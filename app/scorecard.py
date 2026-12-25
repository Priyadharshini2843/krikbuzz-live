from collections import defaultdict
from typing import Any


def compute_scorecard(balls: list[Any]) -> dict:
    total_runs = 0
    wickets = 0
    legal_balls = 0
    extras = 0

    for b in balls:
        total_runs += b.runs_batter + b.runs_extras
        extras += b.runs_extras
        if b.is_wicket:
            wickets += 1
        if b.is_legal:
            legal_balls += 1

    overs = f"{legal_balls // 6}.{legal_balls % 6}"
    run_rate = round(total_runs / (legal_balls / 6), 2) if legal_balls > 0 else 0.0

    return {
        "runs": total_runs,
        "wickets": wickets,
        "overs": overs,
        "legal_balls": legal_balls,
        "extras": extras,
        "run_rate": run_rate,
    }


def ball_to_dict(b: Any) -> dict:
    return {
        "type": "ball",
        "id": b.id,
        "match_id": b.match_id,
        "seq": b.seq,
        "innings": b.innings,
        "over_num": b.over_num,
        "ball_in_over": b.ball_in_over,
        "is_legal": b.is_legal,
        "batter": b.batter,
        "bowler": b.bowler,
        "runs_batter": b.runs_batter,
        "runs_extras": b.runs_extras,
        "extra_type": b.extra_type,
        "is_wicket": b.is_wicket,
        "wicket_type": b.wicket_type,
        "commentary": b.commentary,
        "created_at": b.created_at.isoformat() if b.created_at else None,
    }


def get_bucket_index(runs: int) -> int:
    if runs <= 5:
        return 0  # "0-5"
    if runs <= 10:
        return 1  # "6-10"
    return 2      # "11+"


def bucket_str_to_index(bucket: str) -> int:
    return {"0-5": 0, "6-10": 1, "11+": 2}[bucket]


def score_prediction(predicted_bucket: str, actual_runs: int) -> int:
    diff = abs(bucket_str_to_index(predicted_bucket) - get_bucket_index(actual_runs))
    if diff == 0:
        return 10
    if diff == 1:
        return 3
    return 0


def compute_match_stats(balls: list[Any], match_id: str) -> dict:
    """Deterministic aggregate stats passed to Gemini for 'Ask the match'."""
    innings_balls: dict[int, list[Any]] = defaultdict(list)
    batters: dict[str, dict] = defaultdict(lambda: {"runs": 0, "balls": 0, "fours": 0, "sixes": 0, "out": False})
    bowlers: dict[str, dict] = defaultdict(lambda: {"runs": 0, "legal_balls": 0, "wickets": 0})

    for b in balls:
        innings_balls[b.innings].append(b)

        bat = batters[b.batter]
        bat["runs"] += b.runs_batter
        if b.extra_type != "wide":
            bat["balls"] += 1
        if b.runs_batter == 4:
            bat["fours"] += 1
        if b.runs_batter == 6:
            bat["sixes"] += 1
        if b.is_wicket:
            bat["out"] = True

        bowl = bowlers[b.bowler]
        bowl["runs"] += b.runs_batter + (b.runs_extras if b.extra_type in ("wide", "noball") else 0)
        if b.is_legal:
            bowl["legal_balls"] += 1
        if b.is_wicket:
            bowl["wickets"] += 1

    batting_summary = sorted(
        [{"name": name, **stats} for name, stats in batters.items()],
        key=lambda x: x["runs"],
        reverse=True,
    )
    bowling_summary = sorted(
        [
            {
                "name": name,
                "overs": f"{s['legal_balls'] // 6}.{s['legal_balls'] % 6}",
                "runs": s["runs"],
                "wickets": s["wickets"],
            }
            for name, s in bowlers.items()
        ],
        key=lambda x: x["wickets"],
        reverse=True,
    )

    latest_innings = max(innings_balls.keys()) if innings_balls else 1
    current_score = compute_scorecard(innings_balls.get(latest_innings, []))

    return {
        "match_id": match_id,
        "current_innings": latest_innings,
        "current_scorecard": current_score,
        "total_balls_recorded": len(balls),
        "top_batters": batting_summary[:5],
        "top_bowlers": bowling_summary[:5],
        "last_6_balls": [
            {
                "seq": b.seq,
                "over": f"{b.over_num - 1}.{b.ball_in_over}",
                "batter": b.batter,
                "bowler": b.bowler,
                "runs_batter": b.runs_batter,
                "runs_extras": b.runs_extras,
                "extra_type": b.extra_type,
                "is_wicket": b.is_wicket,
                "wicket_type": b.wicket_type,
            }
            for b in balls[-6:]
        ],
    }