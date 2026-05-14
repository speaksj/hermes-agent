# Hermes Plugins

Plugins extend Hermes without hardcoding provider, memory, tool, dashboard, or
platform-specific behavior into core files.

Main plugin families:

- `model-providers/`: inference backend profiles discovered by
  `providers/__init__.py`.
- `memory/`: memory-provider plugins implementing the MemoryProvider surface.
- `context_engine/`: context-engine providers.
- `image_gen/` and `video_gen/`: media generation providers.
- `platforms/`: gateway platform plugins.
- Other directories: repo-shipped example or built-in plugins such as
  observability, Kanban, Google Meet, Spotify, and achievements.

When a plugin needs a capability that the generic plugin API does not expose,
extend the generic plugin surface. Do not add plugin-specific logic to core
entry points such as `run_agent.py`, `cli.py`, `gateway/run.py`, or
`hermes_cli/main.py`.

