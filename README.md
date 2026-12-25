# Krikbuzz Live — Real-Time Cricket Match Centre with AI

A mobile-first, real-time cricket match centre featuring sub-second WebSocket fan-out, sequence-based reconnect replay, over-by-over predictions with a live leaderboard, rate-limited & AI-moderated fan chat, non-blocking AI ball commentary, and grounded match Q&A.

- **Built by:** Priyadharshini M
- **Live Demo:**  https://krikbuzz-live-c0zj.onrender.com/
- **Tech Stack:** FastAPI, SQLAlchemy, SQLite/PostgreSQL, Native WebSockets, Google Gemini (`gemini-3.5-flash-lite`), Vanilla HTML/CSS/JS

## Quick Start (Local)
```bash
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1 | macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # Add your JWT_SECRET and GEMINI_API_KEY
uvicorn app.main:app --reload
