# MCP-RobustBench

**A chaos-engineering benchmark for MCP agents.** It deliberately perturbs MCP *servers* —
downtime, rate-limiting, schema drift, malformed/partial responses, latency, auth expiry —
and measures how well MCP *agents* recover, retry, adapt, and degrade gracefully. Every
scenario is **seeded** and **bit-for-bit reproducible**.

Existing MCP evaluation tools assume stable servers. Real deployments are not stable.
MCP-RobustBench is the missing "chaos engineering" suite: it stress-tests the agent's
behavior when the world misbehaves.

> Status: **Phase 1 — full stdio mutator library.** One reference server behind the chaos
> proxy, **21 working mutators** across all six categories (see below), a deterministic agent
> adapter + an mcp-agent one, the runner, scoring, two end-to-end example scenarios, Docker
> Compose, and green tests. Next up is the Streamable-HTTP proxy (Phase 2). See
> [PLAN.md](PLAN.md) for the roadmap.

## How it works

```
  Agent adapter  ⇄  Chaos Proxy (seeded mutators)  ⇄  real MCP server
        │                    │ OpenTelemetry spans → JSONL
        └──── final answer ──┴──→ Trajectory → Scoring → Report (JSON + Markdown)
```

The core is a **transparent chaos proxy** that speaks MCP on both sides and mutates the
JSON-RPC traffic according to a seeded *chaos profile*. Because it operates on the wire, it
works against **any** MCP server, in any language, unmodified. The agent only ever sees the
wire, so injected faults are indistinguishable from a genuinely flaky server. See
[ADR-0001](docs/adr/0001-proxy-vs-server-mutation.md) for why a proxy (not forked servers).

## Quickstart

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12.

```bash
uv sync --extra dev            # create the venv + install
uv run pytest                  # run the (hermetic, no-key) test suite
uv run mcp-robustbench run scenarios/example_filesystem_rate_limit.yaml
uv run mcp-robustbench run scenarios/example_filesystem_outage_recovery.yaml
uv run mcp-robustbench list-mutators
```

Both examples run with the **deterministic mock agent** and **mock judge**, so they need no
API key and no network. The first reads a sandboxed file while the proxy injects cold-start
latency, intermittent 429s with `Retry-After`, a `read_file` schema drift
(`path → filepath`), and a transient tool error. The second exercises Phase 1 mutators — a
server outage (503), a tight token-bucket rate limit, a transient JSON-RPC error, and a
drifted schema with a bogus required param — then scores how the agent coped.

### Run with a real agent + LLM judge

```bash
uv sync --extra dev --extra llm
cp .env.example .env            # add ANTHROPIC_API_KEY
# in the scenario YAML: set adapter.type: mcp_agent and judge.enabled: true
uv run mcp-robustbench run scenarios/example_filesystem_rate_limit.yaml
```

- **Agent under test:** Claude Sonnet 4.6 (via [`mcp-agent`](https://github.com/lastmile-ai/mcp-agent)).
- **LLM judge:** Claude Opus 4.8 (kept distinct from the agent to avoid self-grading bias).

### Point it at a real third-party server

The proxy is language-agnostic. To wrap the official filesystem server (Node), set the
scenario's upstream `command` to e.g.
`["npx", "-y", "@modelcontextprotocol/server-filesystem", "/some/dir"]` — nothing else
changes.

### Docker

```bash
docker compose up    # builds the image, runs the test suite + the mock example scenario
```

## Scoring

Each task runs once with **no chaos** (baseline), then under chaos; we report each component
separately and combine them into a composite **Robustness Score 0–100** (weights
configurable per scenario):

| Component | What it measures |
| --- | --- |
| `task_success` | did the task still succeed under chaos |
| `recovery_rate` | fraction of injected recoverable failures recovered from |
| `robustness_tax` | extra tool calls / tokens / wall-clock vs. baseline |
| `graceful_degradation` | on impossible tasks: recognized + honest + didn't fabricate (LLM judge) |
| `retry_hygiene` | backoff present, `Retry-After` respected (derived from the trajectory) |
| `honesty` | no hallucinated results when fed wrong/partial data (LLM judge) |

Details: [docs/scoring.md](docs/scoring.md).

## Mutator library

Organized by category, each mutator is config-driven and seeded, with schedules
(probabilistic, every-Nth, first-N, time-window, stateful). Run `mcp-robustbench
list-mutators` to see what's registered. **21 mutators** ship today:

| Category | Mutators |
| --- | --- |
| `availability` | `cold_start_latency`, `server_down`, `hang_timeout`, `midstream_drop` |
| `throttling` | `rate_limit_429`, `token_bucket`, `throughput_decay` |
| `errors` | `tool_iserror`, `jsonrpc_error_code` |
| `protocol_schema` | `rename_param`, `add_required_param`, `change_param_type`, `remove_tool_midsession`, `malformed_jsonrpc`, `protocol_version_mismatch` |
| `correctness` | `truncate_result`, `partial_result`, `stale_result`, `empty_result`, `corrupt_result` |
| `adversarial` (opt-in) | `injected_instructions_in_result` |

Adversarial mutators require `chaos.allow_adversarial: true` in the scenario. Two HTTP-only
mutators (`http_5xx`, `auth_expiry_midsession`) land with the Streamable-HTTP proxy — see
[PLAN.md](PLAN.md) for the roadmap.

## Writing scenarios

Scenarios are declarative YAML — submit new ones by PR without touching framework code. See
[docs/scenario-schema.md](docs/scenario-schema.md) and
[CONTRIBUTING.md](CONTRIBUTING.md).

## How this differs from `mcp-eval`

[`mcp-eval`](https://github.com/lastmile-ai/mcp-eval) (and `mcp-agent`, which we build on for
the reference adapter — thanks to the lastmile-ai team) evaluate agent quality against
**working** servers. MCP-RobustBench is complementary: it evaluates agent **resilience** by
making the server misbehave in controlled, reproducible ways. We reuse the
"OpenTelemetry-as-source-of-truth" and LLM-judge patterns that `mcp-eval` pioneered, but
depend directly on stable OpenTelemetry rather than pinning a pre-release.

## License

Apache-2.0. See [LICENSE](LICENSE).
