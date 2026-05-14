# Hermes Codex Gateway

The Hermes Codex Gateway lets Hermes, including gateway sessions reached from
Discord, start and monitor local Codex work on this device through a bounded
local bridge.

## Architecture

```
Discord or other Hermes gateway
  -> Hermes AIAgent tool loop
  -> MCP server: codex-gateway
  -> hermes_cli.codex_gateway.TaskRunner
  -> codex app-server child over stdio JSON-RPC, or codex exec fallback
  -> SQLite task state, JSONL audit/events, task artifacts
```

The bridge now supports the native first-party Codex app-server runtime as the
primary backend for write-capable gateway tasks. The raw app-server is never
bound to the network; it is a private child process owned by the gateway and
driven over stdio JSON-RPC. `codex exec --json` remains the strict read-only
backend and fallback path.

## Current Status

Ready for Discord/Hermes engineering work. The Hermes gateway service has been
restarted after MCP registration, and the gateway policy allowlists both the
Hermes repo and the local engineering workspace.

Implemented in this slice:

- Codex task start/status/events/list/cancel over MCP.
- Native `codex app-server` backend for workspace-write tasks.
- Strict read-only mode through `codex exec --json`, because app-server stable
  `thread/start` does not yet enforce a per-task permission profile and can
  inherit a write-capable `~/.codex/config.toml`.
- Degraded fallback from app-server startup/turn failures to `codex exec`.
- Workspace allowlist, dirty-worktree guard, sandbox/approval policy checks.
- SQLite task state, JSONL audit/events, and per-task artifacts.
- Durable app-server approval rows with CLI/MCP/HTTP approval list/respond
  surfaces.
- Transport-owned task visibility for MCP and HTTP callers.
- PID `create_time` verification for restart reconciliation and persisted
  cancellation.

Not implemented in this slice:

- Computer Use mode.
- Remote Tailscale/JWT deployment runbook.
- Generic third-party MCP/plugin elicitation response bridge. Non-Hermes
  elicitation remains unsupported until it can be surfaced safely.

## Safety Invariants

- Workspaces must be explicitly allowlisted in
  `~/.hermes-codex-gateway/config.yaml`.
- `danger-full-access` sandbox mode is refused by policy.
- `approval_policy=never` is refused by policy.
- Gateway read-only tasks use `codex exec -s read-only` by default. Native
  app-server read-only is disabled unless a controlled test config explicitly
  opts in, because Codex app-server currently derives permissions from Codex
  config rather than a stable per-task gateway profile.
- Tasks run with `stdin=subprocess.DEVNULL` so MCP stdio frames cannot be
  consumed by `codex exec`.
- Subprocesses are launched with an argument array, never through a shell.
- Credential-shaped environment variables and `SSH_AUTH_SOCK` are stripped
  before launching Codex.
- Prompts are stored as hashes and redacted previews, not raw process argv.
- HTTP serving is loopback-only and all `/v1/*` routes require a bearer token.
- Task records are owned by transport principal: MCP can only see MCP-created
  tasks, HTTP tokens can only see tasks for that token, and CLI remains the
  local administrative inspection surface.
- Restart recovery and persisted cancellation verify PID plus process
  `create_time` before treating a process as the original Codex child.
- App-server cancellation requests interrupt and close the gateway-owned
  session and preserve `cancelled` as terminal state.

## Local Commands

```bash
hermes codex-gateway init --workspace /Users/chaseungjae/.hermes/hermes-agent --allow-write
hermes codex-gateway health
hermes codex-gateway capabilities
hermes codex-gateway probe
hermes codex-gateway task start --workspace /Users/chaseungjae/.hermes/hermes-agent --mode read_only --wait "Read pyproject.toml and answer with only the project name and version."
hermes codex-gateway task start --workspace /Users/chaseungjae/vibed-projects/my-app --mode workspace_write --wait "Inspect the repo, make the next safe engineering change, run tests, and summarize."
hermes codex-gateway approval list
hermes codex-gateway approval respond <approval-id> approve
```

## Engineering Workspace

The primary Discord-driven engineering workspace is:

```text
/Users/chaseungjae/vibed-projects
```

It is a private GitHub repo:

```text
https://github.com/ch920425/vibed-projects
```

The Hermes agent checkout is mirrored privately at:

```text
https://github.com/ch920425/hermes-agent
```

Gateway policy:

```yaml
policy:
  allowed_workspaces:
    - /Users/chaseungjae/.hermes/hermes-agent
    - /Users/chaseungjae/vibed-projects
  allow_workspace_write: true
  allow_dirty_worktree: false
  require_git_workspace: true
```

For reliable write-mode work, create each project as a Git repo under
`/Users/chaseungjae/vibed-projects` and keep the target repo clean before asking
Codex to run `workspace_write` tasks. The gateway intentionally blocks dirty
worktrees by default.

The MCP server is registered as:

```bash
hermes mcp add codex-gateway --command /Users/chaseungjae/.hermes/hermes-agent/venv/bin/hermes --args codex-gateway mcp
```

Installed environments can also use the preset:

```bash
hermes mcp add codex-gateway --preset codex-gateway
```

## MCP Tools

- `codex_health`
- `codex_capabilities`
- `codex_task_start`
- `codex_task_status`
- `codex_task_events`
- `codex_task_list`
- `codex_task_cancel`
- `codex_approval_list`
- `codex_approval_respond`

## GBrain, GStack, And Obsidian

Codex tasks launched through this gateway inherit the local Codex runtime's MCP
configuration, including the user-level `gbrain` stdio server when present in
`~/.codex/config.toml`. The gateway still strips credential-shaped environment
variables before launching Codex, so GBrain connection secrets must live in
GBrain's own private config (`~/.gbrain/config.json`), not in task prompts,
gateway config, or environment overrides.

Recommended local GBrain entry for Codex:

```toml
[mcp_servers.gbrain]
command = "/Users/chaseungjae/.bun/bin/gbrain"
args = ["serve"]
startup_timeout_sec = 15.0

[mcp_servers.gbrain.env]
GBRAIN_DISABLE_DIRECT_POOL = "1"
GBRAIN_PREPARE = "false"
```

For code work, ask Codex to use GStack's `/sync-gbrain` guidance only for code
repos and gstack memory sources. For the Obsidian/Speak knowledge base, use the
Obsidian repo's own `ask-kb` and `sync-gbrain-vault` skills because that vault
has a host-specific mirror/materialization layer for GBrain-native slugs, links,
and timeline entries.

If Hermes needs Discord-driven Codex tasks over the Obsidian vault, explicitly
add the vault path to `~/.hermes-codex-gateway/config.yaml` first and keep the
worktree clean. Then use a read-only task for questions:

```text
Use the Obsidian ask-kb workflow in /Users/chaseungjae/Desktop/projects/obsidian.
Run the healthcheck first, ask the question through scripts/ask_kb.py, and cite
canonical vault notes. Do not edit files.
```

## State

- Config: `~/.hermes-codex-gateway/config.yaml`
- HTTP token: `~/.hermes-codex-gateway/tokens/gateway-http.token`
- SQLite: `~/.hermes-codex-gateway/db/gateway.sqlite3`
- Audit/events: `~/.hermes-codex-gateway/logs/*.jsonl`
- Artifacts: `~/.hermes-codex-gateway/artifacts/<task_id>/`
- Codex app-server schemas: `~/.hermes-codex-gateway/schema/`

## Verification

Targeted tests:

```bash
venv/bin/python -m pytest -o addopts='' \
  tests/hermes_cli/test_codex_gateway.py \
  tests/hermes_cli/test_codex_gateway_app_server.py \
  tests/agent/transports/test_codex_app_server_runtime.py \
  tests/agent/transports/test_codex_app_server_session.py \
  tests/agent/transports/test_codex_event_projector.py \
  tests/run_agent/test_codex_app_server_integration.py \
  -q
```

Coverage for the gateway/app-server target:

```bash
venv/bin/python -m coverage erase
venv/bin/python -m coverage run --branch -m pytest -o addopts='' \
  tests/hermes_cli/test_codex_gateway.py \
  tests/hermes_cli/test_codex_gateway_app_server.py \
  tests/agent/transports/test_codex_app_server_session.py \
  tests/agent/transports/test_codex_event_projector.py \
  tests/agent/transports/test_codex_app_server_runtime.py \
  tests/run_agent/test_codex_app_server_integration.py \
  -q
venv/bin/python -m coverage report -m \
  hermes_cli/codex_gateway.py \
  agent/transports/codex_app_server.py \
  agent/transports/codex_app_server_session.py \
  agent/transports/codex_event_projector.py
```

Latest targeted result: `149 passed`; total targeted coverage `82%`.

Live smoke:

1. Confirm `hermes mcp list` shows `codex-gateway` enabled.
2. Discover MCP tools from Hermes.
3. Dispatch `mcp_codex_gateway_codex_task_start`.
4. Poll `mcp_codex_gateway_codex_task_status` until terminal.

Discord smoke prompt:

```text
Use the codex-gateway MCP tool to start a read_only Codex task in /Users/chaseungjae/.hermes/hermes-agent. Ask Codex to read pyproject.toml and answer only with the project name and version. Poll until complete and report the result.
```

Expected result:

```text
hermes-agent 0.13.0
```

Workspace-write engineering prompt:

```text
Use the codex-gateway MCP tool to start a workspace_write Codex task in /Users/chaseungjae/vibed-projects. Ask Codex to inspect the repo, propose an engineering plan, implement the next safe change, run tests, and report the result. Poll until complete.
```

For a child project repo, replace the workspace path with that child repo path,
for example:

```text
/Users/chaseungjae/vibed-projects/my-app
```
