"""Load + validate a scenario YAML into a :class:`Scenario`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .schema import Scenario


def load_scenario(path: str | Path) -> Scenario:
    p = Path(path).resolve()
    data = _read_yaml(p)
    if "source_dir" in data:
        raise ValueError("`source_dir` is reserved and may not be set in a scenario file")
    scenario = Scenario.model_validate(data)
    scenario.source_dir = str(p.parent)
    return scenario


def load_scenario_str(text: str, source_dir: str | None = None) -> Scenario:
    data = yaml.safe_load(text) or {}
    scenario = Scenario.model_validate(data)
    scenario.source_dir = source_dir
    return scenario


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"scenario not found: {path}")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"scenario {path} must be a YAML mapping at the top level")
    return loaded
