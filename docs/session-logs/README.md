# Hermes Agent Session Logs

This directory holds operator-facing session logs for local Hermes agent work.
It is intentionally separate from runtime logs in `~/.hermes/logs/` and session
transcripts in `~/.hermes/sessions/`.

## Organization

```text
docs/session-logs/
  projects/
    <project-slug>/
      README.md
      tasks/
        YYYY-MM-DD-HH-MM-<task-slug>.md
```

Each task log should include:

- What changed
- What was learned
- What was intentionally not changed
- Verification evidence
- Follow-up ideas and next steps

## Projects

- [GBrain Supabase recovery](projects/gbrain-supabase-recovery/README.md)
- [Hermes Agent maintenance](projects/hermes-agent-maintenance/README.md)
- [Hermes Codex Gateway](projects/hermes-codex-gateway/README.md)
- [Hermes agent session logging](projects/hermes-agent-session-logging/README.md)
- [oh-my-opencode departments orchestrator](projects/oh-my-opencode-departments/README.md)
