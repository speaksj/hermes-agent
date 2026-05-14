# 2026-05-13-20:29 - Private GitHub Mirrors And Vibed Projects Workspace

## Scope

Prepare the local Hermes/Codex setup for practical Discord-driven engineering:
create a dedicated allowlisted engineering workspace, publish private GitHub
repositories under `ch920425`, restart Hermes, and document the operator
workflow.

## What Changed

- Created the local engineering workspace:

```text
/Users/chaseungjae/vibed-projects
```

- Added it to the Hermes Codex Gateway allowlist in:

```text
~/.hermes-codex-gateway/config.yaml
```

- Kept the safety posture:
  - `allow_workspace_write: true`
  - `allow_dirty_worktree: false`
  - `require_git_workspace: true`
  - `danger-full-access` refused by gateway code
  - shell execution not exposed by gateway

- Initialized and pushed the private GitHub repo:

```text
https://github.com/ch920425/vibed-projects
```

- Committed and pushed the Hermes agent checkout, including the Codex Gateway
  implementation and docs, to the private GitHub repo:

```text
https://github.com/ch920425/hermes-agent
```

- Restarted the launchd-backed Hermes gateway service after the allowlist and
  MCP changes.
- Updated [docs/codex-gateway.md](/Users/chaseungjae/.hermes/hermes-agent/docs/codex-gateway.md) with the `vibed-projects` workflow and Discord prompts.
- Removed generated cache artifacts such as `__pycache__` and `.pytest_cache`
  from the local Hermes agent checkout.

## What We Learned

- `gh` had both `speaksj` and `ch920425` authenticated. The active account was
  switched to `ch920425` before private repo creation.
- `ch920425/vibed-projects` and `ch920425/hermes-agent` did not exist before
  this session.
- The Hermes agent checkout keeps upstream `origin` pointed at
  `NousResearch/hermes-agent`; the private mirror was added as a separate
  `ch920425` remote.
- Gateway write-mode work should target clean Git repos under
  `/Users/chaseungjae/vibed-projects`. A non-Git directory will fail preflight
  because `require_git_workspace` remains enabled.

## What We Did Not Change

- Did not relax the gateway hard safety invariants.
- Did not disable workspace allowlisting.
- Did not enable `danger-full-access`.
- Did not make the GitHub repos public.
- Did not replace the upstream `origin` remote for the Hermes agent checkout.

## Verification

- Gateway allowlist and health:

```text
hermes codex-gateway health
ok: true
allowed_workspaces:
  - /Users/chaseungjae/.hermes/hermes-agent
  - /Users/chaseungjae/vibed-projects
```

- Workspace-write smoke under `/Users/chaseungjae/vibed-projects`:

```text
task: ct_7b8868e3597247a5
mode: workspace_write
status: completed
created: gateway_write_check.txt containing ok
```

- Hermes gateway restart:

```text
hermes gateway restart
Service restarted
```

- Private GitHub repos:

```text
ch920425/vibed-projects: PRIVATE
ch920425/hermes-agent: PRIVATE
```

- Hermes agent repo commit pushed:

```text
c6db13077 Add Hermes Codex gateway
```

## Follow-Up Ideas

- Create child repos under `/Users/chaseungjae/vibed-projects` for each product
  or experiment instead of putting all app code in the root workspace repo.
- Add a small template command or script for creating a new clean child Git repo
  under `vibed-projects`.
- Add a Discord-facing canned prompt for `ENG plan`, `ENG implement`, and
  `ENG QA` workflows that always names the target workspace.
