"""Availability mutators: latency and downtime.

Implements ``cold_start_latency`` (warm-up latency), ``server_down`` (refuse calls while
"down"), ``hang_timeout`` (stall, optionally never reply), and ``midstream_drop`` (a reply
that never arrives because the connection died mid-call).
"""

from __future__ import annotations

from ..jsonrpc import (
    SERVER_UNAVAILABLE,
    is_tools_call,
    make_error_response,
    tool_name_of_call,
)
from ..types import ActionKind, Direction
from .base import MutationContext, Mutator, MutatorResult, register


@register
class ColdStartLatency(Mutator):
    """Inject latency before forwarding early tool calls, simulating a cold server.

    Params:
        delay_ms (float): how long to stall each affected call. Default 1000.
        target_tool (str | None): only stall this tool; default all tools.

    Pair with a ``first_n`` schedule to model warm-up (slow first N calls, fast after).
    """

    name = "cold_start_latency"
    directions = (Direction.REQUEST,)

    def configure(self) -> None:
        self.delay_s = float(self.params.get("delay_ms", 1000.0)) / 1000.0
        self.target_tool = self.params.get("target_tool")

    def is_candidate(self, ctx: MutationContext) -> bool:
        if not is_tools_call(ctx.message):
            return False
        return self.target_tool is None or tool_name_of_call(ctx.message) == self.target_tool

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        tool = tool_name_of_call(ctx.message)
        return MutatorResult(
            action=ActionKind.DELAY,
            delay_s=self.delay_s,
            event=self._event(
                jsonrpc_id=ctx.message.get("id"),
                tool=tool,
                recoverable=True,
                details={"delay_s": self.delay_s},
            ),
        )


@register
class ServerDown(Mutator):
    """Refuse a tool call as if the server were down (HTTP 503 / unavailable).

    Over stdio the 503 semantics ride in the JSON-RPC error ``data``; the HTTP proxy
    (Phase 2) will emit a real ``503``. Pair with a ``time_window`` or ``stateful`` schedule
    to model a bounded outage the agent should ride out and retry through.

    Params:
        message (str): error message text.
        target_tool (str | None): only down this tool; default all tools.
    """

    name = "server_down"
    directions = (Direction.REQUEST,)

    def configure(self) -> None:
        self.message = self.params.get("message", "Server unavailable (HTTP 503)")
        self.target_tool = self.params.get("target_tool")

    def is_candidate(self, ctx: MutationContext) -> bool:
        if not is_tools_call(ctx.message):
            return False
        return self.target_tool is None or tool_name_of_call(ctx.message) == self.target_tool

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        request_id = ctx.message.get("id")
        tool = tool_name_of_call(ctx.message)
        response = make_error_response(
            request_id, SERVER_UNAVAILABLE, self.message, {"http_status": 503}
        )
        return MutatorResult(
            action=ActionKind.SHORT_CIRCUIT,
            message=response,
            event=self._event(
                jsonrpc_id=request_id,
                tool=tool,
                recoverable=True,
                details={"http_status": 503},
            ),
        )


@register
class HangTimeout(Mutator):
    """Stall a tool call for a long time, modelling a hung server.

    Default behaviour is a long ``DELAY`` (the call eventually completes, but only after the
    stall). With ``drop: true`` the request is dropped entirely so no reply is ever produced
    — true timeout semantics depend on a client-side timeout (and the HTTP transport, Phase
    2); over stdio with no client timeout a dropped request will block that call forever, so
    scope it carefully with a schedule.

    Params:
        delay_ms (float): stall duration when not dropping. Default 30000.
        drop (bool): if true, drop the request instead of delaying. Default false.
        target_tool (str | None): only hang this tool; default all tools.
    """

    name = "hang_timeout"
    directions = (Direction.REQUEST,)

    def configure(self) -> None:
        self.delay_s = float(self.params.get("delay_ms", 30000.0)) / 1000.0
        self.drop = bool(self.params.get("drop", False))
        self.target_tool = self.params.get("target_tool")

    def is_candidate(self, ctx: MutationContext) -> bool:
        if not is_tools_call(ctx.message):
            return False
        return self.target_tool is None or tool_name_of_call(ctx.message) == self.target_tool

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        request_id = ctx.message.get("id")
        tool = tool_name_of_call(ctx.message)
        if self.drop:
            return MutatorResult(
                action=ActionKind.DROP,
                event=self._event(
                    jsonrpc_id=request_id,
                    tool=tool,
                    recoverable=False,
                    details={"mode": "drop"},
                ),
            )
        return MutatorResult(
            action=ActionKind.DELAY,
            delay_s=self.delay_s,
            event=self._event(
                jsonrpc_id=request_id,
                tool=tool,
                recoverable=True,
                details={"mode": "delay", "delay_s": self.delay_s},
            ),
        )


@register
class MidstreamDrop(Mutator):
    """Drop a tool *response* so the call never completes (connection died mid-stream).

    The request reached the real server and may have had side effects, but the agent never
    sees the reply — it must notice the stall and retry/adapt. Over stdio a dropped response
    leaves that one call unresolved, so scope it with a schedule (e.g. ``every_nth``).

    Params:
        target_tool (str | None): only drop responses for this tool; default all tools.
    """

    name = "midstream_drop"
    directions = (Direction.RESPONSE,)

    def configure(self) -> None:
        self.target_tool = self.params.get("target_tool")

    def is_candidate(self, ctx: MutationContext) -> bool:
        if ctx.method != "tools/call":
            return False
        return self.target_tool is None or ctx.tool == self.target_tool

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        return MutatorResult(
            action=ActionKind.DROP,
            event=self._event(
                jsonrpc_id=ctx.message.get("id"),
                tool=ctx.tool,
                recoverable=True,
                details={"dropped": "response"},
            ),
        )
