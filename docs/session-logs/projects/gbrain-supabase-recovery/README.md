# GBrain Supabase Recovery Session Logs

Project:

```text
/Users/chaseungjae/Desktop/projects/obsidian
```

Purpose:

Recover GBrain for the Obsidian vault after the local PGLite store became
unsafe to open. The target backend is a Supabase Postgres database using the
Hermes Supabase project, pgvector, OpenAI `text-embedding-3-large`, and 1536
embedding dimensions.

## Task Logs

- [2026-05-13-23:41 - GBrain adversarial eval, docs cleanup, Hermes relaunch](tasks/2026-05-13-23-41-gbrain-eval-docs-hermes-cleanup.md)
- [2026-05-13-18:42 - Supabase project discovery, pooler diagnosis, and GBrain recovery handoff](tasks/2026-05-13-18-42-gbrain-supabase-hermes-project-recovery.md)

## Current Backend

Observed at documentation time:

```text
engine: postgres
host: aws-1-us-west-1.pooler.supabase.com
port: 5432
user: postgres.zyyryokjhnwvpkgztmzm
database: postgres
embedding_model: openai:text-embedding-3-large
embedding_dimensions: 1536
```

The password and full database URL are intentionally omitted from these logs.

## Recovery Guardrails

```text
/Users/chaseungjae/.gbrain/brain.pglite/
```

is the broken local PGLite store and must remain preserved unless the operator
explicitly approves moving or deleting it.

The pre-Supabase home backup exists at:

```text
/private/tmp/gbrain-home-backup-before-supabase-20260513-1450.tar.gz
```
