# 2026-05-13-18:37 - Cross-Agent Session Logging Discovery And Design Prep

## Scope

Prepare the implementation plan for a shared session logging system that records
Codex, Claude Code, and Hermes agent work into one canonical Hermes-owned
session-log folder with the same schema used by existing operator logs.

The requested end state is a mix of skills, hooks, and automations:

- A reusable skill that agents invoke when a session ends or compaction happens.
- Native lifecycle hooks where the local agent runtime exposes them.
- A cron/no-agent fallback sweep so missed hooks do not silently drop work.
- Separate source subdirectories for Codex, Claude Code, and Hermes while using
  one common Markdown schema.

## What Changed

- Added this Hermes-agent project index:
  - `docs/session-logs/projects/hermes-agent-session-logging/README.md`
- Added this task log:
  - `docs/session-logs/projects/hermes-agent-session-logging/tasks/2026-05-13-18-37-cross-agent-session-logging-discovery.md`
- Updated the top-level session-log index:
  - `docs/session-logs/README.md`

No runtime logging hook or cron job was installed in this pass because the user
redirected the task to documentation before implementation began.

## What We Learned

- Existing Hermes session logs use this organization:

```text
docs/session-logs/
  projects/
    <project-slug>/
      README.md
      tasks/
        YYYY-MM-DD-HH-MM-<task-slug>.md
```

- Existing task logs use these durable sections:
  - Scope
  - What Changed
  - What We Learned
  - What We Did Not Change
  - Verification
  - Follow-Up Ideas

- Codex already writes JSONL rollout artifacts under:
  - `/Users/chaseungjae/.codex/sessions/`
- Codex also has oh-my-codex native hook support for:
  - `SessionStart`
  - `PreToolUse`
  - `PostToolUse`
  - `UserPromptSubmit`
  - `PreCompact`
  - `PostCompact`
  - `Stop`
- The current Codex config has a notification hook chain but no visible
  `~/.codex/hooks.json` file in the checked location, so Codex hook wiring
  should be added carefully and preserved alongside existing oh-my-codex
  managed behavior.

- Claude Code has multiple session artifact sources:
  - `/Users/chaseungjae/.claude/projects/**/*.jsonl`
  - `/Users/chaseungjae/.claude/transcripts/*.jsonl`
  - `/Users/chaseungjae/.claude/sessions/*.json`
- Installed Claude plugins show concrete hook examples for:
  - `SessionStart`
  - `SessionEnd`
  - `Stop`
  - `PreToolUse`
  - `PostToolUse`
  - `UserPromptSubmit`
- Claude hook wiring can likely be implemented as a small plugin-style hook
  bundle or settings-level hook, but the collector should still rely on a
  fallback sweep because plugin availability can vary by host/session.

- Hermes has first-class plugin lifecycle hooks:
  - `on_session_start`
  - `on_session_end`
  - `on_session_finalize`
  - `on_session_reset`
  - `pre_llm_call`
  - `post_llm_call`
  - tool-call hooks
- Hermes user plugins are discovered from:
  - `/Users/chaseungjae/.hermes/plugins/`
- Hermes bundled plugins are opt-in through config allowlists, and the current
  user config does not have a top-level `plugins:` allowlist section yet.
- Hermes also has shell hooks configured at `hooks: {}` in
  `/Users/chaseungjae/.hermes/config.yaml`.
- Hermes cron supports no-agent script jobs under `/Users/chaseungjae/.hermes/scripts/`,
  which is a good fit for a fallback collector that should not spend model calls.
- Hermes runtime sources available for harvesting include:
  - `/Users/chaseungjae/.hermes/sessions/`
  - `/Users/chaseungjae/.hermes/logs/`
  - `/Users/chaseungjae/.hermes/cron/jobs.json`

## What We Did Not Change

- Did not modify Hermes core files such as `run_agent.py`, `cli.py`, or
  `model_tools.py`.
- Did not install a Hermes plugin.
- Did not create or enable a Hermes cron job.
- Did not modify Codex hook configuration.
- Did not modify Claude Code hook configuration.
- Did not touch GBrain setup.
- Did not print or copy secret values from local config files into this log.

## Verification

- Read existing session-log structure and task logs under:

```text
/Users/chaseungjae/.hermes/hermes-agent/docs/session-logs/
```

- Confirmed Hermes AGENTS guidance before documenting inside the Hermes agent
  tree:

```text
/Users/chaseungjae/.hermes/hermes-agent/AGENTS.md
```

- Inspected local config and artifact surfaces without mutating them:

```text
/Users/chaseungjae/.codex/config.toml
/Users/chaseungjae/.claude/settings.json
/Users/chaseungjae/.claude/settings.local.json
/Users/chaseungjae/.hermes/config.yaml
/Users/chaseungjae/.hermes/cron/jobs.json
```

- Confirmed recent source artifacts exist for all three agents:

```text
/Users/chaseungjae/.codex/sessions/
/Users/chaseungjae/.claude/projects/
/Users/chaseungjae/.claude/transcripts/
/Users/chaseungjae/.hermes/sessions/
/Users/chaseungjae/.hermes/logs/
```

- Confirmed Hermes plugin lifecycle support in:

```text
/Users/chaseungjae/.hermes/hermes-agent/hermes_cli/plugins.py
/Users/chaseungjae/.hermes/hermes-agent/run_agent.py
```

- Confirmed oh-my-codex native hook event support in:

```text
/Users/chaseungjae/.nvm/versions/node/v22.22.0/lib/node_modules/oh-my-codex/dist/config/codex-hooks.js
```

## Follow-Up Ideas

- Implement a shared collector script at:

```text
/Users/chaseungjae/.hermes/scripts/session_log_collector.py
```

- Have the collector support:
  - `--source codex|claude-code|hermes|all`
  - `--trigger hook|cron|manual|precompact|session-end`
  - `--input <path>`
  - `--dry-run`
  - checksum-based deduplication

- Write normalized logs into a future subdirectory such as:

```text
docs/session-logs/agents/
  codex/
  claude-code/
  hermes/
```

- Add a concise `session-log-recorder` skill in both:

```text
/Users/chaseungjae/.codex/skills/session-log-recorder/SKILL.md
/Users/chaseungjae/.hermes/skills/session-log-recorder/SKILL.md
```

- Add hook wiring in the safest order:
  - Hermes plugin hook for `on_session_end`.
  - Claude Code `SessionEnd` and `Stop` hooks.
  - Codex `PreCompact`, `PostCompact`, and `Stop` hooks, preserving existing
    oh-my-codex hook ownership.

- Add a no-agent Hermes cron fallback that runs the collector every 15-30
  minutes and only emits output on errors or newly captured logs.

- Add tests around:
  - JSONL discovery.
  - malformed/corrupt JSONL lines.
  - checksum/idempotency behavior.
  - Markdown rendering.
  - path redaction and secret redaction.
  - cron dry-run/no-agent behavior.
