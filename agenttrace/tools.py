"""Deterministic fake tools for the thin agent harness.

No network, no API keys, no randomness: every tool returns fixed data and a
fixed simulated latency so traces are reproducible in tests and in the demo.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any


def args_hash(args: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(args, sort_keys=True).encode()).hexdigest()[:12]


def result_hash(result: Any) -> str:
    return hashlib.sha256(json.dumps(result, sort_keys=True, default=str).encode()).hexdigest()[:12]


@dataclass(frozen=True)
class ToolResult:
    value: Any
    latency_ms: float


class ToolTimeout(TimeoutError):
    pass


def get_quote(symbol: str) -> ToolResult:
    return ToolResult({"symbol": symbol, "last": 25893.0, "change_pct": 0.42}, latency_ms=80)


def get_regime_indicators(symbol: str, *, slow: bool = False) -> ToolResult:
    if slow:
        # Simulated upstream hang: latency far beyond the caller's timeout.
        raise ToolTimeout(f"get_regime_indicators({symbol}) exceeded deadline")
    return ToolResult(
        {"symbol": symbol, "trend": "range-bound", "hurst": 0.586, "gamma_regime": "negative"},
        latency_ms=120,
    )


def search_news(query: str) -> ToolResult:
    return ToolResult(
        {"query": query, "headlines": ["Markets steady ahead of policy decision"]},
        latency_ms=150,
    )


def calculate_position_size(capital: float, max_risk_pct: float, stop_distance_pct: float) -> ToolResult:
    risk_amount = capital * (max_risk_pct / 100.0)
    size = risk_amount / (stop_distance_pct / 100.0)
    return ToolResult({"position_value": round(size, 2), "risk_amount": round(risk_amount, 2)}, latency_ms=30)
