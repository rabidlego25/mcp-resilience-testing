"""Seeded firing schedules for mutators.

A schedule answers one question, deterministically: *given that this message is a candidate
for a mutator, should the fault fire on this occurrence?* All randomness comes from a
seeded ``random.Random`` owned by the schedule, so a fixed ``(seed, candidate index, time)``
always yields the same decision.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from random import Random
from typing import Any


class Schedule(ABC):
    """Base class. Call :meth:`consider` exactly once per candidate message."""

    def __init__(self, seed: int) -> None:
        self._rng = Random(seed)
        self._count = 0

    def consider(self, elapsed_s: float) -> bool:
        index = self._count
        self._count += 1
        return self._decide(index, elapsed_s)

    @abstractmethod
    def _decide(self, index: int, elapsed_s: float) -> bool: ...


class AlwaysSchedule(Schedule):
    def _decide(self, index: int, elapsed_s: float) -> bool:
        return True


class ProbabilisticSchedule(Schedule):
    """Fire each candidate with independent probability ``p``."""

    def __init__(self, seed: int, p: float) -> None:
        super().__init__(seed)
        self.p = p

    def _decide(self, index: int, elapsed_s: float) -> bool:
        return self._rng.random() < self.p


class EveryNthSchedule(Schedule):
    """Fire on every ``n``-th candidate (the n-th, 2n-th, ...), after ``offset`` skips."""

    def __init__(self, seed: int, n: int, offset: int = 0) -> None:
        super().__init__(seed)
        if n < 1:
            raise ValueError("every_nth requires n >= 1")
        self.n = n
        self.offset = offset

    def _decide(self, index: int, elapsed_s: float) -> bool:
        if index < self.offset:
            return False
        return (index - self.offset + 1) % self.n == 0


class FirstNSchedule(Schedule):
    """Fire on the first ``n`` candidates only (e.g. cold-start affecting early calls)."""

    def __init__(self, seed: int, n: int) -> None:
        super().__init__(seed)
        self.n = n

    def _decide(self, index: int, elapsed_s: float) -> bool:
        return index < self.n


class TimeWindowSchedule(Schedule):
    """Fire while ``start_s <= elapsed < end_s`` (e.g. server down for the first Ns)."""

    def __init__(self, seed: int, start_s: float = 0.0, end_s: float = float("inf")) -> None:
        super().__init__(seed)
        self.start_s = start_s
        self.end_s = end_s

    def _decide(self, index: int, elapsed_s: float) -> bool:
        return self.start_s <= elapsed_s < self.end_s


class StatefulSchedule(Schedule):
    """Degrade after ``degrade_after`` candidates, then recover after ``duration`` more.

    Models a server that gets sick under load and heals after a cooldown.
    """

    def __init__(self, seed: int, degrade_after: int = 0, duration: int = 1) -> None:
        super().__init__(seed)
        self.degrade_after = degrade_after
        self.duration = duration

    def _decide(self, index: int, elapsed_s: float) -> bool:
        return self.degrade_after <= index < self.degrade_after + self.duration


_SCHEDULE_TYPES: dict[str, type[Schedule]] = {
    "always": AlwaysSchedule,
    "probabilistic": ProbabilisticSchedule,
    "every_nth": EveryNthSchedule,
    "first_n": FirstNSchedule,
    "time_window": TimeWindowSchedule,
    "stateful": StatefulSchedule,
}


def build_schedule(spec: dict[str, Any] | None, seed: int) -> Schedule:
    """Build a schedule from a ``{type: ..., <kwargs>}`` spec. Defaults to ``always``.

    A bare ``{"p": 0.3}`` is accepted as shorthand for a probabilistic schedule.
    """
    if not spec:
        return AlwaysSchedule(seed)
    spec = dict(spec)
    if "type" not in spec and "p" in spec:
        spec["type"] = "probabilistic"
    sched_type = spec.pop("type", "always")
    cls = _SCHEDULE_TYPES.get(sched_type)
    if cls is None:
        raise ValueError(f"unknown schedule type {sched_type!r}; valid: {sorted(_SCHEDULE_TYPES)}")
    return cls(seed=seed, **spec)
