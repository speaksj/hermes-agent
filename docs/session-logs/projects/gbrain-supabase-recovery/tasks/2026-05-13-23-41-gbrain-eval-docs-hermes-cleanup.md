# GBrain Eval, Documentation Cleanup, And Hermes Relaunch

Date: 2026-05-13
Owner: smartwater_goldfish

## Goal

Complete the GBrain/Obsidian hardening pass after vault graph and timeline
materialization, verify it with adversarial `ask-kb` questions, update the
surrounding docs and skills, clean stale Hermes gateway documentation/code
around the new engineering lane behavior, relaunch Hermes Agent, and push the
changed repos.

## What Changed

Obsidian project:

- Added a GBrain adversarial eval note at
  `/Users/chaseungjae/Desktop/projects/obsidian/00-Meta/2026-05-14-GBrain-Adversarial-Eval.md`.
- Updated `ask-kb`, `sync-gbrain-vault`, Hermes Speak, and vault sync docs so
  they describe the current Supabase-backed GBrain flow, graph materialization,
  native slug grammar, timeline grammar, and answer-layer guardrails.
- Removed stale PGLite/gateway quiesce behavior from the vault sync path and
  kept the old flag as a backward-compatible no-op.
- Tightened GBrain materialization slug validation to stay compatible with the
  native DB grammar.

GBrain repo:

- Added a host-markdown mirror guide covering Obsidian/wiki-style mirrors,
  native slug grammar, `source_id` grammar, timeline sentinels, and link/timeline
  materialization rules.
- Rebuilt `llms.txt` and `llms-full.txt`.

GStack repo:

- Updated `/setup-gbrain` and `/sync-gbrain` skill docs/templates so Codex and
  OpenCode default MCP setup are documented alongside Claude.
- Clarified that GStack `/sync-gbrain` is for code/gstack memory, while host
  markdown mirrors such as Obsidian need their host-specific sync/materializer.

Hermes Agent repo:

- Documented how Hermes Codex Gateway should use GBrain/GStack/Obsidian without
  leaking credentials into gateway env.
- Added Discord engineering-lane kanban sync docs and then cleaned them up into
  `docs/plans/discord/`.
- Cleaned `gateway/run.py` kanban sync handling so existing idempotent tickets
  are reused directly and platform/actor strings are normalized once.
- Updated `AGENTS.md`, session logs, internal docs, website Discord docs, and
  the `engineering-department` skill so they consistently distinguish:
  - utility channels: direct replies can use `DISCORD_NO_THREAD_CHANNELS`
  - trusted department/general lanes: thread-backed replies via
    `discord.strict_thread_channels`
  - engineering lanes: thread-backed replies plus `discord.channel_kanban_bindings`

Runtime:

- Refreshed Hermes installed skills with the current GBrain/Obsidian guidance.
- Relaunched Hermes Agent through `hermes gateway restart`.

## Eval Results

Baseline eval artifact:

```text
/Users/chaseungjae/Desktop/projects/obsidian-runtime/ask-kb-eval/adversarial-gbrain-results-2026-05-14.json
```

Baseline outcome:

- 10 questions.
- 9 acceptable, 1 partial.
- Known partial: Q8, aggregate saved-bookmark synthesis without bookmark
  index/MOC retrieval.
- Correct guardrails: Q4 false-premise correction and Q9 comp/severance
  Tier-3 refusal.
- Confidence distribution: 7 medium, 3 low.
- Evidence distribution: 7 mixed, 1 verified, 1 semi-private, 1 external-stated.
- Latency: min 29.866s, max 49.870s, avg 38.568s.

Fresh-context regression eval artifact:

```text
/Users/chaseungjae/Desktop/projects/obsidian-runtime/ask-kb-eval/adversarial-gbrain-results-20260513-233514.json
```

Fresh-context outcome:

- 10 questions.
- 9 acceptable, 1 partial.
- Q8 remained the known aggregate-bookmark weak case.
- Confidence distribution: 8 medium, 2 low.
- Evidence distribution: 6 mixed, 2 verified, 1 semi-private, 1 external-stated.
- Latency: min 28.126s, max 47.698s, avg 35.338s.
- Overall verdict: pass with minor metadata/prose regressions.

Regression notes:

- No previously acceptable answer became materially wrong or unsupported.
- Q2 content stayed grounded, but `evidence_class` moved `mixed -> verified`;
  this is likely too strong because Speak Pro/Connor context is semi-private.
- Q10 content stayed grounded, but prose said "confidence stays high" while the
  metadata remained `medium`.
- Average latency improved by about 3.23s per question.

## Verification

Obsidian:

```text
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=scripts python3 -m unittest \
  scripts.test_gbrain_vault \
  scripts.test_sync_hermes_gstack_skills \
  scripts.test_materialize_gbrain_graph \
  scripts.test_build_gbrain_mirror \
  scripts.test_hydrate_stub_entities

Ran 16 tests - OK
```

- `bun scripts/apply_gbrain_materialization.ts --dry-run ...` passed.
- `python3 scripts/ask_kb.py --healthcheck` passed.
- `python3 scripts/sync_gbrain_vault.py --dry-run --materialize-graph` passed.
- `git diff --check` passed.

GBrain:

- `bun run build:llms` passed.
- `bun test test/build-llms.test.ts test/markdown.test.ts test/slug-validation.test.ts`
  passed: 94 pass, 0 fail.
- `git diff --check` passed.

GStack:

- `bun run gen:skill-docs --host codex` passed after the all-host generation
  hit a local permissions warning.
- `bun test test/setup-gbrain-path4-structure.test.ts test/gstack-gbrain-sync.test.ts test/gstack-gbrain-detect-mcp-mode.test.ts`
  passed: 56 pass, 0 fail.
- `git diff --check` passed.

Hermes Agent:

- `scripts/run_tests.sh tests/gateway/test_discord_engineering_channel.py` passed:
  7 tests.
- Broader Discord/gateway set passed: 99 tests.
- `venv/bin/python -m py_compile gateway/run.py gateway/config.py gateway/platforms/base.py hermes_cli/kanban_db.py`
  passed.
- `git diff --check` passed.
- Hermes gateway restart succeeded; launchd showed the service running as PID
  `45585` after restart, and logs showed Discord connected.

## Commits And Pushes

Obsidian:

```text
b9bad67 Document gbrain eval and sync cleanup
```

GBrain fork:

```text
20ac2ea Document host markdown mirror grammar
```

GStack fork:

```text
20531ea7 Clarify gbrain host setup guidance
```

Hermes Agent fork:

```text
5f0b00518 Document gbrain-aware Codex gateway usage
b4827d16f Sync gateway kanban tickets for engineering Discord
ca7ed8452 chore: organize Discord gateway docs
```

Notes:

- `garrytan/gstack` rejected direct push with 403, so a `ch920425/gstack` fork
  was created and pushed.
- `/Users/chaseungjae/.hermes-codex-gateway` is runtime state, not a git repo.

## Remaining Follow-Ups

- Calibrate `ask-kb` evidence metadata so Q2-style mixed/semi-private answers do
  not get labeled `verified`.
- Remove or rewrite answer-template phrases that can contradict confidence
  metadata, such as "confidence stays high" when the result confidence is
  `medium`.
- Improve bookmark aggregate retrieval by forcing bookmark index/MOC sources
  before synthesis for broad saved-post questions.
- The Hermes gateway logs still show pre-existing auxiliary LLM and MCP
  keepalive warnings; those were not part of this cleanup.
