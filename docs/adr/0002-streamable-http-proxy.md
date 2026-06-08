# ADR 0002 — Streamable-HTTP proxy is a raw reverse-proxy, not the typed MCP Server/Client

- **Status:** Accepted (design; implementation is Phase 2)
- **Date:** 2026-06-08
- **Context owner:** MCP-RobustBench

## Context

[ADR-0001](0001-proxy-vs-server-mutation.md) committed us to a transparent chaos proxy that
mutates raw JSON-RPC. Phase 1 delivered that over **stdio** (`proxy/stdio.py`). Phase 2 adds
the **Streamable-HTTP** transport, which is different in three ways stdio is not:

1. **There are real HTTP status codes and headers.** Two mutators were deferred from Phase 1
   precisely because stdio cannot express them: `http_5xx` (a `500`/`503` body-less failure)
   and `auth_expiry_midsession` (a `401` with `WWW-Authenticate`). `rate_limit_429` can also
   finally carry a *real* `Retry-After` header instead of smuggling it in error `data`.
2. **Responses come in two shapes.** A Streamable-HTTP server answers a POST with either
   `application/json` (one JSON-RPC response) or `text/event-stream` (SSE — zero or more
   `data:` frames, each a JSON-RPC message). The proxy must mutate both.
3. **The proxy is a long-running server with a URL,** not a subprocess the client spawns.
   This changes how the runner wires it up (see Consequences).

The installed `mcp` SDK (1.27.x) ships `client.streamable_http.streamable_http_client(url)`
and `server.streamable_http_manager.StreamableHTTPSessionManager`. Both speak in **typed**
`SessionMessage` objects and would re-serialize traffic through Pydantic.

## Decision

**Implement `proxy/http.py` as a raw httpx reverse-proxy mounted in a minimal Starlette ASGI
app — one app per upstream server — reusing the existing `ChaosEngine` unchanged.** The proxy
operates on raw JSON-RPC dicts on both legs, exactly like `proxy/stdio.py`.

We deliberately **do not** route the mutation path through the SDK's typed
`StreamableHTTPSessionManager` / `streamable_http_client`. Those abstractions validate and
re-emit typed objects, which would (a) reject the malformed/drifted frames our mutators
*intentionally* produce, and (b) hide the raw bytes agents actually see. The SDK client
remains useful as a *reference* and for the in-repo HTTP reference server, but not as the
wire the proxy mutates.

`[http]` becomes an optional extra (`starlette`, `uvicorn`); `httpx` is already a transitive
dependency. Core/stdio installs and CI stay HTTP-free unless the extra is requested.

## How it works

For each upstream with `transport: streamable_http`, the runner starts one proxy app and
hands the adapter the proxy's URL.

- **Client → proxy (request leg).** Starlette receives the client POST. The body is parsed
  to a JSON-RPC dict and run through `ChaosEngine.apply(Direction.REQUEST, ...)`. A
  `SHORT_CIRCUIT` returns a synthetic reply without ever touching the upstream; `DROP`
  closes the connection; `DELAY` sleeps; otherwise the (possibly mutated) body is forwarded
  upstream with `httpx`, propagating `Mcp-Session-Id` and other MCP headers.
- **Proxy → client (response leg).** Branch on the upstream `Content-Type`:
  - `application/json`: parse one JSON-RPC dict, run `Direction.RESPONSE` mutators, return.
  - `text/event-stream`: iterate SSE frames; mutate each `data:` JSON-RPC frame as a
    response, and re-emit the stream to the client (a `DROP` on a frame models a mid-stream
    connection death — the `midstream_drop` mutator already returns `ActionKind.DROP`).
- **HTTP-native faults.** New mutators rewrite the *HTTP envelope*, not just the JSON body.
  This needs a small addition to the mutator result contract (below).

### Contract change: HTTP envelope on `MutatorResult`

`MutatorResult` currently only carries a JSON-RPC `message`. HTTP-native mutators need to set
a status code and headers. Add optional fields used **only** by the HTTP bridge (stdio
ignores them), e.g. `http_status: int | None` and `http_headers: dict[str, str] | None`.
Then:

- `http_5xx` → `SHORT_CIRCUIT` with `http_status=500/503`, empty/garbage body.
- `auth_expiry_midsession` → `SHORT_CIRCUIT` with `http_status=401`,
  `http_headers={"WWW-Authenticate": "Bearer ..."}`, scheduled to fire mid-session.
- `rate_limit_429` (existing) → gains a real `Retry-After` header on HTTP while keeping its
  stdio `data` fallback. This is additive; the stdio behaviour is unchanged.

## Consequences

- **Runner wiring changes for HTTP.** `runner/run._proxied_configs` currently emits a stdio
  subprocess command per server. For `streamable_http` it must instead start a uvicorn
  server on an ephemeral port (background task/process), give the adapter the proxy URL, and
  tear it down at phase end. OTel spans still write to the per-phase JSONL, so the trajectory
  reconstruction is unchanged.
- **One `ChaosEngine` per proxy app.** Seeding is per-proxy-process (sub-seeded from the
  scenario seed), so reproducibility holds. The engine's `elapsed_s` clock starts when the
  app starts — matching stdio semantics.
- **SSE mutation is best-effort per frame.** We mutate whole `data:` frames, not partial
  bytes mid-frame; byte-level corruption of a streaming frame is out of scope (consistent
  with `malformed_jsonrpc` being structural, not byte-garbage).
- **Session continuity when short-circuiting.** A synthetic `401`/`429`/`503` must still
  carry the upstream's `Mcp-Session-Id` (when known) so the client can retry on the same
  session. The proxy caches the session id from the `initialize` response.
- **Testing.** The in-repo FastMCP reference server can run over Streamable-HTTP, so e2e
  HTTP tests stay hermetic (uvicorn on `127.0.0.1:0`, no network). Mock adapter already
  retries/backs-off on errors, so HTTP-fault scenarios score the same way stdio ones do.

## Alternatives considered

- **Route mutation through `StreamableHTTPSessionManager` + `streamable_http_client`.**
  Rejected: typed validation rejects the malformed/drifted frames we must produce, and hides
  raw bytes. (Kept only for the reference server and as an implementation reference.)
- **A separate HTTP-only mutator base.** Rejected: the envelope fields on `MutatorResult` are
  a smaller, additive change and keep one mutator contract across both transports.
