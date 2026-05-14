# 2026-05-13-18:28 - Structured Outcomes, Cadence, And Kanban Bridge

## Scope

Extend `/Users/chaseungjae/Desktop/projects/oh-my-opencode-departments` so each
department run can produce a structured outcome and convert next actions into
Hermes Kanban tasks.

## What Changed

- Added structured outcome types:
  - `src/types/outcomes.ts`
- Added constrained JSON outcome parsing:
  - `src/orchestrator/outcomeParser.ts`
- Added department cadence and cycle IDs:
  - `departments.yaml`
  - `src/departments.ts`
  - `src/orchestrator/cadence.ts`
- Updated department office-hours prompts to ask for structured JSON in addition
  to free-text synthesis:
  - `src/orchestrator/officeHours.ts`
- Added Kanban tenant/profile mapping:
  - `src/kanban/config.ts`
- Added outcome-to-Hermes command construction:
  - `src/kanban/bridge.ts`
- Added file/stdin sync CLI:
  - `src/cli/syncKanban.ts`
- Added docs and helper:
  - `README.md`
  - `docs/cadence.md`
  - `docs/dashboard.md`
  - `scripts/open-dashboard.sh`
  - `SESSION-LOG.md`

## What We Learned

- Hermes Kanban tenant mapping can stay simple for now:
  - tenant = department slug
- Hermes `kanban create --priority` expects integer priorities `1`, `2`, or `3`,
  not strings like `high`, `medium`, or `low`.
- Building command argv arrays, then shell-escaping only for display, keeps task
  titles with quotes/apostrophes safe.
- The Hermes dashboard is already enough for the first UI layer; custom UI would
  add coupling without much near-term value.

## What We Did Not Change

- Did not modify Hermes global cron.
- Did not build a custom dashboard.
- Did not rely on GBrain stability or change GBrain infrastructure.
- Did not hard-code tenant names in multiple places; mapping lives in
  `src/kanban/config.ts`.

## Verification

- `bun test` passed with 30 tests.
- `bun test --coverage` passed with new modules above 80% meaningful coverage.
- `bun run build` passed.
- Dry-run command:

```bash
node dist/cli/syncKanban.js --department doug --outcome-file ./tmp/doug_outcome.json --dry-run
```

- Live command created two DOUG E2E tasks:
  - `t_130bea12` - `Codex E2E sync test DOUG bridge task A`
  - `t_ad7073f2` - `Codex E2E sync test DOUG bridge task B`
- Verified with:

```bash
hermes kanban list --tenant doug
```

- Verified visually at:

```text
http://127.0.0.1:9119/kanban?tenant=doug
```

- Screenshot evidence:

```text
/tmp/hermes-kanban-doug.png
```

## Follow-Up Ideas

- Add idempotency to avoid duplicate tasks when rerunning the same outcome.
- Add a wrapper that extracts structured JSON from raw Codex output and pipes it
  directly into task sync.
- Decide whether `nextActions[].owner` should remain a raw assignee string,
  override defaults, or map through department/persona profiles.
- Add department-specific notification recipes with
  `hermes kanban notify-subscribe`.
- Consider cleaning up the two DOUG E2E test tasks after confirming board
  behavior.
