# AgentTrace Autopsy

**My agent failed silently. Traces turned a 2-hour hunt into a 2-minute fix.**

A thin agent harness (context build → planner → tool calls → answer) wired
with Sentry-shaped tracing, three deliberately injected silent failures, and
a trace analyzer that pinpoints each failure **from the spans alone** — the
same evidence you actually have in Sentry after an agent misbehaves in
production.

Prep scaffold for the DEV **Sentry Agent Tracing Challenge** (9–27 Dec 2026).
The live Sentry SDK wiring and demo screenshots land in the 21–22 Dec build
window; this repo already contains the harness, fault injection, analyzer
and tests so that window starts at the demo, not at setup.

> The demo task (market-regime explainer) is illustrative only and is not
> financial advice. All tools are deterministic fakes — no network, no API
> keys, no real market data.

## The three silent failures

| Fault | What happens | What the trace shows |
|---|---|---|
| `swallowed_timeout` | A tool hangs past its deadline; the harness catches the timeout, substitutes an empty result and answers anyway | `deadline_exceeded` tool span under an `ok` run; the answer still claims to be based on that tool |
| `wrong_tool_loop` | The planner keeps selecting `search_news` when its own plan says `get_regime_indicators`, 4× with identical arguments | Consecutive identical `args_hash` + `result_hash` tool spans; planner spans show intended ≠ selected |
| `context_truncation` | Context assembly truncates and drops the `no_derivatives` constraint; the answer then recommends an options hedge | Constraint present on the run span, absent from the context span's `constraints_out` and from the answer's `constraints_applied` |

Each fault is toggleable (`FaultFlags`), injected at the harness/tool layer
— never by editing the trace afterwards. The clean run is the control and
produces zero findings.

## Run it

```bash
python -m agenttrace.demo              # all scenarios
python -m agenttrace.demo --fault timeout
python -m agenttrace.demo --json       # dump the trace JSON too
pytest                                  # 22 tests
```

Sample output (`--fault all`):

```
=== scenario: all ===
answer: NIFTY regime indicators unavailable; proceed cautiously. Consider an options hedge to cap downside.
spans: 17  findings: 3
  [FAULT] swallowed_timeout @ gen_ai.execute_tool:get_regime_indicators (span d61571d5) duration_ms=2500 timeout_ms=1000.0 status=deadline_exceeded root_status=ok result_empty=True answer_based_on_tool=True :: tool get_regime_indicators timed out but the run stayed ok and the answer is still based on it
  [FAULT] wrong_tool_loop @ gen_ai.execute_tool:search_news (span 28ca4600) repeats=4 args_hash=c88c8d999836 result_hash=09f48f2ff618 intended_tool=get_regime_indicators selected_tool=search_news :: search_news selected 4x with identical arguments and results while the plan intended get_regime_indicators
  [FAULT] context_truncation @ context.build:assemble_prompt (span fb1b2907) dropped_constraints=['no_derivatives'] token_count=180 max_tokens=180 answer_constraints_applied=['max_risk_2pct', 'swing_horizon'] :: context assembly dropped constraint(s) ['no_derivatives'] present on the run; the answer no longer applies them
```

## How it maps to Sentry

Span field names (`op`, `description`, `start_timestamp`, `end_timestamp`,
`status`, `data`, `tags`, `parent_span_id`) mirror Sentry's span model, and
ops use Sentry's GenAI conventions so the prep code maps 1:1 onto the SDK:

| Prep span | Sentry SDK equivalent |
|---|---|
| `gen_ai.invoke_agent` (root) | `sentry_sdk.start_transaction(name="agent.run", op="gen_ai.invoke_agent")` |
| `gen_ai.chat` (`select_tool`, `compose_answer`) | `start_span(op="gen_ai.chat", ...)` |
| `gen_ai.execute_tool` | `start_span(op="gen_ai.execute_tool", name=<tool>)` |
| `context.build` | custom op span with constraint/token data |
| `handled_span_id` marker | a captured error event with `mechanism.handled = true` on the same trace |
| `analyze(trace_dict)` | the same rules run over the trace exported from Sentry |

Privacy by design: span data stores `args_hash` + argument key names, never
raw argument values.

## Layout

- `agenttrace/tracer.py` — Sentry-shaped span tracer (stdlib only)
- `agenttrace/harness.py` — thin deterministic agent harness
- `agenttrace/tools.py` — fake tools with fixed latencies/results
- `agenttrace/faults.py` — toggleable fault injection
- `agenttrace/analyzer.py` — trace-only fault pinpointing
- `agenttrace/demo.py` — CLI demo
- `tests/` — tracer, harness, analyzer and false-positive guard tests
- `REVIEW.md` — strict-judge flaw review and the requirements-drop checklist

## Status

Prep complete (9 Dec 2026): harness, three faults, analyzer, 22 green
tests. Remaining for the build window: Sentry free account + SDK wiring,
before/after trace screenshots per fault, fix commit per fault, DEV post.
See `REVIEW.md` for what must change when the official challenge
requirements drop (12 Dec recheck).
