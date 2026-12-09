"""Analyzer tests: each fault pinpointed from the trace alone; clean control
and near-miss variants produce zero false positives."""

import copy
import json

from agenttrace.analyzer import analyze
from agenttrace.faults import FaultFlags
from agenttrace.harness import run_agent


def _roundtripped(trace):
    """Analyzer must work on a JSON-parsed trace, not harness objects."""
    return json.loads(json.dumps(trace))


def test_clean_run_has_zero_findings():
    _, trace = run_agent()
    assert analyze(_roundtripped(trace)) == []


def test_swallowed_timeout_pinpointed():
    _, trace = run_agent(faults=FaultFlags.only("swallow_timeout"))
    findings = analyze(_roundtripped(trace))
    assert [f.fault for f in findings] == ["swallowed_timeout"]
    f = findings[0]
    assert f.span_name == "gen_ai.execute_tool:get_regime_indicators"
    assert f.evidence["status"] == "deadline_exceeded"
    assert f.evidence["duration_ms"] >= f.evidence["timeout_ms"]
    assert f.evidence["root_status"] == "ok"
    assert f.evidence["result_empty"] is True


def test_wrong_tool_loop_pinpointed():
    _, trace = run_agent(faults=FaultFlags.only("wrong_tool_loop"))
    findings = analyze(_roundtripped(trace))
    assert [f.fault for f in findings] == ["wrong_tool_loop"]
    f = findings[0]
    assert f.span_name == "gen_ai.execute_tool:search_news"
    assert f.evidence["repeats"] == 4
    assert f.evidence["intended_tool"] == "get_regime_indicators"
    assert f.evidence["selected_tool"] == "search_news"


def test_context_truncation_pinpointed():
    _, trace = run_agent(faults=FaultFlags.only("context_truncation"))
    findings = analyze(_roundtripped(trace))
    assert [f.fault for f in findings] == ["context_truncation"]
    f = findings[0]
    assert f.span_name == "context.build:assemble_prompt"
    assert f.evidence["dropped_constraints"] == ["no_derivatives"]
    assert f.severity == "high"
    assert "no_derivatives" not in f.evidence["answer_constraints_applied"]


def test_all_faults_together_all_found():
    _, trace = run_agent(faults=FaultFlags.all())
    faults = {f.fault for f in analyze(_roundtripped(trace))}
    assert faults == {"swallowed_timeout", "wrong_tool_loop", "context_truncation"}


def test_handled_timeout_is_not_flagged():
    """Near miss: a timeout that the trace shows as handled is not silent."""
    _, trace = run_agent(faults=FaultFlags.only("swallow_timeout"))
    trace = copy.deepcopy(trace)
    tool = next(s for s in trace["spans"] if s["description"] == "get_regime_indicators")
    trace["spans"].append(
        {
            "trace_id": trace["trace_id"],
            "span_id": "f" * 16,
            "parent_span_id": trace["spans"][0]["span_id"],
            "op": "agent.recover",
            "description": "fallback_declared",
            "start_timestamp": tool["end_timestamp"],
            "end_timestamp": tool["end_timestamp"] + 0.01,
            "status": "ok",
            "data": {"handled_span_id": tool["span_id"]},
            "tags": {},
        }
    )
    assert analyze(trace) == []


def test_legitimate_retry_with_changing_args_is_not_flagged():
    """Near miss: repeated tool calls whose arguments change are progress."""
    _, trace = run_agent(faults=FaultFlags.only("wrong_tool_loop"))
    trace = copy.deepcopy(trace)
    news = [s for s in trace["spans"] if s["description"] == "search_news"]
    for i, span in enumerate(news):
        span["data"]["args_hash"] = f"hash-{i}"
        span["data"]["result_hash"] = f"result-{i}"
    assert analyze(trace) == []


def test_summarized_constraint_is_not_flagged():
    """Near miss: a constraint carried in summarized form is not dropped."""
    _, trace = run_agent(faults=FaultFlags.only("context_truncation"))
    trace = copy.deepcopy(trace)
    ctx = next(s for s in trace["spans"] if s["op"] == "context.build")
    ctx["data"]["constraints_summarized"] = ["no_derivatives"]
    assert analyze(trace) == []


def test_finding_line_is_human_readable():
    _, trace = run_agent(faults=FaultFlags.only("swallow_timeout"))
    line = analyze(trace)[0].line()
    assert line.startswith("[FAULT] swallowed_timeout @ gen_ai.execute_tool:get_regime_indicators")
