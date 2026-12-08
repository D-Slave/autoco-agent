"""실행 이벤트 알림. 이벤트 자체는 DB(run_events)에 있고, 여기서는 기다리는 SSE에 "새 것이 있다"만 알린다."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Callable


class EventHub:
    def __init__(self) -> None:
        self._waiters: dict[str, set[asyncio.Event]] = defaultdict(set)
        # 모든 실행의 새 이벤트를 듣는 쪽(알림기)
        self._listeners: list[Callable[[str], None]] = []

    def listen(self, callback: Callable[[str], None]) -> None:
        self._listeners.append(callback)

    def subscribe(self, run_id: str) -> asyncio.Event:
        event = asyncio.Event()
        self._waiters[run_id].add(event)
        return event

    def unsubscribe(self, run_id: str, event: asyncio.Event) -> None:
        waiters = self._waiters.get(run_id)
        if waiters is None:
            return
        waiters.discard(event)
        if not waiters:
            del self._waiters[run_id]

    def notify(self, run_id: str) -> None:
        for event in self._waiters.get(run_id, ()):
            event.set()
        for callback in self._listeners:
            callback(run_id)
