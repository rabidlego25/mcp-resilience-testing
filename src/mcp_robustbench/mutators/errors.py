"""Error mutators: surface failures the agent must notice and handle.

MVP implements ``tool_iserror``. ``jsonrpc_error_code``, ``http_5xx``, and
``auth_expiry_midsession`` are Phase 1 (the latter two need the HTTP proxy).
"""

from __future__ import annotations

from ..jsonrpc import make_tool_error_result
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
