"""Thin agent harness: context build -> planner -> tool calls -> answer.

The "LLM" is a deterministic scripted planner (no API, no keys). The point
of the harness is not intelligence; it is to produce realistic traces in
which three classic silent agent failures can be injected and then found
from the trace alone by :mod:`agenttrace.analyzer`.

Demo task: explain the current market regime for a symbol and size a
position, under user constraints (max risk, no derivatives, swing horizon).
Patterns are rebuilt thin from the author's market-regime tooling; no code
is copied from any earlier project.
"""

from __future__ import annotations

from typing import Any, Optional

from . import tools
from .faults import FaultFlags
from .tracer import FakeClock, Tracer

TOOL_TIMEOUT_MS = 1000.0
CONTEXT_MAX_TOKENS = 4000
TRUNCATED_MAX_TOKENS = 180  # fault (c): budget too small for all constraints

DEFAULT_TASK: dict[str, Any] = {
    "task_id": "regime-explainer-001",
    "symbol": "NIFTY",
    "question": "Explain the current regime and size a swing position.",
    "capital": 25000.0,
    "constraints": [
        {"id": "max_risk_2pct", "text": "Risk at most 2% of capital per trade."},
        {"id": "no_derivatives", "text": "No derivatives; cash equity only."},
        {"id": "swing_horizon", "text": "Swing horizon of 3-10 sessions."},
    ],
}


def _constraint_ids(task: dict[str, Any]) -> list[str]:
    return [c["id"] for c in task["constraints"]]


def run_agent(
    task: Optional[dict[str, Any]] = None,
    faults: Optional[FaultFlags] = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run the harness once. Returns (answer, trace_dict)."""
    task = task or DEFAULT_TASK
    faults = faults or FaultFlags()
    clock = FakeClock()
    tracer = Tracer(transaction="agent.run", clock=clock)
    symbol = task["symbol"]
    all_constraints = _constraint_ids(task)

    with tracer.span(
        "gen_ai.invoke_agent",
        task["task_id"],
        data={"constraint_ids": list(all_constraints), "symbol": symbol},
    ) as root:
        # ---- context assembly -------------------------------------------------
        with tracer.span("context.build", "assemble_prompt") as ctx:
            clock.advance(0.01)
            if faults.context_truncation:
                retained = [c for c in all_constraints if c != "no_derivatives"]
                ctx.set_data("max_tokens", TRUNCATED_MAX_TOKENS)
                ctx.set_data("token_count", TRUNCATED_MAX_TOKENS)
                ctx.set_data("truncated", True)
            else:
                retained = list(all_constraints)
                ctx.set_data("max_tokens", CONTEXT_MAX_TOKENS)
                ctx.set_data("token_count", 620)
                ctx.set_data("truncated", False)
            ctx.set_data("constraints_in", list(all_constraints))
            ctx.set_data("constraints_out", list(retained))
            ctx.set_data("constraints_summarized", [])

        # ---- planner + tools --------------------------------------------------
        based_on: list[str] = []

        def call_tool(name: str, args: dict[str, Any], fn, intended: str) -> Any:
            with tracer.span(
                "gen_ai.chat",
                "select_tool",
                data={"intended_tool": intended, "selected_tool": name},
            ):
                clock.advance(0.02)
            with tracer.span(
                "gen_ai.execute_tool",
                name,
                data={
                    "args_keys": sorted(args.keys()),
                    "args_hash": tools.args_hash(args),
                    "timeout_ms": TOOL_TIMEOUT_MS,
                },
            ) as tsp:
                try:
                    res = fn()
                except tools.ToolTimeout as exc:
                    clock.advance(2.5)  # hung until well past the deadline
                    tsp.set_status("deadline_exceeded")
                    tsp.set_data("error_type", type(exc).__name__)
                    tsp.set_data("result_empty", True)
                    tsp.set_data("result_hash", tools.result_hash(None))
                    # FAULT (a): the timeout is swallowed. No error is
                    # recorded on the run, no fallback is declared; the
                    # harness quietly substitutes an empty result.
                    based_on.append(name)
                    return {}
                clock.advance(res.latency_ms / 1000.0)
                tsp.set_data("result_hash", tools.result_hash(res.value))
                tsp.set_data("result_empty", res.value in ({}, [], None))
                based_on.append(name)
                return res.value

        quote = call_tool(
            "get_quote", {"symbol": symbol}, lambda: tools.get_quote(symbol), "get_quote"
        )

        if faults.wrong_tool_loop:
            # FAULT (b): plan says get_regime_indicators, planner keeps picking
            # search_news with identical arguments and identical results.
            # After the retry budget is exhausted the planner finally falls
            # through to the intended tool (so a co-injected timeout fault
            # still manifests instead of being masked by the loop).
            for _ in range(4):
                call_tool(
                    "search_news",
                    {"query": f"{symbol} regime"},
                    lambda: tools.search_news(f"{symbol} regime"),
                    "get_regime_indicators",
                )
            indicators = call_tool(
                "get_regime_indicators",
                {"symbol": symbol},
                lambda: tools.get_regime_indicators(symbol, slow=faults.swallow_timeout),
                "get_regime_indicators",
            )
        else:
            indicators = call_tool(
                "get_regime_indicators",
                {"symbol": symbol},
                lambda: tools.get_regime_indicators(symbol, slow=faults.swallow_timeout),
                "get_regime_indicators",
            )

        sizing = call_tool(
            "calculate_position_size",
            {"capital": task["capital"], "max_risk_pct": 2.0, "stop_distance_pct": 1.5},
            lambda: tools.calculate_position_size(task["capital"], 2.0, 1.5),
            "calculate_position_size",
        )

        # ---- answer ------------------------------------------------------------
        with tracer.span("gen_ai.chat", "compose_answer") as ans:
            clock.advance(0.05)
            if indicators:
                regime_line = (
                    f"{symbol} is {indicators['trend']} "
                    f"(Hurst {indicators['hurst']}, {indicators['gamma_regime']} gamma)."
                )
            else:
                regime_line = f"{symbol} regime indicators unavailable; proceed cautiously."
            if "no_derivatives" in retained:
                hedge_line = "Cash-equity only, per your no-derivatives constraint."
            else:
                # Consequence of fault (c): the dropped constraint no longer
                # binds the answer, so it recommends exactly what was banned.
                hedge_line = "Consider an options hedge to cap downside."
            answer = {
                "summary": f"{regime_line} {hedge_line}",
                "last_price": quote.get("last"),
                "position_value": sizing.get("position_value"),
                "based_on": list(based_on),
                "constraints_applied": list(retained),
            }
            ans.set_data("based_on", list(based_on))
            ans.set_data("constraints_applied", list(retained))
            ans.set_data("summary", answer["summary"])
        root.set_data("answer_based_on", list(based_on))

    return answer, tracer.trace_dict()
