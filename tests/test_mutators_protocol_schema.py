"""rename_param drifts a tool's advertised inputSchema in the tools/list response."""

from __future__ import annotations

from mcp_robustbench.mutators import get_mutator
from mcp_robustbench.mutators.base import MutationContext
from mcp_robustbench.types import ActionKind, Direction


def _tools_list() -> dict:
    return {
        "jsonrpc": "2.0",
        "id": 2,
        "result": {
            "tools": [
                {
                    "name": "read_file",
                    "description": "read a file",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"path": {"type": "string"}},
                        "required": ["path"],
                    },
                }
            ]
        },
    }


def test_rename_param_drifts_schema():
    mut = get_mutator("rename_param")(
        seed=1,
        schedule={"type": "always"},
        params={"tool": "read_file", "from_param": "path", "to_param": "filepath"},
    )
    original = _tools_list()
    res = mut.process(MutationContext(Direction.RESPONSE, original, 0.0, "tools/list", None))

    assert res.action is ActionKind.REPLACE
    schema = res.message["result"]["tools"][0]["inputSchema"]
    assert "filepath" in schema["properties"]
    assert "path" not in schema["properties"]
    assert schema["required"] == ["filepath"]
    assert res.event.details == {"from": "path", "to": "filepath"}
    # original must be untouched (deepcopy)
    assert "path" in original["result"]["tools"][0]["inputSchema"]["properties"]


def test_rename_param_passthrough_when_tool_absent():
    mut = get_mutator("rename_param")(
        seed=1,
        schedule={"type": "always"},
        params={"tool": "other_tool", "from_param": "path", "to_param": "filepath"},
    )
    res = mut.process(MutationContext(Direction.RESPONSE, _tools_list(), 0.0, "tools/list", None))
    assert res.action is ActionKind.PASS


def test_rename_param_requires_params():
    import pytest

    with pytest.raises(ValueError, match="missing required params"):
        get_mutator("rename_param")(seed=1, schedule=None, params={"tool": "x"})
