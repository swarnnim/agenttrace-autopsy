"""Toggleable fault injection for the AgentTrace Autopsy demo.

Each fault is off by default; the clean run is the control. Faults are
injected at the harness/tool layer, never by editing the trace afterwards —
the analyzer must find them from trace evidence alone.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FaultFlags:
    # (a) get_regime_indicators exceeds its timeout; the harness catches the
    #     TimeoutError, substitutes an empty result and carries on as if the
    #     call succeeded. The trace shows a deadline_exceeded tool span under
    #     an "ok" run whose answer still claims to be based on that tool.
    swallow_timeout: bool = False

    # (b) The planner keeps selecting search_news when its own plan says
    #     get_regime_indicators, with identical arguments, four times in a
    #     row — a wrong-tool selection loop with no progress between retries.
    wrong_tool_loop: bool = False

    # (c) Context assembly truncates to a small token budget and drops the
    #     "no_derivatives" constraint. The answer then recommends an options
    #     hedge — behaviour the dropped constraint existed to prevent.
    context_truncation: bool = False

    @classmethod
    def only(cls, name: str) -> "FaultFlags":
        valid = {"swallow_timeout", "wrong_tool_loop", "context_truncation"}
        if name not in valid:
            raise ValueError(f"unknown fault {name!r}; expected one of {sorted(valid)}")
        return cls(**{name: True})

    @classmethod
    def all(cls) -> "FaultFlags":
        return cls(swallow_timeout=True, wrong_tool_loop=True, context_truncation=True)
