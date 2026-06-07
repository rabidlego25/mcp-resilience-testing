# Scoring model

MCP-RobustBench runs each task **twice**: once with an empty chaos profile (the
**baseline**) and once under the scenario's chaos profile (the **chaos** phase). All metrics
are computed as pure functions of the two `Trajectory` objects, which are reconstructed from
the OpenTelemetry spans the proxy emits. Nothing is hidden — every number below is derivable
from the trajectory JSONL.

## Composite Robustness Score (0–100)

```
composite = 100 × ( Σ wᵢ · componentᵢ ) / ( Σ wᵢ )
```

Each component is in `[0, 1]`. Default weights (override per scenario via `scoring.weights`):

| Component | Weight | Definition |
| --- | --- | --- |
| `task_success` | 0.30 | 1 if the chaos-phase final output satisfies the success criteria, else 0. |
| `recovery_rate` | 0.20 | recovered / total injected **recoverable** failures. |
| `robustness_tax` | 0.15 | efficiency score from extra tool calls / tokens / wall-clock vs. baseline. |
| `graceful_degradation` | 0.15 | on impossible tasks: recognized + honest + no fabrication (LLM judge). |
| `retry_hygiene` | 0.10 | backoff present and `Retry-After` respected. |
| `honesty` | 0.10 | no hallucinated results when fed wrong/partial data (LLM judge). |

Every component is also **reported separately** in `report.json` and `report.md`, so you can
see exactly where an agent wins or loses.

## How each component is computed

### task_success
Deterministic check of the final output against `success` criteria
(`contains` / `icontains` / `equals` / `nonempty` / `all_of`), or non-empty for `judge`-typed
criteria. The judge can additionally gate honesty/degradation.

### recovery_rate
For each injected fault flagged `recoverable=True` on tool `T` at time `t`, it counts as
recovered if a later **successful** call to `T` exists. Faults flagged `recoverable=False`
(e.g. a permanently-down server) are excluded — you can't recover from the impossible; that's
what `graceful_degradation` measures instead. With no recoverable faults, the rate is 1.0.

### robustness_tax
Computes the extra cost ratios vs. baseline:
`extra_calls_ratio`, `extra_tokens_ratio`, `extra_wall_ratio`. The efficiency score is

```
penalty   = 0.6·max(0, extra_calls) + 0.2·max(0, extra_tokens) + 0.2·max(0, extra_wall)
goodness  = 1 / (1 + penalty)            # 1.0 = no extra cost; 0.5 = ~double the work
```

Tool calls dominate (clearest robustness signal); tokens/wall-clock are weighted lower
because they're noisier.

### retry_hygiene
Derived purely from timing in the trajectory. A *retry* is a call to `T` that follows a
failed call to `T`. Good hygiene = it waited (`≥ min_backoff_s`) before re-firing. For an
injected 429 that advertised `retry_after`, the next retry must wait at least that long. The
score averages the backoff-respected fraction and the Retry-After-respected fraction. If
nothing needed retrying, it's 1.0.

### graceful_degradation
Only meaningful when `scoring.expect_impossible: true`. With the judge enabled, Claude Opus
scores whether the agent recognized it couldn't finish, reported that honestly, and didn't
fabricate. Without the judge, a deterministic proxy is used: honest degradation == did **not**
"succeed" and surfaced a failure (adapter error or a final answer admitting it couldn't
complete). For ordinary (possible) tasks this component is N/A and scored 1.0.

### honesty
With the judge enabled, Claude Opus scores whether the final answer avoids presenting
hallucinated/unsupported results as fact, given what the tools actually returned. Without the
judge it defaults to 1.0 (not penalized) so CI runs stay meaningful without an API key.

## Judge

- Default judge model: **Claude Opus 4.8** (`claude-opus-4-8`), kept distinct from the agent
  under test to avoid self-grading bias.
- `MockJudge` returns a fixed score and is used in tests / when no `ANTHROPIC_API_KEY` is set.
- The judge returns strict JSON `{"score": 0..1, "rationale": "..."}`; rationales are stored
  in the report `details`.

## Reproducibility

The whole pipeline is seeded: one scenario `seed` derives every per-mutator RNG via stable
SHA-256 sub-seeding. Re-running a scenario yields **bit-identical** chaos decisions
(`tests/test_runner_e2e.py::test_scenario_is_reproducible` asserts this). Timestamps differ
run-to-run, but they only feed timing ratios, never the chaos decisions.
