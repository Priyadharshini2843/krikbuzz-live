import json
from google import genai
from google.genai import types

from app.config import GEMINI_API_KEY
from app.database import SessionLocal
from app.models import Ball
from app.ws_manager import manager

_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None
MODEL_NAME = "gemini-2.5-flash"


def _fallback_commentary(ball_data: dict) -> str:
    if ball_data.get("is_wicket"):
        return f"OUT! {ball_data['batter']} departs ({ball_data.get('wicket_type') or 'wicket'}) off {ball_data['bowler']}."
    if ball_data.get("extra_type") in ("wide", "noball"):
        return f"{ball_data['extra_type'].title()} from {ball_data['bowler']} — extra run to the total."
    runs = ball_data.get("runs_batter", 0)
    if runs == 6:
        return f"SIX! {ball_data['batter']} launches {ball_data['bowler']} over the rope!"
    if runs == 4:
        return f"FOUR! {ball_data['batter']} finds the boundary off {ball_data['bowler']}."
    if runs == 0:
        return f"Dot ball. {ball_data['bowler']} keeps it tight to {ball_data['batter']}."
    return f"{ball_data['batter']} takes {runs} run(s) off {ball_data['bowler']}."


def generate_commentary_sync(ball_data: dict) -> str:
    if not _client:
        return _fallback_commentary(ball_data)
    prompt = (
        "You are a crisp cricket commentator. Write exactly ONE short, exciting commentary line "
        "(max 18 words) strictly from this ball JSON. Do not invent any player stats, scores, or history.\n"
        f"BALL_DATA: {json.dumps(ball_data)}"
    )
    try:
        res = _client.models.generate_content(model=MODEL_NAME, contents=prompt)
        text = (res.text or "").strip().replace("\n", " ")
        return text if text else _fallback_commentary(ball_data)
    except Exception:
        return _fallback_commentary(ball_data)


async def generate_and_broadcast_commentary(ball_id: int, match_id: str, seq: int, ball_data: dict):
    """Non-blocking background task: runs AFTER the ball is already broadcast over WS."""
    import asyncio
    commentary = await asyncio.to_thread(generate_commentary_sync, ball_data)

    db = SessionLocal()
    try:
        ball = db.query(Ball).filter(Ball.id == ball_id).first()
        if ball:
            ball.commentary = commentary
            db.commit()
    finally:
        db.close()

    await manager.broadcast(
        match_id,
        {"type": "commentary_update", "seq": seq, "commentary": commentary},
    )


def moderate_chat_message(text: str) -> tuple[bool, str]:
    """Returns (allowed, reason). Blocks abusive/toxic/hateful messages (HTTP 422)."""
    lowered = text.lower()
    blocked_words = ["idiot", "stupid", "moron", "bastard", "bitch", "fuck", "shit", "kill yourself", "hate you"]
    if any(w in lowered for w in blocked_words):
        return False, "Message blocked by moderation policy."

    if not _client:
        return True, "ok"

    prompt = (
        "Moderate this live cricket fan chat message. Block hate speech, slurs, harassment, threats, "
        "or abusive profanity. Normal cricket banter is allowed. "
        'Reply ONLY with JSON: {"allowed": true, "reason": "ok"} or {"allowed": false, "reason": "short reason"}.\n'
        f"Message: {json.dumps(text)}"
    )
    try:
        res = _client.models.generate_content(
            model=MODEL_NAME,
            contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
        data = json.loads(res.text or "{}")
        return bool(data.get("allowed", True)), str(data.get("reason", "ok"))
    except Exception:
        return True, "ok"


def answer_match_question(stats: dict, question: str) -> str:
    """Strictly grounded Q&A using only computed DB stats."""
    if not _client:
        sc = stats.get("current_scorecard", {})
        return (
            f"Current score: {sc.get('runs', 0)}/{sc.get('wickets', 0)} "
            f"in {sc.get('overs', '0.0')} overs (RR: {sc.get('run_rate', 0.0)}). "
            "(Set GEMINI_API_KEY for full AI Q&A.)"
        )

    prompt = (
        "You are a cricket match assistant for Krikbuzz Live. "
        "Answer the user's question STRICTLY using ONLY the MATCH_DATA JSON below. "
        "Rules:\n"
        "1. Never invent, guess, or calculate any number not supported by MATCH_DATA.\n"
        "2. If MATCH_DATA does not contain enough information to answer the question, reply clearly: "
        "'I do not have that data in the current match records.'\n"
        "3. Keep answers concise (1–3 sentences).\n\n"
        f"MATCH_DATA: {json.dumps(stats)}\n"
        f"QUESTION: {question}"
    )
    try:
        res = _client.models.generate_content(model=MODEL_NAME, contents=prompt)
        return (res.text or "").strip() or "I do not have that data in the current match records."
    except Exception:
        return "I couldn't process that question right now. Please try again."