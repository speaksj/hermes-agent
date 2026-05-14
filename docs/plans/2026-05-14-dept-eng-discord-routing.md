# Dept Eng Discord Routing Spec

Date: 2026-05-14
Status: Implemented and verified
Owner: Hermes Agent

## Problem

Messages sent to Discord `#dept-eng` are not being handled by Hermes Agent,
while the existing department channels are handled without requiring a bot
mention.

The discovered channel identity is:

- Guild: `sj_agents_server`
- Channel: `#dept-eng`
- Channel ID: `1504325971132813312`

## Current Behavior

The live runtime config has a dedicated set of department channels wired in
three places:

- `~/.hermes/config.yaml` `discord.free_response_channels`
- `~/.hermes/config.yaml` `discord.channel_prompts`
- `~/.hermes/.env` `DISCORD_ALLOWED_CHANNELS` and
  `DISCORD_NO_THREAD_CHANNELS`

The six existing department channels are present in those runtime gates, but
`#dept-eng` is absent. Because `DISCORD_ALLOWED_CHANNELS` is set, Discord
messages in `#dept-eng` are ignored before the normal handler can emit a
`MessageEvent`. Because `discord.require_mention` is also true, unmentioned
messages would still need `#dept-eng` in `free_response_channels` even if the
allowlist were fixed.

## Root Cause

This is configuration drift, not a missing Discord adapter feature.

The Hermes Discord adapter already supports all primitives needed by
`#dept-eng`:

- channel allowlists and ignored-channel deny lists
- free-response mention bypass
- no-thread direct channel replies
- per-channel prompts
- per-channel skill bindings with parent thread fallback

The engineering department skill also already exists at
`skills/software-development/engineering-department/SKILL.md`. The live
`#dept-eng` channel was created after the other department lanes and never
received the same allowlist, free-response, no-thread, prompt, and skill
binding entries.

## Target Behavior

`#dept-eng` should work like the other trusted department channels, with one
additional engineering-specific routing behavior:

- Top-level messages in `#dept-eng` are accepted without a bot mention.
- Hermes replies directly in `#dept-eng` rather than creating a per-message
  thread.
- The session receives an engineering-specific channel prompt on every turn.
- New sessions auto-load the `engineering-department` skill.
- Existing Discord safety controls remain active:
  - allowed users and roles still apply
  - ignored channels still win
  - allowed channel gates still apply
  - Codex Gateway workspace allowlists and approvals still govern code writes

## Design

Use the existing Discord routing surface. Do not add core Discord-specific
logic for this channel.

Runtime config shape:

```yaml
discord:
  free_response_channels:
    - "1504325971132813312"
  channel_skill_bindings:
    - id: "1504325971132813312"
      skills:
        - engineering-department
  channel_prompts:
    "1504325971132813312": |
      Department context: ENG (eng).

      Treat this Discord channel as the Hermes Agent Engineering Department.
      Use it for software engineering intake, diagnosis, planning, code edits,
      tests, documentation, commits, and handoffs for Hermes Agent or other
      allowlisted local Git workspaces.

      Prefer gstack investigation, planning, review, and documentation skills
      when the work affects architecture, safety, gateway behavior, or durable
      repo contracts.

      Use GBrain durable memory under entity dept/eng when memory tools are
      available. Inspect relevant Obsidian/GBrain context before durable
      recommendations when available.

      Keep decisions, changes, tests, and residual risk scoped to ENG unless
      the user explicitly asks for cross-department synthesis.
```

Runtime env additions:

```bash
DISCORD_ALLOWED_CHANNELS=...,1504325971132813312
DISCORD_NO_THREAD_CHANNELS=...,1504325971132813312
```

## Acceptance Criteria

1. A message in `#dept-eng` without a bot mention passes the Discord adapter
   mention gate when the channel is configured as free-response.
2. A message in `#dept-eng` is not rejected by `DISCORD_ALLOWED_CHANNELS`.
3. Top-level `#dept-eng` messages do not auto-create threads when
   `DISCORD_NO_THREAD_CHANNELS` includes the channel.
4. A dispatched `MessageEvent` for `#dept-eng` includes:
   - `auto_skill == ["engineering-department"]`
   - a non-empty engineering channel prompt
   - `source.chat_id == "1504325971132813312"`
   - `source.chat_type == "group"` for direct in-channel handling
5. Thread or forum child messages inherit engineering skill and prompt from a
   parent binding when applicable.
6. Documentation explains the complete channel wiring surface and corrects any
   stale statement that free-response channels automatically bypass threading.
7. Focused tests for this path pass.
8. Coverage for the new routing coverage surface is at least 80%.
9. The runtime config is updated and Hermes Agent is relaunched.

## Test Plan

Add focused gateway tests that cover the full engineering channel contract:

- config bridging preserves `free_response_channels`, `channel_skill_bindings`,
  and string-normalized `channel_prompts`
- unmentioned `#dept-eng` messages are accepted when the channel is
  free-response
- `DISCORD_NO_THREAD_CHANNELS` keeps `#dept-eng` replies direct and prevents
  auto-thread creation
- the resulting event has engineering skill and prompt metadata
- parent-channel inheritance works for child thread dispatch

Run:

```bash
scripts/run_tests.sh \
  tests/gateway/test_discord_engineering_channel.py \
  tests/gateway/test_discord_channel_skills.py \
  tests/gateway/test_discord_channel_prompts.py \
  tests/gateway/test_discord_free_response.py \
  -q
```

Run coverage for the focused Discord routing surface:

```bash
venv/bin/python -m coverage run \
  --source=tests.gateway.test_discord_engineering_channel \
  -m pytest -o "addopts=" tests/gateway/test_discord_engineering_channel.py
venv/bin/python -m coverage report --fail-under=80
```

## Spec Review Notes

Engineering review pass:

- Hold scope to existing gateway primitives. This avoids adding a
  one-channel branch inside `gateway.platforms.discord`.
- Treat the runtime env allowlist as a hard gate. Do not auto-expand
  `DISCORD_ALLOWED_CHANNELS` from prompts or skill bindings because that would
  turn descriptive routing config into authorization.
- Keep `DISCORD_NO_THREAD_CHANNELS` explicit. `free_response_channels` controls
  mention admission, not the response surface. Department lanes need both.
- Cover the negative cases in tests: allowed-channel drift and free-response
  drift must each fail closed.

## Rollout

1. Update repo docs and tests.
2. Update live `~/.hermes/config.yaml` with the `#dept-eng` free-response,
   prompt, and skill binding entries.
3. Update live `~/.hermes/.env` with the `#dept-eng` allowed-channel and
   no-thread entries.
4. Run focused tests and coverage.
5. Commit and push the repo changes.
6. Relaunch Hermes Agent.
7. Verify Hermes gateway status and inspect recent logs for startup errors.

## Implementation Notes

Repo changes:

- Added `tests/gateway/test_discord_engineering_channel.py` for the complete
  `#dept-eng` routing contract.
- Tightened Discord free-response and channel-control tests so they do not
  inherit live `DISCORD_ALLOWED_CHANNELS` values from operator config.
- Corrected Discord messaging docs and code comments that implied
  `free_response_channels` automatically disabled auto-threading.
- Updated the `engineering-department` skill and repo agent guidance to list
  the full channel wiring surface.

Live runtime changes:

- Added `1504325971132813312` to
  `~/.hermes/config.yaml` `discord.free_response_channels`.
- Added a `channel_skill_bindings` entry that auto-loads
  `engineering-department` for `1504325971132813312`.
- Added an ENG channel prompt for `1504325971132813312`.
- Added `1504325971132813312` to `.env` `DISCORD_ALLOWED_CHANNELS`.
- Added `1504325971132813312` to `.env` `DISCORD_NO_THREAD_CHANNELS`.

Verification:

```bash
env -u DISCORD_ALLOWED_CHANNELS -u DISCORD_NO_THREAD_CHANNELS \
  scripts/run_tests.sh \
  tests/gateway/test_discord_engineering_channel.py \
  tests/gateway/test_discord_channel_skills.py \
  tests/gateway/test_discord_channel_prompts.py \
  tests/gateway/test_discord_free_response.py \
  tests/gateway/test_discord_channel_controls.py \
  -q
# 57 passed

env -u DISCORD_ALLOWED_CHANNELS -u DISCORD_NO_THREAD_CHANNELS \
  venv/bin/python -m coverage run \
  --source=tests.gateway.test_discord_engineering_channel \
  -m pytest -o "addopts=" tests/gateway/test_discord_engineering_channel.py
venv/bin/python -m coverage report --fail-under=80
# 99% coverage
```

## Rollback

Remove `1504325971132813312` from:

- `discord.free_response_channels`
- `discord.channel_skill_bindings`
- `discord.channel_prompts`
- `DISCORD_ALLOWED_CHANNELS`
- `DISCORD_NO_THREAD_CHANNELS`

Then relaunch Hermes Agent.
