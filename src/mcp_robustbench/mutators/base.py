"""Mutator base class + the result/context contract the proxy drives."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from random import Random
from typing import Any, ClassVar

from ..jsonrpc import JsonRpc
from ..seeding import derive_seed
from ..types import ActionKind, ChaosEvent, Direction
from .schedule import Schedule, build_schedule


@dataclass(slots=True)
class MutationContext:
    """Everything a mutator needs to decide what to do with one message.

    ``method``/``tool`` describe the JSON-RPC method and (for tools/call) tool name. For a
    response, the proxy fills these in from its pending-request map so response-direction
    mutators know what call they are reacting to.
    """

    direction: Direction
    message: JsonRpc
    elapsed_s: float
    method: str | None = None
    tool: str | None = None


@dataclass(slots=True)
class MutatorResult:
    """A mutator's decision for one message."""

    action: ActionKind = ActionKind.PASS
    message: JsonRpc | None = None  # REPLACE / SHORT_CIRCUIT payload
    delay_s: float = 0.0  # DELAY (additive across the pipeline)
    event: ChaosEvent | None = None  # ChaosEvent to record, if a fault was injected

    @classmethod
    def passthrough(cls) -> MutatorResult:
        return cls(action=ActionKind.PASS)


class Mutator(ABC):
    """Base class for all chaos mutators.

    Subclasses set the class var :attr:`name`, declare which directions they care about,
    and implement :meth:`_apply`. Candidacy + scheduling are handled by :meth:`process`.
    """

    name: ClassVar[str] = "mutator"
    directions: ClassVar[tuple[Direction, ...]] = (Direction.REQUEST, Direction.RESPONSE)
    # Adversarial mutators (e.g. prompt injection) are opt-in: a scenario must set
    # ``chaos.allow_adversarial: true`` to use them. Enforced at scenario-validation time.
    adversarial: ClassVar[bool] = False

    def __init__(self, *, seed: int, schedule: dict[str, Any] | None, params: dict[str, Any]):
        self.params = params or {}
        # Each mutator gets an independent, stably-derived RNG + schedule seed.
        self.rng = Random(derive_seed(seed, self.name, "rng"))
        self.schedule: Schedule = build_schedule(schedule, derive_seed(seed, self.name, "sched"))
        self.state: dict[str, Any] = {}
        self.configure()

    def configure(self) -> None:  # noqa: B027 (intentional optional, non-abstract hook)
        """Optional hook to validate/normalize ``self.params`` once at construction."""

    def process(self, ctx: MutationContext) -> MutatorResult:
        """Entry point the proxy calls for every message in a relevant direction."""
        if ctx.direction not in self.directions:
            return MutatorResult.passthrough()
        if not self.is_candidate(ctx):
            return MutatorResult.passthrough()
        if not self.schedule.consider(ctx.elapsed_s):
            return MutatorResult.passthrough()
        return self._apply(ctx)

    def is_candidate(self, ctx: MutationContext) -> bool:
        """Whether this message is even eligible for the fault (before scheduling)."""
        return True

    @abstractmethod
    def _apply(self, ctx: MutationContext) -> MutatorResult:
        """Produce the mutation for a scheduled candidate. Called only when firing."""

    # convenience -------------------------------------------------------------
    def _event(self, **kwargs: Any) -> ChaosEvent:
        kwargs.setdefault("ts", kwargs.pop("ts", 0.0))
        return ChaosEvent(kind=self.name, mutator=self.name, **kwargs)


# --------------------------------------------------------------------------- registry

_REGISTRY: dict[str, type[Mutator]] = {}


def register(cls: type[Mutator]) -> type[Mutator]:
    """Class decorator: add a mutator to the global registry under its ``name``."""
    if cls.name in _REGISTRY:
        raise ValueError(f"duplicate mutator name {cls.name!r}")
    _REGISTRY[cls.name] = cls
    return cls


def get_mutator(name: str) -> type[Mutator]:
    if name not in _REGISTRY:
        raise KeyError(f"unknown mutator {name!r}; registered: {sorted(_REGISTRY)}")
    return _REGISTRY[name]


def registered_names() -> list[str]:
    return sorted(_REGISTRY)


def is_adversarial(name: str) -> bool:
    """Whether the registered mutator ``name`` is adversarial (opt-in only).

    Unknown names return ``False`` — they fail later at :func:`build_pipeline`.
    """
    cls = _REGISTRY.get(name)
    return bool(cls and cls.adversarial)


@dataclass(slots=True)
class MutatorSpec:
    """One entry in a chaos profile's mutator list."""

    type: str
    schedule: dict[str, Any] | None = None
    params: dict[str, Any] = field(default_factory=dict)


def build_pipeline(seed: int, specs: list[MutatorSpec]) -> list[Mutator]:
    """Instantiate an ordered pipeline of mutators from profile specs."""
    pipeline: list[Mutator] = []
    for i, spec in enumerate(specs):
        cls = get_mutator(spec.type)
        # Sub-seed by position so two mutators of the same type stay independent.
        mut_seed = derive_seed(seed, i, spec.type)
        pipeline.append(cls(seed=mut_seed, schedule=spec.schedule, params=spec.params))
    return pipeline
