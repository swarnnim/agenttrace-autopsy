"""Structured span tracer modelled on Sentry's span/transaction shape.

A trace is a plain JSON-serialisable dict::

    {
      "trace_id": "<32 hex>",
      "transaction": "agent.run",
      "spans": [
        {
          "trace_id": ..., "span_id": "<16 hex>", "parent_span_id": ... | None,
          "op": "gen_ai.execute_tool", "description": "get_regime_indicators",
          "start_timestamp": 0.0, "end_timestamp": 0.12,
          "status": "ok" | "deadline_exceeded" | "internal_error",
          "data": {...}, "tags": {...}
        }, ...
      ]
    }

Field names (op, description, start_timestamp, end_timestamp, status, data,
tags, parent_span_id) deliberately mirror Sentry's span model so the prep
code maps 1:1 onto ``sentry_sdk.start_span`` when the real SDK is wired in
during the 21-22 Dec build window. No Sentry SDK dependency is taken here:
stdlib only, zero cost, no keys.
"""

from __future__ import annotations

import json
import secrets
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Optional


def _new_trace_id() -> str:
    return secrets.token_hex(16)  # 32 hex chars, like Sentry trace ids


def _new_span_id() -> str:
    return secrets.token_hex(8)  # 16 hex chars


@dataclass
class Span:
    trace_id: str
    span_id: str
    parent_span_id: Optional[str]
    op: str
    description: str
    start_timestamp: float
    end_timestamp: Optional[float] = None
    status: str = "ok"
    data: dict[str, Any] = field(default_factory=dict)
    tags: dict[str, str] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return f"{self.op}:{self.description}"

    @property
    def duration_ms(self) -> float:
        if self.end_timestamp is None:
            return 0.0
        return (self.end_timestamp - self.start_timestamp) * 1000.0

    def set_data(self, key: str, value: Any) -> None:
        self.data[key] = value

    def set_status(self, status: str) -> None:
        self.status = status

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "op": self.op,
            "description": self.description,
            "start_timestamp": self.start_timestamp,
            "end_timestamp": self.end_timestamp,
            "status": self.status,
            "data": dict(self.data),
            "tags": dict(self.tags),
        }


class FakeClock:
    """Deterministic clock: time only moves when ``advance`` is called."""

    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self._now = start

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


class Tracer:
    """Collects spans for one transaction (one agent run)."""

    def __init__(
        self,
        transaction: str = "agent.run",
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.trace_id = _new_trace_id()
        self.transaction = transaction
        self._clock = clock or time.time
        self._spans: list[Span] = []
        self._stack: list[Span] = []

    @contextmanager
    def span(
        self,
        op: str,
        description: str,
        data: Optional[dict[str, Any]] = None,
        tags: Optional[dict[str, str]] = None,
    ) -> Iterator[Span]:
        parent = self._stack[-1] if self._stack else None
        span = Span(
            trace_id=self.trace_id,
            span_id=_new_span_id(),
            parent_span_id=parent.span_id if parent else None,
            op=op,
            description=description,
            start_timestamp=self._clock(),
            data=dict(data or {}),
            tags=dict(tags or {}),
        )
        self._spans.append(span)
        self._stack.append(span)
        try:
            yield span
        except Exception:
            if span.status == "ok":
                span.status = "internal_error"
            raise
        finally:
            span.end_timestamp = self._clock()
            self._stack.pop()

    def advance(self, seconds: float) -> None:
        """Advance a FakeClock (no-op for a real clock)."""
        adv = getattr(self._clock, "advance", None)
        if callable(adv):
            adv(seconds)

    def trace_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "transaction": self.transaction,
            "spans": [s.to_dict() for s in self._spans],
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.trace_dict(), indent=indent, sort_keys=True)
