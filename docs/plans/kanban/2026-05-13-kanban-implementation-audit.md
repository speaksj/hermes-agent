Kanban implementation audit vs skills
=====================================

Scope
-----

Audit the current Hermes Kanban implementation (CLI + DB + tools + dashboard plugin + dispatcher) and compare it against the kanban-orchestrator and kanban-worker skills.

This document is a living implementation map, not marketing copy. It should be safe for future contributors to treat as ground truth, then refine as the code evolves.

High-level architecture
-----------------------

Core pieces

- hermes_cli/kanban_db.py
  - Single source of truth for the Kanban data model and lifecycle.
  - Owns:
    - SQLite schema (tasks, task_links, task_comments, task_events, task_runs, boards metadata, etc.).
    - Board resolution and path layout (multi-board support).
    - Dispatcher primitives (claim, heartbeat, release stale claims, complete/block, create, link).
    - Worker-context construction (build_worker_context) for KANBAN_GUIDANCE.
- hermes_cli/kanban.py
  - CLI façade for `hermes kanban …`.
  - Implements the 15-verb surface in the v1 spec.
  - Delegates all state changes to kanban_db.
- tools/kanban_tools.py
  - Structured tool surface that agents see when running under the dispatcher or in a profile with the `kanban` toolset.
  - Wraps kanban_db operations with safety rails (task ownership, orchestrator-only tools, hallucination guard on created_cards, etc.).
- plugins/kanban/dashboard/plugin_api.py
  - Dashboard plugin backend (mounted under /api/plugins/kanban/).
  - Provides HTTP + WebSocket endpoints for the TUI/React dashboard to inspect boards, tasks, diagnostics, and live events.
  - Uses the same kanban_db code paths as CLI/tools, so UI cannot drift.
- plugins/kanban/systemd/hermes-kanban-dispatcher.service
  - Legacy/systemd-friendly dispatcher entrypoint (superseded by gateway-embedded dispatcher, but still present).
- tests/hermes_cli/test_kanban_*.py, tests/tools/test_kanban_tools.py, tests/plugins/test_kanban_dashboard_plugin.py, tests/gateway/test_kanban_notifier.py
  - Contract tests around DB invariants, CLI behavior, diagnostics, tools, and dashboard wiring.

How components talk to each other

- All stateful operations flow through hermes_cli.kanban_db.
- CLI (hermes_cli.kanban) and agent tools (tools.kanban_tools) are thin shells that:
  - Parse/normalise arguments.
  - Enforce context-specific guards (worker vs orchestrator).
  - Call kanban_db.* functions.
  - Format results as text (CLI) or JSON (tools).
- Dashboard plugin imports hermes_cli.kanban_db directly and builds REST/WebSocket routes around it.
- Dispatcher is a separate loop (in hermes_cli.kanban_db and/or gateway integration) that periodically:
  - Recomputes ready tasks (dependency promotion).
  - Claims work for profiles.
  - Spawns workers (processes with HERMES_KANBAN_TASK/HERMES_KANBAN_RUN_ID/HERMES_KANBAN_BOARD/HERMES_KANBAN_DB/etc.).

Entrypoints
-----------

Human entrypoints

- hermes kanban … (hermes_cli/kanban.py)
  - Subcommands include:
    - init
    - boards (list/create/rm/switch/show/rename)
    - create
    - list
    - show
    - comment
    - complete
    - block
    - link
    - unblock
    - claim / release / daemon / notify / specify / diagnostics (exact verbs in code/spec).
- /kanban … slash command (CLI + gateway)
  - Parses a single string and forwards to the argparse surface in hermes_cli.kanban.
- hermes dashboard → Kanban tab
  - Uses the plugins/kanban/dashboard/plugin_api.py HTTP/WebSocket API.

Agent entrypoints

- tools/kanban_tools.py registers the following tool handlers (subset, not exhaustive):
  - kanban_show
    - Read-only: returns task, parents, children, comments, events (tail), runs, worker_context.
  - kanban_list (orchestrator-only)
    - Lists tasks with filters (assignee/status/tenant/include_archived/limit) and recomputes ready before listing.
  - kanban_complete
    - Marks a task done with summary/metadata/result and optional created_cards claim list.
    - Enforces that dispatcher workers only operate on their own task id.
    - Applies hallucinated created_cards gate (HallucinatedCardsError → tool_error, no state change).
  - kanban_block
    - Transitions a running/ready task to blocked with a human-readable reason.
  - kanban_heartbeat
    - Extends claim TTL (heartbeat_claim) and records a heartbeat event.
  - kanban_comment
    - Appends a comment (author derived from HERMES_PROFILE, never from args).
  - kanban_create
    - Creates a new task with parents/tenant/priority/workspace_kind/skills/etc.
  - kanban_link (if present) / kanban_unblock / kanban_list_boards / kanban_set_board etc. (full surface in file).

Lifecycle (worker view)
-----------------------

Source of truth: tools/kanban_tools.py + hermes_cli/kanban_db.build_worker_context + kanban-worker skill.

Dispatcher → worker spawn

- Dispatcher claims a task via kanban_db.
- Spawns a worker process (profile-specific) with env:
  - HERMES_KANBAN_TASK = <task id>
  - HERMES_KANBAN_RUN_ID = <run id>
  - HERMES_KANBAN_BOARD = <board slug>
  - HERMES_KANBAN_DB / HERMES_KANBAN_WORKSPACES_ROOT as needed.
  - HERMES_KANBAN_CLAIM_LOCK = <claimer id> for heartbeat_claim.
- Worker profile usually has kanban-worker skill preloaded (KANBAN_GUIDANCE block).

Worker lifecycle via tools

- kanban_show(task_id=None)
  - Resolves task_id from HERMES_KANBAN_TASK by default.
  - Returns full state + worker_context string used in system prompt.
- Work happens in $HERMES_KANBAN_WORKSPACE (workspace_kind / workspace_path from DB row).
- Long-running operations should periodically call kanban_heartbeat(note=...).
  - Extends claim TTL in task_runs.
  - Records a heartbeat event.
- When the worker finishes:
  - Call kanban_complete(summary=..., metadata=..., result=..., created_cards=[...]).
  - Or, if blocked on human input:
    - Call kanban_block(reason=...).
    - Optionally add rich context via kanban_comment(task_id=..., body=...).

Ownership and safety invariants

- Task ownership guard
  - _enforce_worker_task_ownership(tid) in tools/kanban_tools.py enforces that:
    - If HERMES_KANBAN_TASK is set (dispatcher worker), kanban_complete/kanban_block/kanban_heartbeat may only mutate that task id.
    - Attempting to act on a different tid returns a tool_error explaining the restriction.
    - Orchestrator contexts (no HERMES_KANBAN_TASK, but kanban toolset enabled) are exempt and may operate on arbitrary tasks.
- Orchestrator-only tools
  - _check_kanban_orchestrator_mode and _require_orchestrator_tool gate tools like kanban_list, kanban_unblock, etc.
  - Dispatcher workers never see these tools in their schema and are rejected with a clear tool_error if they somehow reach them.
- created_cards hallucination gate
  - kanban_complete wraps kb.complete_task in a try/except for kb.HallucinatedCardsError.
  - When hallucinated ids are detected:
    - No task state is mutated.
    - A task_event of kind completion_blocked_hallucination is recorded.
    - Tool returns a detailed tool_error instructing the worker to retry with corrected created_cards or created_cards=[].
- Comments authoring
  - kanban_comment derives author from HERMES_PROFILE, ignoring any caller-supplied value.
  - Prevents workers from forging comments that look like system directives.
- Heartbeats and claim TTL
  - kanban_heartbeat combines heartbeat_claim (claim TTL extension) and heartbeat_worker (event record).
  - Uses HERMES_KANBAN_CLAIM_LOCK injected by dispatcher to identify the claimer.
- Board isolation
  - Boards are isolated at the DB level; workers see only the board their task is on via HERMES_KANBAN_BOARD.
  - get_current_board() in kanban_db resolves env → on-disk current → default.

Lifecycle (orchestrator view)
-----------------------------

Source of truth: kanban-orchestrator skill + tools/kanban_tools.py + hermes_cli/kanban.py.

Capabilities

- Enumerate tasks
  - kanban_list(assignee/status/tenant/include_archived/limit)
    - Recomputes ready tasks via kb.recompute_ready(conn) before listing.
    - Returns compact task dicts including parent/child ids and counts.
- Create tasks
  - kanban_create(...) in tools / `hermes kanban create` in CLI.
  - Common pattern:
    - Extract lanes from user request.
    - Map to profiles (must exist; dispatcher silently ignores unknown assignees).
    - Create parent tasks first; capture ids.
    - Create children with parents=[...].
- Link existing tasks
  - kanban_link(parent_id=..., child_id=...) and CLI equivalent.
- Unblock tasks
  - kanban_unblock / CLI `hermes kanban unblock`.
  - Clears blocked status and returns to ready/todo as appropriate.
- Boards management
  - CLI: `hermes kanban boards (list/create/rm/switch/show/rename)` wired to kanban_db.board_* helpers.
  - Dashboard: GET /board, POST /boards, etc. via plugin_api.

Dispatcher and gateway integration
----------------------------------

- Dispatcher loop (kanban_db + gateway)
  - Periodically:
    - Scans tasks per board, per assignee.
    - Claims tasks atomically using CAS on tasks.status + tasks.claim_lock.
    - Spawns profile-specific workers with env for task, run, board, DB paths.
  - Embedded by default in the Hermes gateway when kanban.dispatch_in_gateway = true.
  - Legacy standalone daemon path still exists via `hermes kanban daemon` and plugins/kanban/systemd/hermes-kanban-dispatcher.service.

- Gateway notifier
  - tests/gateway/test_kanban_notifier.py exercises notifications.
  - Notifier sends messages on task transitions to messaging platforms.

Dashboard plugin and diagnostics
--------------------------------

- plugin_api.get_board
  - Returns tasks grouped by status column (triage/todo/ready/running/blocked/done).
  - Computes:
    - Link counts per task (parents/children).
    - Comment counts.
    - Parent progress summary (done/total children).
    - Diagnostics per task via hermes_cli.kanban_diagnostics.
    - Compact warnings summary (count/kinds/latest_at/highest_severity).
- /events WebSocket
  - Streams new task_events using an internal tailer on task_events.id.
  - Authenticated via session token (same pattern as PTY WebSocket).
- Diagnostics
  - hermes_cli.kanban_diagnostics implements diagnostic rules (stuck workers, repeated crashes, hallucination warnings, etc.).
  - plugin_api._compute_task_diagnostics runs these across tasks and returns structured diagnostics per task.

Alignment vs kanban-worker skill
--------------------------------

What the skill promises

- Worker lifecycle: orient → work → heartbeat → block/complete.
- Workspace handling semantics by workspace_kind (scratch/dir/worktree).
- Tenant isolation via HERMES_TENANT.
- Good patterns for summary/metadata/created_cards and for review-required blocking.
- Guidance on block reasons, heartbeats, retry handling, and when not to use delegate_task.

How the implementation matches

- Lifecycle tools
  - kanban_show, kanban_complete, kanban_block, kanban_heartbeat, kanban_comment all exist and map exactly to the described semantics.
  - build_worker_context() in kanban_db constructs the same worker_context string the skill refers to.
- Workspace semantics
  - kanban_db stores workspace_kind and workspace_path per task.
  - Dispatcher spawns workers with $HERMES_KANBAN_WORKSPACE set to that path.
  - Skills describe how to behave in scratch/dir/worktree; implementation does not enforce behavior, but guarantees the workspace layout.
- Tenant isolation
  - Tenant is a first-class column on tasks.
  - kanban_create defaults tenant from args or HERMES_TENANT.
  - kanban_list and dashboard filter by tenant when requested.
  - build_worker_context can include tenant in context.
- created_cards contract
  - Skill explicitly warns about hallucinated created_cards and shows correct kanban_complete(created_cards=[...]) usage.
  - Implementation enforces this via HallucinatedCardsError gate and diagnostics/warnings.
- Block and heartbeat patterns
  - kanban_block enforces non-empty reason and uses expected_run_id to avoid racing stale runs.
  - kanban_heartbeat extends claim TTL and records heartbeat events, as described.
- Retry scenarios
  - kanban_db persists runs with outcome/status/summary/error/metadata.
  - build_worker_context includes prior runs (bounded).
  - Skill’s guidance on interpreting outcome values lines up with fields in task_runs.

Known divergences or sharp edges

- Skills mention kanban_list for discovery from worker context, but tools deliberately hide kanban_list from dispatcher workers (orchestrator-only). This is intentional; not a bug, but worth calling out.
- Some advanced CLI verbs (diagnostics, specify, notify, daemon) do not have direct tool equivalents yet; they are primarily operator-facing and not meant for models.
- docs/hermes-kanban-v1-spec.pdf is canonical design; some newer features (multi-board diagnostics, hallucination-gate ergonomics, warning badges) are beyond v1 and live only in code/tests and skills.
- Worker skills assume gateway-embedded dispatcher by default; systemd unit remains for legacy setups, but features like kanban.dispatch_in_gateway and board-aware dispatch live in newer code paths.

Open questions / follow-ups
---------------------------

- Should there be explicit tools for board inspection (e.g. kanban_boards_list) available to orchestrator profiles?
- Do we want a minimal read-only kanban_list variant for workers that only lists siblings or children of the current task for richer autonomous planning?
- How aggressively should we expose diagnostics to workers vs humans (e.g. a kanban_diagnostics tool)?

Appendix: file map
------------------

- tools/kanban_tools.py
- hermes_cli/kanban_db.py
- hermes_cli/kanban.py
- hermes_cli/kanban_specify.py
- hermes_cli/kanban_diagnostics.py
- plugins/kanban/dashboard/plugin_api.py
- plugins/kanban/systemd/hermes-kanban-dispatcher.service
- tests/tools/test_kanban_tools.py
- tests/hermes_cli/test_kanban_db.py
- tests/hermes_cli/test_kanban_boards.py
- tests/hermes_cli/test_kanban_cli.py
- tests/hermes_cli/test_kanban_diagnostics.py
- tests/hermes_cli/test_pin_kanban_board_env.py
- tests/hermes_cli/test_kanban_core_functionality.py
- tests/hermes_cli/test_kanban_notify.py
- tests/hermes_cli/test_kanban_specify.py
- tests/hermes_cli/test_kanban_specify_db.py
- tests/plugins/test_kanban_dashboard_plugin.py
- tests/gateway/test_kanban_notifier.py
- docs/hermes-kanban-v1-spec.pdf
