"""WebSocket rooms for group chat.

Each open chat page holds one socket per group. Whenever a message is saved
(`publish(gid)`, safe to call from the sync request handlers), every connected
member is sent the messages they haven't seen, rendered for *them*, so what a
nudge reveals to each person is decided in one place (groups._render_message).

One process only: rooms live in memory. Running several workers would need a
shared channel (e.g. Redis pub/sub) behind `publish`.
"""
from __future__ import annotations

import asyncio
from typing import Callable

from fastapi import WebSocket
from starlette.concurrency import run_in_threadpool


class Hub:
    def __init__(self) -> None:
        self.rooms: dict[int, dict[WebSocket, dict]] = {}
        self.loop: asyncio.AbstractEventLoop | None = None
        # fetch(gid, user_id, after) -> list of rendered messages, or None if no longer a member
        self.fetch: Callable[[int, int, int], list[dict] | None] | None = None

    async def join(self, gid: int, ws: WebSocket, user_id: int, after: int) -> None:
        self.loop = asyncio.get_running_loop()
        self.rooms.setdefault(gid, {})[ws] = {"uid": user_id, "last": after}
        await self._push_one(gid, ws)

    def leave(self, gid: int, ws: WebSocket) -> None:
        room = self.rooms.get(gid)
        if room:
            room.pop(ws, None)
            if not room:
                self.rooms.pop(gid, None)

    def publish(self, gid: int) -> None:
        """Tell everyone in the room there is something new. Thread-safe."""
        if self.loop and self.rooms.get(gid):
            asyncio.run_coroutine_threadsafe(self._push_all(gid), self.loop)

    async def _push_all(self, gid: int) -> None:
        for ws in list(self.rooms.get(gid, {})):
            await self._push_one(gid, ws)

    async def _push_one(self, gid: int, ws: WebSocket) -> None:
        state = self.rooms.get(gid, {}).get(ws)
        if not state or not self.fetch:
            return
        try:
            msgs = await run_in_threadpool(self.fetch, gid, state["uid"], state["last"])
            if msgs is None:                       # they left the group
                await ws.close(code=4403)
                self.leave(gid, ws)
            elif msgs:
                state["last"] = max(m["id"] for m in msgs)
                await ws.send_json({"type": "messages", "messages": msgs})
        except Exception:                          # dead socket: drop it, the client reconnects
            self.leave(gid, ws)


hub = Hub()
