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


def _list_ctx(msg: dict) -> MutationContext:
    return MutationContext(Direction.RESPONSE, msg, 0.0, "tools/list", None)


def test_add_required_param_drifts_schema():
    mut = get_mutator("add_required_param")(
        seed=1,
        schedule={"type": "always"},
        params={"tool": "read_file", "param": "encoding"},
    )
    res = mut.process(_list_ctx(_tools_list()))
    schema = res.message["result"]["tools"][0]["inputSchema"]
    assert res.action is ActionKind.REPLACE
    assert schema["properties"]["encoding"] == {"type": "string"}
    assert "encoding" in schema["required"]


def test_change_param_type_drifts_type():
    mut = get_mutator("change_param_type")(
        seed=1,
        schedule={"type": "always"},
        params={"tool": "read_file", "param": "path", "to_type": "integer"},
    )
    res = mut.process(_list_ctx(_tools_list()))
    assert res.action is ActionKind.REPLACE
    assert (
        res.message["result"]["tools"][0]["inputSchema"]["properties"]["path"]["type"] == "integer"
    )
    assert res.event.details == {"param": "path", "from": "string", "to": "integer"}


def test_remove_tool_midsession_removes_tool():
    mut = get_mutator("remove_tool_midsession")(
        seed=1, schedule={"type": "always"}, params={"tool": "read_file"}
    )
    res = mut.process(_list_ctx(_tools_list()))
    assert res.action is ActionKind.REPLACE
    assert res.message["result"]["tools"] == []


def test_remove_tool_midsession_passthrough_when_absent():
    mut = get_mutator("remove_tool_midsession")(
        seed=1, schedule={"type": "always"}, params={"tool": "other"}
    )
    res = mut.process(_list_ctx(_tools_list()))
    assert res.action is ActionKind.PASS


def test_malformed_jsonrpc_breaks_version():
    mut = get_mutator("malformed_jsonrpc")(
        seed=1, schedule={"type": "always"}, params={"mode": "bad_version"}
    )
    msg = {"jsonrpc": "2.0", "id": 3, "result": {"content": []}}
    res = mut.process(MutationContext(Direction.RESPONSE, msg, 0.0, "tools/call", "read_file"))
    assert res.action is ActionKind.REPLACE
    assert res.message["jsonrpc"] == "1.0"
    assert msg["jsonrpc"] == "2.0"  # original untouched


def test_malformed_jsonrpc_rejects_bad_mode():
    import pytest

    with pytest.raises(ValueError, match="mode must be one of"):
        get_mutator("malformed_jsonrpc")(seed=1, schedule=None, params={"mode": "nonsense"})


def test_protocol_version_mismatch_drifts_initialize():
    mut = get_mutator("protocol_version_mismatch")(
        seed=1, schedule={"type": "always"}, params={"version": "1999-01-01"}
    )
    init = {"jsonrpc": "2.0", "id": 0, "result": {"protocolVersion": "2025-06-18"}}
    res = mut.process(MutationContext(Direction.RESPONSE, init, 0.0, "initialize", None))
    assert res.action is ActionKind.REPLACE
    assert res.message["result"]["protocolVersion"] == "1999-01-01"
    assert res.event.details == {"from": "2025-06-18", "to": "1999-01-01"}


def test_protocol_version_mismatch_ignores_non_initialize():
    mut = get_mutator("protocol_version_mismatch")(seed=1, schedule={"type": "always"}, params={})
    res = mut.process(_list_ctx(_tools_list()))
    assert res.action is ActionKind.PASS
