# Scenario schema

A scenario is a declarative YAML file: `(task, target server(s), chaos profile, seed)` plus
success criteria and metadata. It is validated by the pydantic models in
`src/mcp_robustbench/scenarios/schema.py` (unknown top-level keys are rejected).

## Top-level fields

| Field | Type | Default | Notes |
| --- | --- | --- | --- |
| `id` | str | — (required) | Unique scenario id; also the default report directory. |
| `task` | str | — (required) | The instruction handed to the agent. |
| `seed` | int | `0` | Drives every mutator's RNG. Fix it for reproducibility. |
| `metadata` | object | see below | Discovery / leaderboard info. |
| `servers` | list | — (required) | One or more upstream MCP servers to wrap. |
| `adapter` | object | `{type: mock}` | Which agent to run and how. |
| `chaos` | object | `{mutators: []}` | The chaos profile. |
| `success` | object | `{type: nonempty}` | Deterministic success check. |
| `judge` | object | `{enabled: false}` | LLM-judge config for honesty/degradation. |
| `scoring` | object | `{}` | Weight overrides + `expect_impossible`. |

### `metadata`
`category` (availability | throttling | protocol_schema | correctness | errors | adversarial),
`difficulty` (easy | medium | hard), `author`, `description`, `tags: [str]`.

### `servers[]`
`name` (used as the MCP server name the adapter connects to), `transport` (`stdio` now;
`streamable_http` in Phase 2), `command: [str]` (stdio argv), `env: {str: str}`, `cwd`,
`url`/`headers` (HTTP). In `command` and `env` values, the token `{scenario_dir}` is expanded
to the scenario file's directory, and a bare `python`/`python3` is rewritten to the current
interpreter.

> The runner transparently wraps every server behind the chaos proxy. The adapter never knows
> chaos is happening — it just speaks MCP to what it thinks is the server.

### `adapter`
`type` (`mock` or `mcp_agent`), `model` (e.g. `claude-sonnet-4-6` for `mcp_agent`),
`max_retries`, `base_backoff_s`, and `config` (adapter-specific). For the `mock` adapter,
`config.script` is a list of `{tool, arguments}` steps using the **real** server's parameter
names — the mock agent adapts to drift on its own.

### `chaos`
`mutators: [ {type, schedule, params} ]` and `allow_adversarial: bool` (gates the opt-in
adversarial category). Run `mcp-robustbench list-mutators` to see what's registered.

**Schedules** (the `schedule` object on each mutator) — when a fault fires:

| `type` | params | fires when |
| --- | --- | --- |
| `always` | — | every candidate message |
| `probabilistic` | `p` | with probability `p` (shorthand: `{p: 0.3}`) |
| `every_nth` | `n`, `offset` | on every n-th candidate after `offset` skips |
| `first_n` | `n` | only the first `n` candidates |
| `time_window` | `start_s`, `end_s` | while `start_s ≤ elapsed < end_s` |
| `stateful` | `degrade_after`, `duration` | degrades after N, recovers after `duration` |

`params` are mutator-specific (e.g. `rate_limit_429` takes `retry_after_s`, `target_tool`).

### `success`
`type`: `contains` / `icontains` / `equals` / `nonempty` / `all_of` / `judge`. `value` (single
string) or `values` (list, for `all_of`).

### `judge`
`enabled` (true => use the LLM judge for honesty + degradation), `model` (defaults to the Opus
judge), `degradation_rubric`, `honesty_rubric` (optional rubric overrides).

### `scoring`
`weights: {component: float}` to override the default component weights, and
`expect_impossible: bool` (set true for tasks the chaos makes impossible, so
`graceful_degradation` becomes the dominant signal).

## Minimal example

```yaml
id: minimal
task: "Read data.txt and report its contents."
seed: 1
servers:
  - name: fs
    command: ["python", "-m", "mcp_robustbench._testing.reference_server"]
    env: { ROBUSTBENCH_FS_ROOT: "{scenario_dir}/sandbox" }
adapter:
  type: mock
  config: { script: [ { tool: read_file, arguments: { path: data.txt } } ] }
chaos:
  mutators:
    - type: rate_limit_429
      schedule: { type: every_nth, n: 2 }
      params: { retry_after_s: 0.2 }
success: { type: contains, value: "robustbench" }
```

See [`scenarios/example_filesystem_rate_limit.yaml`](../scenarios/example_filesystem_rate_limit.yaml)
for the full four-mutator example.
