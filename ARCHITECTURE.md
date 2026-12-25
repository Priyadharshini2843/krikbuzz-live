# Krikbuzz Live — Architecture

## System Overview
```text
[Mobile Web Client]
   │  REST (Auth, Matches, Predictions, Chat, Ask)
   │  WebSocket (/ws?matchId=demo&since=<seq>)
   ▼
[FastAPI + Uvicorn]
   ├── Auth Layer (JWT + bcrypt + fan/admin guards)
   ├── WebSocket ConnectionManager (in-memory match rooms, parallel fan-out)
   ├── Background Demo Simulator (1 ball / ~2.8s, loops forever)
   ├── AI Service (Gemini 3.5 Flash-Lite: async commentary, chat moderation, grounded Ask)
   └── SQLAlchemy ORM ──► [SQLite / PostgreSQL]