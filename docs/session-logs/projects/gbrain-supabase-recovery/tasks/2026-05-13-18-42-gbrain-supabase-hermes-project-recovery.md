# 2026-05-13-18:42 - Supabase Project Discovery, Pooler Diagnosis, And GBrain Recovery Handoff

## Scope

Continue the GBrain recovery from a corrupted local PGLite backend to a
Supabase-backed Postgres database for the Obsidian vault.

The user asked for end-to-end setup through the Supabase browser UI, then local
GBrain initialization, mirror import, embedding generation, and health checks.
The work was done with a hard constraint to preserve the broken PGLite data
directory and avoid printing database secrets.

## What Changed

- Used the Supabase dashboard to inspect the existing Hermes project:
  - organization: `Hermes Agent`
  - project: `Hermes`
  - project ref: `zyyryokjhnwvpkgztmzm`
  - region: West US / North California, `us-west-1`
  - compute: Nano
  - status: healthy
- Identified the Supabase transaction pooler URL pattern:

```text
postgresql://postgres.zyyryokjhnwvpkgztmzm:<redacted>@aws-1-us-west-1.pooler.supabase.com:6543/postgres
```

- Verified the Hermes transaction pooler was reachable with the user-provided
  database password, without echoing the password or full URI.
- Attempted `gbrain init --supabase` against the Hermes transaction pooler with:
  - `openai:text-embedding-3-large`
  - `1536` dimensions
- Confirmed `gbrain init` created the `vector` extension successfully before
  failing later in migration.
- Attempted the session pooler path:

```text
postgresql://postgres.zyyryokjhnwvpkgztmzm:<redacted>@aws-1-us-west-1.pooler.supabase.com:5432/postgres
```

- Inspected the installed GBrain CLI source under:

```text
/Users/chaseungjae/.bun/install/global/node_modules/gbrain/src/
```

- Found the root cause for the failed migration attempts:
  - GBrain detected Supabase pooler URLs.
  - GBrain derived a direct host at `db.zyyryokjhnwvpkgztmzm.supabase.co:5432`.
  - That direct host failed local DNS resolution with `getaddrinfo ENOTFOUND`.
  - The GBrain source exposes `GBRAIN_DISABLE_DIRECT_POOL=1` as a kill switch.
- Created and deleted an empty trial Supabase project named
  `gbrain-obsidian` after password authentication failed repeatedly on that new
  project. The deletion was confirmed in the Supabase UI.
- Provided the operator a handoff prompt explaining the Supabase project,
  pooler choices, `GBRAIN_DISABLE_DIRECT_POOL=1`, `GBRAIN_PREPARE=false`, and
  the remaining rebuild/import commands.
- Added this session-log project and task record under:

```text
/Users/chaseungjae/.hermes/hermes-agent/docs/session-logs/projects/gbrain-supabase-recovery/
```

## Current State Observed At Documentation Time

The local GBrain config now points at Postgres:

```text
engine: postgres
host: aws-1-us-west-1.pooler.supabase.com
port: 5432
user: postgres.zyyryokjhnwvpkgztmzm
database: postgres
embedding_model: openai:text-embedding-3-large
embedding_dimensions: 1536
```

The full URL and password are intentionally redacted from this log.

`gbrain stats` now succeeds without PGLite WASM errors:

```text
Pages:     5677
Chunks:    9749
Embedded:  9749
Links:     0
Tags:      2464
Timeline:  0
```

Top observed content types:

```text
bookmark: 3622
project: 663
weekly-log: 386
person: 318
concept: 300
bookmark-index: 97
artifact: 53
channel: 49
bookmark-moc-month: 41
context-snapshot: 33
```

`gbrain search "Hermes GBrain Obsidian vault"` returns relevant results,
including:

```text
hermes-gbrain-speak-operating-proposal
2026-05-12-hermes-agent-auth-enablement-guide
hermes-agent-access-and-usage-guide
hermes-speak-operator
2026-05-13-pre-meeting-context
sync-gbrain-vault
```

This documentation pass did not independently prove which process completed the
final successful init/import/embed step. It records that the current local state
is now Supabase-backed and healthy enough for stats/search.

## What We Learned

- The corrupted live PGLite directory should not be used as a migration source.
  It must be treated as preserved forensic data, not a recoverable source of
  truth for `gbrain migrate --to supabase`.
- A fresh throwaway PGLite backend can cold-start on this Mac, so the original
  failure was not a host-wide WASM runtime failure.
- A `pg_resetwal` repair on copies of the broken store could make Postgres open,
  but the counts were inconsistent enough that promoting a repaired copy would
  risk data loss or semantic drift.
- Supabase direct database hosts can be unsuitable for this local client path.
  The pooler host resolved and authenticated, while the derived direct host
  failed DNS locally.
- GBrain 0.33.1.1 has direct-pool behavior for Supabase pooler URLs. When the
  direct Supabase host is not reachable, setup should use:

```bash
export GBRAIN_DISABLE_DIRECT_POOL=1
```

- For Supabase poolers on non-6543 ports, prepared statements can be risky.
  The safe operator setting is:

```bash
export GBRAIN_PREPARE=false
```

- The current working config uses the session pooler on port `5432`, not the
  transaction pooler on port `6543`.
- `gbrain doctor --fast` intentionally skips DB checks when a URL is present
  from the config file, so `gbrain stats` and `gbrain search` are better
  evidence that the current backend is usable.

## What We Did Not Change

- Did not delete, overwrite, or move:

```text
/Users/chaseungjae/.gbrain/brain.pglite/
```

- Did not promote any repaired PGLite copy.
- Did not run `gbrain migrate --to supabase`.
- Did not print the Supabase database password or full database URL.
- Did not leave the failed trial `gbrain-obsidian` Supabase project active.
- Did not reset the Hermes database password.
- Did not modify Hermes agent runtime code.
- Did not add persistent environment variables for GBrain.
- Did not extract links or timeline data after the import.

## Verification

Baseline checks performed before Supabase work:

```text
which gbrain -> /Users/chaseungjae/.bun/bin/gbrain
gbrain --version -> gbrain 0.33.1.1
backup exists -> /private/tmp/gbrain-home-backup-before-supabase-20260513-1450.tar.gz
```

Preservation checks at documentation time:

```text
/Users/chaseungjae/.gbrain/brain.pglite/ -> preserved
/private/tmp/gbrain-home-backup-before-supabase-20260513-1450.tar.gz -> present
```

Current config redacted check:

```text
engine: postgres
host: aws-1-us-west-1.pooler.supabase.com
port: 5432
user: postgres.zyyryokjhnwvpkgztmzm
database: postgres
embedding_model: openai:text-embedding-3-large
embedding_dimensions: 1536
```

Current health commands:

```bash
gbrain stats
gbrain doctor --fast
gbrain search "Hermes GBrain Obsidian vault"
```

`gbrain doctor --fast` output:

```text
[OK] resolver_health: 42 skills, all reachable
[OK] skill_conformance: 42/42 skills pass
[WARN] connection: Skipping DB checks (--fast mode, URL present from config-file)
Health score: 95/100. All checks OK (some warnings).
```

`gbrain stats` and `gbrain search` both ran without PGLite WASM errors.

## Follow-Up Ideas

- Run a full non-fast DB doctor if GBrain exposes one that is safe for Supabase:

```bash
gbrain doctor
```

- If prepared-statement errors appear on the current session pooler config,
  either persist `prepare=false` in the database URL or set:

```bash
export GBRAIN_PREPARE=false
```

- If direct-pool DNS errors reappear during future migrations or schema checks,
  run with:

```bash
export GBRAIN_DISABLE_DIRECT_POOL=1
```

- Consider extracting richer relationship data now that the backend is stable:

```bash
gbrain extract links --source db
gbrain extract timeline --source db
gbrain stats
```

- Keep the preserved PGLite directory until the operator explicitly signs off
  that the Supabase-backed database and mirror rebuild are sufficient.

- Add this recovery note to the Obsidian-side GBrain operating docs so future
  agents know why the setup uses Supabase poolers and why the old PGLite store
  is not a valid migration source.
