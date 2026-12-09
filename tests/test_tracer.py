import json

from agenttrace.tracer import FakeClock, Tracer


def test_span_parent_linkage_and_status():
    tracer = Tracer(clock=FakeClock())
    with tracer.span("agent.run", "root") as root:
        with tracer.span("gen_ai.execute_tool", "get_quote") as tool:
            tracer.advance(0.1)
            tool.set_data("args_hash", "abc")
    trace = tracer.trace_dict()
    assert trace["transaction"] == "agent.run"
    spans = trace["spans"]
    assert spans[0]["parent_span_id"] is None
    assert spans[1]["parent_span_id"] == spans[0]["span_id"] == root.span_id
    assert spans[1]["status"] == "ok"
    assert spans[1]["data"]["args_hash"] == "abc"
    assert spans[1]["end_timestamp"] > spans[1]["start_timestamp"]


def test_trace_is_json_roundtrippable():
    tracer = Tracer(clock=FakeClock())
    with tracer.span("agent.run", "root"):
        with tracer.span("gen_ai.execute_tool", "get_quote"):
            tracer.advance(0.05)
    parsed = json.loads(tracer.to_json())
    assert parsed["trace_id"] == tracer.trace_id
    assert len(parsed["trace_id"]) == 32
    assert all(len(s["span_id"]) == 16 for s in parsed["spans"])


def test_exception_marks_span_internal_error():
    tracer = Tracer(clock=FakeClock())
    try:
        with tracer.span("gen_ai.execute_tool", "boom"):
            raise RuntimeError("nope")
    except RuntimeError:
        pass
    assert tracer.trace_dict()["spans"][0]["status"] == "internal_error"
