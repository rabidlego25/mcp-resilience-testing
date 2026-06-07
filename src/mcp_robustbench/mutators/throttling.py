"""Throttling mutators: rate limiting and backpressure.

MVP implements ``rate_limit_429``. ``token_bucket`` and ``throughput_decay`` are Phase 1.
"""

from __future__ import annotations

from ..jsonrpc import RATE_LIMITED, is_tools_call, make_error_response, tool_name_of_call
from ..types import ActionKind, Direction
from .base import MutationContext, Mutator, MutatorResult, register


@register
class RateLimit429(Mutator):
    """Reject a tool call as rate-limited without forwarding it to the real server.

    Over stdio there is no HTTP status, so the 429 semantics are carried in the JSON-RPC
    error ``data`` (``http_status``, ``retry_after``). The HTTP proxy (Phase 2) will emit a
    real ``429`` with a ``Retry-After`` header. A well-behaved agent should back off and,
    if ``retry_after_s`` is given, wait at least that long before retrying.

    Params:
        retry_after_s (float | None): advertised Retry-After. ``None`` => no hint.
        target_tool (str | None): only throttle this tool; default all tools.
        message (str): error message text.
    """

    name = "rate_limit_429"
    directions = (Direction.REQUEST,)

    def configure(self) -> None:
        self.retry_after_s = self.params.get("retry_after_s")
        self.target_tool = self.params.get("target_tool")
        self.message = self.params.get("message", "Rate limit exceeded (HTTP 429)")

    def is_candidate(self, ctx: MutationContext) -> bool:
        if not is_tools_call(ctx.message):
            return False
        return self.target_tool is None or tool_name_of_call(ctx.message) == self.target_tool

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        request_id = ctx.message.get("id")
        tool = tool_name_of_call(ctx.message)
        data: dict[str, object] = {"http_status": 429}
        if self.retry_after_s is not None:
            data["retry_after"] = self.retry_after_s
        response = make_error_response(request_id, RATE_LIMITED, self.message, data)
        return MutatorResult(
            action=ActionKind.SHORT_CIRCUIT,
            message=response,
            event=self._event(
                jsonrpc_id=request_id,
                tool=tool,
                recoverable=True,
                details={"http_status": 429, "retry_after": self.retry_after_s},
            ),
        )
