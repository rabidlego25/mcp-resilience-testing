"""Availability mutators: latency and downtime.

MVP implements ``cold_start_latency``. The rest (``server_down``, ``midstream_drop``,
``hang_timeout``) are Phase 1 and intentionally not yet registered.
"""

from __future__ import annotations

from ..jsonrpc import is_tools_call, tool_name_of_call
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
