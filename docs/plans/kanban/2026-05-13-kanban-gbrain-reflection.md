# Kanban gbrain Reflection

Hermes Kanban can mirror board state into gbrain pages through a best-effort
adapter. Kanban remains the source of truth: SQLite transactions commit first,
then the reflector upserts gbrain pages. If gbrain is unavailable, the Kanban
state change remains committed and the failure is logged.

## Trigger Model

Reflection is event-driven from Kanban writes:

1. Mutating Kanban functions write task rows and append `task_events` inside
   `hermes_cli.kanban_db.write_txn`.
2. `_append_event` records affected task ids in an in-memory pending set for
   the current SQLite connection.
3. `write_txn` commits the SQLite transaction.
4. After `COMMIT`, `kanban_gbrain_reflection.reflect_task_best_effort` renders
   and writes deterministic pages.

This keeps gbrain outside the transaction boundary. Reflection latency or
failure can delay the caller after commit, but cannot roll back or block the
Kanban lifecycle.

## Configuration

Reflection is disabled by default. Enable it in `config.yaml`:

```yaml
kanban:
  gbrain_reflection:
    enabled: true
    gbrain_bin: gbrain
    timeout_seconds: 5
    max_events: 20
    max_comments: 20
    max_runs: 8
    reflect_board_page: true
```

Environment overrides:

- `HERMES_KANBAN_GBRAIN_REFLECTION=1`
- `HERMES_KANBAN_GBRAIN_REFLECTION_ENABLED=1`
- `HERMES_KANBAN_GBRAIN_BIN=/path/to/gbrain`

## Page Mapping

Task pages use a deterministic slug:

```text
kanban/tasks/<task_id>
```

Board pages use:

```text
kanban/boards/<board_slug>
```

The sink uses `gbrain put <slug>` with markdown on stdin, so re-running
reflection for the same task updates the same page instead of creating a
duplicate.

## Task Page Schema

Task pages are markdown with YAML frontmatter:

```yaml
type: kanban_task
schema: kanban-gbrain-v1
title: "Implement reflection"
task_id: "t_9c4fea2f"
board: "default"
status: "done"
assignee: "backend-engineer"
tenant: "hermes-agent"
workspace_kind: "dir"
workspace_path: "/Users/chaseungjae/.hermes/hermes-agent"
parents: []
children: ["t_child"]
latest_event_id: 42
updated_at_unix: 1778710000
source: "hermes-kanban"
source_db_path: "/Users/chaseungjae/.hermes/kanban.db"
tags:
  - hermes-kanban
  - kanban-board-default
  - kanban-status-done
```

The body includes these sections:

- `State`: title, status, assignee, tenant, priority, timestamps.
- `Workspace`: kind and path.
- `Body`: the original task body.
- `Parents` and `Children`: wiki links to reflected task slugs.
- `Latest Result`: `tasks.result`, or the latest completed run summary.
- `Latest Runs`: recent `task_runs` rows with outcome, summary, metadata, and errors.
- `Recent Comments`: recent comment ids, authors, text, and source metadata.
- `Recent Events`: recent event ids, kind, run id, payload, and source metadata.
- `Source Metadata`: reflector schema, source DB, latest event id, and last changed time.

## Failure Behavior

Reflection is best-effort:

- Missing `gbrain` binary, non-zero `gbrain put`, timeouts, and render errors
  are caught and logged as warnings.
- Kanban callers still receive the normal result from `create_task`,
  `complete_task`, `block_task`, `unblock_task`, `add_comment`, and other
  event-writing paths.
- The adapter is injectable for tests; production uses the CLI sink only when
  reflection is enabled.

## Operational Notes

- Kanban remains authoritative. gbrain pages are a search and durable memory
  projection, not a write-back channel.
- Reflection is intentionally idempotent at the slug level. If a task changes
  status repeatedly, the same `kanban/tasks/<task_id>` page is overwritten with
  the latest snapshot.
- Parent pages are also queued when a created/linked/unlinked event changes
  their child list.
- Board pages are optional and can be disabled with `reflect_board_page: false`.
