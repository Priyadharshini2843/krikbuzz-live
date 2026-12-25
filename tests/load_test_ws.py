import asyncio
import json
import sys
import time
import websockets

WS_URL = sys.argv[1] if len(sys.argv) > 1 else "ws://127.0.0.1:8000/ws?matchId=demo&since=0"


async def client_worker(client_id: int, results: list):
    async with websockets.connect(WS_URL) as ws:
        # Drain initial replay, wait for one fresh live ball
        start = time.time()
        while True:
            raw = await asyncio.wait_for(ws.recv(), timeout=10)
            msg = json.loads(raw)
            if msg.get("type") == "ball" and (time.time() - start) > 0.5:
                results.append((client_id, msg["seq"], time.time()))
                break


async def main():
    print(f"Testing 50 concurrent WebSocket clients against: {WS_URL}")
    results = []
    await asyncio.gather(*(client_worker(i, results) for i in range(50)))

    assert len(results) == 50, f"Expected 50 clients, got {len(results)}"
    seqs = [r[1] for r in results]
    timestamps = [r[2] for r in results]
    spread = max(timestamps) - min(timestamps)
    print(f"All 50 clients received live balls (seqs {min(seqs)}..{max(seqs)}) with {spread:.3f}s spread.")
    assert spread < 1.0, f"Fan-out took too long: {spread:.3f}s"
    print("PASS: 50-client fan-out under 1 second!")


if __name__ == "__main__":
    asyncio.run(main())