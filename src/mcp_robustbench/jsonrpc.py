"""Tiny helpers for inspecting and constructing JSON-RPC 2.0 / MCP messages.

The proxy and mutators operate on raw parsed JSON-RPC dicts (not the typed ``mcp`` SDK
objects) so they can corrupt, drift, and short-circuit messages freely.
"""

from __future__ import annotations

from typing import Any

# Standard JSON-RPC error codes (subset) + our custom range for simulated transport faults.
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
# Custom codes for faults that have no native JSON-RPC equivalent over stdio.
RATE_LIMITED = -32001
SERVER_UNAVAILABLE = -32002
AUTH_EXPIRED = -32003

JsonRpc = dict[str, Any]


def is_request(msg: JsonRpc) -> bool:
    return "method" in msg and "id" in msg


def is_notification(msg: JsonRpc) -> bool:
    return "method" in msg and "id" not in msg


def is_response(msg: JsonRpc) -> bool:
    return ("result" in msg or "error" in msg) and "id" in msg


def is_error_response(msg: JsonRpc) -> bool:
    return "error" in msg and "id" in msg


def method_of(msg: JsonRpc) -> str | None:
    m = msg.get("method")
    return m if isinstance(m, str) else None


def id_of(msg: JsonRpc) -> Any:
    return msg.get("id")


def is_tools_call(msg: JsonRpc) -> bool:
    return method_of(msg) == "tools/call"


def is_tools_list_result(msg: JsonRpc) -> bool:
    result = msg.get("result")
    return isinstance(result, dict) and isinstance(result.get("tools"), list)


def tool_name_of_call(msg: JsonRpc) -> str | None:
    params = msg.get("params")
    if isinstance(params, dict):
        name = params.get("name")
        if isinstance(name, str):
            return name
    return None


def tool_arguments_of_call(msg: JsonRpc) -> dict[str, Any]:
    params = msg.get("params")
    if isinstance(params, dict) and isinstance(params.get("arguments"), dict):
        return dict(params["arguments"])
    return {}


def make_error_response(
    request_id: Any, code: int, message: str, data: dict[str, Any] | None = None
) -> JsonRpc:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": err}


def make_tool_error_result(request_id: Any, message: str) -> JsonRpc:
    """A *successful* JSON-RPC response whose CallToolResult is flagged ``isError``.

    This is the MCP-level way a tool reports failure (distinct from a protocol error).
    """
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "result": {"content": [{"type": "text", "text": message}], "isError": True},
    }
