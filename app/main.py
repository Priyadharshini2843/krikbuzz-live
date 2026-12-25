from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import asyncio
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai_service import answer_match_question, moderate_chat_message
from app.auth import create_access_token, get_current_user, hash_password, require_admin, verify_password
from app.config import ADMIN_EMAIL, ADMIN_PASSWORD
from app.database import Base, SessionLocal, engine, get_db
from app.models import Ball, ChatMessage, Match, Prediction, User
from app.scorecard import ball_to_dict, compute_match_stats, compute_scorecard
from app.simulator import broadcast_ball_event, create_next_ball, run_demo_simulator
from app.ws_manager import manager

# Rate limiter: max 5 chat messages per 10 seconds per user
chat_rate_windows: dict[int, deque] = defaultdict(deque)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        if not db.query(Match).filter(Match.id == "demo").first():
            db.add(Match(id="demo", team_a="IND", team_b="AUS", status="live", current_innings=1))
            db.commit()

        if not db.query(User).filter(User.email == ADMIN_EMAIL).first():
            db.add(
                User(
                    name="Admin",
                    email=ADMIN_EMAIL,
                    password_hash=hash_password(ADMIN_PASSWORD),
                    role="admin",
                )
            )
            db.commit()
    finally:
        db.close()

    sim_task = asyncio.create_task(run_demo_simulator())
    yield
    sim_task.cancel()


app = FastAPI(title="Krikbuzz Live", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---- Schemas ----
class SignupRequest(BaseModel):
    email: EmailStr
    password: str
    name: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class PredictionRequest(BaseModel):
    innings: int
    over: int
    bucket: str  # "0-5" | "6-10" | "11+"


class ChatRequest(BaseModel):
    text: str


class AskRequest(BaseModel):
    question: str


# ---- Contract Endpoints ----
@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/auth/signup")
def signup(body: SignupRequest, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == body.email.lower()).first():
        raise HTTPException(status_code=409, detail="Email already registered")

    user = User(
        name=body.name.strip(),
        email=body.email.lower(),
        password_hash=hash_password(body.password),
        role="fan",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(user.id, user.role)
    return {
        "token": token,
        "user": {"id": user.id, "name": user.name, "email": user.email, "role": user.role},
    }


@app.post("/api/auth/login")
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == body.email.lower()).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    token = create_access_token(user.id, user.role)
    return {
        "token": token,
        "user": {"id": user.id, "name": user.name, "email": user.email, "role": user.role},
    }


@app.get("/api/matches")
def list_matches(db: Session = Depends(get_db)):
    matches = db.query(Match).all()
    results = []
    for m in matches:
        innings_balls = (
            db.query(Ball)
            .filter(Ball.match_id == m.id, Ball.innings == m.current_innings)
            .all()
        )
        results.append(
            {
                "id": m.id,
                "team_a": m.team_a,
                "team_b": m.team_b,
                "status": m.status,
                "current_innings": m.current_innings,
                "scorecard": compute_scorecard(innings_balls),
            }
        )
    return {"matches": results}


@app.get("/api/matches/{match_id}/balls")
def get_balls(match_id: str, since: int = Query(0, ge=0), db: Session = Depends(get_db)):
    balls = (
        db.query(Ball)
        .filter(Ball.match_id == match_id, Ball.seq > since)
        .order_by(Ball.seq.asc())
        .all()
    )
    return {"balls": [ball_to_dict(b) for b in balls]}


@app.post("/api/matches/{match_id}/predictions")
def create_prediction(
    match_id: str,
    body: PredictionRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if body.bucket not in ("0-5", "6-10", "11+"):
        raise HTTPException(status_code=400, detail="bucket must be '0-5', '6-10', or '11+'")

    innings_balls = (
        db.query(Ball)
        .filter(Ball.match_id == match_id, Ball.innings == body.innings)
        .all()
    )
    legal_count = sum(1 for b in innings_balls if b.is_legal)
    current_over = (legal_count // 6) + 1

    # Lock predictions once the over has started
    if body.over <= current_over:
        raise HTTPException(
            status_code=400,
            detail=f"Predictions are locked for over {body.over}. Current over is {current_over}.",
        )

    pred = Prediction(
        match_id=match_id,
        user_id=user.id,
        innings=body.innings,
        over_num=body.over,
        bucket=body.bucket,
    )
    db.add(pred)
    try:
        db.commit()
        db.refresh(pred)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="You already predicted this over.")

    return {
        "prediction": {
            "id": pred.id,
            "innings": pred.innings,
            "over": pred.over_num,
            "bucket": pred.bucket,
        }
    }


@app.get("/api/matches/{match_id}/leaderboard")
def get_leaderboard(match_id: str, db: Session = Depends(get_db)):
    rows = (
        db.query(
            User.id,
            User.name,
            func.coalesce(func.sum(Prediction.points), 0).label("total_points"),
            func.count(Prediction.id).label("predictions_count"),
        )
        .join(Prediction, Prediction.user_id == User.id)
        .filter(Prediction.match_id == match_id)
        .group_by(User.id, User.name)
        .order_by(func.coalesce(func.sum(Prediction.points), 0).desc())
        .all()
    )
    return {
        "leaderboard": [
            {
                "user_id": r.id,
                "name": r.name,
                "points": int(r.total_points),
                "predictions": int(r.predictions_count),
            }
            for r in rows
        ]
    }


@app.post("/api/matches/{match_id}/chat")
async def post_chat(
    match_id: str,
    body: ChatRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    # Rate limit: 5 messages per 10 seconds
    now = time.time()
    q = chat_rate_windows[user.id]
    while q and now - q[0] > 10.0:
        q.popleft()
    if len(q) >= 5:
        raise HTTPException(status_code=429, detail="Rate limit exceeded: max 5 messages per 10 seconds")

    # AI moderation check -> HTTP 422 if blocked
    allowed, reason = moderate_chat_message(text)
    if not allowed:
        raise HTTPException(status_code=422, detail=f"Message blocked: {reason}")

    q.append(now)

    msg = ChatMessage(match_id=match_id, user_id=user.id, user_name=user.name, text=text)
    db.add(msg)
    db.commit()
    db.refresh(msg)

    payload = {
        "type": "chat",
        "id": msg.id,
        "user_id": msg.user_id,
        "user_name": msg.user_name,
        "text": msg.text,
        "created_at": msg.created_at.isoformat() if msg.created_at else None,
    }
    await manager.broadcast(match_id, payload)
    return payload


@app.get("/api/matches/{match_id}/chat")
def get_chat_history(match_id: str, db: Session = Depends(get_db)):
    msgs = (
        db.query(ChatMessage)
        .filter(ChatMessage.match_id == match_id)
        .order_by(ChatMessage.created_at.desc())
        .limit(50)
        .all()
    )
    return {
        "messages": [
            {
                "id": m.id,
                "user_id": m.user_id,
                "user_name": m.user_name,
                "text": m.text,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in reversed(msgs)
        ]
    }


@app.post("/api/matches/{match_id}/ask")
def ask_match(match_id: str, body: AskRequest, db: Session = Depends(get_db)):
    balls = (
        db.query(Ball)
        .filter(Ball.match_id == match_id)
        .order_by(Ball.seq.asc())
        .all()
    )
    stats = compute_match_stats(balls, match_id)
    answer = answer_match_question(stats, body.question)
    return {"answer": answer}


@app.post("/api/matches/{match_id}/simulate")
async def simulate_ball(
    match_id: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    ball, over_completed, _ = create_next_ball(db, match_id)
    await broadcast_ball_event(db, ball, over_completed)
    return {"ball": ball_to_dict(ball)}


# ---- WebSocket Hub with Replay ----
@app.websocket("/ws")
async def websocket_endpoint(
    websocket: WebSocket,
    matchId: str = Query("demo"),
    since: int = Query(0, ge=0),
):
    await websocket.accept()

    db = SessionLocal()
    try:
        missed = (
            db.query(Ball)
            .filter(Ball.match_id == matchId, Ball.seq > since)
            .order_by(Ball.seq.asc())
            .all()
        )
        for b in missed:
            await websocket.send_json(ball_to_dict(b))
    finally:
        db.close()

    await manager.connect(matchId, websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(matchId, websocket)
    except Exception:
        manager.disconnect(matchId, websocket)

app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
def serve_index():
    return FileResponse("static/index.html")