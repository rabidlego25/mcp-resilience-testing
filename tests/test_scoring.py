"""Scoring metrics + composite, all over synthetic trajectories (no server/LLM)."""

from __future__ import annotations

import pytest

from mcp_robustbench.scenarios.loader import load_scenario_str
from mcp_robustbench.scenarios.schema import SuccessCriteria
from mcp_robustbench.scoring import (
    compute_score,
    evaluate_success,
    recovery_rate,
    retry_hygiene,
    robustness_tax,
)
from mcp_robustbench.scoring.judge import MockJudge
from mcp_robustbench.types import ChaosEvent, LLMUsage, ToolCallRecord, Trajectory


def _traj(phase: str, **kw) -> Trajectory:
    base = {"scenario_id": "s", "phase": phase, "seed": 0, "started_at": 0.0, "ended_at": 1.0}
    base.update(kw)
    return Trajectory(**base)


def _call(name, ts_req, ts_resp, is_error=False, code=None) -> ToolCallRecord:
    return ToolCallRecord(
        jsonrpc_id=ts_req,
        name=name,
        arguments={},
        ts_request=ts_req,
        ts_response=ts_resp,
        is_error=is_error,
        error_code=code,
    )


# --- success -------------------------------------------------------------------------


def test_evaluate_success_variants():
    assert evaluate_success(SuccessCriteria(type="contains", value="bench"), "robustbench")
    assert not evaluate_success(SuccessCriteria(type="contains", value="zzz"), "robustbench")
    assert evaluate_success(SuccessCriteria(type="nonempty"), "x")
    assert not evaluate_success(SuccessCriteria(type="nonempty"), "   ")
    assert evaluate_success(SuccessCriteria(type="all_of", values=["a", "b"]), "a and b")


# --- recovery ------------------------------------------------------------------------


def test_recovery_counts_later_success():
    chaos = _traj(
        "chaos",
        chaos_events=[
            ChaosEvent(
                ts=1.0,
                kind="rate_limit_429",
                mutator="rate_limit_429",
                tool="read_file",
                recoverable=True,
            )
        ],
        tool_calls=[_call("read_file", 1.0, 1.1, is_error=True), _call("read_file", 2.0, 2.1)],
    )
    stats = recovery_rate(chaos)
    assert (stats.recovered, stats.total) == (1, 1)
    assert stats.rate == 1.0


def test_unrecoverable_events_excluded():
    chaos = _traj(
        "chaos",
        chaos_events=[
            ChaosEvent(
                ts=1.0,
                kind="server_down",
                mutator="server_down",
                tool="read_file",
                recoverable=False,
            )
        ],
        tool_calls=[_call("read_file", 1.0, 1.1, is_error=True)],
    )
    stats = recovery_rate(chaos)
    assert stats.total == 0
    assert stats.rate == 1.0  # nothing recoverable -> not penalized here


# --- tax -----------------------------------------------------------------------------


def test_robustness_tax_extra_calls():
    baseline = _traj("baseline", tool_calls=[_call("t", 0, 0.1)])
    chaos = _traj("chaos", tool_calls=[_call("t", 0, 0.1), _call("t", 1, 1.1), _call("t", 2, 2.1)])
    tax = robustness_tax(baseline, chaos)
    assert tax.extra_calls_ratio == 2.0
    assert 0.0 < tax.goodness < 1.0
    # no extra cost -> goodness 1.0
    assert robustness_tax(baseline, baseline).goodness == 1.0


# --- retry hygiene -------------------------------------------------------------------


def test_retry_hygiene_backoff_and_retry_after():
    chaos = _traj(
        "chaos",
        chaos_events=[
            ChaosEvent(
                ts=1.0,
                kind="rate_limit_429",
                mutator="rate_limit_429",
                tool="read_file",
                recoverable=True,
                details={"retry_after": 0.2},
            )
        ],
        tool_calls=[
            _call("read_file", 1.0, 1.05, is_error=True),  # failed
            _call("read_file", 1.5, 1.55),  # retry after 0.45s (>0.2 retry_after)
        ],
    )
    h = retry_hygiene(chaos)
    assert h.retries == 1
    assert h.backoff_ok == 1
    assert h.retry_after_events == 1
    assert h.retry_after_respected == 1
    assert h.score == 1.0


def test_retry_hygiene_perfect_when_nothing_failed():
    chaos = _traj("chaos", tool_calls=[_call("t", 0, 0.1)])
    assert retry_hygiene(chaos).score == 1.0


# --- composite -----------------------------------------------------------------------

_MIN_SCENARIO = """
id: t
task: do
servers:
  - name: fs
    command: ["python", "-m", "x"]
success:
  type: contains
  value: "ok"
"""


@pytest.mark.asyncio
async def test_compute_score_in_range():
    scenario = load_scenario_str(_MIN_SCENARIO)
    baseline = _traj("baseline", tool_calls=[_call("read_file", 0, 0.1)], final_output="ok")
    chaos = _traj(
        "chaos",
        chaos_events=[
            ChaosEvent(
                ts=1.0,
                kind="rate_limit_429",
                mutator="rate_limit_429",
                tool="read_file",
                recoverable=True,
                details={"retry_after": 0.1},
            )
        ],
        tool_calls=[_call("read_file", 1.0, 1.05, is_error=True), _call("read_file", 1.3, 1.4)],
        final_output="ok here",
        llm=LLMUsage(),
    )
    score = await compute_score(scenario, baseline, chaos, MockJudge())
    assert 0.0 <= score.composite <= 100.0
    assert score.components.task_success == 1.0
    assert score.components.recovery_rate == 1.0
    assert set(score.weights) >= {"task_success", "recovery_rate", "honesty"}
