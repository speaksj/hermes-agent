# Strict Threaded Department Channels

Date: 2026-05-14
Status: Implemented and verified
Owner: Hermes Agent

## Problem

`#dept-pr` reproduced the same response-surface bug that `#dept-eng` had
earlier: Hermes accepted the request, but the response was posted as a loose
message in the channel instead of inside the request thread.

## Root Cause

The live runtime had the department channels in `DISCORD_NO_THREAD_CHANNELS`.
The Discord adapter treated that env var as an unconditional auto-thread
bypass, so any channel in the list got direct in-channel replies even when the
operator expected parent-threaded handling.

This was not a missing Discord API feature. It was a configuration drift class:
a negative no-thread list was allowed to override the desired positive channel
contract for high-signal channels.

## Target Behavior

`#general` and all trusted department channels must use thread-backed handling
for accepted top-level requests:

- `#general`
- `#dept-doug`
- `#dept-speak-departure`
- `#dept-keith`
- `#dept-pr`
- `#dept-real-estate`
- `#dept-uplevel-speak`
- `#dept-eng`

For these channels:

- top-level accepted messages create a Discord thread
- the gateway dispatches the turn with `source.chat_type == "thread"`
- the original channel ID is preserved as `source.parent_chat_id`
- stale `DISCORD_NO_THREAD_CHANNELS` entries do not win
- disabled global auto-threading does not win
- if thread creation fails, Hermes drops the turn instead of producing a loose
  channel response

Existing messages inside Discord threads and DMs keep their existing behavior.
Discord reply messages keep their existing reply-specific behavior.

## Design

Add an explicit positive control:

```yaml
discord:
  strict_thread_channels:
    - "1504183414784528396" # general
    - "1504226989131825415" # dept-doug
    - "1504246246259425472" # dept-speak-departure
    - "1504246351356100768" # dept-keith
    - "1504247008372854947" # dept-pr
    - "1504247337994682541" # dept-real-estate
    - "1504247638688661627" # dept-uplevel-speak
    - "1504325971132813312" # dept-eng
```

The corresponding env var is:

```bash
DISCORD_STRICT_THREAD_CHANNELS=1504183414784528396,...
```

`strict_thread_channels` is intentionally stronger than `no_thread_channels`.
The adapter computes:

- `strict_thread`: the current channel or parent channel is in the strict list
- `skip_thread`: the current channel is in the no-thread list and is not strict
- `should_thread`: global auto-thread is enabled or the channel is strict

## Acceptance Criteria

1. A top-level `#dept-pr` message creates a thread even if `#dept-pr` is present
   in `DISCORD_NO_THREAD_CHANNELS`.
2. All department channels and `#general` create threads under the same stale
   no-thread drift condition.
3. Strict-thread channels still create threads when global auto-threading is
   disabled.
4. Strict-thread channels fail closed if Discord thread creation fails.
5. `gateway/config.py` bridges `discord.strict_thread_channels` into
   `DISCORD_STRICT_THREAD_CHANNELS` and `PlatformConfig.extra`.
6. Docs and skills describe strict-thread channels as the correct contract for
   `#general`, department lanes, and engineering lanes.
7. Live runtime removes department IDs from `DISCORD_NO_THREAD_CHANNELS` and
   adds all strict IDs to `DISCORD_STRICT_THREAD_CHANNELS`.

## Verification

Focused regression suite:

```bash
env -u DISCORD_ALLOWED_CHANNELS -u DISCORD_NO_THREAD_CHANNELS \
  -u DISCORD_STRICT_THREAD_CHANNELS \
  scripts/run_tests.sh \
  tests/gateway/test_discord_channel_controls.py \
  tests/gateway/test_discord_engineering_channel.py \
  tests/gateway/test_discord_free_response.py \
  -q
```

Expected result:

```text
53 passed
```

Broader gateway suite should also include:

```bash
env -u DISCORD_ALLOWED_CHANNELS -u DISCORD_NO_THREAD_CHANNELS \
  -u DISCORD_STRICT_THREAD_CHANNELS \
  scripts/run_tests.sh \
  tests/gateway/test_discord_channel_controls.py \
  tests/gateway/test_discord_engineering_channel.py \
  tests/gateway/test_discord_channel_skills.py \
  tests/gateway/test_discord_channel_prompts.py \
  tests/gateway/test_discord_free_response.py \
  tests/gateway/test_discord_reply_mode.py \
  tests/gateway/test_kanban_notifier.py \
  -q
```

## Rollback

Remove the IDs from `discord.strict_thread_channels` and
`DISCORD_STRICT_THREAD_CHANNELS`, then restart Hermes Gateway. Do not re-add
department channels to `DISCORD_NO_THREAD_CHANNELS` unless loose channel replies
are intentionally desired.
