# Repo Cleanup, Dept-Eng Docs, And Gateway Relaunch

Date: 2026-05-13
Owner: smartwater_goldfish

## Goal

Finish the Hermes Agent cleanup plan after the `#dept-eng` Discord routing and
kanban sync fix worked in production: remove stale cleanup candidates, keep the
docs and skills consistent, relaunch Hermes Agent, and push the repository.

## What Changed

- Audited the repo for temporary or stale files such as `.bak`, `.orig`, `.tmp`,
  editor backups, and `.DS_Store`; none were present in the tracked workspace
  surface checked.
- Re-ran the `#dept-eng`, `DISCORD_NO_THREAD_CHANNELS`, and
  `discord.channel_kanban_bindings` documentation scan.
- Tightened the dept-eng routing spec so the original outage is described as
  historical behavior instead of current behavior.
- Confirmed the Discord plan docs now live under `docs/plans/discord/` with a
  topic README, and the broader docs placement rules point to topic buckets.
- Confirmed live runtime config keeps `#dept-eng` allowed/free-response,
  removes it from `DISCORD_NO_THREAD_CHANNELS`, and keeps the
  `discord.channel_kanban_bindings` entry for `dept-eng`.

Later note: `#dept-pr` reproduced the loose channel reply bug on 2026-05-14.
The current contract is stricter than this log's original `#dept-eng` scope:
`#general` and all trusted department lanes should be in
`DISCORD_STRICT_THREAD_CHANNELS`, not `DISCORD_NO_THREAD_CHANNELS`.

## What We Learned

- The remaining no-thread references are either generic Discord behavior,
  routine office-hours department-lane history, or explicit negative guidance
  for engineering channels.
- `#dept-eng` is now operating as a thread-backed engineering lane; gateway logs
  showed inbound traffic in Discord thread sessions and automatic loading of
  the `engineering-department` skill.
- Hermes `gateway status` reports the launchd service definition and PID; the
  runtime logs are the clearest verification source for Discord connection,
  channel directory rebuilds, and embedded kanban dispatcher startup.

## What We Did Not Change

- No source-code moves.
- No test deletions.
- No broad skill reshuffle.
- No runtime secret edits.
- No destructive git operations.

## Verification

Focused Discord/gateway regression suite:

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

Result:

```text
99 passed in 6.29s
```

Whitespace check:

```bash
git diff --check
```

Result: passed.

Gateway relaunch:

```bash
hermes gateway restart
hermes gateway status
```

Result:

- launchd service loaded
- gateway running as PID `88275` after restart
- logs showed Discord connected as `Horace Hermes#9379`
- logs showed channel directory rebuilt with `33 target(s)`

Git state:

```text
75700482b Clarify dept eng routing problem history
37c0e7088 Document gbrain eval cleanup session
ca7ed8452 chore: organize Discord gateway docs
```

`git push` reported `Everything up-to-date` before this session-log commit.

## Follow-Up Ideas

- Add a lightweight docs consistency script for Discord channel mode guidance.
- Add a smoke probe that posts a harmless `#dept-eng` request and asserts the
  response lands in a thread with a mapped kanban ticket.
- Consider teaching `hermes status` to report the same launchd PID detail as
  `hermes gateway status` when the service is loaded and running.
