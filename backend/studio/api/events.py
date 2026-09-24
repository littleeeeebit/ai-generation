"""WebSocket hub. publish() is sync and runs on the event loop thread; each client drains its own queue."""

import asyncio

from starlette.websockets import WebSocket, WebSocketDisconnect


class Hub:
    def __init__(self):
        self._clients: set[asyncio.Queue] = set()

    def publish(self, type: str, **data) -> None:
        for q in self._clients:
            q.put_nowait({"type": type, **data})

    async def serve(self, ws: WebSocket) -> None:
        await ws.accept()
        q: asyncio.Queue = asyncio.Queue()
        self._clients.add(q)

        async def pump():
            while True:
                await ws.send_json(await q.get())

        sender = asyncio.create_task(pump())
        try:
            # Receiving is how a closed socket (client gone, server shutting down) is noticed.
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            self._clients.discard(q)
            sender.cancel()
