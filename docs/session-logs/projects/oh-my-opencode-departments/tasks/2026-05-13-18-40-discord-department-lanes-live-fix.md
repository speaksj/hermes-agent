# 2026-05-13-18:40 - Discord Department Lanes Live Fix

## Scope

Finish and verify the live Hermes Discord wiring for department-aware channels
after the channels existed but Hermes did not react to, or answer, messages in
the new private department lanes.

This was the live follow-up to the initial department channel setup. The goal
was to make routine department office-hours messages work end-to-end in Discord
without requiring an explicit bot mention and without hiding replies in
auto-created per-message threads.

Historical note: this direct-channel behavior was the intended short-term
routine office-hours department-lane behavior at the time. It is not the current
contract for `#dept-eng`, which intentionally stays out of
`DISCORD_NO_THREAD_CHANNELS` so Hermes can answer inside an auto-created parent
thread and keep that thread in sync with one kanban ticket.

Superseded note: on 2026-05-14, `#dept-pr` showed that the direct-channel
pattern was too easy to confuse with the desired threaded department contract.
Hermes now treats `#general` and all trusted department lanes as strict-thread
channels. `DISCORD_NO_THREAD_CHANNELS` should be reserved for explicit utility
channels where loose replies are intentional.

## What Changed

- Confirmed the five new private Discord channels existed in `sj_agents_server`:
  - `dept-speak-departure`: `1504246246259425472`
  - `dept-keith`: `1504246351356100768`
  - `dept-pr`: `1504247008372854947`
  - `dept-real-estate`: `1504247337994682541`
  - `dept-uplevel-speak`: `1504247638688661627`
- Confirmed existing `dept-doug` remained the reference channel:
  - `dept-doug`: `1504226989131825415`
- Verified `/Users/chaseungjae/.hermes/config.yaml` already had:
  - all six department channel IDs under `discord.free_response_channels`
  - department-specific `discord.channel_prompts`
  - `discord.reactions: true`
- Found and fixed the live intake blocker in `/Users/chaseungjae/.hermes/.env`:
  - `DISCORD_ALLOWED_CHANNELS` only allowed `#general`
  - expanded it to include `#general`, `dept-doug`, and all five new
    department channels
- Added all six department channel IDs to:
  - `DISCORD_NO_THREAD_CHANNELS`
- Restarted the launchd gateway service after env changes:
  - `ai.hermes.gateway`
- Appended an operator summary to the project-local session log:
  - `/Users/chaseungjae/Desktop/projects/oh-my-opencode-departments/SESSION-LOG.md`

## What We Learned

- Hermes Discord intake checks environment-level channel allowlists before the
  free-response channel prompt path.
- A channel can be present in `discord.free_response_channels` and
  `discord.channel_prompts` but still be silently ignored if
  `DISCORD_ALLOWED_CHANNELS` excludes it.
- Before the env fix, messages in department channels did not appear as inbound
  gateway events at all.
- After the env allowlist fix, Hermes began processing department messages, but
  `DISCORD_AUTO_THREAD=true` caused first responses to go into auto-created
  threads instead of the department channel.
- At the time, `DISCORD_NO_THREAD_CHANNELS` looked like the right operational
  fit for routine office-hours department lanes because direct channel
  responses kept casual context visible. That direct-channel contract has since
  been superseded for trusted department channels.
- Engineering-style channels with durable work tracking have a different
  contract: leave the channel out of `DISCORD_NO_THREAD_CHANNELS`, bind the
  parent channel through `discord.channel_kanban_bindings`, and let the gateway
  maintain one ticket per Discord thread.
- After the strict-thread hardening, trusted department channels should also be
  listed in `discord.strict_thread_channels` so stale no-thread settings cannot
  force loose channel replies.
- Restarting Hermes while a department request is active can send an interruption
  notice into the active chat:

```text
Gateway shutting down - Your current task will be interrupted
```

- The observed `mcp_obsidian_list_resources` interruption was caused by the
  gateway restart during an active task, not by broken Discord channel wiring.
- GBrain and Obsidian MCP warnings remain visible in gateway error logs, but they
  are separate from the Discord intake and response-path fix.

## What We Did Not Change

- Did not modify Hermes source code.
- Did not broaden Discord permissions beyond the existing private department
  channel pattern.
- Did not change the Discord bot token, user allowlist, or home channel.
- Did not disable `DISCORD_AUTO_THREAD` globally; only department channels were
  added to `DISCORD_NO_THREAD_CHANNELS` in that historical fix. Current trusted
  department-channel handling uses `discord.strict_thread_channels` instead.
- Did not repair GBrain/PGLite or Obsidian MCP keepalive issues.
- Did not expose secret values from `/Users/chaseungjae/.hermes/.env` in this
  log.

## Verification

- Confirmed the gateway service was loaded under launchd:

```text
ai.hermes.gateway
```

- Confirmed Hermes rebuilt its channel directory with the department channels:

```text
/Users/chaseungjae/.hermes/channel_directory.json
```

- Confirmed `DISCORD_ALLOWED_CHANNELS` includes:

```text
1504183414784528396
1504226989131825415
1504246246259425472
1504246351356100768
1504247008372854947
1504247337994682541
1504247638688661627
```

- Confirmed `DISCORD_NO_THREAD_CHANNELS` includes:

```text
1504226989131825415
1504246246259425472
1504246351356100768
1504247008372854947
1504247337994682541
1504247638688661627
```

- Before fixing `DISCORD_ALLOWED_CHANNELS`, department-channel test messages did
  not appear in `gateway.log`.
- After fixing `DISCORD_ALLOWED_CHANNELS`, a `dept-keith` test appeared as an
  inbound gateway message.
- After adding `DISCORD_NO_THREAD_CHANNELS`, a fresh `dept-keith` test was
  handled directly in the channel:

```text
2026-05-13 15:32:40,253 INFO gateway.platforms.discord:
[Discord] Flushing text batch agent:main:discord:group:1504246351356100768:630572613680234537 (62 chars)

2026-05-13 15:32:40,992 INFO gateway.run:
inbound message: platform=discord user=smartwater_goldfish chat=1504246351356100768
msg='Test after no-thread fix: keith direct channel response check.'

2026-05-13 15:32:46,049 INFO gateway.run:
response ready: platform=discord chat=1504246351356100768 time=5.1s api_calls=1 response=105 chars

2026-05-13 15:32:46,056 INFO gateway.platforms.base:
[Discord] Sending response (105 chars) to 1504246351356100768
```

- Discord UI showed:
  - the user message in `#dept-keith`
  - a success reaction on the message
  - a direct in-channel response from Horace Hermes

## Follow-Up Ideas

- Add a small no-agent health check that validates all trusted department
  channel IDs are present in `discord.free_response_channels`,
  `discord.strict_thread_channels`, and `DISCORD_ALLOWED_CHANNELS`.
- Add an optional strict-thread probe for each department lane that checks for:
  - inbound log event
  - success reaction
  - auto-created thread
  - no loose in-channel response
- Add a separate engineering-lane probe that asserts top-level requests create
  a thread, inherit the parent channel skill/prompt, and sync to a kanban ticket.
- Consider making Hermes warn at startup when `discord.free_response_channels`
  contains IDs excluded by `DISCORD_ALLOWED_CHANNELS`.
- Consider moving department-lane configuration into one generated source of
  truth so YAML prompts, env allowlists, and no-thread channels cannot drift.
- Keep GBrain and Obsidian MCP reliability as a separate follow-up; the Discord
  path can work while those tools are degraded, but department prompts currently
  ask Hermes to inspect them when available.
