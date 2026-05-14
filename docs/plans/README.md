# Hermes Plans

This directory is the canonical home for active Hermes design plans,
ticket-level specs, and implementation notes.

Use this directory for:

- Architecture specs before a code change.
- Ticket plans with implementation notes and verification evidence.
- Review notes that should stay with the repo.

Do not use this directory for:

- Runtime logs. Use `~/.hermes/logs/`.
- Operator task logs. Use `docs/session-logs/`.
- Published website docs. Use `website/docs/`.

Legacy plan notes still exist in top-level `plans/` and `.plans/`; new plans
should be added here.

## Current Buckets

- `discord/`: Discord gateway routing, department-lane, and thread-backed
  kanban-sync plans.
- `kanban/`: Kanban dispatcher, ticket lifecycle, and GBrain reflection plans.

Standalone files in this directory are cross-cutting plans that do not yet need
a topic bucket.
