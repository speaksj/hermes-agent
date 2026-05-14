# 2026-05-13-18:28 - Discord Department Lanes And Hermes Channel Wiring

## Scope

Set up Hermes-aware Discord department lanes so department work can be routed
through dedicated channels instead of a single general chat.

Historical note: this log records the first direct-channel department-lane
setup. The later `#dept-eng` engineering lane intentionally differs: it uses
auto-created Discord threads plus `discord.channel_kanban_bindings` so each
engineering request has a stable thread-backed kanban ticket.

Superseded note: on 2026-05-14, `#dept-pr` reproduced the loose-reply problem.
Hermes now treats `#general` and all trusted department lanes as strict-thread
channels via `discord.strict_thread_channels`; this historical direct-channel
setup should not be copied for new department lanes.

## What Changed

- Confirmed the existing `dept-doug` channel and used it as the pattern.
- Added private Discord department channels in `sj_agents_server`:
  - `dept-speak-departure`
  - `dept-keith`
  - `dept-pr`
  - `dept-real-estate`
  - `dept-uplevel-speak`
- Updated `/Users/chaseungjae/.hermes/config.yaml` so all six department channel
  IDs are in `discord.free_response_channels`.
- Added department-aware `channel_prompts` for each department channel.
- Updated `/Users/chaseungjae/.hermes/.env` channel allowlists so Hermes intake
  did not reject department messages before processing.
- At the time, added the department channels to `DISCORD_NO_THREAD_CHANNELS`
  so normal department messages got direct in-channel responses instead of
  hidden auto-thread replies. This was later superseded by the strict-thread
  contract above.
- Restarted the `ai.hermes.gateway` launchd service after config/env changes.

## What We Learned

- Hermes Discord intake has two layers that both matter:
  - YAML config for free-response channels and prompts.
  - Environment allowlists that can silently block messages earlier in the path.
- The channel prompt injection works cleanly for department framing when mapped
  by Discord channel ID.
- At the time, routine department lanes were treated as direct channels rather
  than per-message threads for office-hours interactions. This is no longer the
  current guidance for trusted department channels.

## What We Did Not Change

- Did not modify Hermes source code.
- Did not change broad Discord permissions beyond mirroring the department
  channel pattern.
- Did not modify GBrain setup; GBrain remained best-effort.

## Verification

- Hermes config was validated through Hermes' own loader.
- Gateway was restarted with launchd.
- A `dept-keith` smoke test received a direct Hermes response in-channel after
  the whitelist/no-thread fix.
- Gateway logs confirmed inbound handling and response on the Keith channel.

## Follow-Up Ideas

- Add a small department-channel health check script that posts a harmless probe
  and verifies Hermes sees the correct channel prompt.
- Keep the config/env allowlist relationship documented; it is easy to update
  one and forget the other.
- Add department-specific `hermes kanban notify-subscribe` recipes once task
  boards are stable.
- For engineering-style channels that require durable ticket sync, prefer
  thread-backed handling and `discord.channel_kanban_bindings` instead of
  adding the channel to `DISCORD_NO_THREAD_CHANNELS`.
- For trusted department channels generally, prefer
  `discord.strict_thread_channels` so stale no-thread drift cannot create loose
  channel replies.
