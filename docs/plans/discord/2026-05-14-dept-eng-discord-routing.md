# Dept Eng Discord Routing Spec

Date: 2026-05-14
Status: Amended and verified
Owner: Hermes Agent

## Problem

Originally, messages sent to Discord `#dept-eng` were not being handled by
Hermes Agent, while the existing department channels were handled without
requiring a bot mention. A follow-up bug then made `#dept-eng` answer in loose
channel messages instead of the parent request thread.

The discovered channel identity is:

- Guild: `sj_agents_server`
- Channel: `#dept-eng`
- Channel ID: `1504325971132813312`

## Original Observed Behavior

Before this fix, the live runtime config had a dedicated set of department
channels wired in three places:

- `~/.hermes/config.yaml` `discord.free_response_channels`
- `~/.hermes/config.yaml` `discord.channel_prompts`
- `~/.hermes/.env` `DISCORD_ALLOWED_CHANNELS` and
  `DISCORD_NO_THREAD_CHANNELS`

The six existing department channels were present in those runtime gates, but
`#dept-eng` was absent. Because `DISCORD_ALLOWED_CHANNELS` was set, Discord
messages in `#dept-eng` were ignored before the normal handler could emit a
`MessageEvent`. Because `discord.require_mention` was also true, unmentioned
messages still needed `#dept-eng` in `free_response_channels` once the
allowlist was fixed.

After the first routing fix, `#dept-eng` began answering requests but inherited
the historical direct-channel `DISCORD_NO_THREAD_CHANNELS` department-lane
pattern. That made Hermes post loose messages in `#dept-eng` instead of
answering inside a per-request parent thread, and it prevented a stable
one-thread to one-kanban-ticket mapping.

## Root Cause

The original non-responsiveness was configuration drift, not a missing Discord
adapter feature. The follow-up loose-message bug was an incorrect runtime
channel-mode choice for engineering work: `#dept-eng` needed strict
thread-backed handling, not the historical direct-channel no-thread behavior
previously used by department lanes.

The Hermes Discord adapter already supports all primitives needed by
`#dept-eng`:

- channel allowlists and ignored-channel deny lists
- free-response mention bypass
- auto-threaded replies with a per-channel no-thread opt-out
- per-channel prompts
- per-channel skill bindings with parent thread fallback
- per-channel kanban bindings with parent thread fallback

The engineering department skill also already exists at
`skills/software-development/engineering-department/SKILL.md`. The live
`#dept-eng` channel was created after the other department lanes and initially
missed the allowlist, free-response, prompt, and skill binding entries. It then
needed a separate engineering-specific correction: remove it from
`DISCORD_NO_THREAD_CHANNELS`, add it to strict-thread channels, and bind it to
kanban ticket sync.

## Target Behavior

`#dept-eng` should work like a trusted engineering department channel, with one
additional durability requirement: Discord conversation threads and kanban
tickets must stay mapped.

- Top-level messages in `#dept-eng` are accepted without a bot mention.
- Hermes auto-creates a Discord thread for each accepted top-level request and
  replies inside that thread.
- The session receives an engineering-specific channel prompt on every turn.
- New sessions auto-load the `engineering-department` skill.
- The gateway creates or reuses one kanban ticket per Discord thread/message
  before starting agentic work.
- The ticket receives user/assistant comments, terminal notification
  subscriptions, and running/done/blocked status updates for the gateway turn.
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
  strict_thread_channels:
    - "1504325971132813312"
  channel_kanban_bindings:
    - id: "1504325971132813312"
      board: default
      tenant: dept-eng
      required: true
      track_status: true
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
DISCORD_STRICT_THREAD_CHANNELS=...,1504325971132813312
# Do not include #dept-eng in DISCORD_NO_THREAD_CHANNELS.
```

## Acceptance Criteria

1. A message in `#dept-eng` without a bot mention passes the Discord adapter
   mention gate when the channel is configured as free-response.
2. A message in `#dept-eng` is not rejected by `DISCORD_ALLOWED_CHANNELS`.
3. Top-level `#dept-eng` messages auto-create Discord threads when
   `DISCORD_AUTO_THREAD=true` and the channel is absent from
   `DISCORD_NO_THREAD_CHANNELS`.
4. A dispatched `MessageEvent` for `#dept-eng` includes:
   - `auto_skill == ["engineering-department"]`
   - a non-empty engineering channel prompt
   - `source.parent_chat_id == "1504325971132813312"`
   - `source.chat_type == "thread"` for thread-backed handling
5. Thread or forum child messages inherit engineering skill and prompt from a
   parent binding when applicable.
6. A configured `channel_kanban_bindings` entry causes the gateway to:
   - create/reuse a ticket by source idempotency key
   - mirror the user request and assistant response as comments
   - subscribe the Discord thread to terminal task events
   - mark the mapped run running before work and done/blocked after work
7. Documentation explains the complete channel wiring surface and corrects any
   stale statement that free-response channels automatically bypass threading.
8. Focused tests for this path pass.
9. Coverage for the new routing coverage surface is at least 80%.
10. The runtime config is updated and Hermes Agent is relaunched.

## Test Plan

Add focused gateway tests that cover the full engineering channel contract:

- config bridging preserves `free_response_channels`, `channel_skill_bindings`,
  and string-normalized `channel_prompts`
- unmentioned `#dept-eng` messages are accepted when the channel is
  free-response
- `DISCORD_STRICT_THREAD_CHANNELS` forces `#dept-eng` to auto-create a Discord
  thread even if no-thread or auto-thread settings drift
- the resulting event has engineering skill and prompt metadata
- parent-channel inheritance works for child thread dispatch
- kanban sync creates/reuses the mapped ticket, comments, subscription, and
  status lifecycle

Run:

```bash
env -u DISCORD_ALLOWED_CHANNELS -u DISCORD_NO_THREAD_CHANNELS \
  -u DISCORD_STRICT_THREAD_CHANNELS \
  scripts/run_tests.sh \
  tests/gateway/test_discord_engineering_channel.py \
  tests/gateway/test_discord_channel_skills.py \
  tests/gateway/test_discord_channel_prompts.py \
  tests/gateway/test_discord_free_response.py \
  tests/gateway/test_discord_channel_controls.py \
  tests/gateway/test_discord_reply_mode.py \
  tests/gateway/test_kanban_notifier.py \
  -q
```

Run coverage for the focused Discord routing surface:

```bash
env -u DISCORD_ALLOWED_CHANNELS -u DISCORD_NO_THREAD_CHANNELS \
  -u DISCORD_STRICT_THREAD_CHANNELS \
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
- Keep `DISCORD_NO_THREAD_CHANNELS` out of the engineering channel and include
  it in `DISCORD_STRICT_THREAD_CHANNELS`. Free response controls mention
  admission, while strict threading controls the response surface and gives
  each engineering ticket a stable Discord thread.
- Cover the negative cases in tests: allowed-channel drift and free-response
  drift must each fail closed.

## Rollout

1. Update repo docs and tests.
2. Update live `~/.hermes/config.yaml` with the `#dept-eng` free-response,
   prompt, skill binding, and kanban binding entries.
3. Update live `~/.hermes/.env` with the `#dept-eng` allowed-channel and
   strict-thread entries, and remove it from `DISCORD_NO_THREAD_CHANNELS`.
4. Run focused tests and coverage.
5. Relaunch Hermes Agent.
6. Commit and push the repo changes.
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
- Added `discord.channel_kanban_bindings`, gateway source-to-ticket
  idempotency, comments, subscriptions, and running/done/blocked status sync
  for configured channels.

Live runtime changes:

- Added `1504325971132813312` to
  `~/.hermes/config.yaml` `discord.free_response_channels`.
- Added a `channel_skill_bindings` entry that auto-loads
  `engineering-department` for `1504325971132813312`.
- Added an ENG channel prompt for `1504325971132813312`.
- Added a `channel_kanban_bindings` entry for `1504325971132813312`.
- Added `1504325971132813312` to `.env` `DISCORD_ALLOWED_CHANNELS`.
- Removed `1504325971132813312` from `.env` `DISCORD_NO_THREAD_CHANNELS`.
- Later hardening added `1504325971132813312` to
  `DISCORD_STRICT_THREAD_CHANNELS` so stale no-thread drift cannot force loose
  channel replies again.

Verification:

```bash
env -u DISCORD_ALLOWED_CHANNELS -u DISCORD_NO_THREAD_CHANNELS \
  -u DISCORD_STRICT_THREAD_CHANNELS \
  scripts/run_tests.sh \
  tests/gateway/test_discord_engineering_channel.py \
  tests/gateway/test_discord_channel_skills.py \
  tests/gateway/test_discord_channel_prompts.py \
  tests/gateway/test_discord_free_response.py \
  tests/gateway/test_discord_channel_controls.py \
  tests/gateway/test_discord_reply_mode.py \
  tests/gateway/test_kanban_notifier.py \
  -q
# 99 passed

env -u DISCORD_ALLOWED_CHANNELS -u DISCORD_NO_THREAD_CHANNELS \
  -u DISCORD_STRICT_THREAD_CHANNELS \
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
- `discord.channel_kanban_bindings`
- `discord.channel_prompts`
- `DISCORD_ALLOWED_CHANNELS`

Then relaunch Hermes Agent.
