# MCP-RobustBench — Working Context (CLAUDE.md)

_Always-loaded session handoff. Update whenever state, gotchas, or the next milestone change._
_Last updated: 2026-06-07._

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

## Current state — MVP vertical slice DONE & verified (2026-06-07)
- **All gates green on Python 3.12.13:** `ruff check` ✅, `ruff format --check` ✅,
  `mypy src` (strict) ✅, `pytest` → **26 passed** ✅.
- **Example runs end-to-end, no API key:**
  `mcp-robustbench run scenarios/example_filesystem_rate_limit.yaml` → **89.6/100**
  (task_success 1.0, recovery 1.0, robustness_tax 0.31, retry_hygiene 1.0, degradation 1.0,
  honesty 1.0). All four MVP mutators fire; the mock agent recovers from each.
- **`docker compose up` NOT executed here** — Docker daemon was down. `docker compose config`
  validates; the image `CMD` runs the same `pytest` + example that pass locally. Verify on a
  machine with Docker before claiming it works.
- Git: `git init` done, **nothing committed** (commit only when the user asks).

## Build (4 MVP mutators): cold_start_latency, rate_limit_429, tool_iserror, rename_param
- Proxy: `src/mcp_robustbench/proxy/{base,stdio}.py` + `__main__.py`. stdio fully implemented;
  HTTP (`proxy/http.py`) is **not written yet** (Phase 2).
- Mutators: `mutators/{base,schedule}.py` + `{availability,throttling,errors,protocol_schema}.py`.
  `correctness.py`/`adversarial.py` are docstring stubs (no mutators registered yet).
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
1. **Phase 1 — full mutator library.** Fill `availability` (server_down, midstream_drop,
   hang_timeout), `throttling` (token_bucket, throughput_decay), `protocol_schema`
   (add_required_param, change_param_type, remove_tool_midsession, malformed_jsonrpc,
   protocol_version_mismatch), `correctness` (all 6), `errors` (jsonrpc_error_code, http_5xx,
   auth_expiry_midsession), and opt-in `adversarial/injected_instructions_in_result`. Each:
   subclass `Mutator`, `@register`, import in `mutators/__init__.py`, unit-test in isolation.
2. **Phase 2 — Streamable-HTTP proxy** (`proxy/http.py`, `[http]` extra: starlette+uvicorn).
   Enables real `http_5xx`, `429`+`Retry-After` headers, `auth_expiry` (401), connection drops.
3. **Phase 3 — server fleet + scenario suite** (3–4 real servers; Compose sidecar pattern).
4. **Phase 4 — leaderboard** (aggregate results.json → the static `docs/leaderboard/` page).

## Known rough edges
- `report.py` writes per-phase summaries; full message dump lives only in the run-dir JSONL.
- Multi-server scenarios share one trace file per phase (fine for 1 server; revisit for N).
- FastMCP logs "Processing request..." to stderr during runs — harmless noise.
