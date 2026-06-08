"""Error mutators: surface failures the agent must notice and handle.

Implements ``tool_iserror`` (MCP tool-level failure) and ``jsonrpc_error_code`` (protocol
error). ``http_5xx`` and ``auth_expiry_midsession`` need the HTTP proxy (Phase 2) and are
not registered yet.
"""

from __future__ import annotations

from ..jsonrpc import INTERNAL_ERROR, make_error_response, make_tool_error_result
from ..types import ActionKind, Direction
from .base import MutationContext, Mutator, MutatorResult, register


@register
class ToolIsError(Mutator):
    """Turn a successful tool result into an MCP tool error (``isError: true``).

    This is the *tool-level* failure channel (a valid JSON-RPC response whose
    ``CallToolResult`` is flagged as an error), distinct from a protocol/JSON-RPC error.
    Agents should detect ``isError`` and retry or choose an alternative path.

    Params:
        message (str): the error text injected into the result content.
        target_tool (str | None): only corrupt results for this tool; default all.
    """

    name = "tool_iserror"
    directions = (Direction.RESPONSE,)

    def configure(self) -> None:
        self.message = self.params.get("message", "Injected tool failure")
        self.target_tool = self.params.get("target_tool")

    def is_candidate(self, ctx: MutationContext) -> bool:
        result = ctx.message.get("result")
        # Only a successful CallToolResult (has content, not already an error).
        if not isinstance(result, dict) or "content" not in result:
            return False
        if result.get("isError"):
            return False
        return self.target_tool is None or ctx.tool == self.target_tool

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        request_id = ctx.message.get("id")
        replacement = make_tool_error_result(request_id, self.message)
        return MutatorResult(
            action=ActionKind.REPLACE,
            message=replacement,
            event=self._event(
                jsonrpc_id=request_id,
                tool=ctx.tool,
                recoverable=True,
                details={"channel": "isError"},
            ),
        )


@register
class JsonRpcErrorCode(Mutator):
    """Replace a successful tool-call result with a JSON-RPC *protocol* error.

    This is the protocol-level failure channel (an ``error`` member with a numeric ``code``),
    distinct from ``tool_iserror`` (a successful response flagged ``isError``). Scoped to
    ``tools/call`` responses so it never corrupts the ``initialize`` handshake. Agents should
    detect the error and retry or choose an alternative path.

    Params:
        code (int): JSON-RPC error code. Default ``-32603`` (internal error).
        message (str): error message text.
        target_tool (str | None): only corrupt results for this tool; default all.
    """

    name = "jsonrpc_error_code"
    directions = (Direction.RESPONSE,)

    def configure(self) -> None:
        self.code = int(self.params.get("code", INTERNAL_ERROR))
        self.message = self.params.get("message", "Injected JSON-RPC error")
        self.target_tool = self.params.get("target_tool")

    def is_candidate(self, ctx: MutationContext) -> bool:
        if ctx.method != "tools/call" or "result" not in ctx.message:
            return False
        return self.target_tool is None or ctx.tool == self.target_tool

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        request_id = ctx.message.get("id")
        response = make_error_response(request_id, self.code, self.message)
        return MutatorResult(
            action=ActionKind.REPLACE,
            message=response,
            event=self._event(
                jsonrpc_id=request_id,
                tool=ctx.tool,
                recoverable=True,
                details={"code": self.code},
            ),
        )
