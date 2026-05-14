# Discord Gateway Plans

This directory contains Discord-specific gateway and department-lane plans.

- `2026-05-14-engineering-department-discord-agent.md`: engineering department
  lane architecture and implementation notes.
- `2026-05-14-dept-eng-discord-routing.md`: concrete `#dept-eng` routing,
  auto-threading, and kanban-ticket sync rollout.

Routine department lanes may use direct in-channel replies via
`DISCORD_NO_THREAD_CHANNELS`. Engineering lanes that need durable work tracking
should stay thread-backed and use `discord.channel_kanban_bindings`.
