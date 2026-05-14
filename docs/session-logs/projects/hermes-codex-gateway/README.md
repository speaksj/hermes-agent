# Hermes Codex Gateway Session Logs

Project:

```text
/Users/chaseungjae/.hermes/hermes-agent
```

Purpose:

Build the local Hermes-to-Codex bridge that lets Hermes gateway sessions, such
as Discord, delegate bounded local Codex work through MCP and a local gateway
without exposing the raw Codex app-server.

## Task Logs

- [2026-05-13-21:03 - Native Codex app-server refactor](tasks/2026-05-13-21-03-native-codex-app-server-refactor.md)
- [2026-05-13-20:29 - Private GitHub mirrors and vibed-projects workspace](tasks/2026-05-13-20-29-private-github-mirrors-vibed-projects-workspace.md)
- [2026-05-13-20:08 - Hardened first safe loop and Discord readiness](tasks/2026-05-13-20-08-hardened-first-safe-loop-discord-readiness.md)

## Current Direction

```text
Hermes gateway / Discord
  -> Hermes MCP tool discovery
  -> codex-gateway MCP server
  -> hermes_cli.codex_gateway
  -> codex app-server child over stdio JSON-RPC for write-capable tasks
  -> codex exec --json for strict read-only and fallback
  -> gateway SQLite, JSONL audit/events, artifacts
```

The raw Codex app-server remains private to the gateway process. It is not a
loopback WebSocket service and must not be exposed directly. The current native
refactor keeps gateway policy, approvals, task state, and audit logs
authoritative while using app-server as an internal execution backend.

Strict read-only tasks still use `codex exec -s read-only` by default because
the stable app-server thread API currently inherits permissions from
`~/.codex/config.toml` rather than a per-task gateway profile. Workspace-write
tasks use native app-server with `codex exec` fallback.

Current operator workspace:

```text
/Users/chaseungjae/vibed-projects
```

Private GitHub mirrors:

```text
https://github.com/ch920425/vibed-projects
https://github.com/ch920425/hermes-agent
```
