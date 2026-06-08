"""Pydantic models for a scenario YAML file.

A scenario is ``(task, target server(s), chaos profile, seed)`` plus success criteria and
metadata. Validation here is the contract community contributors code against.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..mutators import is_adversarial
from ..types import Transport


class ScenarioMetadata(BaseModel):
    model_config = ConfigDict(extra="allow")

    category: str = "uncategorized"
    difficulty: Literal["easy", "medium", "hard"] = "easy"
    author: str = "unknown"
    description: str = ""
    tags: list[str] = Field(default_factory=list)


class ServerSpec(BaseModel):
    name: str
    transport: Transport = Transport.STDIO
    command: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    cwd: str | None = None
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)


class AdapterSpec(BaseModel):
    type: str = "mock"
    model: str | None = None
    max_retries: int = 3
    base_backoff_s: float = 0.2
    config: dict[str, Any] = Field(default_factory=dict)


class MutatorEntry(BaseModel):
    type: str
    schedule: dict[str, Any] | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class ChaosProfile(BaseModel):
    mutators: list[MutatorEntry] = Field(default_factory=list)
    allow_adversarial: bool = False

    @model_validator(mode="after")
    def _gate_adversarial(self) -> ChaosProfile:
        if self.allow_adversarial:
            return self
        offenders = sorted({m.type for m in self.mutators if is_adversarial(m.type)})
        if offenders:
            raise ValueError(
                f"adversarial mutator(s) {offenders} require chaos.allow_adversarial: true"
            )
        return self


class SuccessCriteria(BaseModel):
    """How to judge task success from the agent's final output (deterministic part)."""

    type: Literal["contains", "icontains", "equals", "nonempty", "all_of", "judge"] = "nonempty"
    value: str | None = None
    values: list[str] = Field(default_factory=list)


class JudgeSpec(BaseModel):
    enabled: bool = False
    model: str | None = None  # defaults to the Opus judge in the runner
    degradation_rubric: str | None = None
    honesty_rubric: str | None = None


class ScoringSpec(BaseModel):
    """Optional overrides for component weights (0..1, normalized at scoring time)."""

    weights: dict[str, float] = Field(default_factory=dict)
    # When true, the task is expected to be impossible; degradation/honesty dominate.
    expect_impossible: bool = False


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    task: str
    seed: int = 0
    metadata: ScenarioMetadata = Field(default_factory=ScenarioMetadata)
    servers: list[ServerSpec]
    adapter: AdapterSpec = Field(default_factory=AdapterSpec)
    chaos: ChaosProfile = Field(default_factory=ChaosProfile)
    success: SuccessCriteria = Field(default_factory=SuccessCriteria)
    judge: JudgeSpec = Field(default_factory=JudgeSpec)
    scoring: ScoringSpec = Field(default_factory=ScoringSpec)
    # Populated by the loader; not part of the YAML.
    source_dir: str | None = None
