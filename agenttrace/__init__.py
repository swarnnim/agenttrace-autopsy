"""AgentTrace Autopsy — prep scaffold for the DEV Sentry Agent Tracing Challenge."""

from .analyzer import Finding, analyze
from .faults import FaultFlags
from .harness import DEFAULT_TASK, run_agent
from .tracer import FakeClock, Span, Tracer

__all__ = [
    "DEFAULT_TASK",
    "FakeClock",
    "FaultFlags",
    "Finding",
    "Span",
    "Tracer",
    "analyze",
    "run_agent",
]
