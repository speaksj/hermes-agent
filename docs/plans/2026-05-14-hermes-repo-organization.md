# Ticket B: Hermes Repo Organization Plan & Changelog

Date: 2026-05-14
Status: Non-breaking documentation cleanup implemented
Owner: smartwater_goldfish

## Repo-Wide Inventory

Primary source directories:

- `run_agent.py`: core synchronous agent loop and provider call handling.
- `cli.py`: classic interactive CLI orchestration.
- `hermes_cli/`: CLI subcommands, config, setup, gateway service commands,
  Codex Gateway, dashboard server, skin engine, profiles, and plugins CLI.
- `agent/`: provider adapters, prompt building, memory, compression, transports,
  LSP support, and Codex app-server integration.
- `tools/`: native Hermes tools registered through `tools/registry.py`.
- `gateway/`: messaging gateway runtime and platform adapters, including
  Discord, Slack, Telegram, webhooks, API server, email, SMS, and others.
- `tui_gateway/` and `ui-tui/`: Ink TUI and Python JSON-RPC backend.
- `plugins/`: in-tree plugin examples and built-in plugin surfaces.
- `skills/`: bundled skills loaded by default.
- `optional-skills/`: heavier or niche official skills installed explicitly.
- `website/`: Docusaurus documentation site.
- `docs/`: internal design plans, operator notes, and implementation specs.
- `tests/`: pytest coverage across gateway, CLI, agent, tools, plugins, skills,
  website generation, and integration surfaces.

Current planning and notes locations:

- `docs/plans/`: current project design plans.
- `docs/session-logs/`: operator-facing task logs by project.
- `plans/`: legacy top-level plan notes.
- `.plans/`: older hidden plan notes.

Config and runtime state:

- User config lives in `~/.hermes/config.yaml`.
- User secrets live in `~/.hermes/.env`.
- Runtime logs live in `~/.hermes/logs/`.
- Codex Gateway runtime state lives in `~/.hermes-codex-gateway/`.

## Diagnosis

The code layout is understandable once you know the main dependency chain, but
the repo is hard to approach because the human-facing guidance is split across
several similarly named surfaces:

- Published docs are in `website/docs/`.
- Internal design docs are in `docs/`.
- Old plan docs also exist in `plans/` and `.plans/`.
- Bundled skills and optional skills have many categories but no local index at
  the tree roots.
- Plugin documentation exists in some plugin directories, but the top-level
  distinction between `plugins/`, `skills/`, and `optional-skills/` is mostly
  explained in `AGENTS.md`, not at the directories themselves.

The safe cleanup is therefore not a mass move. It is adding signposts where
future contributors naturally look first.

## Target Structure

Keep this stable structure:

```text
docs/
  README.md                  # Internal documentation index
  codex-gateway.md           # Local Codex bridge runbook
  plans/                     # Active design notes and ticket specs
    discord/                 # Discord gateway and department-lane plans
    kanban/                  # Kanban dispatcher and ticket lifecycle plans
  session-logs/              # Operator execution logs

website/docs/
  ...                        # Published product documentation

skills/
  README.md                  # Bundled skill authoring and placement guide
  <category>/<skill>/SKILL.md

optional-skills/
  README.md                  # Optional skill placement and install guide
  <category>/<skill>/SKILL.md

plugins/
  README.md                  # Plugin surface overview
  <plugin>/...

plans/ and .plans/
  legacy only                # Do not add new plans here
```

New design and implementation notes should go to `docs/plans/`. Execution logs
should go to `docs/session-logs/projects/<project>/tasks/`.

## Non-Breaking Implementation Changelog

Implemented:

- Added `docs/README.md` as the internal docs index.
- Added `docs/plans/README.md` to define the canonical plan location.
- Grouped related Discord gateway plans under `docs/plans/discord/`.
- Added `skills/README.md` to clarify bundled skill placement.
- Added `optional-skills/README.md` to clarify optional skill placement.
- Added `plugins/README.md` to explain plugin families without changing plugin
  discovery.
- Added this Ticket B plan and changelog.

Intentionally not changed:

- No source code moves.
- No import path changes.
- No skill category reshuffle.
- No generated website catalog regeneration.
- No changes to runtime config paths.

## Internal Review Notes

Office-hours synthesis:

- The user need is future update clarity, not cosmetic churn.
- The narrowest useful wedge is indexes and canonical locations.
- The status quo works technically, so the cleanup should reduce search time
  without invalidating existing contributor habits.

CEO review:

- Scope choice: scope reduction. Avoid ambitious reorganizations until there is
  a release migration plan.
- Business value: lower onboarding cost for contributors and future local
  Hermes self-modification.
- Risk: moving files could break docs links, scripts, or contributor muscle
  memory. Avoid moves in this slice.

Engineering review:

- Existing architecture expects specific paths such as `skills/`,
  `optional-skills/`, `plugins/`, and `website/docs/`.
- Additive README files are low risk and easy to review.
- Any future moves should be done with link checks and generated docs updates.

Design review:

- Information architecture should answer "where do I put this?" quickly.
- Keep docs concise and scannable.
- Prefer directory-level signposts over a single giant map.

## Future Cleanup Backlog

- Decide whether `plans/` and `.plans/` should be migrated or archived under
  `docs/plans/legacy/`.
- Add a docs link-check job for moved or renamed plan files.
- Generate or update a skills catalog after any new bundled skill lands.
- Add a top-level maintainer map that points from ownership areas to tests.
- Consider `docs/development/` only if internal docs outgrow the simple index.
