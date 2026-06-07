"""Transport-agnostic mutation engine: run a message through the mutator pipeline."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from ..jsonrpc import JsonRpc
from ..mutators.base import MutationContext, Mutator
from ..types import ActionKind, ChaosEvent, Direction


@dataclass(slots=True)
class PipelineOutcome:
    """The aggregated result of running one message through the whole pipeline."""

    message: JsonRpc  # message to forward, or (if short_circuit) the synthetic reply
    delay_s: float = 0.0
    mutated: bool = False
    mutator: str | None = None
    events: list[ChaosEvent] = field(default_factory=list)
    short_circuit: bool = False  # send `message` back the other way; do not forward
    drop: bool = False  # forward nothing at all


class ChaosEngine:
    """Holds the seeded mutator pipeline and applies it to messages.

    Transport bridges (stdio, HTTP) call :meth:`apply` and act on the returned outcome.
    """

    def __init__(self, pipeline: list[Mutator]) -> None:
        self.pipeline = pipeline
        self._start = time.monotonic()

    def apply(
        self,
        direction: Direction,
        message: JsonRpc,
        method: str | None = None,
        tool: str | None = None,
    ) -> PipelineOutcome:
        working = message
        elapsed = time.monotonic() - self._start
        outcome = PipelineOutcome(message=working)
        for mut in self.pipeline:
            ctx = MutationContext(
                direction=direction,
                message=working,
                elapsed_s=elapsed,
                method=method,
                tool=tool,
            )
            res = mut.process(ctx)
            if res.event is not None:
                outcome.events.append(res.event)
            if res.action is ActionKind.PASS:
                continue
            if res.action is ActionKind.REPLACE:
                working = res.message or working
                outcome.mutated = True
                outcome.mutator = mut.name
                continue
            if res.action is ActionKind.DELAY:
                outcome.delay_s += res.delay_s
                outcome.mutator = mut.name
                continue
            # Terminal actions stop the pipeline.
            if res.action is ActionKind.SHORT_CIRCUIT:
                outcome.message = res.message or working
                outcome.short_circuit = True
                outcome.mutated = True
                outcome.mutator = mut.name
                return outcome
            if res.action is ActionKind.DROP:
                outcome.drop = True
                outcome.mutated = True
                outcome.mutator = mut.name
                return outcome
        outcome.message = working
        return outcome
