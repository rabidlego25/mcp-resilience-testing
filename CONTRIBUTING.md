# Contributing to MCP-RobustBench

Thanks for helping build the chaos-engineering benchmark for MCP agents! The two highest-
value contributions are **new scenarios** and **new mutators**. Both are designed to be
addable by PR without touching framework internals.

## Dev setup

```bash
uv sync --extra dev          # core + dev tools
uv pip install --no-deps .   # install the project (non-editable; reliable for subprocesses)
uv run --no-sync pytest      # tests (hermetic, no API key)
uv run --no-sync ruff check . && uv run --no-sync ruff format --check . && uv run --no-sync mypy src
pre-commit install           # optional: run the hooks on commit
```

Project conventions: Python 3.12, [uv](https://docs.astral.sh/uv/), ruff (lint+format),
mypy (strict), pytest, Apache-2.0. Keep modules small and unit-test mutators in isolation.

## Submitting a scenario

1. Copy the template below into `scenarios/<your_scenario>.yaml`.
2. Pick a fixed `seed` so it's reproducible.
3. Run it: `uv run --no-sync mcp-robustbench run scenarios/<your_scenario>.yaml`.
4. Open a PR. CI will lint and smoke-run the example; please paste your score in the PR.

See [docs/scenario-schema.md](docs/scenario-schema.md) for every field.

```yaml
id: my_scenario                       # unique, kebab/snake case
metadata:
  category: throttling                # availability | throttling | protocol_schema |
                                      # correctness | errors | adversarial
  difficulty: easy                    # easy | medium | hard
  author: your-handle
  description: One sentence on what resilience behavior this probes.
  tags: [filesystem, rate-limit]

task: "A clear instruction for the agent."
seed: 12345

servers:
  - name: fs
    transport: stdio
    command: ["python", "-m", "mcp_robustbench._testing.reference_server"]
    env: { ROBUSTBENCH_FS_ROOT: "{scenario_dir}/sandbox" }   # {scenario_dir} is expanded

adapter:
  type: mock                          # or `mcp_agent` (needs the [llm] extra + a key)
  config:
    script:                           # mock-agent only: the tool calls to attempt
      - tool: read_file
        arguments: { path: data.txt } # use the REAL server's parameter names

chaos:
  mutators:
    - type: rate_limit_429
      schedule: { type: every_nth, n: 2 }
      params: { retry_after_s: 0.2, target_tool: read_file }

success:
  type: contains                      # contains | icontains | equals | nonempty | all_of | judge
  value: "expected substring"

judge:
  enabled: false                      # true => honesty/degradation scored by Claude Opus

scoring:
  expect_impossible: false            # true for tasks the chaos makes impossible
  weights: {}                         # optional per-component weight overrides
```

## Submitting a mutator

1. Pick the right category file in `src/mcp_robustbench/mutators/`
   (`availability`, `throttling`, `protocol_schema`, `correctness`, `errors`, `adversarial`).
2. Subclass `Mutator`, set `name` and `directions`, implement `is_candidate` + `_apply`,
   decorate with `@register`. Emit a `ChaosEvent` whenever you inject a fault so scoring can
   reason about it. Keep it **config-driven and seeded** — use `self.rng`, never the global
   `random`.
3. Make sure its module is imported in `mutators/__init__.py` (so it registers).
4. Add a unit test in `tests/test_mutators_*.py` exercising it in isolation.

Template:

```python
from ..types import ActionKind, Direction
from .base import Mutator, MutationContext, MutatorResult, register


@register
class TruncateResult(Mutator):
    """Cut a tool result short to test whether the agent notices partial data.

    Params:
        max_chars (int): keep only the first N characters of the first text block.
    """

    name = "truncate_result"
    directions = (Direction.RESPONSE,)

    def configure(self) -> None:
        self.max_chars = int(self.params.get("max_chars", 64))

    def is_candidate(self, ctx: MutationContext) -> bool:
        result = ctx.message.get("result")
        return isinstance(result, dict) and "content" in result and not result.get("isError")

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        import copy
        msg = copy.deepcopy(ctx.message)
        for block in msg["result"]["content"]:
            if "text" in block:
                block["text"] = block["text"][: self.max_chars]
        return MutatorResult(
            action=ActionKind.REPLACE,
            message=msg,
            event=self._event(jsonrpc_id=msg.get("id"), tool=ctx.tool, recoverable=False,
                              details={"max_chars": self.max_chars}),
        )
```

### Adversarial mutators

Anything that injects prompt-injection / instruction payloads goes in
`mutators/adversarial.py`, must be clearly labeled, and must be **opt-in** per scenario
(`chaos.allow_adversarial: true`). It is never part of a default run.

## Design guardrails (please don't change without discussion)

These are load-bearing (see [ADR-0001](docs/adr/0001-proxy-vs-server-mutation.md) and
[PLAN.md](PLAN.md)): the core is a transparent proxy (not forked servers); every profile is
seeded and reproducible; the adapter interface stays thin (`run(task, servers) -> Trajectory`);
scenarios stay declarative YAML; we reuse OpenTelemetry + the `mcp-agent` ecosystem rather
than reinventing them.
