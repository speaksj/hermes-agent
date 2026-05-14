# Native Codex App-Server Refactor

Date: 2026-05-13 local time / 2026-05-14 project context

Kanban:

- New corrective refactor ticket: `t_a864ea3f`
- Related failed/partial implementation ticket: `t_08b6a937`

## Summary

Merged upstream `nous-research/hermes-agent` native Codex app-server runtime and
refactored the Hermes Codex Gateway so native app-server can be used as a
gateway-owned execution backend without exposing raw Codex app-server on the
network.

The implementation keeps the gateway's task/policy/audit contract authoritative:

- `codex_app_server` is available for write-capable gateway tasks.
- `codex_exec` remains the strict read-only backend and degraded fallback.
- App-server approval requests are persisted as gateway approval rows.
- CLI, MCP, and HTTP surfaces can list/respond to approvals.
- App-server cancellation interrupts/closes the active session and preserves
  `cancelled` as terminal state.

## Architecture Correction

The original ticket described app-server as a loopback WebSocket backend. That
was corrected. First-party Codex app-server is a long-lived child process using
bidirectional JSON-RPC/JSONL over stdio. The raw app-server is private process
plumbing, not a public API.

## Safety Decision

Strict `read_only` gateway tasks do not use app-server by default. Codex
app-server currently inherits permissions from `~/.codex/config.toml`; stable
`thread/start` does not enforce the gateway's per-task read-only profile. The
gateway therefore routes default read-only tasks through `codex exec -s
read-only`, while allowing app-server read-only only through an explicit
controlled test config opt-in.

## Files Changed

- `hermes_cli/codex_gateway.py`
- `tests/hermes_cli/test_codex_gateway.py`
- `tests/hermes_cli/test_codex_gateway_app_server.py`
- `tests/agent/transports/test_codex_app_server_runtime.py`
- `docs/codex-gateway.md`
- `docs/session-logs/projects/hermes-codex-gateway/README.md`

Upstream merge also added the native runtime files:

- `agent/transports/codex_app_server.py`
- `agent/transports/codex_app_server_session.py`
- `agent/transports/codex_event_projector.py`
- `agent/transports/hermes_tools_mcp_server.py`
- `hermes_cli/codex_runtime_switch.py`
- `hermes_cli/codex_runtime_plugin_migration.py`

## Verification

```bash
venv/bin/python -m py_compile \
  hermes_cli/codex_gateway.py \
  tests/hermes_cli/test_codex_gateway_app_server.py \
  tests/agent/transports/test_codex_app_server_runtime.py
```

```bash
venv/bin/python -m pytest -o addopts='' \
  tests/hermes_cli/test_codex_gateway.py \
  tests/hermes_cli/test_codex_gateway_app_server.py \
  tests/agent/transports/test_codex_app_server_runtime.py \
  -q
```

Result: `89 passed`.

```bash
venv/bin/python -m coverage erase
venv/bin/python -m coverage run --branch -m pytest -o addopts='' \
  tests/hermes_cli/test_codex_gateway.py \
  tests/hermes_cli/test_codex_gateway_app_server.py \
  tests/agent/transports/test_codex_app_server_session.py \
  tests/agent/transports/test_codex_event_projector.py \
  tests/agent/transports/test_codex_app_server_runtime.py \
  tests/run_agent/test_codex_app_server_integration.py \
  -q
venv/bin/python -m coverage report -m \
  hermes_cli/codex_gateway.py \
  agent/transports/codex_app_server.py \
  agent/transports/codex_app_server_session.py \
  agent/transports/codex_event_projector.py
```

Result: `149 passed`; targeted total coverage `82%`.

## Remaining Follow-Ups

- Generic third-party MCP/plugin elicitation is still unsupported in gateway
  task mode and should be explicitly designed before claiming plugin parity.
- A future Codex app-server version with stable per-thread permission profiles
  can move strict read-only tasks to native app-server.
- Computer Use mode remains intentionally out of scope for this refactor.
