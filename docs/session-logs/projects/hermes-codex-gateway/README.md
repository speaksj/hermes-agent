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

- [2026-05-13-20:29 - Private GitHub mirrors and vibed-projects workspace](tasks/2026-05-13-20-29-private-github-mirrors-vibed-projects-workspace.md)
- [2026-05-13-20:08 - Hardened first safe loop and Discord readiness](tasks/2026-05-13-20-08-hardened-first-safe-loop-discord-readiness.md)

## Current Direction

```text
Hermes gateway / Discord
  -> Hermes MCP tool discovery
  -> codex-gateway MCP server
  -> hermes_cli.codex_gateway
  -> codex exec --json
  -> gateway SQLite, JSONL audit/events, artifacts
```

The shipped slice is intentionally the safe local bridge, not the raw app-server
or Computer Use phases. The next build step is the app-server WebSocket adapter
and approval-list/respond tooling.

Current operator workspace:

```text
/Users/chaseungjae/vibed-projects
```

Private GitHub mirrors:

```text
https://github.com/ch920425/vibed-projects
https://github.com/ch920425/hermes-agent
```
