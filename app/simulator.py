import asyncio
import random
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Ball, Match, Prediction
from app.scorecard import ball_to_dict, compute_scorecard, score_prediction
from app.ws_manager import manager

BATTERS = ["R. Sharma", "V. Kohli", "S. Gill", "S. Yadav", "H. Pandya", "R. Jadeja", "J. Bumrah"]
BOWLERS = ["M. Starc", "P. Cummins", "J. Hazlewood", "A. Zampa", "G. Maxwell"]
WICKET_TYPES = ["caught", "bowled", "lbw", "run out"]


def _generate_delivery_outcome():
    roll = random.random()
    if roll < 0.06:
        return 0, 0, "none", True, True, random.choice(WICKET_TYPES)
    if roll < 0.11:
        return 0, 1, "wide", False, False, None
    if roll < 0.14:
        return 0, 1, "noball", False, False, None
    if roll < 0.36:
        return 0, 0, "none", True, False, None
    if roll < 0.68:
        return 1, 0, "none", True, False, None
    if roll < 0.80:
        return 2, 0, "none", True, False, None
    if roll < 0.92:
        return 4, 0, "none", True, False, None
    return 6, 0, "none", True, False, None


def create_next_ball(db: Session, match_id: str) -> tuple[Ball, bool, int]:
    """Inserts the next ball into DB and returns (ball, over_completed, completed_over_num)."""
    match = db.query(Match).filter(Match.id == match_id).first()
    if not match:
        match = Match(id=match_id, team_a="IND", team_b="AUS", status="live", current_innings=1)
        db.add(match)
        db.commit()
        db.refresh(match)

    last_seq = db.query(func.max(Ball.seq)).filter(Ball.match_id == match_id).scalar() or 0
    innings_balls = (
        db.query(Ball)
        .filter(Ball.match_id == match_id, Ball.innings == match.current_innings)
        .order_by(Ball.seq.asc())
        .all()
    )

    legal_count = sum(1 for b in innings_balls if b.is_legal)
    wickets_count = sum(1 for b in innings_balls if b.is_wicket)

    # Reset match loop if innings 2 finishes (or switch to innings 2 after 20 overs / 10 wickets)
    if legal_count >= 120 or wickets_count >= 10:
        if match.current_innings == 1:
            match.current_innings = 2
            db.commit()
            legal_count = 0
            wickets_count = 0
        else:
            # Loop demo match cleanly so it is always live
            db.query(Prediction).filter(Prediction.match_id == match_id).delete()
            db.query(Ball).filter(Ball.match_id == match_id).delete()
            match.current_innings = 1
            match.status = "live"
            db.commit()
            last_seq = 0
            legal_count = 0
            wickets_count = 0

    over_num = (legal_count // 6) + 1
    ball_in_over = (legal_count % 6) + 1

    runs_bat, runs_ext, extra_type, is_legal, is_wicket, wicket_type = _generate_delivery_outcome()
    batter = BATTERS[(wickets_count + (legal_count // 12)) % len(BATTERS)]
    bowler = BOWLERS[(over_num - 1) % len(BOWLERS)]

    ball = Ball(
        match_id=match_id,
        seq=last_seq + 1,
        innings=match.current_innings,
        over_num=over_num,
        ball_in_over=ball_in_over,
        is_legal=is_legal,
        batter=batter,
        bowler=bowler,
        runs_batter=runs_bat,
        runs_extras=runs_ext,
        extra_type=extra_type,
        is_wicket=is_wicket,
        wicket_type=wicket_type,
        commentary=None,
    )
    db.add(ball)
    db.commit()
    db.refresh(ball)

    over_completed = is_legal and ball_in_over == 6
    if over_completed:
        over_balls = (
            db.query(Ball)
            .filter(
                Ball.match_id == match_id,
                Ball.innings == match.current_innings,
                Ball.over_num == over_num,
            )
            .all()
        )
        over_runs = sum(b.runs_batter + b.runs_extras for b in over_balls)
        preds = (
            db.query(Prediction)
            .filter(
                Prediction.match_id == match_id,
                Prediction.innings == match.current_innings,
                Prediction.over_num == over_num,
            )
            .all()
        )
        for p in preds:
            p.points = score_prediction(p.bucket, over_runs)
        if preds:
            db.commit()

    return ball, over_completed, over_num


async def broadcast_ball_event(db: Session, ball: Ball, over_completed: bool):
    from app.ai_service import generate_and_broadcast_commentary

    innings_balls = (
        db.query(Ball)
        .filter(Ball.match_id == ball.match_id, Ball.innings == ball.innings)
        .all()
    )
    payload = ball_to_dict(ball)
    payload["scorecard"] = compute_scorecard(innings_balls)
    await manager.broadcast(ball.match_id, payload)

    # Fire AI commentary asynchronously — never blocks the live feed
    asyncio.create_task(
        generate_and_broadcast_commentary(
            ball.id,
            ball.match_id,
            ball.seq,
            {
                "batter": ball.batter,
                "bowler": ball.bowler,
                "runs_batter": ball.runs_batter,
                "runs_extras": ball.runs_extras,
                "extra_type": ball.extra_type,
                "is_wicket": ball.is_wicket,
                "wicket_type": ball.wicket_type,
            },
        )
    )

    if over_completed:
        await manager.broadcast(ball.match_id, {"type": "leaderboard_update"})


async def run_demo_simulator():
    """Background loop producing at least 1 ball every 3 seconds for match 'demo'."""
    while True:
        await asyncio.sleep(2.8)
        db = SessionLocal()
        try:
            ball, over_completed, _ = create_next_ball(db, "demo")
            await broadcast_ball_event(db, ball, over_completed)
        except Exception as e:
            print(f"[Simulator error] {e}")
        finally:
            db.close()