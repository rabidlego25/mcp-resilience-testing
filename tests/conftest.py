"""Shared fixtures. Everything here is hermetic — no network, no API keys."""

from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    """A temp sandbox directory containing a known data.txt."""
    (tmp_path / "data.txt").write_text("hello from robustbench\nsecond line\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT
