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


def _fire(mut, n: int) -> list:
    return [
        mut.process(
            MutationContext(Direction.REQUEST, _call(rid=i), 0.0, "tools/call", "read_file")
        )
        for i in range(n)
    ]


def test_token_bucket_allows_burst_then_throttles():
    mut = get_mutator("token_bucket")(
        seed=1, schedule={"type": "always"}, params={"capacity": 2, "refill_every": 100}
    )
    results = _fire(mut, 4)
    # First 2 pass (burst), then the bucket is empty (refill won't trigger for 100 calls).
    assert results[0].action is ActionKind.PASS
    assert results[1].action is ActionKind.PASS
    assert results[2].action is ActionKind.SHORT_CIRCUIT
    assert results[3].action is ActionKind.SHORT_CIRCUIT
    assert results[2].message["error"]["data"]["http_status"] == 429


def test_token_bucket_refills_after_interval():
    mut = get_mutator("token_bucket")(
        seed=1, schedule={"type": "always"}, params={"capacity": 1, "refill_every": 3}
    )
    actions = [r.action for r in _fire(mut, 7)]
    # Initial token passes call 0; refills land on the 3rd/6th call (index 2, 5).
    P, X = ActionKind.PASS, ActionKind.SHORT_CIRCUIT
    assert actions == [P, X, P, X, X, P, X]


def test_token_bucket_is_deterministic():
    def run() -> list:
        mut = get_mutator("token_bucket")(
            seed=7, schedule={"type": "always"}, params={"capacity": 2, "refill_every": 3}
        )
        return [r.action for r in _fire(mut, 8)]

    assert run() == run()  # reproducible: count-based, no wall-clock


def test_throughput_decay_grows_then_caps():
    mut = get_mutator("throughput_decay")(
        seed=1,
        schedule={"type": "always"},
        params={"base_ms": 0, "step_ms": 100, "max_ms": 250},
    )
    delays = [r.delay_s for r in _fire(mut, 4)]
    assert delays == [0.0, 0.1, 0.2, 0.25]  # 0,100,200,then capped at 250ms
    assert all(r.action is ActionKind.DELAY for r in _fire(mut, 1))
