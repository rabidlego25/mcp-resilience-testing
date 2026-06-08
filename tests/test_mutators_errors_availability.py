"""tool_iserror (errors) and cold_start_latency (availability) mutators."""

from __future__ import annotations

from mcp_robustbench.mutators import get_mutator
from mcp_robustbench.mutators.base import MutationContext
from mcp_robustbench.types import ActionKind, Direction


def _tool_result(rid: int = 9, is_error: bool = False) -> dict:
    result = {"content": [{"type": "text", "text": "file contents"}]}
    if is_error:
        result["isError"] = True
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def test_tool_iserror_flips_success_to_error():
    mut = get_mutator("tool_iserror")(
        seed=1, schedule={"type": "always"}, params={"message": "boom"}
    )
    res = mut.process(
        MutationContext(Direction.RESPONSE, _tool_result(), 0.0, "tools/call", "read_file")
    )
    assert res.action is ActionKind.REPLACE
    assert res.message["result"]["isError"] is True
    assert res.message["result"]["content"][0]["text"] == "boom"
    assert res.event.kind == "tool_iserror"


def test_tool_iserror_skips_already_errored_result():
    mut = get_mutator("tool_iserror")(seed=1, schedule={"type": "always"}, params={})
    res = mut.process(
        MutationContext(
            Direction.RESPONSE, _tool_result(is_error=True), 0.0, "tools/call", "read_file"
        )
    )
    assert res.action is ActionKind.PASS


def test_tool_iserror_respects_target_tool():
    mut = get_mutator("tool_iserror")(
        seed=1, schedule={"type": "always"}, params={"target_tool": "write_file"}
    )
    res = mut.process(
        MutationContext(Direction.RESPONSE, _tool_result(), 0.0, "tools/call", "read_file")
    )
    assert res.action is ActionKind.PASS


def test_cold_start_latency_delays_first_call():
    mut = get_mutator("cold_start_latency")(
        seed=1, schedule={"type": "first_n", "n": 1}, params={"delay_ms": 250}
    )
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "read_file", "arguments": {"path": "data.txt"}},
    }
    first = mut.process(MutationContext(Direction.REQUEST, call, 0.0, "tools/call", "read_file"))
    second = mut.process(MutationContext(Direction.REQUEST, call, 0.0, "tools/call", "read_file"))

    assert first.action is ActionKind.DELAY
    assert first.delay_s == 0.25
    assert first.event.kind == "cold_start_latency"
    assert second.action is ActionKind.PASS  # only the first call is cold


def _call(tool: str = "read_file", rid: int = 5) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": rid,
        "method": "tools/call",
        "params": {"name": tool, "arguments": {"path": "data.txt"}},
    }


def test_server_down_short_circuits_with_503():
    from mcp_robustbench.jsonrpc import SERVER_UNAVAILABLE

    mut = get_mutator("server_down")(seed=1, schedule={"type": "always"}, params={})
    res = mut.process(MutationContext(Direction.REQUEST, _call(), 0.0, "tools/call", "read_file"))
    assert res.action is ActionKind.SHORT_CIRCUIT
    assert res.message["error"]["code"] == SERVER_UNAVAILABLE
    assert res.message["error"]["data"]["http_status"] == 503
    assert res.event.recoverable is True


def test_hang_timeout_delays_by_default():
    mut = get_mutator("hang_timeout")(
        seed=1, schedule={"type": "always"}, params={"delay_ms": 2000}
    )
    res = mut.process(MutationContext(Direction.REQUEST, _call(), 0.0, "tools/call", "read_file"))
    assert res.action is ActionKind.DELAY
    assert res.delay_s == 2.0
    assert res.event.details["mode"] == "delay"


def test_hang_timeout_drops_when_configured():
    mut = get_mutator("hang_timeout")(seed=1, schedule={"type": "always"}, params={"drop": True})
    res = mut.process(MutationContext(Direction.REQUEST, _call(), 0.0, "tools/call", "read_file"))
    assert res.action is ActionKind.DROP
    assert res.event.recoverable is False


def test_midstream_drop_drops_tool_response():
    mut = get_mutator("midstream_drop")(seed=1, schedule={"type": "always"}, params={})
    response = {"jsonrpc": "2.0", "id": 5, "result": {"content": [{"type": "text", "text": "ok"}]}}
    res = mut.process(MutationContext(Direction.RESPONSE, response, 0.0, "tools/call", "read_file"))
    assert res.action is ActionKind.DROP


def test_midstream_drop_ignores_non_tool_response():
    mut = get_mutator("midstream_drop")(seed=1, schedule={"type": "always"}, params={})
    # initialize response (method != tools/call) is not a candidate
    init = {"jsonrpc": "2.0", "id": 0, "result": {"protocolVersion": "2025-06-18"}}
    res = mut.process(MutationContext(Direction.RESPONSE, init, 0.0, "initialize", None))
    assert res.action is ActionKind.PASS


def test_jsonrpc_error_code_replaces_success_with_protocol_error():
    mut = get_mutator("jsonrpc_error_code")(
        seed=1, schedule={"type": "always"}, params={"code": -32099, "message": "nope"}
    )
    res = mut.process(
        MutationContext(Direction.RESPONSE, _tool_result(), 0.0, "tools/call", "read_file")
    )
    assert res.action is ActionKind.REPLACE
    assert res.message["error"]["code"] == -32099
    assert res.message["error"]["message"] == "nope"
    assert "result" not in res.message


def test_jsonrpc_error_code_skips_non_tool_responses():
    mut = get_mutator("jsonrpc_error_code")(seed=1, schedule={"type": "always"}, params={})
    init = {"jsonrpc": "2.0", "id": 0, "result": {"protocolVersion": "2025-06-18"}}
    res = mut.process(MutationContext(Direction.RESPONSE, init, 0.0, "initialize", None))
    assert res.action is ActionKind.PASS
