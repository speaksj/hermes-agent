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
  -> codex exec --json
  -> SQLite task state, JSONL audit/events, task artifacts
```

The bridge currently uses `codex exec --json` as the execution backend and
generates the Codex app-server JSON schema during `probe` for protocol tracking.
It deliberately does not expose the Codex app-server directly.

## Current Status

Ready for Discord/Hermes engineering work. The Hermes gateway service has been
restarted after MCP registration, and the gateway policy allowlists both the
Hermes repo and the local engineering workspace.

Implemented in this slice:

- Codex task start/status/events/list/cancel over MCP.
- Read-only and workspace-write modes through `codex exec --json`.
- Workspace allowlist, dirty-worktree guard, sandbox/approval policy checks.
- SQLite task state, JSONL audit/events, and per-task artifacts.
- Transport-owned task visibility for MCP and HTTP callers.
- PID `create_time` verification for restart reconciliation and persisted
  cancellation.

Not implemented in this slice:

- Full `codex app-server` WebSocket backend.
- Computer Use mode.
- Remote Tailscale/JWT deployment runbook.
- Approval list/respond tools.

## Safety Invariants

- Workspaces must be explicitly allowlisted in
  `~/.hermes-codex-gateway/config.yaml`.
- `danger-full-access` sandbox mode is refused by policy.
- `approval_policy=never` is refused by policy.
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

## Local Commands

```bash
hermes codex-gateway init --workspace /Users/chaseungjae/.hermes/hermes-agent --allow-write
hermes codex-gateway health
hermes codex-gateway capabilities
hermes codex-gateway probe
hermes codex-gateway task start --workspace /Users/chaseungjae/.hermes/hermes-agent --mode read_only --wait "Read pyproject.toml and answer with only the project name and version."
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
venv/bin/python -m pytest tests/hermes_cli/test_codex_gateway.py tests/hermes_cli/test_mcp_config.py::TestMcpAdd::test_add_stdio_server -q
```

Coverage for the gateway module:

```bash
venv/bin/python -m coverage run --source=hermes_cli -m pytest tests/hermes_cli/test_codex_gateway.py -q -n0
venv/bin/python -m coverage report -m hermes_cli/codex_gateway.py
```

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
