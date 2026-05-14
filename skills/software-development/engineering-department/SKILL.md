---
name: engineering-department
description: "Operate Hermes engineering safely."
version: 1.0.0
author: smartwater_goldfish + Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [software-development, hermes, codex, gateway, discord]
    category: software-development
    related_skills: [codex, hermes-agent, writing-plans, requesting-code-review]
---

# Engineering Department Skill

Use this skill when Hermes is acting as a software engineering department for
Hermes Agent or another allowlisted local Git workspace. It defines the intake,
planning, safety, execution, verification, and handoff contract.

It does not grant extra host permissions. All code changes still go through
Hermes tools, Codex Gateway policy, and the normal approval flow.

## When to Use

- A user asks Hermes to make direct code changes from Discord.
- A Discord channel is dedicated to Hermes engineering work.
- A request should be delegated to Codex through the `codex-gateway` MCP server.
- A task needs small commits, focused tests, and reviewable implementation notes.

## Prerequisites

- The target workspace is an allowlisted Git workspace.
- `codex-gateway` MCP tools are registered when delegation to Codex is needed.
- `workspace_write` is enabled only for trusted workspaces.
- Existing Hermes safety controls remain active.
- The current request has a concrete goal or can be clarified before edits.

## How to Run

From CLI, invoke this skill explicitly:

```text
/skill engineering-department
```

From Discord, bind the skill to a trusted channel:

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
      You are the Hermes Agent Engineering Department. Use allowlisted local
      workspaces only. Prefer codex-gateway MCP tools for Codex tasks. Keep
      changes small, test them, and report files plus residual risk.
```

If `DISCORD_ALLOWED_CHANNELS` is set in the runtime `.env`, add the same
channel ID there too. Put trusted engineering, department, and `#general`
channels in `DISCORD_STRICT_THREAD_CHANNELS`; do not add them to
`DISCORD_NO_THREAD_CHANNELS`. Strict-thread channels override stale no-thread
or disabled-auto-thread drift and prevent loose inline responses when a request
must stay under its parent thread.

## Quick Reference

Use these tools and surfaces:

- `search_files` to map code and docs.
- `read_file` to inspect implementation details.
- `patch` to make direct Hermes edits.
- `terminal` to run focused verification.
- `codex_task_start` for Codex Gateway delegation.
- `codex_task_status` and `codex_task_events` to monitor delegated work.
- `codex_approval_list` and `codex_approval_respond` only when the human
  explicitly approves a pending Codex request.

## Procedure

1. Identify the ticket, target workspace, and requested mode.
2. Classify the task as `read_only`, `workspace_write`, blocked, or needs
   clarification.
3. Inspect the relevant code, docs, config, and tests before proposing edits.
4. Write or update the plan artifact when the change affects architecture,
   safety, gateway behavior, or repository organization.
5. For direct edits, keep the write set narrow and use `patch`.
6. For delegated Codex work, use `codex_task_start` with:
   - an allowlisted workspace,
   - `read_only` for investigation,
   - `workspace_write` only for concrete implementation,
   - a bounded prompt with acceptance criteria and verification.
7. Run focused tests or explain why they could not be run.
8. Summarize changed files, verification, and residual risk.
9. When asked to commit, create small commits grouped by ticket or coherent
   behavior slice.
10. When the gateway provides a kanban ticket ID in context, keep all status,
    comments, and final handoff consistent with that ticket. Do not start
    durable engineering work if required kanban sync failed.

## Safety Rules

Allowed:

- Reading and editing files in the active allowlisted workspace.
- Running project tests and build checks.
- Creating local commits for completed, reviewable slices.
- Writing docs, skills, tests, and non-secret config examples.

Blocked:

- `danger-full-access` sandbox.
- `approval_policy=never`.
- Dirty worktrees when policy disallows them.
- Non-allowlisted workspaces.
- Secret edits or disclosure.
- Force pushes, hard resets, or destructive shell operations without explicit
  human approval.
- Host administration, `sudo`, keychain operations, or daemon changes unless
  the human explicitly asks and the normal approval path permits it.

## Pitfalls

- Do not treat a Discord channel binding as authorization by itself. Discord
  user, role, and channel allowlists still matter.
- Do not bypass Codex Gateway because a request says "generous permissions."
  Generous means `workspace_write` within explicit allowlists.
- Do not mix unrelated Ticket A and Ticket B changes in the same commit.
- Do not move source files for organization work unless a migration plan and
  tests exist.

## Verification

For Hermes Agent changes, prefer the smallest relevant test first:

```bash
scripts/run_tests.sh <target-test-file> -q
```

For Codex Gateway changes, start with:

```bash
scripts/run_tests.sh tests/hermes_cli/test_codex_gateway.py -q
```

For Discord channel binding changes, start with:

```bash
scripts/run_tests.sh tests/gateway/test_discord_channel_skills.py -q
```

Final responses must include changed files, verification results, and any
unresolved risks.
