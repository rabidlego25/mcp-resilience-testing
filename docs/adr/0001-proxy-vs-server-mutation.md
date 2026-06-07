# ADR 0001 — Inject chaos in a transparent proxy, not in forked servers

- **Status:** Accepted
- **Date:** 2026-06-07
- **Context owner:** MCP-RobustBench

## Context

We need to perturb MCP **servers** (downtime, throttling, schema drift, malformed/partial
responses, latency, auth expiry) so we can measure how MCP **agents** cope. There are two
broad places to inject these faults:

1. **Server-side**: fork/patch each target MCP server (or wrap it with server-specific
   hooks) to misbehave on command.
2. **In the middle**: a transparent proxy that speaks MCP on both sides, sits between the
   client and an unmodified real server, and mutates the JSON-RPC traffic.

## Decision

**The core fault-injection mechanism is a transparent chaos proxy.** It speaks MCP over
both stdio and Streamable HTTP, forwards to an unmodified upstream server, and mutates
JSON-RPC messages according to a seeded chaos profile. Server-side hooks are used **only**
for the one fault a proxy cannot fully simulate from the middle: true process death
(handled via a Docker Compose lifecycle action). Everything else — including schema drift,
implemented by mutating `tools/list` responses — lives in the proxy.

## Rationale

- **Language-agnostic by construction.** MCP servers ship in TypeScript, Python, Go, Rust,
  etc. A proxy that operates on the wire protocol works against *any* server with zero
  per-server code. Forking servers would mean N implementations and constant upstream drift.
- **The protocol is the natural seam.** JSON-RPC over stdio is newline-delimited JSON;
  Streamable HTTP carries JSON-RPC in request/response bodies. Both are trivial to
  intercept and mutate. Schema drift, malformed frames, error codes, latency, partial/
  truncated/corrupt results, and injected content are all *message* phenomena — exactly
  what a proxy sees.
- **Faithful to what agents actually experience.** Agents only ever see the wire. A proxy
  reproduces real failure modes (a 429 with `Retry-After`, a renamed parameter in an
  advertised schema, a dropped mid-stream message) precisely as a flaky production server
  would surface them.
- **Reproducibility.** One seeded profile drives all mutations deterministically,
  independent of the server's own (possibly nondeterministic) behavior. A forked server
  would entangle chaos with server internals and be far harder to make bit-for-bit
  reproducible.
- **Clean separation of concerns.** Targets stay pristine and swappable; the benchmark's
  logic lives in one place; trajectories captured at the proxy are the single source of
  truth for scoring.

## Consequences

- We must implement two transport bridges (stdio now, Streamable HTTP next). SSE is legacy
  and optional.
- A few faults are inherently endpoint-level. **True process death** (connection refused
  because the OS process is gone) is delivered by a Compose/server-side lifecycle hook, not
  the proxy. The proxy can *simulate* "server down" by refusing/short-circuiting, and we
  expose both: `server_down` (proxy-simulated, default) vs an optional Compose kill for
  realism.
- HTTP-specific faults (`http_5xx`, real `429`/`Retry-After` headers, connection resets,
  `auth_expiry_midsession` via 401) require the HTTP proxy and are scheduled for Phase 2;
  over stdio their semantic equivalents are encoded as JSON-RPC errors carrying the
  relevant metadata (e.g. `data.http_status`, `data.retry_after`).
- The proxy must be careful to preserve framing and ids when not deliberately corrupting
  them, so that "no chaos" baseline runs are perfectly transparent.

## Alternatives considered

- **Fork each server**: rejected — N codebases, upstream drift, entangled reproducibility,
  not language-agnostic.
- **Client/adapter-side fault injection** (have the agent harness fake failures): rejected —
  couples chaos to one agent framework, can't exercise the real transport/parsing paths,
  and doesn't generalize across adapters.
