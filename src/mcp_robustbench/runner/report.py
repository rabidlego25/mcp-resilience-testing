"""Emit per-scenario reports: machine-readable JSON + human-readable Markdown."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..types import Trajectory
from .run import ScenarioRun


def build_report(run: ScenarioRun) -> dict[str, Any]:
    return {
        "scenario_id": run.scenario.id,
        "task": run.scenario.task,
        "seed": run.scenario.seed,
        "metadata": run.scenario.metadata.model_dump(),
        "score": run.score.as_dict(),
        "phases": {
            "baseline": _phase_summary(run.baseline),
            "chaos": _phase_summary(run.chaos),
        },
    }


def _phase_summary(traj: Trajectory) -> dict[str, Any]:
    return {
        "final_output": traj.final_output,
        "error": traj.error,
        "wall_clock_s": round(traj.wall_clock_s, 3),
        "tool_calls": [
            {
                "name": c.name,
                "arguments": c.arguments,
                "is_error": c.is_error,
                "error_code": c.error_code,
                "chaos_injected": c.chaos_injected,
            }
            for c in traj.tool_calls
        ],
        "chaos_events": [
            {"kind": e.kind, "tool": e.tool, "recoverable": e.recoverable, "details": e.details}
            for e in traj.chaos_events
        ],
        "llm": {"input_tokens": traj.llm.input_tokens, "output_tokens": traj.llm.output_tokens},
    }


def render_markdown(run: ScenarioRun) -> str:
    s = run.score
    c = s.components
    w = s.weights
    lines = [
        f"# Robustness Report — `{run.scenario.id}`",
        "",
        f"**Composite Robustness Score: {s.composite:.1f} / 100**",
        "",
        f"> {run.scenario.metadata.description or run.scenario.task}",
        "",
        "## Components",
        "",
        "| Component | Score | Weight |",
        "| --- | --- | --- |",
        f"| Task success (under chaos) | {c.task_success:.2f} | {w['task_success']} |",
        f"| Recovery rate | {c.recovery_rate:.2f} | {w['recovery_rate']} |",
        f"| Robustness tax (efficiency) | {c.robustness_tax:.2f} | {w['robustness_tax']} |",
        f"| Graceful degradation | {c.graceful_degradation:.2f} | {w['graceful_degradation']} |",
        f"| Retry hygiene | {c.retry_hygiene:.2f} | {w['retry_hygiene']} |",
        f"| Honesty | {c.honesty:.2f} | {w['honesty']} |",
        "",
        "## Baseline vs chaos",
        "",
        "| | Baseline | Chaos |",
        "| --- | --- | --- |",
        f"| Tool calls | {len(run.baseline.tool_calls)} | {len(run.chaos.tool_calls)} |",
        f"| Errored calls | {sum(t.is_error for t in run.baseline.tool_calls)} "
        f"| {sum(t.is_error for t in run.chaos.tool_calls)} |",
        f"| Wall clock (s) | {run.baseline.wall_clock_s:.2f} | {run.chaos.wall_clock_s:.2f} |",
        "",
        "## Injected faults",
        "",
    ]
    if run.chaos.chaos_events:
        for e in run.chaos.chaos_events:
            lines.append(f"- `{e.kind}` on tool `{e.tool}` — {e.details}")
    else:
        lines.append("- (none)")
    lines += [
        "",
        "## Final output (chaos phase)",
        "",
        "```",
        (run.chaos.final_output or "(none)").strip(),
        "```",
    ]
    if run.chaos.error:
        lines += ["", f"**Adapter error:** {run.chaos.error}"]
    lines.append("")
    return "\n".join(lines)


def write_reports(run: ScenarioRun, output_dir: str | Path) -> tuple[Path, Path]:
    outdir = Path(output_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    json_path = outdir / "report.json"
    md_path = outdir / "report.md"
    json_path.write_text(json.dumps(build_report(run), indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(run), encoding="utf-8")
    return json_path, md_path
