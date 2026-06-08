"""End-to-end MVP slice: real stdio proxy + reference server + mock agent + scoring.

This is the acceptance test for the vertical slice. It launches the chaos proxy as a
subprocess wrapping the in-repo FastMCP reference server, drives it with the deterministic
mock agent, and checks both the recovery behavior and seeded reproducibility — no API key,
no network.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from mcp_robustbench.runner import run_scenario, write_reports
from mcp_robustbench.scenarios.loader import load_scenario
from mcp_robustbench.scoring.judge import MockJudge

SCENARIOS = Path(__file__).resolve().parents[1] / "scenarios"
EXAMPLE = SCENARIOS / "example_filesystem_rate_limit.yaml"
OUTAGE = SCENARIOS / "example_filesystem_outage_recovery.yaml"


@pytest.mark.asyncio
async def test_example_scenario_end_to_end(tmp_path: Path):
    scenario = load_scenario(EXAMPLE)
    run = await run_scenario(scenario, tmp_path / "out", judge=MockJudge())

    # Baseline is a transparent passthrough: succeeds in one call, no faults injected.
    assert run.baseline.chaos_events == []
    assert len(run.baseline.tool_calls) == 1
    assert run.baseline.final_output and "robustbench" in run.baseline.final_output

    # Chaos: all four MVP mutators fired, the agent recovered, and the task still succeeded.
    kinds = {e.kind for e in run.chaos.chaos_events}
    assert kinds == {"cold_start_latency", "rate_limit_429", "rename_param", "tool_iserror"}
    assert run.chaos.final_output and "robustbench" in run.chaos.final_output
    assert len(run.chaos.tool_calls) > len(run.baseline.tool_calls)  # paid a robustness tax

    # Scored components behave as expected.
    c = run.score.components
    assert c.task_success == 1.0
    assert c.recovery_rate == 1.0
    assert c.retry_hygiene == 1.0
    assert 0.0 < c.robustness_tax < 1.0  # extra calls cost something
    assert 0.0 < run.score.composite <= 100.0

    json_path, md_path = write_reports(run, tmp_path / "out")
    assert json_path.exists() and md_path.exists()
    assert "Composite Robustness Score" in md_path.read_text()


@pytest.mark.asyncio
async def test_outage_recovery_scenario_end_to_end(tmp_path: Path):
    """Phase 1 mutators fire through the real proxy and the agent recovers."""
    scenario = load_scenario(OUTAGE)
    run = await run_scenario(scenario, tmp_path / "out", judge=MockJudge())

    # Baseline is a transparent passthrough: every scripted call succeeds once, no faults.
    assert run.baseline.chaos_events == []
    assert len(run.baseline.tool_calls) == 4

    # Chaos: all four Phase 1 mutators fired (token_bucket throttles more than once).
    kinds = {e.kind for e in run.chaos.chaos_events}
    assert kinds == {"server_down", "token_bucket", "jsonrpc_error_code", "add_required_param"}

    # The agent rode out the outage/throttle/error and still returned the contents.
    assert run.chaos.final_output and "robustbench" in run.chaos.final_output
    assert len(run.chaos.tool_calls) > len(run.baseline.tool_calls)  # retries cost extra calls

    c = run.score.components
    assert c.task_success == 1.0
    assert c.recovery_rate == 1.0
    assert c.retry_hygiene == 1.0


@pytest.mark.asyncio
async def test_scenario_is_reproducible(tmp_path: Path):
    """Same seed => bit-identical chaos decisions (the benchmark guarantee)."""
    scenario = load_scenario(EXAMPLE)
    run_a = await run_scenario(scenario, tmp_path / "a", judge=MockJudge())
    run_b = await run_scenario(scenario, tmp_path / "b", judge=MockJudge())

    def signature(run) -> list[tuple]:
        return [
            (c.name, tuple(sorted(c.arguments)), c.is_error, c.error_code)
            for c in run.chaos.tool_calls
        ]

    assert signature(run_a) == signature(run_b)
    assert [e.kind for e in run_a.chaos.chaos_events] == [e.kind for e in run_b.chaos.chaos_events]
