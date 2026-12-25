import json
import time
from google import genai
from google.genai import types

from app.config import GEMINI_API_KEY
from app.database import SessionLocal
from app.models import Ball
from app.ws_manager import manager

_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None
MODEL_NAME = "gemini-3.5-flash-lite"
_last_comm_ai_call = 0.0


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
    global _last_comm_ai_call
    # Throttle commentary AI calls to preserve free-tier RPM for Ask AI & Moderation
    now = time.time()
    if not _client or (now - _last_comm_ai_call) < 6.0:
        return _fallback_commentary(ball_data)

    _last_comm_ai_call = now
    prompt = (
        "You are a crisp cricket commentator. Write exactly ONE short, exciting commentary line "
        "(max 18 words) strictly from this ball JSON. Do not invent any player stats, scores, or history.\n"
        f"BALL_DATA: {json.dumps(ball_data)}"
    )
    try:
        res = _client.models.generate_content(model=MODEL_NAME, contents=prompt)
        text = (res.text or "").strip().replace("\n", " ")
        return text if text else _fallback_commentary(ball_data)
    except Exception as e:
        print(f"[Gemini commentary error] {e}")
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
    except Exception as e:
        print(f"[Gemini moderation error] {e}")
        return True, "ok"


def _grounded_fallback_answer(stats: dict, question: str) -> str:
    q = question.lower()
    sc = stats.get("current_scorecard", {})
    if "run rate" in q or "crr" in q:
        return f"The current run rate is {sc.get('run_rate', 0.0)} ({sc.get('runs', 0)}/{sc.get('wickets', 0)} in {sc.get('overs', '0.0')} overs)."
    if "top scorer" in q or "most runs" in q or "highest" in q:
        top = (stats.get("top_batters") or [None])[0]
        if top:
            return f"The top scorer is {top['name']} with {top['runs']} runs off {top['balls']} balls."
    if "wicket" in q or "bowler" in q:
        top_b = (stats.get("top_bowlers") or [None])[0]
        if top_b:
            return f"The top bowler is {top_b['name']} with {top_b['wickets']} wicket(s) for {top_b['runs']} runs in {top_b['overs']} overs."
    if "score" in q or "overs" in q:
        return f"The current score is {sc.get('runs', 0)}/{sc.get('wickets', 0)} in {sc.get('overs', '0.0')} overs."
    return "I do not have that data in the current match records."


def answer_match_question(stats: dict, question: str) -> str:
    """Strictly grounded Q&A using only computed DB stats."""
    if not _client:
        return _grounded_fallback_answer(stats, question)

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
        return (res.text or "").strip() or _grounded_fallback_answer(stats, question)
    except Exception as e:
        print(f"[Gemini ask error] {e}")
        return _grounded_fallback_answer(stats, question)