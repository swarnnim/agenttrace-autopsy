"""Trace analyzer: pinpoint injected agent faults from spans alone.

The analyzer receives only the trace dict (as parsed from JSON). It never
sees harness internals, fault flags, or the answer object — every finding
cites a span and the trace evidence that convicts it. This mirrors what a
developer actually has in Sentry after a silent agent failure: spans,
statuses and span data.

Rules
-----
1. ``swallowed_timeout`` — a tool span ended ``deadline_exceeded`` (or ran
   past its ``timeout_ms`` with an empty/error result) yet the run stayed
   ``ok`` and no span records the error as handled. Severity is high when
   the answer still claims to be based on that tool. A timeout that *is*
   handled (a span with ``handled_span_id`` pointing at it, or the run
   itself marked as an error) is not flagged; neither is a slow call that
   returned a real result.
2. ``wrong_tool_loop`` — the same tool is called >=3 times consecutively
   with identical ``args_hash`` *and* identical ``result_hash`` (no
   progress), while planner spans for that tool show the selected tool
   differs from the intended tool. Legitimate retries (changing arguments
   or results) and spans tagged ``poll=true`` are not flagged.
3. ``context_truncation`` — a constraint id present on the run span is
   absent from the context span's ``constraints_out`` and not listed in
   ``constraints_summarized``. Severity rises when the answer span's
   ``constraints_applied`` also lacks it (the drop actually bound behaviour).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

LOOP_MIN_REPEATS = 3


@dataclass
class Finding:
    fault: str
    span_id: str
    span_name: str
    severity: str
    evidence: dict[str, Any] = field(default_factory=dict)
    message: str = ""

    def line(self) -> str:
        ev = " ".join(f"{k}={v}" for k, v in self.evidence.items())
        return f"[FAULT] {self.fault} @ {self.span_name} (span {self.span_id[:8]}) {ev} :: {self.message}"


def _spans(trace: dict[str, Any]) -> list[dict[str, Any]]:
    return list(trace.get("spans", []))


def _name(span: dict[str, Any]) -> str:
    return f"{span.get('op')}:{span.get('description')}"


def _duration_ms(span: dict[str, Any]) -> float:
    start, end = span.get("start_timestamp"), span.get("end_timestamp")
    if start is None or end is None:
        return 0.0
    return (end - start) * 1000.0


def _by_op(spans: list[dict[str, Any]], op: str) -> list[dict[str, Any]]:
    return [s for s in spans if s.get("op") == op]


def _check_swallowed_timeout(spans: list[dict[str, Any]]) -> list[Finding]:
    findings: list[Finding] = []
    roots = _by_op(spans, "gen_ai.invoke_agent")
    root_status = roots[0].get("status", "ok") if roots else "ok"
    answers = [s for s in spans if s.get("description") == "compose_answer"]
    based_on: list[str] = []
    for a in answers:
        based_on.extend(a.get("data", {}).get("based_on", []))
    handled_ids = {
        s.get("data", {}).get("handled_span_id")
        for s in spans
        if s.get("data", {}).get("handled_span_id")
    }

    for span in _by_op(spans, "gen_ai.execute_tool"):
        data = span.get("data", {})
        timeout_ms = data.get("timeout_ms")
        duration = _duration_ms(span)
        # A deadline_exceeded status is decisive. Duration alone is not: a
        # slow-but-successful call that returned a real result is a latency
        # anomaly, not a swallowed timeout, so the duration-only path also
        # requires an empty result or a recorded error type.
        timed_out = span.get("status") == "deadline_exceeded" or (
            timeout_ms is not None
            and duration >= float(timeout_ms)
            and (data.get("result_empty") is True or data.get("error_type"))
        )
        if not timed_out:
            continue
        if span.get("span_id") in handled_ids:
            continue  # error was surfaced/handled somewhere in the trace
        if root_status != "ok":
            continue  # run failed loudly; not a silent swallow
        # "based_on" is corroboration, not a gate: the core evidence
        # (deadline_exceeded tool span under an ok run) is standard Sentry
        # data. When the answer also claims to rely on the dead tool, the
        # silence did real damage, so severity rises.
        relied_on = span.get("description") in based_on
        findings.append(
            Finding(
                fault="swallowed_timeout",
                span_id=span["span_id"],
                span_name=_name(span),
                severity="high" if relied_on else "medium",
                evidence={
                    "duration_ms": round(duration),
                    "timeout_ms": timeout_ms,
                    "status": span.get("status"),
                    "root_status": root_status,
                    "result_empty": data.get("result_empty"),
                    "answer_based_on_tool": relied_on,
                },
                message=(
                    f"tool {span.get('description')} timed out but the run stayed ok"
                    + (" and the answer is still based on it" if relied_on else "")
                ),
            )
        )
    return findings


def _check_wrong_tool_loop(spans: list[dict[str, Any]]) -> list[Finding]:
    findings: list[Finding] = []
    tool_spans = _by_op(spans, "gen_ai.execute_tool")
    plans = [s for s in spans if s.get("op") == "gen_ai.chat" and s.get("description") == "select_tool"]

    def mismatches_for(tool_name: str) -> int:
        """Planner mismatches for this specific tool (not a global count, so
        an unrelated mismatch elsewhere cannot convict an intended repeat)."""
        return sum(
            1
            for p in plans
            if p.get("data", {}).get("selected_tool") == tool_name
            and p.get("data", {}).get("intended_tool")
            and p.get("data", {}).get("intended_tool") != tool_name
        )

    # Consecutive runs of identical (tool, args_hash, result_hash).
    run: list[dict[str, Any]] = []
    runs: list[list[dict[str, Any]]] = []
    for span in tool_spans:
        data = span.get("data", {})
        key = (span.get("description"), data.get("args_hash"), data.get("result_hash"))
        if run:
            prev = run[-1].get("data", {})
            prev_key = (run[-1].get("description"), prev.get("args_hash"), prev.get("result_hash"))
            if key != prev_key:
                runs.append(run)
                run = []
        run.append(span)
    if run:
        runs.append(run)

    for group in runs:
        if len(group) < LOOP_MIN_REPEATS:
            continue
        if any(s.get("tags", {}).get("poll") == "true" for s in group):
            continue  # declared polling: identical repeats are the design
        if mismatches_for(group[0].get("description")) < 2:
            continue  # repeated calls were (mostly) what the planner intended
        first = group[0]
        intended = next(
            (
                p.get("data", {}).get("intended_tool")
                for p in plans
                if p.get("data", {}).get("selected_tool") == first.get("description")
                and p.get("data", {}).get("intended_tool") != first.get("description")
            ),
            None,
        )
        findings.append(
            Finding(
                fault="wrong_tool_loop",
                span_id=first["span_id"],
                span_name=_name(first),
                severity="high",
                evidence={
                    "repeats": len(group),
                    "args_hash": first.get("data", {}).get("args_hash"),
                    "result_hash": first.get("data", {}).get("result_hash"),
                    "intended_tool": intended,
                    "selected_tool": first.get("description"),
                },
                message=(
                    f"{first.get('description')} selected {len(group)}x with identical "
                    f"arguments and results while the plan intended {intended}"
                ),
            )
        )
    return findings


def _check_context_truncation(spans: list[dict[str, Any]]) -> list[Finding]:
    findings: list[Finding] = []
    roots = _by_op(spans, "gen_ai.invoke_agent")
    if not roots:
        return findings
    run_constraints = roots[0].get("data", {}).get("constraint_ids", [])
    answers = [s for s in spans if s.get("description") == "compose_answer"]
    applied: list[str] = []
    for a in answers:
        applied.extend(a.get("data", {}).get("constraints_applied", []))

    for span in _by_op(spans, "context.build"):
        data = span.get("data", {})
        out = set(data.get("constraints_out", []))
        summarized = set(data.get("constraints_summarized", []))
        dropped = [c for c in run_constraints if c not in out and c not in summarized]
        if not dropped:
            continue
        unapplied = [c for c in dropped if c not in applied]
        findings.append(
            Finding(
                fault="context_truncation",
                span_id=span["span_id"],
                span_name=_name(span),
                severity="high" if unapplied else "medium",
                evidence={
                    "dropped_constraints": dropped,
                    "token_count": data.get("token_count"),
                    "max_tokens": data.get("max_tokens"),
                    "answer_constraints_applied": applied,
                },
                message=(
                    f"context assembly dropped constraint(s) {dropped} present on the run; "
                    + (
                        "the answer no longer applies them"
                        if unapplied
                        else "the answer still applies them defensively"
                    )
                ),
            )
        )
    return findings


def analyze(trace: dict[str, Any]) -> list[Finding]:
    """Return all findings for a trace dict (JSON-shaped)."""
    spans = _spans(trace)
    findings: list[Finding] = []
    findings.extend(_check_swallowed_timeout(spans))
    findings.extend(_check_wrong_tool_loop(spans))
    findings.extend(_check_context_truncation(spans))
    return findings
