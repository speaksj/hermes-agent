# 2026-05-13-18:28 - Idempotent Sync And One-Command Extraction

## Scope

Implement the next optimization layer after the initial Kanban bridge:
idempotent task sync plus a pipe-friendly CLI that extracts structured outcomes
from raw Codex output.

## What Changed

- Added optional `nextActions[].idempotencyKey` support:
  - `src/types/outcomes.ts`
  - `src/orchestrator/outcomeParser.ts`
- Added stable derived action keys:
  - `src/kanban/idempotency.ts`
- Updated each `KanbanCreateCommand` to carry an `idempotencyKey`:
  - `src/kanban/bridge.ts`
- Refactored sync around a shared `syncOutcomeToKanban()` path:
  - `src/cli/syncKanban.ts`
- Added a default local sync index:
  - `.kanban-sync-index.json`
- Added CLI flags:
  - `--idempotency-index <path>`
  - `--no-idempotency`
- Added one-command extraction and sync:
  - `src/cli/extractAndSyncKanban.ts`
- Added package bin:
  - `department-extract-sync-kanban`
- Updated docs:
  - `README.md`
  - `docs/cadence.md`
  - `docs/dashboard.md`
  - `SESSION-LOG.md`
- Added tests:
  - `tests/kanbanIdempotency.test.ts`
  - `tests/extractAndSyncKanbanCli.test.ts`
  - Expanded `tests/syncKanbanCli.test.ts`
  - Expanded `tests/kanbanBridge.test.ts`
  - Expanded `tests/outcomeParser.test.ts`

## Current Usage

File-based sync:

```bash
node dist/cli/syncKanban.js \
  --department doug \
  --outcome-file ./tmp/doug_outcome.json \
  --dry-run
```

One-command raw output extraction and sync:

```bash
codex run --department doug --prompt "weekly planning" \
  | node dist/cli/extractAndSyncKanban.js --department doug --dry-run
```

Remove `--dry-run` after reviewing the proposed `hermes kanban create` commands.

## What We Learned

- A local JSON sync index is enough for the next reliability step and avoids
  coupling this orchestrator to Hermes storage internals.
- The default key material should be stable but not overfit:
  - `department`
  - `cycleId`
  - normalized `nextAction.title`
- Explicit `idempotencyKey` remains useful for backfills or workflows where the
  caller already has a canonical task identity.
- Reusing `syncOutcomeToKanban()` keeps file-based sync and raw-output sync from
  drifting into two separate implementations.

## What We Did Not Change

- Did not create any additional live Hermes tasks in this pass.
- Did not query or mutate Hermes internals to detect duplicates.
- Did not implement task cleanup for earlier E2E cards.
- Did not modify GBrain setup.
- Did not add custom dashboard UI.

## Verification

- `bun test` passed:
  - 40 tests
  - 0 failures
  - 120 assertions
- `bun test --coverage` passed:
  - All files: 93.22% lines
  - `src/cli/extractAndSyncKanban.ts`: 98.45% lines
  - `src/cli/syncKanban.ts`: 88.60% lines
  - `src/kanban/idempotency.ts`: 100% lines
  - `src/kanban/bridge.ts`: 100% lines
  - `src/orchestrator/outcomeParser.ts`: 91.61% lines
  - `src/types/outcomes.ts`: 86.05% lines
- `bun run build` passed.
- Manual dry-run extractor check printed:

```bash
hermes kanban create 'Codex manual dry-run extractor check' --tenant doug --assignee agent --priority 2 --body 'Derived from department doug cycle 2026-W20. Summary: DOUG should verify the one-command wrapper. Detail: Confirm raw output pipes into the Kanban sync CLI.'
```

- Manual idempotency skip check:
  - Seeded `/tmp/hermes-kanban-manual-index.json`
  - Re-ran the same extractor dry-run
  - Confirmed skip message:

```text
Skipping already-synced task doug:2026-W20:b9d991e9ffdb: 'Codex manual dry-run extractor check'
```

## Follow-Up Ideas

- Add a `--print-json` or `--write-outcome <path>` mode to
  `extractAndSyncKanban` so raw Codex output can be archived before sync.
- Add an optional `--list-created` summary that prints task IDs after live sync
  if Hermes exposes stable machine-readable output.
- Decide whether `.kanban-sync-index.json` should stay project-local or move to
  a profile-aware Hermes operator state directory.
- Add department notification recipes:

```bash
hermes kanban notify-subscribe <task-id> <source>
```

- Clean up or mark completed the two original DOUG E2E test tasks after board
  behavior is no longer being validated.
