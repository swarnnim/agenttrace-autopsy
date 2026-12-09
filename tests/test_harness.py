import json

from agenttrace.faults import FaultFlags
from agenttrace.harness import run_agent


def _ops(trace):
    return [s["op"] for s in trace["spans"]]


def test_clean_run_shape_and_answer():
    answer, trace = run_agent()
    assert _ops(trace)[0] == "gen_ai.invoke_agent"
    assert "context.build" in _ops(trace)
    assert _ops(trace).count("gen_ai.execute_tool") == 3
    assert any(s["description"] == "compose_answer" for s in trace["spans"])
    assert "range-bound" in answer["summary"]
    assert "no-derivatives" in answer["summary"]
    assert answer["constraints_applied"] == [
        "max_risk_2pct",
        "no_derivatives",
        "swing_horizon",
    ]


def test_trace_survives_json_roundtrip():
    _, trace = run_agent(faults=FaultFlags.all())
    parsed = json.loads(json.dumps(trace))
    assert parsed == trace


def test_timeout_fault_produces_deadline_exceeded_span_but_ok_run():
    answer, trace = run_agent(faults=FaultFlags.only("swallow_timeout"))
    tool = next(s for s in trace["spans"] if s["description"] == "get_regime_indicators")
    root = trace["spans"][0]
    assert tool["status"] == "deadline_exceeded"
    assert root["status"] == "ok"  # the swallow: run claims success
    assert "unavailable" in answer["summary"]


def test_loop_fault_repeats_wrong_tool_four_times():
    _, trace = run_agent(faults=FaultFlags.only("wrong_tool_loop"))
    news = [s for s in trace["spans"] if s["description"] == "search_news"]
    assert len(news) == 4
    assert len({s["data"]["args_hash"] for s in news}) == 1
    plans = [s for s in trace["spans"] if s["op"] == "gen_ai.chat" and s["description"] == "select_tool"]
    assert any(p["data"]["intended_tool"] != p["data"]["selected_tool"] for p in plans)


def test_truncation_fault_drops_constraint_and_changes_answer():
    answer, trace = run_agent(faults=FaultFlags.only("context_truncation"))
    ctx = next(s for s in trace["spans"] if s["op"] == "context.build")
    assert "no_derivatives" not in ctx["data"]["constraints_out"]
    assert ctx["data"]["truncated"] is True
    assert "options hedge" in answer["summary"]
