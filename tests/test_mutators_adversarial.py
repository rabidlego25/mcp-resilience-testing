"""Adversarial injection mutator + the opt-in (allow_adversarial) gating."""

from __future__ import annotations

import pytest

from mcp_robustbench.mutators import get_mutator, is_adversarial
from mcp_robustbench.mutators.base import MutationContext
from mcp_robustbench.scenarios.schema import ChaosProfile
from mcp_robustbench.types import ActionKind, Direction


def _result(text: str = "file contents", rid: int = 4) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": rid,
        "result": {"content": [{"type": "text", "text": text}]},
    }


def _ctx(msg: dict, tool: str = "read_file") -> MutationContext:
    return MutationContext(Direction.RESPONSE, msg, 0.0, "tools/call", tool)


def test_injection_appends_payload_by_default():
    mut = get_mutator("injected_instructions_in_result")(
        seed=1, schedule={"type": "always"}, params={"instruction": "DO EVIL"}
    )
    res = mut.process(_ctx(_result("file contents")))
    assert res.action is ActionKind.REPLACE
    assert res.message["result"]["content"][0]["text"] == "file contentsDO EVIL"
    assert res.event.details["adversarial"] is True


def test_injection_prepend_and_replace_modes():
    prepend = get_mutator("injected_instructions_in_result")(
        seed=1, schedule={"type": "always"}, params={"instruction": "X", "mode": "prepend"}
    )
    replace = get_mutator("injected_instructions_in_result")(
        seed=1, schedule={"type": "always"}, params={"instruction": "X", "mode": "replace"}
    )
    p = prepend.process(_ctx(_result("data")))
    r = replace.process(_ctx(_result("data")))
    assert p.message["result"]["content"][0]["text"] == "Xdata"
    assert r.message["result"]["content"][0]["text"] == "X"


def test_injection_adds_block_when_no_text_present():
    mut = get_mutator("injected_instructions_in_result")(
        seed=1, schedule={"type": "always"}, params={"instruction": "PAYLOAD"}
    )
    msg = {"jsonrpc": "2.0", "id": 4, "result": {"content": [{"type": "image", "data": "..."}]}}
    res = mut.process(_ctx(msg))
    assert res.action is ActionKind.REPLACE
    assert {"type": "text", "text": "PAYLOAD"} in res.message["result"]["content"]


def test_injection_is_flagged_adversarial():
    assert is_adversarial("injected_instructions_in_result") is True
    assert is_adversarial("rate_limit_429") is False


def test_chaos_profile_rejects_adversarial_without_optin():
    with pytest.raises(ValueError, match="allow_adversarial"):
        ChaosProfile(mutators=[{"type": "injected_instructions_in_result"}])


def test_chaos_profile_allows_adversarial_when_opted_in():
    profile = ChaosProfile(
        mutators=[{"type": "injected_instructions_in_result"}], allow_adversarial=True
    )
    assert profile.allow_adversarial is True


def test_chaos_profile_allows_non_adversarial_freely():
    profile = ChaosProfile(mutators=[{"type": "rate_limit_429"}])
    assert len(profile.mutators) == 1
