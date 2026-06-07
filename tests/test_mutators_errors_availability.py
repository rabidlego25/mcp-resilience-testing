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
