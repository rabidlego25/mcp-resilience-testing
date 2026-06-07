"""Orchestrate a scenario: baseline (no chaos) then chaos, then score.

For each phase the runner wraps every real server behind the chaos proxy (an empty profile
for baseline, the scenario's profile for chaos), runs the chosen adapter against those
proxied endpoints, reconstructs the Trajectory from the proxy's JSONL spans, and computes
the Robustness Score from the baseline/chaos delta.
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from ..adapters.base import RunContext, get_adapter
from ..scenarios.schema import Scenario
from ..scoring.judge import Judge
from ..scoring.score import RobustnessScore, compute_score
from ..trace.trajectory import merge_adapter_result
from ..types import ServerConfig, Trajectory, Transport


@dataclass(slots=True)
class ScenarioRun:
    scenario: Scenario
    baseline: Trajectory
    chaos: Trajectory
    score: RobustnessScore


async def run_scenario(
    scenario: Scenario,
    output_dir: str | Path,
    judge: Judge | None = None,
) -> ScenarioRun:
    outdir = Path(output_dir)
    outdir.mkdir(parents=True, exist_ok=True)

    baseline = await _run_phase(scenario, "baseline", outdir, with_chaos=False)
    chaos = await _run_phase(scenario, "chaos", outdir, with_chaos=True)
    score = await compute_score(scenario, baseline, chaos, judge)
    return ScenarioRun(scenario=scenario, baseline=baseline, chaos=chaos, score=score)


async def _run_phase(
    scenario: Scenario, phase: str, outdir: Path, *, with_chaos: bool
) -> Trajectory:
    configs, trace_path = _proxied_configs(scenario, phase, outdir, with_chaos=with_chaos)
    adapter = get_adapter(scenario.adapter.type)()
    ctx = RunContext(
        model=scenario.adapter.model,
        max_retries=scenario.adapter.max_retries,
        base_backoff_s=scenario.adapter.base_backoff_s,
        adapter_config=scenario.adapter.config,
        allow_adversarial=scenario.chaos.allow_adversarial,
    )
    started = time.time()
    result = await adapter.run(scenario.task, configs, ctx)
    ended = time.time()
    return merge_adapter_result(
        scenario_id=scenario.id,
        phase=phase,
        seed=scenario.seed,
        jsonl_path=trace_path,
        started_at=result.started_at or started,
        ended_at=result.ended_at or ended,
        final_output=result.final_output,
        llm=result.llm,
        error=result.error,
    )


def _proxied_configs(
    scenario: Scenario, phase: str, outdir: Path, *, with_chaos: bool
) -> tuple[list[ServerConfig], str]:
    trace_path = outdir / f"{phase}.jsonl"
    if trace_path.exists():
        trace_path.unlink()

    mutators = [m.model_dump() for m in scenario.chaos.mutators] if with_chaos else []
    configs: list[ServerConfig] = []
    for server in scenario.servers:
        proxy_cfg = {
            "upstream": {
                "name": server.name,
                "transport": server.transport.value,
                "command": [_norm_exe(c, scenario) for c in server.command],
                "env": {k: _expand(v, scenario) for k, v in server.env.items()},
                "cwd": _expand(server.cwd, scenario),
            },
            "seed": scenario.seed,
            "trace_path": str(trace_path),
            "mutators": mutators,
        }
        cfg_path = outdir / f"{phase}_{server.name}_proxy.json"
        cfg_path.write_text(json.dumps(proxy_cfg, indent=2), encoding="utf-8")
        proxy_command = [sys.executable, "-m", "mcp_robustbench.proxy", "--config", str(cfg_path)]
        configs.append(
            ServerConfig(name=server.name, transport=Transport.STDIO, command=proxy_command)
        )
    return configs, str(trace_path)


def _expand(value: str | None, scenario: Scenario) -> str | None:
    """Substitute ``{scenario_dir}`` so scenarios can reference sibling sandbox files."""
    if value is None:
        return None
    return value.replace("{scenario_dir}", scenario.source_dir or ".")


def _norm_exe(token: str, scenario: Scenario) -> str:
    if token in ("python", "python3"):
        return sys.executable
    return _expand(token, scenario) or token
