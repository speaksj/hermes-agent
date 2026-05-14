# Discord Gateway Plans

This directory contains Discord-specific gateway and department-lane plans.

- `2026-05-14-engineering-department-discord-agent.md`: engineering department
  lane architecture and implementation notes.
- `2026-05-14-dept-eng-discord-routing.md`: concrete `#dept-eng` routing,
  auto-threading, and kanban-ticket sync rollout.
- `2026-05-14-strict-threaded-department-channels.md`: deterministic
  strict-threading rule for `#general` and all department lanes.

Trusted department lanes and `#general` should be thread-backed through
`discord.strict_thread_channels`. Use `DISCORD_NO_THREAD_CHANNELS` only for
explicit utility channels where loose in-channel replies are intentional.
