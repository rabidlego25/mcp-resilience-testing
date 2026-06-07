"""``mcp-robustbench`` CLI: run a scenario and emit a report.

mcp-robustbench run scenarios/example_filesystem_rate_limit.yaml
mcp-robustbench list-mutators
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

from ..mutators import registered_names
from ..scenarios.loader import load_scenario
from ..scoring.judge import AnthropicJudge, Judge, MockJudge
from .report import write_reports
from .run import run_scenario


def _select_judge(scenario_judge_enabled: bool, judge_model: str | None, force_mock: bool) -> Judge:
    if force_mock or not scenario_judge_enabled or not os.environ.get("ANTHROPIC_API_KEY"):
        return MockJudge()
    return AnthropicJudge(model=judge_model)


def _cmd_run(args: argparse.Namespace) -> int:
    scenario = load_scenario(args.scenario)
    outdir = Path(args.out) if args.out else Path("runs") / scenario.id
    judge = _select_judge(scenario.judge.enabled, scenario.judge.model, args.mock_judge)

    run = asyncio.run(run_scenario(scenario, outdir, judge=judge))
    json_path, md_path = write_reports(run, outdir)

    print(f"\nScenario:  {scenario.id}")
    print(f"Composite Robustness Score: {run.score.composite:.1f} / 100")
    for name, value in run.score.components.as_dict().items():
        print(f"  - {name:<22} {value:.2f}")
    print(f"\nReports written:\n  {json_path}\n  {md_path}")
    return 0


def _cmd_list_mutators(_: argparse.Namespace) -> int:
    print("Registered mutators:")
    for name in registered_names():
        print(f"  - {name}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mcp-robustbench")
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="run a scenario (baseline + chaos) and score it")
    run_p.add_argument("scenario", type=Path, help="path to a scenario YAML file")
    run_p.add_argument("--out", type=Path, default=None, help="output dir (default runs/<id>)")
    run_p.add_argument(
        "--mock-judge", action="store_true", help="force the mock judge (no LLM calls)"
    )
    run_p.set_defaults(func=_cmd_run)

    list_p = sub.add_parser("list-mutators", help="list registered chaos mutators")
    list_p.set_defaults(func=_cmd_list_mutators)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
