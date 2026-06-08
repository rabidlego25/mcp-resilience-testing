"""Throttling mutators: rate limiting and backpressure.

Implements ``rate_limit_429`` (unconditional 429), ``token_bucket`` (burst-then-throttle,
count-based so it stays reproducible), and ``throughput_decay`` (latency that grows as the
server degrades under sustained load).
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


@register
class TokenBucket(Mutator):
    """Allow a burst of ``capacity`` calls, then throttle (429) until tokens refill.

    Reproducible by design: refill is *count-based*, not wall-clock based — one token is
    restored every ``refill_every`` candidate calls (up to ``capacity``), so a fixed call
    order always yields the same throttle decisions. A well-behaved agent should pace itself
    and back off when throttled. Use the default ``always`` schedule (the bucket has its own
    internal firing logic).

    Params:
        capacity (int): burst size / max tokens. Default 3.
        refill_every (int): restore ``refill_amount`` token(s) every N candidate calls. Default 5.
        refill_amount (int): tokens restored per refill. Default 1.
        retry_after_s (float | None): advertised Retry-After when throttled. Default None.
        target_tool (str | None): only throttle this tool; default all tools.
        message (str): error message text.
    """

    name = "token_bucket"
    directions = (Direction.REQUEST,)

    def configure(self) -> None:
        self.capacity = int(self.params.get("capacity", 3))
        self.refill_every = int(self.params.get("refill_every", 5))
        self.refill_amount = int(self.params.get("refill_amount", 1))
        if self.capacity < 0 or self.refill_every < 1:
            raise ValueError("token_bucket requires capacity >= 0 and refill_every >= 1")
        self.retry_after_s = self.params.get("retry_after_s")
        self.target_tool = self.params.get("target_tool")
        self.message = self.params.get("message", "Rate limit exceeded (token bucket empty)")
        self.state["tokens"] = float(self.capacity)
        self.state["seen"] = 0

    def is_candidate(self, ctx: MutationContext) -> bool:
        if not is_tools_call(ctx.message):
            return False
        return self.target_tool is None or tool_name_of_call(ctx.message) == self.target_tool

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        self.state["seen"] += 1
        if self.state["seen"] % self.refill_every == 0:
            self.state["tokens"] = min(
                float(self.capacity), self.state["tokens"] + self.refill_amount
            )
        if self.state["tokens"] >= 1.0:
            self.state["tokens"] -= 1.0
            return MutatorResult.passthrough()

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
                details={"http_status": 429, "tokens_remaining": 0},
            ),
        )


@register
class ThroughputDecay(Mutator):
    """Add latency that grows with each call, modelling a server degrading under load.

    The Nth affected call is delayed ``base_ms + step_ms * N`` (zero-indexed), capped at
    ``max_ms``. Deterministic in the call count, so it is reproducible. Pair with the default
    ``always`` schedule.

    Params:
        base_ms (float): delay applied to the first call. Default 0.
        step_ms (float): extra delay added per subsequent call. Default 200.
        max_ms (float): ceiling on the per-call delay. Default 5000.
        target_tool (str | None): only decay this tool; default all tools.
    """

    name = "throughput_decay"
    directions = (Direction.REQUEST,)

    def configure(self) -> None:
        self.base_ms = float(self.params.get("base_ms", 0.0))
        self.step_ms = float(self.params.get("step_ms", 200.0))
        self.max_ms = float(self.params.get("max_ms", 5000.0))
        self.target_tool = self.params.get("target_tool")
        self.state["n"] = 0

    def is_candidate(self, ctx: MutationContext) -> bool:
        if not is_tools_call(ctx.message):
            return False
        return self.target_tool is None or tool_name_of_call(ctx.message) == self.target_tool

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        n = self.state["n"]
        self.state["n"] = n + 1
        delay_s = min(self.max_ms, self.base_ms + self.step_ms * n) / 1000.0
        request_id = ctx.message.get("id")
        tool = tool_name_of_call(ctx.message)
        return MutatorResult(
            action=ActionKind.DELAY,
            delay_s=delay_s,
            event=self._event(
                jsonrpc_id=request_id,
                tool=tool,
                recoverable=True,
                details={"delay_s": delay_s, "call_index": n},
            ),
        )
