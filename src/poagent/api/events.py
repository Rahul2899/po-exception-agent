"""App-wide Server-Sent Events: every document and activity change goes to every open screen.

Each subscriber has its own bounded queue on the server's event loop. Worker threads publish
through `call_soon_threadsafe`. A subscriber that disconnects, or falls so far behind that its
queue fills up, is removed, so a closed browser tab leaves nothing behind.
"""

import asyncio
import threading
from collections.abc import AsyncIterator

from pydantic import BaseModel

HEARTBEAT_S = 15.0
_QUEUE_SIZE = 1000


class Broadcast:
    """Fan-out of (kind, json) events to every subscriber."""

    def __init__(self) -> None:
        self._subscribers: dict[asyncio.Queue[str], asyncio.AbstractEventLoop] = {}
        self._lock = threading.Lock()

    @property
    def subscribers(self) -> int:
        """How many streams are open."""
        with self._lock:
            return len(self._subscribers)

    def publish(self, kind: str, payload: BaseModel) -> None:
        """Send one event to every subscriber; safe to call from any thread."""
        text = f"event: {kind}\ndata: {payload.model_dump_json()}\n\n"
        with self._lock:
            targets = list(self._subscribers.items())
        for queue, loop in targets:
            loop.call_soon_threadsafe(self._offer, queue, text)

    def _offer(self, queue: asyncio.Queue[str], text: str) -> None:
        try:
            queue.put_nowait(text)
        except asyncio.QueueFull:  # a stuck client: drop it rather than grow without bound
            self._drop(queue)

    def _drop(self, queue: asyncio.Queue[str]) -> None:
        with self._lock:
            self._subscribers.pop(queue, None)

    async def stream(self, heartbeat_s: float = HEARTBEAT_S) -> AsyncIterator[str]:
        """SSE text for one client: events as they happen, a comment line when it is quiet."""
        queue: asyncio.Queue[str] = asyncio.Queue(_QUEUE_SIZE)
        with self._lock:
            self._subscribers[queue] = asyncio.get_running_loop()
        try:
            yield ": connected\n\n"
            while queue in self._subscribers:
                try:
                    yield await asyncio.wait_for(queue.get(), heartbeat_s)
                except TimeoutError:
                    yield ": heartbeat\n\n"
        finally:
            self._drop(queue)
