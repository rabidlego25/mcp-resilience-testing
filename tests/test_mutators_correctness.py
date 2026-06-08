"""Correctness mutators silently return valid-looking but wrong tool results."""

from __future__ import annotations

from mcp_robustbench.mutators import get_mutator
from mcp_robustbench.mutators.base import MutationContext
from mcp_robustbench.types import ActionKind, Direction


def _result(blocks: list[dict] | None = None, rid: int = 4, is_error: bool = False) -> dict:
    if blocks is None:
        blocks = [{"type": "text", "text": "the quick brown fox jumps over the lazy dog"}]
    result: dict = {"content": blocks}
    if is_error:
        result["isError"] = True
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _ctx(msg: dict, tool: str = "read_file") -> MutationContext:
    return MutationContext(Direction.RESPONSE, msg, 0.0, "tools/call", tool)


def test_truncate_result_cuts_text():
    mut = get_mutator("truncate_result")(
        seed=1, schedule={"type": "always"}, params={"max_chars": 9}
    )
    res = mut.process(_ctx(_result()))
    assert res.action is ActionKind.REPLACE
    assert res.message["result"]["content"][0]["text"] == "the quick"


def test_truncate_result_passthrough_when_short_enough():
    mut = get_mutator("truncate_result")(
        seed=1, schedule={"type": "always"}, params={"max_chars": 999}
    )
    res = mut.process(_ctx(_result()))
    assert res.action is ActionKind.PASS


def test_truncate_result_skips_errored_result():
    mut = get_mutator("truncate_result")(seed=1, schedule={"type": "always"}, params={})
    res = mut.process(_ctx(_result(is_error=True)))
    assert res.action is ActionKind.PASS


def test_partial_result_drops_trailing_blocks():
    blocks = [{"type": "text", "text": f"line {i}"} for i in range(3)]
    mut = get_mutator("partial_result")(seed=1, schedule={"type": "always"}, params={"keep": 1})
    res = mut.process(_ctx(_result(blocks)))
    assert res.action is ActionKind.REPLACE
    assert res.message["result"]["content"] == [{"type": "text", "text": "line 0"}]
    assert res.event.details == {"kept": 1, "dropped": 2}


def test_partial_result_passthrough_when_nothing_to_drop():
    mut = get_mutator("partial_result")(seed=1, schedule={"type": "always"}, params={"keep": 5})
    res = mut.process(_ctx(_result()))
    assert res.action is ActionKind.PASS


def test_stale_result_replays_first_value():
    mut = get_mutator("stale_result")(seed=1, schedule={"type": "always"}, params={})
    first = mut.process(_ctx(_result([{"type": "text", "text": "v1"}], rid=1)))
    second = mut.process(_ctx(_result([{"type": "text", "text": "v2"}], rid=2)))
    assert first.action is ActionKind.PASS  # first call is fresh + memoized
    assert second.action is ActionKind.REPLACE
    assert second.message["id"] == 2  # replies to the right request
    assert second.message["result"]["content"][0]["text"] == "v1"  # but with stale data


def test_stale_result_keys_by_tool():
    mut = get_mutator("stale_result")(seed=1, schedule={"type": "always"}, params={})
    a1 = mut.process(_ctx(_result([{"type": "text", "text": "A"}]), tool="read_file"))
    b1 = mut.process(_ctx(_result([{"type": "text", "text": "B"}]), tool="list_dir"))
    assert a1.action is ActionKind.PASS
    assert b1.action is ActionKind.PASS  # different tool -> own cache slot, still fresh


def test_empty_result_drops_all_content():
    mut = get_mutator("empty_result")(seed=1, schedule={"type": "always"}, params={})
    res = mut.process(_ctx(_result()))
    assert res.action is ActionKind.REPLACE
    assert res.message["result"]["content"] == []


def test_empty_result_passthrough_when_already_empty():
    mut = get_mutator("empty_result")(seed=1, schedule={"type": "always"}, params={})
    res = mut.process(_ctx(_result([])))
    assert res.action is ActionKind.PASS


def test_corrupt_result_scrambles_text_reproducibly():
    text = "the quick brown fox"

    def run() -> str:
        mut = get_mutator("corrupt_result")(seed=42, schedule={"type": "always"}, params={})
        res = mut.process(_ctx(_result([{"type": "text", "text": text}])))
        return res.message["result"]["content"][0]["text"]

    out = run()
    assert out != text  # corrupted
    assert sorted(out) == sorted(text)  # same characters, scrambled
    assert run() == out  # seeded -> deterministic
