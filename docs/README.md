# Hermes Internal Documentation

This directory is for repository-internal design notes, operator runbooks, and
implementation records. Published user and developer docs live under
`website/docs/`.

## Index

- `codex-gateway.md`: local Hermes-to-Codex bridge runbook.
- `plans/`: active design specs, ticket plans, and implementation notes,
  grouped by topic when a surface has multiple related plans.
- `session-logs/`: operator-facing task logs grouped by project.
- `hermes-kanban-v1-spec.pdf`: archived Kanban v1 design artifact.

## Placement Rules

- Put new ticket specs and design plans in `docs/plans/`, using a topic
  subdirectory such as `docs/plans/discord/` or `docs/plans/kanban/` when the
  surface already has several related notes.
- Put execution notes in `docs/session-logs/projects/<project>/tasks/`.
- Put published docs changes in `website/docs/`.
- Treat top-level `plans/` and `.plans/` as legacy locations.
