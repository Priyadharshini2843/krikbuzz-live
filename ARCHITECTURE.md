# Krikbuzz Live — Architecture

## System Overview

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

## Data Model
- **`users`**: `id`, `name`, `email` (unique), `password_hash`, `role` (`fan` | `admin`)
- **`matches`**: `id` (`demo`), `team_a`, `team_b`, `status`, `current_innings`
- **`balls`**: `id`, `match_id`, `seq` (unique per match), `innings`, `over_num`, `ball_in_over`, `is_legal`, `batter`, `bowler`, `runs_batter`, `runs_extras`, `extra_type`, `is_wicket`, `wicket_type`, `commentary`
- **`predictions`**: `id`, `match_id`, `user_id`, `innings`, `over_num`, `bucket` (`0-5` | `6-10` | `11+`), `points` — unique constraint on `(match_id, user_id, innings, over_num)`
- **`chat_messages`**: `id`, `match_id`, `user_id`, `user_name`, `text`, `created_at`

## Key Design Decisions & Trade-offs
1. **Reconnect Replay (`since=<seq>`):** Every ball is persisted with a monotonically increasing `seq` per match. On reconnect, the client passes its `lastSeq` in `/ws?matchId=demo&since=<lastSeq>`. The server replays all DB rows with `seq > lastSeq` in order before attaching the socket to live fan-out, and the client deduplicates by `seq`.
2. **Non-blocking AI Commentary:** The simulator persists and broadcasts each ball over WebSocket immediately (<50ms), then fires `asyncio.create_task()` to generate commentary and emit a `commentary_update` event. LLM latency never stalls the live feed.
3. **Preventing AI Hallucinations:** `compute_match_stats()` deterministically aggregates exact batter/bowler/scorecard stats from the `balls` table. Gemini receives only that JSON summary and is instructed to refuse any question the data cannot answer.

## What Breaks First at 100,000 Fans?
1. **Single-process WebSocket fan-out & file descriptors:** One Python process cannot hold 100k concurrent sockets or fan out within 1s. **Fix:** Run multiple stateless WebSocket gateway instances behind a load balancer, connected via **Redis Pub/Sub**.
2. **Database read/write contention:** 100k reconnecting clients querying `balls` simultaneously would overwhelm the primary DB. **Fix:** Cache the latest scorecard and recent ball list in **Redis**, use connection pooling (**PgBouncer**), and serve replay reads from cache/read-replicas.
3. **LLM quota on `/ask` and `/chat`:** **Fix:** Per-user rate limiting (backed by Redis), response caching for common match questions, and queuing moderation/commentary bursts.