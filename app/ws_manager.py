import asyncio
from collections import defaultdict
from fastapi import WebSocket


class ConnectionManager:
    def __init__(self):
        self.rooms: dict[str, set[WebSocket]] = defaultdict(set)

    async def connect(self, match_id: str, websocket: WebSocket):
        self.rooms[match_id].add(websocket)

    def disconnect(self, match_id: str, websocket: WebSocket):
        self.rooms[match_id].discard(websocket)
        if not self.rooms[match_id]:
            self.rooms.pop(match_id, None)

    async def broadcast(self, match_id: str, payload: dict):
        clients = list(self.rooms.get(match_id, set()))
        if not clients:
            return

        async def _send(ws: WebSocket):
            try:
                await ws.send_json(payload)
            except Exception:
                self.disconnect(match_id, ws)

        await asyncio.gather(*(_send(ws) for ws in clients), return_exceptions=True)


manager = ConnectionManager()