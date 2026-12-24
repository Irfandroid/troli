from __future__ import annotations

import time
from threading import Lock
from typing import Any

from pydantic import BaseModel, Field


class FunnelEvent(BaseModel):
    name: str
    session_id: str
    timestamp: float = Field(default_factory=time.time)
    meta: dict[str, Any] = Field(default_factory=dict)


class FunnelTracker:
    """Thread-safe in-memory funnel event log."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._events: list[FunnelEvent] = []
        self._sessions: set[str] = set()

    def record(self, name: str, session_id: str, **meta: Any) -> FunnelEvent:
        event = FunnelEvent(name=name, session_id=session_id, meta=dict(meta))
        with self._lock:
            self._events.append(event)
            self._sessions.add(session_id)
        return event

    def events(self) -> list[FunnelEvent]:
        with self._lock:
            return [event.model_copy(deep=True) for event in self._events]

    def counts(self) -> dict[str, int]:
        with self._lock:
            names = [event.name for event in self._events]
            sessions = len(self._sessions)
        return {
            "sessions": sessions,
            "questions": names.count("question_received"),
            "product_matches": names.count("product_matched"),
            "checkout_links": names.count("checkout_link_created"),
            "handoffs": names.count("handoff_created"),
        }

    def metrics(self) -> dict[str, int | float]:
        counts = self.counts()
        questions = counts["questions"]
        return {
            **counts,
            "checkout_link_rate": round(counts["checkout_links"] / questions, 4) if questions else 0.0,
            "handoff_rate": round(counts["handoffs"] / questions, 4) if questions else 0.0,
        }
