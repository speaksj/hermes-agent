K2 ticket-before-work invariant
================================

Context
-------

K2/K3/K4 were migrated from scratch Kanban workers to Codex Gateway
`workspace_write` tasks after earlier workers started without enough repo
context, asked for clarification conversationally, exited 0, and were recorded
as protocol violations.

Invariant
---------

Durable automated engineering work must not begin until both are true:

- A persisted Kanban task exists and has been claimed by the dispatcher, giving
  the worker an active run id and claim lock.
- The worker has an explicit absolute workspace path in
  `HERMES_KANBAN_WORKSPACE`.

The dispatcher now validates this before spawning a worker. A worker-shaped
Hermes process with `HERMES_KANBAN_TASK` also validates the environment before
the first model call, so missing workspace/task context fails before any model
can ask the user for clarification outside the Kanban lifecycle.

Migration Impact
----------------

Normal Hermes CLI/chat sessions are unchanged when `HERMES_KANBAN_TASK` is not
set. Hermes-core engineering tasks should be created with an explicit persistent
workspace and force-loaded context skills, for example:

```bash
hermes kanban create "K2 - enforce ticket-before-work invariant" \
  --assignee engineer \
  --workspace dir:/Users/chaseungjae/.hermes/hermes-agent \
  --skill engineering-department \
  --skill hermes-agent
```

Tasks that force-load durable engineering skills such as
`engineering-department` or `hermes-agent` are blocked rather than spawned if
they still use the default scratch workspace. This keeps Hermes Agent repo work
in the real checkout instead of an empty temporary directory.
