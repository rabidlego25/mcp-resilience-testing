# MCP-RobustBench — Implementation Plan

A chaos-engineering benchmark for MCP **agents**. We deliberately perturb MCP servers
(downtime, throttling, schema drift, malformed/partial responses, latency, auth expiry)
through a **transparent chaos proxy** and measure how well agents recover, retry, adapt,
and degrade gracefully. Every run is a seeded, bit-for-bit-reproducible scenario.

> Status: **MVP vertical slice COMPLETE and verified** (2026-06-07). ruff/format/mypy clean,
> 26 tests pass, example scenario scores 89.6/100 end-to-end. See `CLAUDE.md` for the
> session handoff (current state, gotchas, exact commands) and "Phase 0" below for the slice
> definition. Next: Phase 1 (full mutator library).

---

## 1. Architecture at a glance

```
            ┌────────────┐   JSON-RPC    ┌──────────────┐   JSON-RPC   ┌────────────┐
  task ───▶ │   Agent    │ ◀───────────▶ │ Chaos Proxy  │ ◀──────────▶ │ Real MCP   │
            │  Adapter   │  (stdio/HTTP) │  (mutators)  │ (stdio/HTTP) │  Server    │
            └────────────┘               └──────┬───────┘              └────────────┘
                  │                              │ OTel spans (JSONL)
                  │ LLM usage / final answer     ▼
                  └──────────────────▶  Trajectory  ──▶  Scoring  ──▶  Report (JSON + MD)
```

- The **chaos proxy** speaks MCP on both sides and mutates JSON-RPC messages according to
  a **seeded chaos profile**. It is language-agnostic — it works against *any* MCP server.
  Almost every mutator lives here (including schema drift via mutating `tools/list`).
  Only true process death needs a Compose/server-side hook.
- The **agent adapter** (`run(task, server_configs) -> Trajectory`) wraps an agent
  framework. We ship a deterministic `MockAgentAdapter` (no LLM) and an `MCPAgentAdapter`
  built on `lastmile-ai/mcp-agent`.
- **Scenarios** are declarative YAML so the community submits new ones by PR.
- **Scoring** runs each task once with no chaos (baseline), then under chaos, and computes
  a composite Robustness Score 0–100 from separately-reported components.
- The **trajectory** (OTel spans serialized to JSONL by the proxy + adapter-side usage) is
  the single source of truth for scoring; it is replayable and diffable.

See `docs/adr/0001-proxy-vs-server-mutation.md` for why the core is a proxy, not a fork.

---

## 2. Verified dependencies (checked against PyPI on 2026-06-07, not training data)

| Package | Latest | Used as | Notes |
|---|---|---|---|
| `mcp` (Python SDK) | 1.27.2 | core | client (`stdio_client`, `streamablehttp_client`) + FastMCP reference server; requires Python ≥3.10 |
| `opentelemetry-api` / `opentelemetry-sdk` | 1.42.1 | core | tracing; **stable**, used directly instead of pinning mcp-eval |
| `pydantic` | 2.13.4 | core | scenario schema + typed records |
| `pyyaml` | 6.0.3 | core | scenario YAML loading |
| `mcp-agent` | 0.2.6 | extra `[llm]` | reference agent adapter (`MCPApp`, `Agent`, `AnthropicAugmentedLLM`) |
| `anthropic` | 0.107.0 | extra `[llm]` | LLM judge (Opus) + (transitively) the agent's Claude calls |
| `mcp-eval` | 0.0.1 | **not pinned** | pre-release; we borrow its OTel-as-source-of-truth + judge-rubric patterns only |
| `pytest` | 9.0.3 | extra `[dev]` | |
| `pytest-asyncio` | 1.4.0 | extra `[dev]` | async proxy/adapter tests |
| `ruff` | 0.15.16 | extra `[dev]` | lint + format |
| `mypy` | 2.1.0 | extra `[dev]` | type checking |
| `pre-commit` | (latest) | extra `[dev]` | hooks |

Streamable-HTTP proxy (Phase 2) will add `starlette` + `uvicorn` behind a `[http]` extra so
the MVP stays light. Versions for those will be verified when that phase starts.

### Model decisions (confirmed with the user)
- **Agent under test (default):** `claude-sonnet-4-6` via `AnthropicAugmentedLLM`.
- **LLM judge:** `claude-opus-4-8` (kept distinct from the agent to avoid self-grading bias).
- **mcp-eval:** patterns only; tracing is plain OpenTelemetry. *(Confirmed.)*

### Dependency-shape decision (recorded here, flagged to user)
`mcp-agent` and `anthropic` are **optional extras (`[llm]`)**, not core deps. The core
library + the entire test suite run with **no API keys and no heavyweight agent stack**,
using `MockAgentAdapter` + `MockJudge`. This keeps the benchmark reproducible, keeps CI
fast and secret-free, and avoids pinning a benchmark to an unstable resolution. We still
ship the mcp-agent reference adapter exactly as the brief requires — it is installed via
`pip install mcp-robustbench[llm]` and selected by scenarios that opt into a real LLM.

---

## 3. File tree (✅ = in MVP slice, ◻ = scaffolded stub, ⏳ = later phase)

```
mcp-robustbench/
├── PLAN.md                                  ✅
├── README.md                                ✅
├── CONTRIBUTING.md                          ✅
├── LICENSE                          (Apache-2.0)  ✅
├── pyproject.toml                           ✅
├── .python-version                          ✅
├── .gitignore .env.example                  ✅
├── .pre-commit-config.yaml                  ✅
├── docker-compose.yml  Dockerfile           ✅
├── .github/workflows/ci.yml                 ✅
├── docs/
│   ├── adr/0001-proxy-vs-server-mutation.md ✅
│   ├── scoring.md                           ✅
│   ├── scenario-schema.md                   ✅
│   └── leaderboard/{index.html,results.json}✅ (static stub)
├── scenarios/
│   ├── example_filesystem_rate_limit.yaml   ✅  4 MVP mutators
│   └── example_filesystem_outage_recovery.yaml ✅ 4 Phase 1 mutators (e2e)
├── src/mcp_robustbench/
│   ├── types.py                             ✅  core dataclasses/pydantic
│   ├── proxy/{base,stdio}.py  __main__.py   ✅
│   ├── proxy/http.py                        ⏳  Streamable-HTTP (Phase 2)
│   ├── mutators/
│   │   ├── base.py schedule.py __init__.py  ✅  ABC, registry (+ is_adversarial), schedules
│   │   ├── throttling.py  (rate_limit_429)  ✅  + token_bucket/throughput_decay ✅
│   │   ├── availability.py(cold_start_latency)✅ + server_down/midstream_drop/hang_timeout ✅
│   │   ├── errors.py      (tool_iserror)    ✅  + jsonrpc_error_code ✅ (http_5xx/auth → Phase 2)
│   │   ├── protocol_schema.py (rename_param)✅  + add/change_type/remove/malformed/version ✅
│   │   ├── correctness.py                    ✅  truncate/partial/stale/empty/corrupt ✅
│   │   └── adversarial.py                    ✅  injected_instructions (opt-in, gated) ✅
│   ├── scenarios/{schema,loader}.py         ✅
│   ├── adapters/{base,mock}.py              ✅
│   ├── adapters/mcp_agent_adapter.py        ✅  (imports guarded behind [llm])
│   ├── trace/{otel,trajectory}.py           ✅
│   ├── scoring/{metrics,judge,score}.py     ✅
│   ├── runner/{run,report}.py __main__.py   ✅
│   └── _testing/reference_server.py         ✅  minimal FastMCP server (hermetic)
└── tests/
    ├── conftest.py                          ✅  reference-server + tmp-sandbox fixtures
    ├── test_schedules.py                    ✅
    ├── test_mutators_*.py                   ✅  one per MVP mutator category
    ├── test_proxy_stdio_roundtrip.py        ✅  end-to-end stdio + mock adapter
    ├── test_scoring_metrics.py              ✅
    └── test_scenario_loader.py              ✅
```

---

## 4. Phases

### Phase 0 — MVP vertical slice (THIS build; pause + summarize after)
**Goal:** one real-shaped scenario runs end-to-end, `pytest` is green, `docker compose up`
succeeds with no secrets.

- Reference target: hermetic in-repo **FastMCP** server (`_testing/reference_server.py`,
  sandboxed file tools). Docs also show pointing the proxy at the official
  `@modelcontextprotocol/server-filesystem` to prove language-agnosticism.
- **Four mutators:** `cold_start_latency`, `rate_limit_429`, `tool_iserror`, `rename_param`.
- **StdioChaosProxy** fully implemented (request/response mutation pipeline, seeded).
- **Adapters:** `MockAgentAdapter` (scripted, deterministic) + `MCPAgentAdapter` (extra).
- **Runner:** load scenario YAML → baseline run → chaos run → trajectory → score → report
  (JSON + Markdown).
- **One example scenario** end-to-end with the mock adapter (no key) and, with `[llm]` +
  key, the real agent.
- **Scoring:** all six components implemented as pure functions over a Trajectory;
  judge-backed components use `MockJudge` in tests / `AnthropicJudge` (Opus) in real runs.

**Acceptance:** `uv run pytest` green; `uv run ruff check`/`format --check` clean;
`uv run mypy src` clean; `docker compose up` runs the mock-agent example scenario + tests
and exits 0; `mcp-robustbench run scenarios/example_filesystem_rate_limit.yaml` emits a
report.

### Phase 1 — Mutator library completion  ✅ DONE (2026-06-08)
Filled in remaining mutators per category (availability, throttling, protocol_schema,
correctness, errors) + the opt-in adversarial `injected_instructions_in_result`. All
seeded + schedule-driven, each unit-tested in isolation (21 mutators, 62 tests, gates green).
Adversarial mutators are gated by a `ChaosProfile` validator against `allow_adversarial`.
Deferred to Phase 2 (need real HTTP status/headers): `http_5xx`, `auth_expiry_midsession`.

### Phase 2 — Streamable-HTTP transport  (design: [ADR-0002](docs/adr/0002-streamable-http-proxy.md))
`proxy/http.py` (Starlette/uvicorn forwarder) enabling true HTTP-level mutators
(`http_5xx`, real `429 Retry-After`, `auth_expiry_midsession`, connection drops).
**Design decided (ADR-0002):** raw httpx reverse-proxy (NOT the SDK's typed
Server/Client), reusing `ChaosEngine` on raw JSON-RPC; handle both `application/json` and
`text/event-stream` (SSE) response shapes. Implementation steps:
1. Add optional `http_status`/`http_headers` envelope fields to `MutatorResult` (stdio ignores).
2. `proxy/http.py`: Starlette app + httpx forwarder; request/response mutation; SSE per-frame.
3. Register `http_5xx` + `auth_expiry_midsession`; add real `Retry-After` header to `rate_limit_429`.
4. Runner: start a uvicorn proxy per HTTP upstream (ephemeral port), hand the adapter the URL.
5. `[http]` extra (starlette+uvicorn); e2e test with the reference server over HTTP on 127.0.0.1:0.

### Phase 3 — Server fleet + scenario suite
3–4 reference servers behind proxies in Compose; a growing `scenarios/` library by
category/difficulty; the Compose "mutable server fleet" pattern (real server + chaos sidecar).

### Phase 4 — Leaderboard
Results JSON → static GitHub-Pages page (stub already in `docs/leaderboard/`).

---

## 5. Key internal contracts

- **Mutator**: `apply(ctx: MutationContext) -> MutatorResult` where `MutatorResult.action`
  ∈ {`PASS`, `REPLACE(msg)`, `DELAY(s)`, `DROP`, `SHORT_CIRCUIT(msg)`} and may emit a
  `ChaosEvent(kind, jsonrpc_id, tool, recoverable, details)`. Every mutator owns a
  **seeded** `Schedule` (probabilistic / every-Nth / first-N / time-window / stateful).
- **Schedule**: `should_fire(ctx) -> bool`, deterministic given `(seed, call_index, t)`.
- **AgentAdapter**: `async run(task, server_configs, run_ctx) -> AdapterResult`
  (final output + LLM usage). The proxy supplies the JSON-RPC half of the Trajectory.
- **Trajectory** = proxy OTel/JSONL events (messages + chaos events) merged with adapter
  usage; tool calls derived by pairing request/response ids. Canonical store: JSONL spans.
- **Scoring**: each component is `f(baseline: Trajectory, chaos: Trajectory) -> float`;
  `composite(...)` applies configurable weights → 0–100.

---

## 6. Reproducibility rules
- A scenario = `(task, server_configs, chaos_profile, seed)`. The single `seed` derives all
  per-mutator RNG via stable sub-seeding (`seed`, mutator name, index) — no global RNG, no
  wall-clock or `random.random()` without a seeded `Random` instance.
- Baseline phase always runs the identical task with an empty profile.
- Trajectories serialize fully; `mcp-robustbench replay` (Phase 1) re-derives scores from a
  stored trajectory with no live server.
