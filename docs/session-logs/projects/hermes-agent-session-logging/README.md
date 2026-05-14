# Hermes Agent Session Logging Session Logs

Project:

```text
/Users/chaseungjae/.hermes/hermes-agent
```

Purpose:

Build a shared, operator-readable session logging layer for Codex, Claude Code,
and Hermes agent work. The target is one canonical session-log tree with
per-agent subdirectories, consistent Markdown schema, lifecycle-hook capture
where available, and cron/no-agent fallback sweeps for missed lifecycle events.

## Task Logs

- [2026-05-13-18:37 - Cross-agent session logging discovery and design prep](tasks/2026-05-13-18-37-cross-agent-session-logging-discovery.md)

## Current Direction

```text
Codex / Claude Code / Hermes session artifacts
  -> shared collector
  -> normalized Markdown session log
  -> docs/session-logs/projects/<project>/tasks/
  -> periodic fallback sweep for missed hook events
```

The collector should keep raw runtime logs and transcripts as sources of truth,
then write durable human-readable summaries into this tree.
