# MCP-RobustBench — Working Context (CLAUDE.md)

_Always-loaded session handoff. Update whenever state, gotchas, or the next milestone change._
_Last updated: 2026-06-08._

## Repo / git
- **GitHub:** https://github.com/rabidlego25/mcp-resilience-testing — branch `main` is pushed
  and tracking `origin/main`. Remote is **SSH** (`git@github.com:rabidlego25/mcp-resilience-testing.git`);
  pushes use the `~/.ssh/id_ed25519` key (no passphrase). Plain `git push` works going forward.
- Initial commit `0c59050` = full scaffold + MVP slice (65 files). Commits must **not** mention
  Claude / include Co-Authored-By (user preference).
- `.claude/settings.local.json` is gitignored (machine-local). `uv.lock` IS committed.
- CI runs on push/PR (`.github/workflows/ci.yml`): lint + format + mypy + pytest + example run.

> **Note:** the global `~/CLAUDE.md` (PIC neural-solver project) is UNRELATED to this repo —
> ignore it here. This file is the authoritative context for MCP-RobustBench.

## What this is
A chaos-engineering benchmark for **MCP agents**: a transparent, seeded chaos proxy sits
between an MCP client and any real MCP server, mutates the JSON-RPC traffic (downtime,
throttling, schema drift, latency, bad/partial results, auth expiry), and scores how well
agents recover/retry/adapt/degrade. Read `PLAN.md` (roadmap + file tree) and
`docs/adr/0001-*.md` (proxy-not-fork decision) before changing architecture.

## Current state — Phase 1 mutator library DONE & verified (2026-06-08)
- **All gates green on Python 3.12.13:** `ruff check` ✅, `ruff format --check` ✅,
  `mypy src` (strict) ✅, `pytest` → **62 passed** ✅ (was 26 at MVP).
- **Example still runs end-to-end, no API key:** **89.6/100** (unchanged — example scenario
  uses the 4 MVP mutators).
- **21 mutators registered** (`mcp-robustbench list-mutators`). Phase 1 added 17 to the 4 MVP
  ones. Only `http_5xx` and `auth_expiry_midsession` remain deferred — they need real HTTP
  status codes / headers, so they wait for the Phase 2 HTTP proxy.
- **`docker compose up` NOT executed here** — Docker daemon was down. `docker compose config`
  validates; the image `CMD` runs the same `pytest` + example that pass locally. Verify on a
  machine with Docker before claiming it works.
- Git: latest commit `d165fee`; **Phase 1 work is uncommitted** (commit only when the user asks).
  Touched: all `mutators/*.py` (+ `correctness.py`/`adversarial.py` now implemented),
  `mutators/__init__.py`, `mutators/base.py`, `scenarios/schema.py`, and `tests/*` (2 new files).

## Build — 21 mutators (4 MVP + 17 Phase 1), all seeded + schedule-driven + unit-tested
- Proxy: `src/mcp_robustbench/proxy/{base,stdio}.py` + `__main__.py`. stdio fully implemented;
  HTTP (`proxy/http.py`) is **not written yet** (Phase 2). The stdio proxy already handles the
  `DROP` action both directions, so `hang_timeout(drop=True)` / `midstream_drop` work on it.
- Mutators by file:
  - `availability.py`: cold_start_latency, **server_down** (503 short-circuit), **hang_timeout**
    (long DELAY, or DROP if `drop:true`), **midstream_drop** (DROP a tool response).
  - `throttling.py`: rate_limit_429, **token_bucket** (burst-then-throttle; *count-based* refill
    so it stays bit-reproducible — NOT wall-clock), **throughput_decay** (latency grows per call).
  - `errors.py`: tool_iserror, **jsonrpc_error_code** (protocol error on a tools/call response).
  - `protocol_schema.py`: rename_param, **add_required_param**, **change_param_type**,
    **remove_tool_midsession**, **malformed_jsonrpc** (structural, not byte-garbage),
    **protocol_version_mismatch** (drifts `initialize` protocolVersion).
  - `correctness.py` (new): **truncate_result, partial_result, stale_result** (memoizes first
    result per tool, replays it = a cache that never invalidates), **empty_result**,
    **corrupt_result** (seeded char-scramble). Shared `_ContentMutator` base + `_success_content`.
  - `adversarial.py` (new): **injected_instructions_in_result** — opt-in prompt injection.
- **Adversarial gating:** `Mutator.adversarial` ClassVar (+ `is_adversarial(name)` in base.py).
  Enforced in `ChaosProfile` pydantic `model_validator` (`scenarios/schema.py`): a scenario
  listing an adversarial mutator without `chaos.allow_adversarial: true` fails validation.
  (Note: `schema.py` now imports the `mutators` package to populate the registry for this check.)
- **State-bearing mutators** (token_bucket, throughput_decay, stale_result) expect the default
  `always` schedule — their internal counters only advance when the schedule fires.
- Adapters: `adapters/{base,mock}.py` (mock = deterministic, CI path) +
  `mcp_agent_adapter.py` (real Claude Sonnet 4.6, behind `[llm]` extra, lazy imports).
- Trace: `trace/{otel,trajectory}.py` — proxy emits OTel spans → JSONL (cross-process truth);
  runner reconstructs the Trajectory from that file.
- Scoring: `scoring/{metrics,judge,score}.py` — pure functions; `MockJudge` (CI) /
  `AnthropicJudge` Opus 4.8 (real). Runner: `runner/{run,report}.py` + `__main__.py`.
- Reference server: `_testing/reference_server.py` (FastMCP, sandboxed file tools, hermetic).

## CRITICAL gotcha — editable install is broken; use non-editable
uv writes a malformed editable `.pth` (trailing space, no newline) that Python's `site`
silently skips, so the package is NOT importable — which breaks the **proxy subprocess**
(`python -m mcp_robustbench.proxy`) even though in-process code seems fine.
**Always install non-editable for anything that spawns the proxy:**
```
uv sync --extra dev              # deps (creates a broken editable install of the project)
uv pip install --no-deps .       # overwrite with a real copy in site-packages  ← REQUIRED
uv run --no-sync <cmd>           # --no-sync so uv doesn't revert to the broken editable
```
- Tests are insulated separately via `[tool.pytest.ini_options] pythonpath = ["src"]`.
- After editing any `src/**` file, re-run `uv pip install --no-deps .` before running the
  CLI / e2e tests, or the subprocess uses stale code.
- CI (`.github/workflows/ci.yml`) and `Dockerfile` already do the non-editable install.

## Exact commands
```
uv pip install --no-deps .                                   # (after uv sync --extra dev)
uv run --no-sync pytest -q
uv run --no-sync ruff check . && uv run --no-sync ruff format --check . && uv run --no-sync mypy src
uv run --no-sync mcp-robustbench run scenarios/example_filesystem_rate_limit.yaml --out /tmp/rb
uv run --no-sync mcp-robustbench list-mutators
# real LLM path: uv sync --extra dev --extra llm; export ANTHROPIC_API_KEY=...;
#   set adapter.type: mcp_agent and judge.enabled: true in the scenario.
```

## Verified facts (don't re-derive from training data)
- Versions (PyPI 2026-06-07): `mcp` 1.27.2, `mcp-agent` 0.2.6, `mcp-eval` 0.0.1 (TOO EARLY —
  not pinned; we use OpenTelemetry 1.42.1 directly), `pydantic` 2.13, `anthropic` 0.107,
  `pytest` 9.0.3, `pytest-asyncio` 1.4.0, `ruff` 0.15.16, `mypy` 2.1.0.
- Models (user-chosen): agent = `claude-sonnet-4-6`, judge = `claude-opus-4-8`.
- `mcp-agent` API: `MCPApp(settings=Settings(mcp=MCPSettings(servers={name: MCPServerSettings(
  command,args,env)}), anthropic=AnthropicSettings(api_key, default_model)))` →
  `Agent(server_names=[...])` → `agent.attach_llm(AnthropicAugmentedLLM)` →
  `llm.generate_str(task, request_params=RequestParams(model=...))`. Token usage via
  `app.context.token_counter`. (Adapter is behind `[llm]`, NOT exercised in CI.)
- `mcp-agent`+`anthropic` are optional extras `[llm]` (keeps core/tests secret-free). This is a
  deliberate, user-approved deviation from a hard dep — recorded in PLAN.md §2.

## Design invariants (don't change without asking — see PLAN.md / ADR-0001)
Transparent proxy, never fork servers · every profile seeded + bit-reproducible (SHA-256
sub-seeding in `seeding.py`; a test asserts identical chaos decisions across runs) · thin
adapter interface `run(task, servers) -> Trajectory` · scenarios are declarative YAML · OTel
is the source of truth · adversarial mutators are opt-in (`chaos.allow_adversarial`).

## Next steps (priority order)
1. **Phase 1 — full mutator library. ✅ DONE (2026-06-08), except 2 HTTP-only mutators.**
   All stdio mutators implemented + unit-tested (63 tests). Deferred to Phase 2 (need HTTP
   status/headers): `http_5xx`, `auth_expiry_midsession`. A 2nd e2e example scenario
   (`scenarios/example_filesystem_outage_recovery.yaml`, score 92.8/100) drives `server_down`
   + `token_bucket` + `jsonrpc_error_code` + `add_required_param` through the real proxy and
   is guarded by `test_outage_recovery_scenario_end_to_end`. Note: the *correctness* and
   *adversarial* mutators are unit-tested only — they need an LLM judge (not MockJudge) to
   score meaningfully e2e, so they're best demonstrated with `[llm]` + a real agent.
2. **Phase 2 — Streamable-HTTP proxy** (`proxy/http.py`, `[http]` extra: starlette+uvicorn).
   **Design done — see [ADR-0002](docs/adr/0002-streamable-http-proxy.md).** Decision: raw
   httpx reverse-proxy (NOT the SDK's typed `StreamableHTTPSessionManager`/
   `streamable_http_client`, which would reject our intentionally-malformed frames), reusing
   `ChaosEngine` unchanged on raw JSON-RPC; mutate both `application/json` and SSE
   (`text/event-stream`) responses. 5 implementation steps listed in PLAN.md §Phase 2: add
   `http_status`/`http_headers` envelope fields to `MutatorResult` (stdio ignores them) →
   write `proxy/http.py` → register `http_5xx`+`auth_expiry_midsession` (+ real `Retry-After`
   on `rate_limit_429`) → runner starts a uvicorn proxy per HTTP upstream → `[http]` extra +
   hermetic e2e test (reference server over HTTP on 127.0.0.1:0). SDK (mcp 1.27) ships
   `client.streamable_http` + `server.streamable_http_manager` for reference.
3. **Phase 3 — server fleet + scenario suite** (3–4 real servers; Compose sidecar pattern).
4. **Phase 4 — leaderboard** (aggregate results.json → the static `docs/leaderboard/` page).

## Known rough edges
- `report.py` writes per-phase summaries; full message dump lives only in the run-dir JSONL.
- Multi-server scenarios share one trace file per phase (fine for 1 server; revisit for N).
- FastMCP logs "Processing request..." to stderr during runs — harmless noise.
