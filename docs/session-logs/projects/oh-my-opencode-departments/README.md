# oh-my-opencode Departments Orchestrator Session Logs

Project:

```text
/Users/chaseungjae/Desktop/projects/oh-my-opencode-departments
```

Purpose:

Build a department-aware orchestration layer around Codex, Hermes Discord
channels, structured department outcomes, Hermes Kanban tasks, and the Hermes
dashboard.

## Task Logs

- [2026-05-13-18:28 - Discord department lanes and Hermes channel wiring](tasks/2026-05-13-18-28-discord-department-lanes.md)
- [2026-05-13-18:40 - Discord department lanes live fix](tasks/2026-05-13-18-40-discord-department-lanes-live-fix.md)
- [2026-05-13-18:28 - Structured outcomes, cadence, and Kanban bridge](tasks/2026-05-13-18-28-structured-outcomes-kanban-bridge.md)
- [2026-05-13-18:28 - Idempotent sync and one-command extraction](tasks/2026-05-13-18-28-idempotent-extract-sync.md)

## Current Canonical Flow

```text
Discord department lane / Codex department run
  -> structured DepartmentOutcome JSON
  -> idempotent sync CLI
  -> hermes kanban create
  -> Hermes dashboard tenant board
```

For the tightest loop:

```bash
cd /Users/chaseungjae/Desktop/projects/oh-my-opencode-departments

codex run --department doug --prompt "weekly planning" \
  | node dist/cli/extractAndSyncKanban.js --department doug --dry-run
```

Remove `--dry-run` after reviewing the proposed task creation commands.

## Board URLs

```text
http://127.0.0.1:9119/kanban?tenant=doug
http://127.0.0.1:9119/kanban?tenant=pr
http://127.0.0.1:9119/kanban?tenant=keith
http://127.0.0.1:9119/kanban?tenant=real-estate
http://127.0.0.1:9119/kanban?tenant=speak-departure
http://127.0.0.1:9119/kanban?tenant=uplevel-speak
```

Start the dashboard with:

```bash
hermes dashboard
```
