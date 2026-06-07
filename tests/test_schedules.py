"""Schedules must be deterministic given a seed (the basis of reproducibility)."""

from __future__ import annotations

from mcp_robustbench.mutators.schedule import build_schedule


def _fire_sequence(spec: dict, seed: int, n: int) -> list[bool]:
    sched = build_schedule(spec, seed)
    return [sched.consider(elapsed_s=float(i)) for i in range(n)]


def test_every_nth_fires_on_each_nth_candidate():
    assert _fire_sequence({"type": "every_nth", "n": 2}, 0, 6) == [
        False,
        True,
        False,
        True,
        False,
        True,
    ]


def test_every_nth_with_offset():
    assert _fire_sequence({"type": "every_nth", "n": 2, "offset": 1}, 0, 6) == [
        False,
        False,
        True,
        False,
        True,
        False,
    ]


def test_first_n_fires_only_for_first_n():
    assert _fire_sequence({"type": "first_n", "n": 2}, 0, 5) == [True, True, False, False, False]


def test_time_window_uses_elapsed():
    sched = build_schedule({"type": "time_window", "start_s": 1.0, "end_s": 3.0}, 0)
    assert [sched.consider(t) for t in (0.0, 1.0, 2.9, 3.0)] == [False, True, True, False]


def test_stateful_degrades_then_recovers():
    assert _fire_sequence({"type": "stateful", "degrade_after": 1, "duration": 2}, 0, 5) == [
        False,
        True,
        True,
        False,
        False,
    ]


def test_probabilistic_is_seed_deterministic():
    a = _fire_sequence({"p": 0.5}, 1234, 20)
    b = _fire_sequence({"p": 0.5}, 1234, 20)
    c = _fire_sequence({"p": 0.5}, 9999, 20)
    assert a == b  # same seed -> identical
    assert a != c  # different seed -> (almost surely) different


def test_default_is_always():
    assert _fire_sequence(None, 0, 3) == [True, True, True]
