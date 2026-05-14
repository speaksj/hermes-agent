import json
import os
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from hermes_cli import codex_gateway as cg


def _config(tmp_path: Path, **overrides):
    raw = cg._default_config(tmp_path)
    raw = cg._deep_merge(
        raw,
        {
            "codex": {
                "bin": "/usr/bin/codex",
                "home": str(tmp_path / "codex-home"),
                "backend": cg.BACKEND_EXEC,
                "timeout_seconds": 5,
            },
            "policy": {
                "allowed_workspaces": [str(tmp_path / "repo")],
                "allow_workspace_write": False,
                "require_git_workspace": False,
            },
        },
    )
    raw = cg._deep_merge(raw, overrides)
    return cg.GatewayConfig(home=tmp_path, raw=raw)


@pytest.fixture
def workspace(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    return repo


class TestRedaction:
    def test_redacts_bearer_env_and_query_secrets(self):
        text = (
            "Authorization: Bearer abc.def "
            "OPENAI_API_KEY=sk-secret "
            "https://x.test/cb?token=tok123&ok=1"
        )

        redacted = cg.redact_secret_text(text)

        assert "abc.def" not in redacted
        assert "sk-secret" not in redacted
        assert "tok123" not in redacted
        assert "Authorization: Bearer [REDACTED]" in redacted
        assert "OPENAI_API_KEY=[REDACTED]" in redacted

    def test_redaction_handles_none_truncation_and_private_keys(self):
        key = "-----BEGIN PRIVATE KEY-----\nabc123\n-----END PRIVATE KEY-----"

        assert cg.redact_secret_text(None) == ""
        assert cg.redact_secret_text("abcdef", max_chars=3) == "abc...[truncated]"
        assert cg.redact_secret_text(key) == "[REDACTED_PRIVATE_KEY]"

    def test_prompt_preview_is_redacted_in_store(self, tmp_path, workspace):
        cfg = _config(tmp_path)
        store = cg.GatewayStore(cfg)

        task = store.create_task(
            mode=cg.READ_ONLY,
            workspace=workspace,
            prompt="use TOKEN=secret-value carefully",
            backend="codex_exec",
            model=None,
            sandbox="read-only",
            approval_policy="on-request",
            caller="test",
        )

        assert "secret-value" not in task["prompt_preview"]
        stored = store.get_task(task["id"])
        assert stored is not None
        assert "secret-value" not in stored["prompt_preview"]


class TestPolicyEngine:
    def test_requires_workspace_allowlist(self, tmp_path, workspace):
        cfg = _config(tmp_path, policy={"allowed_workspaces": []})

        with pytest.raises(PermissionError, match="allowed_workspaces"):
            cg.PolicyEngine(cfg).preflight(
                prompt="hi",
                workspace=str(workspace),
                mode=cg.READ_ONLY,
            )

    def test_rejects_empty_prompt(self, tmp_path, workspace):
        cfg = _config(tmp_path)

        with pytest.raises(ValueError, match="prompt is required"):
            cg.PolicyEngine(cfg).preflight(
                prompt="   ",
                workspace=str(workspace),
                mode=cg.READ_ONLY,
            )

    def test_rejects_workspace_escape(self, tmp_path, workspace):
        outside = tmp_path / "outside"
        outside.mkdir()
        cfg = _config(tmp_path)

        with pytest.raises(PermissionError, match="outside allowed_workspaces"):
            cg.PolicyEngine(cfg).preflight(
                prompt="hi",
                workspace=str(outside),
                mode=cg.READ_ONLY,
            )

    def test_rejects_workspace_write_until_enabled(self, tmp_path, workspace):
        cfg = _config(tmp_path)

        with pytest.raises(PermissionError, match="workspace_write mode is disabled"):
            cg.PolicyEngine(cfg).preflight(
                prompt="hi",
                workspace=str(workspace),
                mode=cg.WORKSPACE_WRITE,
            )

    def test_rejects_approval_policy_never(self, tmp_path, workspace):
        cfg = _config(tmp_path)

        with pytest.raises(PermissionError, match="approval_policy=never"):
            cg.PolicyEngine(cfg).preflight(
                prompt="hi",
                workspace=str(workspace),
                mode=cg.READ_ONLY,
                approval_policy="never",
            )

    def test_rejects_danger_full_access_sandbox(self, tmp_path, workspace):
        cfg = _config(tmp_path, codex={"read_only_sandbox": "danger-full-access"})

        with pytest.raises(PermissionError, match="danger-full-access"):
            cg.PolicyEngine(cfg).preflight(
                prompt="hi",
                workspace=str(workspace),
                mode=cg.READ_ONLY,
            )

    def test_rejects_prompt_over_max_chars(self, tmp_path, workspace):
        cfg = _config(tmp_path, codex={"max_prompt_chars": 3})

        with pytest.raises(ValueError, match="max_prompt_chars=3"):
            cg.PolicyEngine(cfg).preflight(
                prompt="too long",
                workspace=str(workspace),
                mode=cg.READ_ONLY,
            )

    def test_requires_git_workspace_when_enabled(self, tmp_path, workspace, monkeypatch):
        cfg = _config(tmp_path, policy={"require_git_workspace": True})

        class Proc:
            returncode = 1
            stderr = "not a repo"
            stdout = ""

        monkeypatch.setattr(cg.subprocess, "run", lambda *args, **kwargs: Proc())

        with pytest.raises(PermissionError, match="not a git repository"):
            cg.PolicyEngine(cfg).preflight(
                prompt="hi",
                workspace=str(workspace),
                mode=cg.READ_ONLY,
            )

    def test_rejects_dirty_worktree_for_write_mode(self, tmp_path, workspace, monkeypatch):
        cfg = _config(
            tmp_path,
            policy={"allow_workspace_write": True, "allow_dirty_worktree": False},
        )

        class Proc:
            returncode = 0
            stderr = ""
            stdout = " M file.py\n"

        monkeypatch.setattr(cg.subprocess, "run", lambda *args, **kwargs: Proc())

        with pytest.raises(PermissionError, match="uncommitted changes"):
            cg.PolicyEngine(cfg).preflight(
                prompt="hi",
                workspace=str(workspace),
                mode=cg.WORKSPACE_WRITE,
            )

    def test_write_mode_uses_workspace_sandbox_when_enabled(self, tmp_path, workspace):
        cfg = _config(
            tmp_path,
            policy={"allow_workspace_write": True, "allow_dirty_worktree": True},
        )

        result = cg.PolicyEngine(cfg).preflight(
            prompt="hi",
            workspace=str(workspace),
            mode=cg.WORKSPACE_WRITE,
        )

        assert result.workspace == workspace.resolve()
        assert result.sandbox == "workspace-write"
        assert result.approval_policy == "on-request"


class TestEnvironment:
    def test_build_codex_env_strips_credential_shaped_vars(self, tmp_path, monkeypatch):
        cfg = _config(tmp_path)
        monkeypatch.setenv("PATH", "/bin")
        monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
        monkeypatch.setenv("CUSTOM_TOKEN", "secret-token")
        monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
        monkeypatch.setenv("LANG", "C.UTF-8")

        env = cg.build_codex_env(cfg)

        assert env["PATH"] == "/bin"
        assert env["LANG"] == "C.UTF-8"
        assert env["CODEX_HOME"] == str(tmp_path / "codex-home")
        assert "OPENAI_API_KEY" not in env
        assert "CUSTOM_TOKEN" not in env
        assert "SSH_AUTH_SOCK" not in env

    def test_pid_helpers_cover_invalid_and_os_fallback_paths(self, monkeypatch):
        monkeypatch.setattr(cg, "psutil", None)
        assert cg._pid_is_alive(0) is False
        assert cg._terminate_pid(0, None) is False
        monkeypatch.setattr(cg.os, "kill", lambda pid, sig: None)
        assert cg._pid_is_alive(123) is True
        assert cg._pid_identity_matches(123, None) is False
        assert cg._terminate_pid(123, None) is False

    def test_pid_helpers_return_false_on_os_errors(self, monkeypatch):
        monkeypatch.setattr(cg, "psutil", None)

        def fail(pid, sig):
            raise OSError("missing")

        monkeypatch.setattr(cg.os, "kill", fail)
        assert cg._pid_is_alive(123) is False
        assert cg._terminate_pid(123, None) is False

    def test_pid_identity_requires_exact_create_time(self, monkeypatch):
        monkeypatch.setattr(cg, "_process_create_time", lambda pid: 100.25)

        assert cg._pid_identity_matches(123, 100.25) is True
        assert cg._pid_identity_matches(123, 100.20) is False


class TestTaskRunner:
    def test_owner_filters_task_reads_lists_events_and_cancel(self, tmp_path, workspace):
        cfg = _config(tmp_path, policy={"max_concurrent_tasks": 10})
        store = cg.GatewayStore(cfg)
        owned = store.create_task(
            mode=cg.READ_ONLY,
            workspace=workspace,
            prompt="owned",
            backend="codex_exec",
            model=None,
            sandbox="read-only",
            approval_policy="on-request",
            caller="test",
            owner_id="owner-a",
        )
        other = store.create_task(
            mode=cg.READ_ONLY,
            workspace=workspace,
            prompt="other",
            backend="codex_exec",
            model=None,
            sandbox="read-only",
            approval_policy="on-request",
            caller="test",
            owner_id="owner-b",
        )

        assert store.get_task(owned["id"], owner_id="owner-a") is not None
        assert store.get_task(owned["id"], owner_id="owner-b") is None
        assert [task["id"] for task in store.list_tasks(owner_id="owner-a")] == [owned["id"]]
        assert store.list_events(owned["id"], owner_id="owner-b") == []
        assert cg.TaskRunner(cfg, store).cancel_task(owned["id"], owner_id="owner-b")["ok"] is False
        assert cg.TaskRunner(cfg, store).cancel_task(owned["id"], owner_id="owner-a")["ok"] is True
        assert store.get_task(other["id"], owner_id="owner-b")["status"] == "queued"

    def test_create_task_max_active_reservation_is_atomic(self, tmp_path, workspace):
        cfg = _config(tmp_path)
        store = cg.GatewayStore(cfg)
        store.create_task(
            mode=cg.READ_ONLY,
            workspace=workspace,
            prompt="active",
            backend="codex_exec",
            model=None,
            sandbox="read-only",
            approval_policy="on-request",
            caller="test",
            max_active=1,
        )

        with pytest.raises(RuntimeError, match="max_concurrent_tasks=1 reached"):
            store.create_task(
                mode=cg.READ_ONLY,
                workspace=workspace,
                prompt="blocked",
                backend="codex_exec",
                model=None,
                sandbox="read-only",
                approval_policy="on-request",
                caller="test",
                max_active=1,
            )

    def test_rejects_when_max_concurrent_tasks_reached(self, tmp_path, workspace):
        cfg = _config(tmp_path, policy={"max_concurrent_tasks": 1})
        store = cg.GatewayStore(cfg)
        store.create_task(
            mode=cg.READ_ONLY,
            workspace=workspace,
            prompt="active task",
            backend="codex_exec",
            model=None,
            sandbox="read-only",
            approval_policy="on-request",
            caller="test",
        )

        with pytest.raises(RuntimeError, match="max_concurrent_tasks=1 reached"):
            cg.TaskRunner(cfg, store).start_task(
                prompt="new task",
                workspace=str(workspace),
                mode=cg.READ_ONLY,
                wait=True,
            )

    def test_reconciles_orphaned_running_task(self, tmp_path, workspace):
        cfg = _config(tmp_path)
        store = cg.GatewayStore(cfg)
        task = store.create_task(
            mode=cg.READ_ONLY,
            workspace=workspace,
            prompt="hi",
            backend="codex_exec",
            model=None,
            sandbox="read-only",
            approval_policy="on-request",
            caller="test",
        )
        store.update_task(
            task["id"],
            status="running",
            process_pid=999999999,
            process_create_time=123.0,
        )

        reconciled = store.reconcile_orphaned_tasks()
        updated = store.get_task(task["id"])

        assert reconciled == 1
        assert updated is not None
        assert updated["status"] == "failed"
        assert "process exited" in updated["error"]

    def test_reconcile_preserves_matching_pid_identity(self, tmp_path, workspace, monkeypatch):
        cfg = _config(tmp_path)
        store = cg.GatewayStore(cfg)
        task = store.create_task(
            mode=cg.READ_ONLY,
            workspace=workspace,
            prompt="hi",
            backend="codex_exec",
            model=None,
            sandbox="read-only",
            approval_policy="on-request",
            caller="test",
        )
        store.update_task(
            task["id"],
            status="running",
            process_pid=12345,
            process_create_time=123.0,
        )
        monkeypatch.setattr(cg, "_pid_identity_matches", lambda pid, ctime: True)

        assert store.reconcile_orphaned_tasks() == 0
        assert store.get_task(task["id"])["status"] == "running"

    def test_reconcile_fails_reused_pid_identity(self, tmp_path, workspace, monkeypatch):
        cfg = _config(tmp_path)
        store = cg.GatewayStore(cfg)
        task = store.create_task(
            mode=cg.READ_ONLY,
            workspace=workspace,
            prompt="hi",
            backend="codex_exec",
            model=None,
            sandbox="read-only",
            approval_policy="on-request",
            caller="test",
        )
        store.update_task(
            task["id"],
            status="running",
            process_pid=12345,
            process_create_time=123.0,
        )
        monkeypatch.setattr(cg, "_pid_identity_matches", lambda pid, ctime: False)

        assert store.reconcile_orphaned_tasks() == 1
        assert store.get_task(task["id"])["status"] == "failed"

    def test_reconcile_skips_starting_running_task_without_pid_identity(self, tmp_path, workspace):
        cfg = _config(tmp_path)
        store = cg.GatewayStore(cfg)
        task = store.create_task(
            mode=cg.READ_ONLY,
            workspace=workspace,
            prompt="hi",
            backend="codex_exec",
            model=None,
            sandbox="read-only",
            approval_policy="on-request",
            caller="test",
        )
        store.update_task(task["id"], status="running", process_pid=None, process_create_time=None)

        assert store.reconcile_orphaned_tasks() == 0
        assert store.get_task(task["id"])["status"] == "running"

    def test_start_task_uses_argument_array_and_records_result(
        self,
        tmp_path,
        workspace,
        monkeypatch,
    ):
        cfg = _config(tmp_path)
        calls = {}

        class FakeProcess:
            pid = 4321
            returncode = 0

            def __init__(self, cmd, **kwargs):
                calls["cmd"] = cmd
                calls["kwargs"] = kwargs

            def communicate(self, timeout=None):
                calls["timeout"] = timeout
                return ('{"type":"agent_message","text":"done"}\n', "")

            def poll(self):
                return None

        monkeypatch.setattr(cg.subprocess, "Popen", FakeProcess)

        task = cg.TaskRunner(cfg, cg.GatewayStore(cfg)).start_task(
            prompt="summarize",
            workspace=str(workspace),
            mode=cg.READ_ONLY,
            wait=True,
        )

        assert task["status"] == "completed"
        assert calls["cmd"][:2] == ["/usr/bin/codex", "exec"]
        assert "--json" in calls["cmd"]
        assert "-C" in calls["cmd"]
        assert str(workspace.resolve()) in calls["cmd"]
        assert "-a" not in calls["cmd"]
        assert 'ask_for_approval="on-request"' in calls["cmd"]
        assert 'approvals_reviewer="user"' in calls["cmd"]
        assert "summarize" == calls["cmd"][-1]
        assert calls["kwargs"]["cwd"] == str(workspace.resolve())
        assert calls["kwargs"]["env"]["CODEX_HOME"] == str(tmp_path / "codex-home")
        assert calls["kwargs"]["stdin"] is cg.subprocess.DEVNULL
        assert calls["timeout"] == 5

    def test_process_start_event_does_not_store_raw_prompt(
        self,
        tmp_path,
        workspace,
        monkeypatch,
    ):
        cfg = _config(tmp_path)
        store = cg.GatewayStore(cfg)

        class FakeProcess:
            pid = 4321
            returncode = 0

            def __init__(self, cmd, **kwargs):
                pass

            def communicate(self, timeout=None):
                return ('{"type":"agent_message","text":"done"}\n', "")

            def poll(self):
                return None

        monkeypatch.setattr(cg.subprocess, "Popen", FakeProcess)
        task = cg.TaskRunner(cfg, store).start_task(
            prompt="do not log PRIVATE_TOKEN=secret-in-command",
            workspace=str(workspace),
            mode=cg.READ_ONLY,
            wait=True,
        )

        process_start = next(
            event for event in store.list_events(task["id"]) if event["type"] == "process_start"
        )
        argv_text = " ".join(process_start["data"]["argv"])
        assert "secret-in-command" not in argv_text
        assert "do not log" not in argv_text
        assert "[PROMPT sha256=" in argv_text

    def test_failed_process_redacts_stderr(self, tmp_path, workspace, monkeypatch):
        cfg = _config(tmp_path)

        class FakeProcess:
            pid = 4321
            returncode = 1

            def __init__(self, cmd, **kwargs):
                pass

            def communicate(self, timeout=None):
                return ("", "OPENAI_API_KEY=sk-secret failed")

            def poll(self):
                return None

        monkeypatch.setattr(cg.subprocess, "Popen", FakeProcess)

        task = cg.TaskRunner(cfg, cg.GatewayStore(cfg)).start_task(
            prompt="summarize",
            workspace=str(workspace),
            mode=cg.READ_ONLY,
            wait=True,
        )

        assert task["status"] == "failed"
        assert "sk-secret" not in json.dumps(task)

    def test_process_start_failure_records_failed_task(self, tmp_path, workspace, monkeypatch):
        cfg = _config(tmp_path)

        def fail_start(*args, **kwargs):
            raise OSError("OPENAI_API_KEY=sk-secret missing executable")

        monkeypatch.setattr(cg.subprocess, "Popen", fail_start)

        task = cg.TaskRunner(cfg, cg.GatewayStore(cfg)).start_task(
            prompt="summarize",
            workspace=str(workspace),
            mode=cg.READ_ONLY,
            wait=True,
        )

        assert task["status"] == "failed"
        assert "sk-secret" not in json.dumps(task)

    def test_cancel_terminates_persisted_pid(self, tmp_path, workspace, monkeypatch):
        cfg = _config(tmp_path)
        store = cg.GatewayStore(cfg)
        task = store.create_task(
            mode=cg.READ_ONLY,
            workspace=workspace,
            prompt="hi",
            backend="codex_exec",
            model=None,
            sandbox="read-only",
            approval_policy="on-request",
            caller="test",
        )
        store.update_task(
            task["id"],
            status="running",
            process_pid=12345,
            process_create_time=123.0,
        )
        called = {}
        monkeypatch.setattr(cg, "_pid_identity_matches", lambda pid, ctime: True)
        monkeypatch.setattr(
            cg,
            "_terminate_pid",
            lambda pid, ctime: called.setdefault("args", (pid, ctime)) or True,
        )

        result = cg.TaskRunner(cfg, store).cancel_task(task["id"])

        assert result["ok"] is True
        assert called["args"] == (12345, 123.0)
        assert store.get_task(task["id"])["status"] == "cancelled"

    def test_cancelled_task_is_not_overwritten_by_process_exit(self, tmp_path, workspace, monkeypatch):
        cfg = _config(tmp_path)
        store = cg.GatewayStore(cfg)
        runner = cg.TaskRunner(cfg, store)
        monkeypatch.setattr(cg, "_process_create_time", lambda pid: 123.0)
        monkeypatch.setattr(cg, "_pid_identity_matches", lambda pid, ctime: True)

        class FakeProcess:
            pid = 4321
            returncode = -15

            def __init__(self, cmd, **kwargs):
                self.terminated = False

            def communicate(self, timeout=None):
                task_id = store.list_tasks(limit=1)[0]["id"]
                runner.cancel_task(task_id)
                return ("", "")

            def poll(self):
                return None

            def terminate(self):
                self.terminated = True

        monkeypatch.setattr(cg.subprocess, "Popen", FakeProcess)

        task = runner.start_task(
            prompt="summarize",
            workspace=str(workspace),
            mode=cg.READ_ONLY,
            wait=True,
        )

        assert task["status"] == "cancelled"
        assert {event["type"] for event in store.list_events(task["id"])} >= {
            "task_cancelled",
            "process_exit_after_cancel",
        }

    def test_cancel_missing_and_terminal_tasks(self, tmp_path, workspace):
        cfg = _config(tmp_path)
        store = cg.GatewayStore(cfg)
        runner = cg.TaskRunner(cfg, store)
        assert runner.cancel_task("missing")["ok"] is False

        task = store.create_task(
            mode=cg.READ_ONLY,
            workspace=workspace,
            prompt="hi",
            backend="codex_exec",
            model=None,
            sandbox="read-only",
            approval_policy="on-request",
            caller="test",
        )
        store.update_task(task["id"], status="completed", completed_at=1.0)

        result = runner.cancel_task(task["id"])

        assert result["ok"] is True
        assert result["already_terminal"] is True


class TestConfigAndCommands:
    def test_gateway_home_defaults_to_user_home(self, tmp_path, monkeypatch):
        monkeypatch.delenv("HERMES_CODEX_GATEWAY_HOME", raising=False)
        monkeypatch.setenv("HOME", str(tmp_path))

        assert cg.gateway_home() == tmp_path / ".hermes-codex-gateway"

    def test_init_writes_private_config_and_token(self, tmp_path, workspace, monkeypatch):
        home = tmp_path / "gateway-home"
        monkeypatch.setenv("HERMES_CODEX_GATEWAY_HOME", str(home))

        path = cg.write_default_config(workspace=workspace, allow_write=True, force=True)
        cfg = cg.load_config(path)
        token = cg.read_gateway_token(cfg)

        assert path == home / "config.yaml"
        assert token
        assert cfg.allowed_workspaces == [workspace.resolve()]
        assert cfg.allow_workspace_write is True

    def test_load_config_uses_custom_config_parent_as_home(self, tmp_path):
        import yaml

        config_dir = tmp_path / "custom-gateway"
        config_dir.mkdir()
        raw = cg._default_config(config_dir)
        config_path = config_dir / "config.yaml"
        config_path.write_text(yaml.safe_dump(raw), encoding="utf-8")

        cfg = cg.load_config(config_path)

        assert cfg.home == config_dir
        assert cfg.token_file == config_dir / "tokens" / "gateway-http.token"

    def test_existing_config_and_token_are_reused(self, tmp_path, workspace, monkeypatch):
        home = tmp_path / "gateway-home"
        monkeypatch.setenv("HERMES_CODEX_GATEWAY_HOME", str(home))
        path = cg.write_default_config(workspace=workspace, allow_write=False, force=True)
        token = cg.ensure_gateway_token(cg.load_config(path), rotate=False)

        reused_path = cg.write_default_config(workspace=workspace, allow_write=True, force=False)
        reused_token = cg.ensure_gateway_token(cg.load_config(path), rotate=False)

        assert reused_path == path
        assert reused_token == token

    def test_read_gateway_token_missing_returns_none(self, tmp_path):
        cfg = _config(tmp_path)

        assert cg.read_gateway_token(cfg) is None

    def test_default_approval_policy_never_is_invalid(self, tmp_path):
        cfg = _config(tmp_path, codex={"default_approval_policy": "never"})

        with pytest.raises(ValueError, match="never"):
            _ = cfg.default_approval_policy

    def test_mcp_server_registers_expected_tools(self, tmp_path, workspace):
        cfg = _config(tmp_path)

        server = cg.create_mcp_server(cfg)

        assert {
            "codex_health",
            "codex_capabilities",
            "codex_task_start",
            "codex_task_status",
            "codex_task_events",
            "codex_task_list",
            "codex_task_cancel",
            "codex_approval_list",
            "codex_approval_respond",
        }.issubset(set(server._tool_manager._tools))

    def test_main_health_outputs_json(self, tmp_path, capsys, monkeypatch):
        cfg = _config(tmp_path)
        config_path = tmp_path / "config.yaml"
        import yaml

        config_path.write_text(yaml.safe_dump(cfg.raw), encoding="utf-8")
        monkeypatch.setattr(
            cg,
            "health_check",
            lambda _cfg: {"ok": True, "codex_ok": True},
        )

        assert cg.main(["--config", str(config_path), "health"]) == 0
        out = json.loads(capsys.readouterr().out)
        assert out["ok"] is True

    def test_main_capabilities_and_probe_outputs_json(self, tmp_path, capsys, monkeypatch):
        cfg = _config(tmp_path)
        config_path = tmp_path / "config.yaml"
        import yaml

        config_path.write_text(yaml.safe_dump(cfg.raw), encoding="utf-8")
        monkeypatch.setattr(cg, "health_check", lambda _cfg: {"ok": True})
        monkeypatch.setattr(
            cg,
            "generate_app_server_schema",
            lambda _cfg: {"ok": True, "schema_file": "schema.json"},
        )

        assert cg.main(["--config", str(config_path), "capabilities"]) == 0
        capabilities = json.loads(capsys.readouterr().out)
        assert capabilities["security"]["max_concurrent_tasks"] == 1
        assert cg.main(["--config", str(config_path), "probe"]) == 0
        probe = json.loads(capsys.readouterr().out)
        assert probe["schema"]["ok"] is True

    def test_main_task_subcommands_use_runner(self, tmp_path, capsys, workspace):
        cfg = _config(tmp_path)
        config_path = tmp_path / "config.yaml"
        import yaml

        config_path.write_text(yaml.safe_dump(cfg.raw), encoding="utf-8")

        class Store:
            def get_task(self, task_id):
                return {"id": task_id, "status": "completed"}

            def list_events(self, task_id, after_id=0, limit=100):
                return [{"id": after_id + 1, "task_id": task_id, "limit": limit}]

            def list_tasks(self, limit=20):
                return [{"id": "ct_1", "limit": limit}]

        class Runner:
            store = Store()

            def start_task(self, **kwargs):
                return {"id": "ct_started", "workspace": kwargs["workspace"]}

            def cancel_task(self, task_id):
                return {"ok": True, "task_id": task_id}

        original_runner = cg._runner
        cg._runner = lambda _cfg: Runner()
        try:
            assert (
                cg.main(
                    [
                        "--config",
                        str(config_path),
                        "task",
                        "start",
                        "hi",
                        "--workspace",
                        str(workspace),
                    ]
                )
                == 0
            )
            assert json.loads(capsys.readouterr().out)["id"] == "ct_started"
            assert cg.main(["--config", str(config_path), "task", "status", "ct_1"]) == 0
            assert json.loads(capsys.readouterr().out)["status"] == "completed"
            assert cg.main(["--config", str(config_path), "task", "events", "ct_1", "--after-id", "4"]) == 0
            assert json.loads(capsys.readouterr().out)[0]["id"] == 5
            assert cg.main(["--config", str(config_path), "task", "list", "--limit", "3"]) == 0
            assert json.loads(capsys.readouterr().out)[0]["limit"] == 3
            assert cg.main(["--config", str(config_path), "task", "cancel", "ct_1"]) == 0
            assert json.loads(capsys.readouterr().out)["task_id"] == "ct_1"
        finally:
            cg._runner = original_runner


class TestHealthAndProbe:
    def test_health_check_success_and_capabilities(self, tmp_path, monkeypatch):
        cfg = _config(tmp_path)
        cg.ensure_gateway_token(cfg)

        class Proc:
            returncode = 0
            stdout = "codex-cli 1.2.3"
            stderr = ""

        monkeypatch.setattr(cg.subprocess, "run", lambda *args, **kwargs: Proc())

        health = cg.health_check(cfg)
        caps = cg.capabilities(cfg)

        assert health["ok"] is True
        assert health["codex_version"] == "codex-cli 1.2.3"
        assert caps["http"]["auth"] == "bearer"

    def test_health_check_failure_and_exception(self, tmp_path, monkeypatch):
        cfg = _config(tmp_path)

        class Proc:
            returncode = 2
            stdout = ""
            stderr = "bad codex"

        monkeypatch.setattr(cg.subprocess, "run", lambda *args, **kwargs: Proc())
        assert cg.health_check(cfg)["error"] == "bad codex"

        def explode(*args, **kwargs):
            raise OSError("missing codex")

        monkeypatch.setattr(cg.subprocess, "run", explode)
        assert "missing codex" in cg.health_check(cfg)["error"]

    def test_generate_app_server_schema_success(self, tmp_path, monkeypatch):
        cfg = _config(tmp_path)

        class Proc:
            returncode = 0
            stdout = "generated"
            stderr = ""

        def fake_run(cmd, **kwargs):
            out = Path(cmd[cmd.index("--out") + 1])
            out.mkdir(parents=True, exist_ok=True)
            (out / "codex_app_server_protocol.v2.schemas.json").write_text("{}", encoding="utf-8")
            return Proc()

        monkeypatch.setattr(cg.subprocess, "run", fake_run)

        result = cg.generate_app_server_schema(cfg)

        assert result["ok"] is True
        assert result["schema_file"].endswith("codex_app_server_protocol.v2.schemas.json")


class TestHTTPHandler:
    def _server(self, cfg):
        store = cg.GatewayStore(cfg)

        class Runner:
            def __init__(self):
                self.store = store

            def start_task(self, **kwargs):
                return {
                    "id": "ct_http",
                    "status": "queued",
                    "workspace": kwargs["workspace"],
                    "caller": kwargs["caller"],
                    "owner_id": kwargs["owner_id"],
                }

            def cancel_task(self, task_id, **kwargs):
                return {"ok": True, "task_id": task_id, "owner_id": kwargs["owner_id"]}

        class Handler(cg._GatewayHTTPHandler):
            pass

        Handler.runner = Runner()
        Handler.config = cfg
        Handler.token = "secret-token"
        Handler.owner_id = cg._http_owner_id("secret-token")
        server = cg.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, store

    def _request(self, server, path, *, token=True, data=None, method=None):
        url = f"http://127.0.0.1:{server.server_port}{path}"
        headers = {}
        body = None
        if token:
            headers["Authorization"] = "Bearer secret-token"
        if data is not None:
            body = json.dumps(data).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=5) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def test_http_get_and_post_routes(self, tmp_path, workspace, monkeypatch):
        cfg = _config(tmp_path)
        monkeypatch.setattr(cg, "health_check", lambda _cfg: {"ok": True})
        server, store = self._server(cfg)
        task = store.create_task(
            mode=cg.READ_ONLY,
            workspace=workspace,
            prompt="hi",
            backend="codex_exec",
            model=None,
            sandbox="read-only",
            approval_policy="on-request",
            caller="test",
            owner_id=cg._http_owner_id("secret-token"),
        )
        try:
            status, ready = self._request(server, "/readyz", token=False)
            assert status == 200
            assert ready["ok"] is True
            status, caps = self._request(server, "/v1/capabilities")
            assert status == 200
            assert "codex_task_start" in caps["mcp_tools"]
            status, tasks = self._request(server, "/v1/tasks")
            assert tasks["tasks"][0]["id"] == task["id"]
            status, one = self._request(server, f"/v1/tasks/{task['id']}")
            assert one["task"]["id"] == task["id"]
            status, events = self._request(server, f"/v1/tasks/{task['id']}/events")
            assert events["events"][0]["task_id"] == task["id"]
            status, created = self._request(
                server,
                "/v1/tasks",
                data={
                    "prompt": "hi",
                    "workspace": str(workspace),
                    "wait": False,
                    "caller": "spoofed-caller",
                },
            )
            assert status == 202
            assert created["task"]["caller"] == "http"
            assert created["task"]["owner_id"] == cg._http_owner_id("secret-token")
            status, cancelled = self._request(server, "/v1/tasks/ct_http/cancel", data={})
            assert cancelled["task_id"] == "ct_http"
            assert cancelled["owner_id"] == cg._http_owner_id("secret-token")
        finally:
            server.shutdown()
            server.server_close()

    def test_http_error_routes(self, tmp_path):
        cfg = _config(tmp_path)
        server, _store = self._server(cfg)
        try:
            with pytest.raises(urllib.error.HTTPError) as unauthorized:
                self._request(server, "/v1/tasks", token=False)
            assert unauthorized.value.code == 401

            with pytest.raises(urllib.error.HTTPError) as missing:
                self._request(server, "/v1/tasks/missing")
            assert missing.value.code == 404

            with pytest.raises(urllib.error.HTTPError) as not_found:
                self._request(server, "/missing")
            assert not_found.value.code == 404
        finally:
            server.shutdown()
            server.server_close()

    def test_run_http_server_refuses_non_loopback(self, tmp_path):
        cfg = _config(tmp_path, server={"host": "0.0.0.0"})

        with pytest.raises(SystemExit, match="non-loopback"):
            cg.run_http_server(cfg)
