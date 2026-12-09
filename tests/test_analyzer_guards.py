"""False-positive guards added after the strict-judge review (see REVIEW.md)."""

import copy

from agenttrace.analyzer import analyze
from agenttrace.faults import FaultFlags
from agenttrace.harness import run_agent


def test_empty_trace_has_no_findings():
    assert analyze({"trace_id": "x", "spans": []}) == []
    assert analyze({}) == []


def test_slow_but_successful_tool_is_not_flagged():
    """A call that exceeds the nominal timeout but returns a real result is
    a latency anomaly, not a swallowed timeout."""
    _, trace = run_agent(faults=FaultFlags.only("swallow_timeout"))
    trace = copy.deepcopy(trace)
    tool = next(s for s in trace["spans"] if s["description"] == "get_regime_indicators")
    tool["status"] = "ok"
    tool["data"]["result_empty"] = False
    tool["data"].pop("error_type", None)
    # duration stays 2500ms > timeout_ms=1000, but the result is real
    assert analyze(trace) == []


def test_timeout_without_answer_reliance_is_medium_not_silent():
    """based_on corroborates; it must not gate detection entirely."""
    _, trace = run_agent(faults=FaultFlags.only("swallow_timeout"))
    trace = copy.deepcopy(trace)
    ans = next(s for s in trace["spans"] if s["description"] == "compose_answer")
    ans["data"]["based_on"] = ["get_quote"]
    findings = analyze(trace)
    assert [f.fault for f in findings] == ["swallowed_timeout"]
    assert findings[0].severity == "medium"
    assert findings[0].evidence["answer_based_on_tool"] is False


def test_declared_polling_repeats_are_not_flagged():
    _, trace = run_agent(faults=FaultFlags.only("wrong_tool_loop"))
    trace = copy.deepcopy(trace)
    for span in trace["spans"]:
        if span["description"] == "search_news":
            span["tags"]["poll"] = "true"
    assert analyze(trace) == []


def test_unrelated_planner_mismatch_does_not_convict_intended_repeats():
    """Mismatches are counted per tool: an intended repeat group stays clean
    even if a different tool was mismatched elsewhere."""
    _, trace = run_agent(faults=FaultFlags.only("wrong_tool_loop"))
    trace = copy.deepcopy(trace)
    # Make the search_news repeats intended, but leave one unrelated mismatch.
    for span in trace["spans"]:
        if span["description"] == "select_tool" and span["data"].get("selected_tool") == "search_news":
            span["data"]["intended_tool"] = "search_news"
    plan = next(s for s in trace["spans"] if s["description"] == "select_tool")
    plan["data"]["intended_tool"] = "get_quote"
    plan["data"]["selected_tool"] = "calculate_position_size"
    assert analyze(trace) == []
