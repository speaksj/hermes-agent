# Ticket A: Engineering Department + Discord Agent Spec & Implementation Notes

Date: 2026-05-14
Status: MVP implemented; amended with thread-backed kanban sync for `#dept-eng`
Owner: smartwater_goldfish

## Summary

The Engineering Department is a dedicated Hermes operating mode for making
safe, reviewable code changes to Hermes Agent and other allowlisted local Git
workspaces from Discord. It is not a new privileged daemon. It is a thin
policy, routing, prompt, and ticket-sync layer over the existing Hermes gateway,
Discord adapter, skill auto-loading, kanban store, and Hermes Codex Gateway.

The MVP uses existing primitives:

- Discord channel or forum post receives an authorized message.
- Discord adapter resolves `channel_skill_bindings` and `channel_prompts`.
- For `#dept-eng`, the adapter auto-creates a Discord thread for top-level
  requests and the gateway maps that thread to a kanban ticket through
  `discord.channel_kanban_bindings`.
- Gateway auto-loads the `engineering-department` skill at new session start.
- The agent uses the registered `codex-gateway` MCP tools for `read_only` or
  `workspace_write` Codex tasks.
- The Codex Gateway enforces allowlisted workspaces, git cleanliness, sandbox
  mode, approval policy, audit logging, and task ownership.

## Architecture

```text
Discord engineering channel
  -> gateway.platforms.discord.DiscordAdapter
  -> MessageEvent(auto_skill=["engineering-department"], channel_prompt=...)
  -> gateway.run.GatewayRunner
  -> Hermes kanban ticket mapped by Discord thread/message source
  -> AIAgent with channel context and enabled toolsets
  -> MCP server: codex-gateway
  -> hermes_cli.codex_gateway.TaskRunner
  -> codex app-server or codex exec
  -> allowlisted Git workspace
  -> SQLite task state, JSONL audit/events, task artifacts
```

## Responsibilities

The Engineering Department owns:

- Intake: convert Discord requests into explicit acceptance criteria.
- Triage: classify work as `read_only`, `workspace_write`, follow-up, or blocked.
- Planning: produce a short plan before edits and identify touched files.
- Execution: dispatch bounded Codex Gateway tasks or make direct Hermes edits
  only inside the current workspace guardrails.
- Review: run focused tests, inspect diffs, and report residual risk.
- Handoff: keep implementation notes in docs or session logs so future Hermes
  updates are easier to review.

It does not own:

- Raw Discord bot API calls from this repository.
- Bypassing Codex, Hermes, shell, or OS safety approvals.
- Privileged host administration, force pushes, credential edits, or arbitrary
  changes outside allowlisted workspaces.

## Codex Gateway Interface

The Engineering Department should prefer the existing MCP tools:

- `codex_health`
- `codex_capabilities`
- `codex_task_start`
- `codex_task_status`
- `codex_task_events`
- `codex_task_list`
- `codex_task_cancel`
- `codex_approval_list`
- `codex_approval_respond`

Default task selection:

- Use `read_only` for inventory, review, diagnosis, and planning.
- Use `workspace_write` only after the workspace is allowlisted, clean, and the
  request includes a concrete change target.
- Keep prompts bounded: target workspace, intent, constraints, files likely in
  scope, verification command, and expected summary.
- Prefer small commits per ticket or sub-ticket. Ticket A and Ticket B remain
  separate efforts even when one operator turn handles both.

The current Codex Gateway policy already provides the required core controls:

```yaml
policy:
  allowed_workspaces:
    - /Users/chaseungjae/.hermes/hermes-agent
    - /Users/chaseungjae/vibed-projects
  allow_workspace_write: true
  allow_dirty_worktree: false
  require_git_workspace: true
```

## Discord Wiring

No new Discord API calls are required for the MVP. Use the existing Discord
gateway channel binding surface:

```yaml
discord:
  allowed_channels:
    - "ENGINEERING_CHANNEL_ID"
  free_response_channels:
    - "ENGINEERING_CHANNEL_ID"
  strict_thread_channels:
    - "ENGINEERING_CHANNEL_ID"
  channel_skill_bindings:
    - id: "ENGINEERING_CHANNEL_ID"
      skills:
        - engineering-department
  channel_kanban_bindings:
    - id: "ENGINEERING_CHANNEL_ID"
      board: default
      tenant: dept-eng
      required: true
      track_status: true
  channel_prompts:
    "ENGINEERING_CHANNEL_ID": |
      You are the Hermes Agent Engineering Department. Treat requests here as
      software engineering work on allowlisted local Git workspaces. Prefer the
      codex-gateway MCP tools for delegated Codex tasks. Keep work split into
      small reviewable commits and report tests plus residual risk.
```

For Discord forum channels, bind the parent forum ID so posts inherit the skill.
For a one-off thread override, bind the thread ID directly.
Do not put engineering channels that need durable ticket tracking in
`DISCORD_NO_THREAD_CHANNELS`; put them in `discord.strict_thread_channels` so
they need thread-backed replies and one request maps cleanly to one kanban
ticket even if no-thread or global auto-thread settings drift.

## Permission Model

Allowed in `workspace_write` mode:

- Read and edit files under an allowlisted Git workspace.
- Run project-local tests, linters, type checks, and build commands.
- Create local commits when the operator asked for implementation work.
- Write docs, plans, skill files, tests, and non-secret config templates.
- Use Codex app-server or `codex exec` with `workspace-write` sandbox and
  `on-request` approval policy.

Blocked by policy or department rules:

- `danger-full-access` sandbox.
- `approval_policy=never`.
- Workspaces outside `policy.allowed_workspaces`.
- Dirty worktrees when `allow_dirty_worktree: false`.
- Editing `.env`, API keys, OAuth tokens, keychains, or secrets unless the
  human explicitly asks and the existing Hermes approval flow allows it.
- Force-pushing, deleting branches, resetting worktrees, or destructive shell
  commands without explicit approval.
- `sudo`, launch daemon changes, system preference changes, payment or bank
  operations, and broad host administration.
- Binding raw Codex app-server to the network.
- Posting externally visible Discord messages beyond normal Hermes replies.

## Monitoring And Observability

Primary evidence surfaces:

- Hermes gateway runtime logs: `~/.hermes/logs/gateway.log`.
- Hermes errors: `~/.hermes/logs/errors.log`.
- Codex Gateway config and state: `~/.hermes-codex-gateway/config.yaml`,
  `~/.hermes-codex-gateway/db/gateway.sqlite3`.
- Codex Gateway audit/events: `~/.hermes-codex-gateway/logs/*.jsonl`.
- Per-task artifacts: `~/.hermes-codex-gateway/artifacts/<task_id>/`.
- Operator notes: `docs/plans/` and `docs/session-logs/`.
- Discord progress bubbles and final summaries.

Minimum final report for each Engineering Department task:

- Workspace and mode used.
- Files changed.
- Tests or validation run.
- Commit hash if a commit was created.
- Blockers, residual risk, and follow-up work.

## Internal Review Notes

Office-hours synthesis:

- Target user: a local Hermes operator who wants to ask for engineering work
  from Discord without handing the whole host to an unconstrained bot.
- Status quo: Hermes can already run in Discord and Codex Gateway can already
  run local Codex tasks, but the operator needs a named channel contract.
- Narrowest useful wedge: one Discord channel auto-loads one skill and points
  at the existing Codex Gateway policy.

CEO review:

- Business value: makes Hermes self-hosted development usable from the same
  messaging surface where the user already manages agent work.
- Scope choice: hold scope. The right MVP is routing and policy, not a new
  orchestrator or Discord bot implementation.
- Main risk: users may interpret "generous permissions" as bypassing guardrails.
  The spec therefore states generous means `workspace_write` inside explicit
  allowlists, not host-wide control.

Engineering review:

- Existing leverage: `channel_skill_bindings`, `channel_prompts`, gateway
  approval handling, MCP discovery, Codex Gateway policy, audit logs.
- Feasibility: no core loop changes are required.
- Safety: keep all write ability downstream of Codex Gateway and Hermes
  approvals. Add docs and tests around the already-supported Discord binding.

Design review:

- UI surface is the Discord channel contract. The important design properties
  are predictable naming, visible boundaries, progress feedback, and final
  summaries that are easy to scan.
- Avoid a second chat interface. The channel is an operator console, not a new
  dashboard.

## MVP Implementation Notes

Implemented in this change:

- Added bundled skill: `skills/software-development/engineering-department/SKILL.md`.
- Added `discord.channel_skill_bindings` to default config for discoverability.
- Documented Discord channel skill bindings in the Discord messaging guide.
- Added a config bridge test for Discord `channel_skill_bindings`.
- Later `#dept-eng` follow-up: added `discord.channel_kanban_bindings`,
  thread-backed replies, source idempotency, comments, terminal notifications,
  and running/done/blocked ticket status sync.

Not implemented in this change:

- No new Discord bot commands.
- No raw Discord API integration.
- No new Codex Gateway privilege mode.
- No automated PR creation or deployment workflow.

## Verification

Targeted verification:

```bash
scripts/run_tests.sh tests/gateway/test_discord_channel_skills.py -q
```

Manual smoke prompt for Discord:

```text
In the engineering channel, ask: Use the codex-gateway MCP tool to start a
read_only Codex task in /Users/chaseungjae/.hermes/hermes-agent. Read
pyproject.toml and report only the project name and version.
```

Manual write smoke prompt:

```text
In the engineering channel, ask: Use codex-gateway workspace_write mode in
/Users/chaseungjae/.hermes/hermes-agent to make one safe docs-only change, run
the focused test, and summarize the diff.
```
