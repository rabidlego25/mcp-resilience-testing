"""rate_limit_429 short-circuits a tool call with a 429-carrying JSON-RPC error."""

from __future__ import annotations

from mcp_robustbench.jsonrpc import RATE_LIMITED
from mcp_robustbench.mutators import get_mutator
from mcp_robustbench.mutators.base import MutationContext
from mcp_robustbench.types import ActionKind, Direction


def _call(tool: str = "read_file", rid: int = 7) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": rid,
        "method": "tools/call",
        "params": {"name": tool, "arguments": {"path": "data.txt"}},
    }


def test_rate_limit_short_circuits_with_retry_after():
    mut = get_mutator("rate_limit_429")(
        seed=1,
        schedule={"type": "always"},
        params={"retry_after_s": 2.0, "target_tool": "read_file"},
    )
    res = mut.process(MutationContext(Direction.REQUEST, _call(), 0.0, "tools/call", "read_file"))

    assert res.action is ActionKind.SHORT_CIRCUIT
    assert res.message is not None
    assert res.message["id"] == 7
    assert res.message["error"]["code"] == RATE_LIMITED
    assert res.message["error"]["data"]["http_status"] == 429
    assert res.message["error"]["data"]["retry_after"] == 2.0
    assert res.event is not None
    assert res.event.kind == "rate_limit_429"
    assert res.event.recoverable is True


def test_rate_limit_ignores_other_tools():
    mut = get_mutator("rate_limit_429")(
        seed=1, schedule={"type": "always"}, params={"target_tool": "write_file"}
    )
    res = mut.process(
        MutationContext(Direction.REQUEST, _call("read_file"), 0.0, "tools/call", "read_file")
    )
    assert res.action is ActionKind.PASS


def test_rate_limit_only_request_direction():
    mut = get_mutator("rate_limit_429")(seed=1, schedule={"type": "always"}, params={})
    # A response message is never a candidate for this request-direction mutator.
    res = mut.process(MutationContext(Direction.RESPONSE, _call(), 0.0, "tools/call", "read_file"))
    assert res.action is ActionKind.PASS
