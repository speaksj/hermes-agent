# 2026-05-13-20:08 - Hardened First Safe Loop And Discord Readiness

## Scope

Implement the first safe loop for kanban ticket `t_08b6a937`: let Hermes,
including Discord gateway sessions, reach local Codex through a bounded MCP
gateway that can start, monitor, list, and cancel Codex tasks.

The implementation explicitly avoided the unsafe request to bypass approvals or
sandboxing. It wraps supported Codex CLI surfaces with a policy layer instead.

## What Changed

- Added [hermes_cli/codex_gateway.py](/Users/chaseungjae/.hermes/hermes-agent/hermes_cli/codex_gateway.py), a local gateway with:
  - `init`, `health`, `capabilities`, `probe`, `serve`, `mcp`, and `task` CLI commands.
  - Loopback HTTP API with bearer-token auth.
  - Stdio MCP server exposing Codex task tools.
  - SQLite task/event/approval tables under `~/.hermes-codex-gateway/db/`.
  - JSONL audit and event logs under `~/.hermes-codex-gateway/logs/`.
  - Codex `exec --json` backend with argument-array process launch.
- Added [docs/codex-gateway.md](/Users/chaseungjae/.hermes/hermes-agent/docs/codex-gateway.md), the runbook and safety summary.
- Added [tests/hermes_cli/test_codex_gateway.py](/Users/chaseungjae/.hermes/hermes-agent/tests/hermes_cli/test_codex_gateway.py), covering policy, state, env stripping, subprocess calls, HTTP, MCP registration, CLI commands, cancellation, ownership, PID identity, and concurrency admission.
- Updated [hermes_cli/main.py](/Users/chaseungjae/.hermes/hermes-agent/hermes_cli/main.py) with `hermes codex-gateway`.
- Updated [hermes_cli/mcp_config.py](/Users/chaseungjae/.hermes/hermes-agent/hermes_cli/mcp_config.py) with a `codex-gateway` MCP preset.
- Updated [pyproject.toml](/Users/chaseungjae/.hermes/hermes-agent/pyproject.toml) with the `hermes-codex-gateway` console script.
- Registered the real local MCP server in `~/.hermes/config.yaml` as `codex-gateway`.
- Commented the kanban ticket with implementation evidence and remaining phases.

## What We Learned

- Codex CLI 0.130.0 supports `codex exec --json` and app-server schema
  generation locally.
- `codex exec` does not accept the old approval `-a` flag in this install; the
  gateway must pass TOML config overrides:

```text
-c ask_for_approval="on-request"
-c approvals_reviewer="user"
```

- When launched as an MCP stdio child, `codex exec` must receive
  `stdin=subprocess.DEVNULL`; otherwise it can consume MCP JSON-RPC frames as
  extra prompt input and hang.
- Hermes MCP discovery sees the registered tool names as
  `mcp_codex_gateway_codex_*`.
- A running Hermes gateway service should be restarted after adding a new MCP
  server so Discord sessions reload the tool surface.

## What We Did Not Change

- Did not implement the full app-server WebSocket primary adapter yet.
- Did not implement Computer Use mode.
- Did not expose the Codex app-server outside loopback.
- Did not add JWT/Tailscale deployment docs beyond noting them as future work.
- Did not implement approval-list/respond MCP tools yet.
- Did not mark kanban ticket `t_08b6a937` complete because later phases remain.

## Verification

- Targeted tests:

```text
venv/bin/python -m pytest tests/hermes_cli/test_codex_gateway.py tests/hermes_cli/test_mcp_config.py -q
80 passed
```

- Gateway module coverage:

```text
venv/bin/python -m coverage run --source=hermes_cli -m pytest tests/hermes_cli/test_codex_gateway.py -q -n0
venv/bin/python -m coverage report -m hermes_cli/codex_gateway.py
85%
```

- Static compile:

```text
venv/bin/python -m py_compile hermes_cli/codex_gateway.py hermes_cli/main.py hermes_cli/mcp_config.py
```

- Live MCP read-only smoke:

```text
mcp_codex_gateway_codex_task_start
task: ct_c45ff66436604d04
result: hermes-agent 0.13.0
status: completed
```

- Live workspace-write smoke in a throwaway nested Git repo:

```text
task: ct_da638ae5bab24ec0
mode: workspace_write
status: completed
created: codex_gateway_write_smoke.txt containing ok
```

- Gateway readiness before restart:

```text
hermes codex-gateway health
ok: true
codex_version: codex-cli 0.130.0
```

- MCP registration before restart:

```text
hermes mcp list
codex-gateway: enabled
```

## Follow-Up Ideas

- Implement the app-server WebSocket adapter as a second backend while keeping
  `codex exec --json` as fallback.
- Add `codex_approval_list` and `codex_approval_respond` MCP tools.
- Add remote operator deployment docs for Tailscale and short-lived JWTs.
- Add token rotation and log-retention commands.
- Add LaunchAgent templates for the gateway itself if HTTP serving becomes a
  long-running process instead of MCP stdio on demand.
