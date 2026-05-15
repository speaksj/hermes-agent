# 2026-05-15-01:02 - Launchd Gateway Restart And Dashboard Action Recovery

## Scope

Diagnose and fix a Hermes Agent state where the dashboard could remain stuck
showing "restarting gateway" after the launchd-backed gateway had already
recovered. Investigate the relaunch flow and Kanban board path, implement the
restart-state fixes, verify the running service, and preserve the session
findings for future maintenance work.

## What Changed

- Hardened launchd restart handling in `hermes_cli/gateway.py`:
  - added launchd PID detection for both table and property-list-style
    `launchctl list` output;
  - added a wait loop that requires a replacement gateway PID to report a
    healthy runtime state before declaring restart success;
  - refreshed the launchd plist during restart so service-definition fixes are
    applied before the next gateway process starts;
  - added `HERMES_GATEWAY_SERVICE_MANAGER=launchd` to generated launchd
    plists.
- Updated `/restart` handling in `gateway/run.py` so launchd-managed gateway
  processes take the service-managed restart path instead of the detached
  helper path.
- Updated the dashboard action state machine in
  `web/src/contexts/SystemActions.tsx` so restart polling reconciles against
  actual gateway health and caps repeated action-status failures.
- Added dashboard action endpoint tests in
  `tests/hermes_cli/test_web_server_actions.py`.
- Added launchd and restart-regression coverage in:
  - `tests/hermes_cli/test_gateway_service.py`
  - `tests/gateway/test_restart_notification.py`

## What We Learned

- The gateway had already recovered under launchd during the stuck-dashboard
  incident. Runtime status showed `gateway_state: running`,
  `restart_requested: false`, and `active_agents: 0`.
- The dashboard stuck state was caused by action-state drift: it could keep
  polling `/api/actions/gateway-restart/status` even when the real gateway
  health endpoint showed the service was healthy again.
- The old launchd restart helper could return before proving a healthy
  replacement process, or wait on the wrong condition when launchd rapidly
  replaced the PID.
- Launchd-managed `/restart` needed an explicit service-manager marker because
  the previous service detection only recognized systemd's `INVOCATION_ID`.
- The Kanban board path was not the root cause. Kanban CLI access failed only
  inside the sandbox because SQLite could not open the live database/WAL files;
  the same command succeeded with normal host permissions.

## What We Did Not Change

- Did not change Kanban schema, dispatcher logic, board routing, or worker
  lifecycle behavior.
- Did not relax any gateway service safety controls or restart drain semantics.
- Did not change Slack configuration. Slack still reports `failed to connect`
  in runtime platform status, while Discord is connected.
- Did not modify release notes for this local maintenance patch.

## Verification

- Targeted Python regression suite:

```text
scripts/run_tests.sh \
  tests/gateway/test_restart_notification.py \
  tests/gateway/test_restart_redelivery_dedup.py \
  tests/plugins/test_kanban_dashboard_plugin.py \
  tests/hermes_cli/test_web_server_actions.py \
  tests/hermes_cli/test_gateway_service.py::TestLaunchdServiceRecovery \
  tests/hermes_cli/test_gateway_service.py::TestProfileArg::test_launchd_plist_marks_launchd_service_manager

133 passed
```

- Dashboard build:

```text
npm --prefix web run build

vite build completed successfully
```

- Whitespace check:

```text
git diff --check

passed
```

- Live launchd restart smoke:

```text
hermes gateway restart

launchd job was reloaded
Service restarted (PID 20687)
```

- Runtime status after restart:

```text
gateway_state: running
restart_requested: false
active_agents: 0
manager: launchd
pid: 20687
discord: connected
slack: retrying / failed to connect
```

- Installed launchd plist verification:

```text
HERMES_GATEWAY_SERVICE_MANAGER => launchd
```

- Kanban smoke:

```text
hermes kanban --board eng list --json

returned board JSON successfully
```

## Follow-Up Ideas

- Add a small frontend test harness for the dashboard system-action provider
  once the web package has a standard React test setup.
- Consider making `/api/actions/{name}/status` reconcile completed restart
  actions against gateway health server-side as a second backstop.
- Investigate Slack platform auth separately; it is unrelated to the restart
  bug but remains visible in gateway health output.
