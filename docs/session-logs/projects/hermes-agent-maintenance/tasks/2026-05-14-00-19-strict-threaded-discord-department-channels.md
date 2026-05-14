# Strict Threaded Discord Department Channels

Date: 2026-05-14
Owner: smartwater_goldfish

## Goal

Fix the `#dept-pr` loose-reply bug and make `#general` plus every trusted
department channel deterministically thread-backed for accepted top-level
Discord requests.

## What Changed

- Added `discord.strict_thread_channels` / `DISCORD_STRICT_THREAD_CHANNELS`.
- Made strict-thread channels override stale no-thread entries and disabled
  global auto-thread settings.
- Made strict-thread failure fail closed: if Discord cannot create the thread,
  Hermes drops the turn instead of posting a loose channel response.
- Updated live runtime config so `#general`, `#dept-doug`,
  `#dept-speak-departure`, `#dept-keith`, `#dept-pr`, `#dept-real-estate`,
  `#dept-uplevel-speak`, and `#dept-eng` are strict-thread channels.
- Cleared live `DISCORD_NO_THREAD_CHANNELS`.
- Updated Discord docs, department skills, engineering specs, and historical
  session logs so direct-channel department guidance is marked superseded.
- Cleaned stale Discord test assumptions around document fallback SSRF mocks,
  slash-command auto-thread reason text, and channel-gate env isolation.

## Verification

Focused strict-thread regression set:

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

Result: `111 passed`.

Full Discord and kanban gateway surface:

```bash
env -u DISCORD_ALLOWED_CHANNELS -u DISCORD_NO_THREAD_CHANNELS \
  -u DISCORD_STRICT_THREAD_CHANNELS \
  scripts/run_tests.sh tests/gateway/test_discord_*.py \
  tests/gateway/test_kanban_notifier.py \
  tests/gateway/test_reload_skills_discord_resync.py -q
```

Result: `350 passed, 1 warning`. The warning was the existing
`test_discord_race_polish` unawaited voice-timeout coroutine warning.

Coverage:

```bash
env -u DISCORD_ALLOWED_CHANNELS -u DISCORD_NO_THREAD_CHANNELS \
  -u DISCORD_STRICT_THREAD_CHANNELS \
  venv/bin/python -m coverage run \
  --source=tests.gateway.test_discord_channel_controls \
  -m pytest -o addopts= tests/gateway/test_discord_channel_controls.py
venv/bin/python -m coverage report --fail-under=80
```

Result: `99%` for `tests/gateway/test_discord_channel_controls.py`.

Other checks:

- `python3 -m py_compile` passed for changed gateway, CLI config, and test
  files.
- `git diff --check` passed.
- stale temp-file scan found no `.bak`, `.orig`, `.tmp`, editor backup,
  `.DS_Store`, or `.coverage` files in the tracked workspace surface checked.

## Relaunch

Ran:

```bash
/Users/chaseungjae/.local/bin/hermes gateway restart
/Users/chaseungjae/.local/bin/hermes gateway status
```

Result:

- service restarted
- launchd service loaded
- gateway running as PID `74935`
- Discord connected as `Horace Hermes#9379`
- channel directory rebuilt with `33 target(s)`
- embedded kanban dispatcher started

## Follow-Up

- Keep `DISCORD_NO_THREAD_CHANNELS` reserved for explicit utility channels.
- Add future department channels to both the allowed/free-response gates and
  the strict-thread set when loose channel replies would be a bug.
