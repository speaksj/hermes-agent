import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from hermes_cli import codex_gateway as cg


def _config(tmp_path: Path, **overrides):
    raw = cg._default_config(tmp_path)
    raw = cg._deep_merge(
        raw,
        {
            "codex": {
                "bin": "/usr/bin/codex",
                "home": str(tmp_path / "codex-home"),
                "backend": cg.BACKEND_APP_SERVER,
                "fallback_backend": cg.BACKEND_EXEC,
                "allow_app_server_read_only": True,
                "timeout_seconds": 5,
                "approval_timeout_seconds": 0.1,
            },
            "policy": {
                "allowed_workspaces": [str(tmp_path / "repo")],
                "allow_workspace_write": True,
                "allow_dirty_worktree": True,
                "require_git_workspace": False,
                "max_concurrent_tasks": 10,
            },
        },
    )
    raw = cg._deep_merge(raw, overrides)
    return cg.GatewayConfig(home=tmp_path, raw=raw)


def _workspace(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    return repo


class FakeSession:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.interrupted = False
        self.closed = False
        self.thread_id = "thread_fake"

    def ensure_started(self):
        return self.thread_id

    def run_turn(self, user_input, turn_timeout=600.0):
        on_event = self.kwargs.get("on_event")
        if on_event:
            on_event({"method": "turn/started", "params": {"turn": {"id": "turn_fake"}}})
            on_event(
                {
                    "method": "item/completed",
                    "params": {
                        "item": {
                            "type": "agentMessage",
                            "id": "msg_fake",
                            "text": f"done: {user_input}",
                        }
                    },
                }
            )
        return SimpleNamespace(
            final_text=f"done: {user_input}",
            projected_messages=[{"role": "assistant", "content": f"done: {user_input}"}],
            tool_iterations=1,
            interrupted=False,
            error=None,
            thread_id=self.thread_id,
            turn_id="turn_fake",
        )

    def request_interrupt(self):
        self.interrupted = True

    def close(self):
        self.closed = True


def test_app_server_backend_completion_persists_result_and_events(tmp_path, monkeypatch):
    workspace = _workspace(tmp_path)
    cfg = _config(tmp_path)
    sessions = []

    def make_session(**kwargs):
        session = FakeSession(**kwargs)
        sessions.append(session)
        return session

    monkeypatch.setattr(cg, "make_codex_app_server_session", make_session)

    task = cg.TaskRunner(cfg, cg.GatewayStore(cfg)).start_task(
        prompt="summarize",
        workspace=str(workspace),
        mode=cg.READ_ONLY,
        wait=True,
    )

    assert task["backend"] == cg.BACKEND_APP_SERVER
    assert task["status"] == "completed"
    assert task["codex_thread_id"] == "thread_fake"
    assert task["codex_turn_id"] == "turn_fake"
    assert task["result"]["final_message_preview"] == "done: summarize"
    assert Path(task["result"]["final_message_path"]).read_text(encoding="utf-8") == "done: summarize"
    events = cg.GatewayStore(cfg).list_events(task["id"])
    assert {event["type"] for event in events} >= {
        "app_server_start",
        "codex_app_server_event",
        "task_finished",
    }
    assert sessions[0].kwargs["cwd"] == str(workspace.resolve())
    assert sessions[0].kwargs["codex_home"] == str(tmp_path / "codex-home")


def test_app_server_approval_timeout_fails_closed_and_records_rows(tmp_path, monkeypatch):
    workspace = _workspace(tmp_path)
    cfg = _config(tmp_path, codex={"approval_timeout_seconds": 0.05})

    class ApprovalSession(FakeSession):
        def run_turn(self, user_input, turn_timeout=600.0):
            decision = self.kwargs["approval_callback"](
                "sudo rm -rf /tmp/nope",
                "Codex requests a destructive command",
                False,
            )
            return SimpleNamespace(
                final_text=f"decision={decision}",
                projected_messages=[],
                tool_iterations=0,
                interrupted=False,
                error=None,
                thread_id=self.thread_id,
                turn_id="turn_approval",
            )

    monkeypatch.setattr(cg, "make_codex_app_server_session", lambda **kwargs: ApprovalSession(**kwargs))
    store = cg.GatewayStore(cfg)

    task = cg.TaskRunner(cfg, store).start_task(
        prompt="needs approval",
        workspace=str(workspace),
        mode=cg.READ_ONLY,
        wait=True,
    )

    approvals = store.list_approvals(task_id=task["id"])
    assert task["status"] == "completed"
    assert approvals[0]["status"] == "denied"
    assert approvals[0]["risk_tier"] == 4
    assert approvals[0]["response"]["responder"] == "timeout"
    assert "decision=deny" in task["result"]["final_message_preview"]


def test_app_server_approval_response_resumes_with_session_choice(tmp_path, monkeypatch):
    workspace = _workspace(tmp_path)
    cfg = _config(tmp_path, codex={"approval_timeout_seconds": 2})

    class ApprovalSession(FakeSession):
        def run_turn(self, user_input, turn_timeout=600.0):
            decision = self.kwargs["approval_callback"](
                "apply_patch",
                "modify tracked file",
                False,
            )
            return SimpleNamespace(
                final_text=f"decision={decision}",
                projected_messages=[],
                tool_iterations=0,
                interrupted=False,
                error=None,
                thread_id=self.thread_id,
                turn_id="turn_approval",
            )

    monkeypatch.setattr(cg, "make_codex_app_server_session", lambda **kwargs: ApprovalSession(**kwargs))
    store = cg.GatewayStore(cfg)

    def approve_when_pending():
        deadline = time.time() + 1
        while time.time() < deadline:
            pending = store.list_approvals(status="pending")
            if pending:
                store.respond_approval(pending[0]["id"], decision="session", responder="test")
                return
            time.sleep(0.01)

    thread = threading.Thread(target=approve_when_pending)
    thread.start()
    task = cg.TaskRunner(cfg, store).start_task(
        prompt="needs approval",
        workspace=str(workspace),
        mode=cg.READ_ONLY,
        wait=True,
    )
    thread.join(timeout=1)

    assert task["status"] == "completed"
    assert "decision=session" in task["result"]["final_message_preview"]
    approvals = store.list_approvals(task_id=task["id"])
    assert approvals[0]["status"] == "approved"
    assert approvals[0]["response"]["codex_choice"] == "session"


def test_app_server_backend_cancel_interrupts_active_session(tmp_path, monkeypatch):
    workspace = _workspace(tmp_path)
    cfg = _config(tmp_path)
    sessions = []

    class BlockingSession(FakeSession):
        def run_turn(self, user_input, turn_timeout=600.0):
            while not self.interrupted:
                time.sleep(0.01)
            return SimpleNamespace(
                final_text="",
                projected_messages=[],
                tool_iterations=0,
                interrupted=True,
                error="cancelled",
                thread_id=self.thread_id,
                turn_id="turn_cancel",
            )

    def make_session(**kwargs):
        session = BlockingSession(**kwargs)
        sessions.append(session)
        return session

    monkeypatch.setattr(cg, "make_codex_app_server_session", make_session)
    store = cg.GatewayStore(cfg)
    runner = cg.TaskRunner(cfg, store)
    task = runner.start_task(
        prompt="block",
        workspace=str(workspace),
        mode=cg.READ_ONLY,
        wait=False,
    )
    deadline = time.time() + 1
    while time.time() < deadline and not sessions:
        time.sleep(0.01)

    result = runner.cancel_task(task["id"])

    assert result["ok"] is True
    assert sessions[0].interrupted is True
    deadline = time.time() + 1
    while time.time() < deadline:
        if store.get_task(task["id"])["status"] == "cancelled":
            break
        time.sleep(0.01)
    assert store.get_task(task["id"])["status"] == "cancelled"


def test_app_server_failure_falls_back_to_exec_and_marks_degraded(tmp_path, monkeypatch):
    workspace = _workspace(tmp_path)
    cfg = _config(tmp_path)

    class BrokenSession(FakeSession):
        def ensure_started(self):
            raise RuntimeError("native unavailable")

    class FakeProcess:
        pid = 1234
        returncode = 0

        def __init__(self, cmd, **kwargs):
            self.cmd = cmd

        def communicate(self, timeout=None):
            return ('{"type":"agent_message","text":"fallback"}\n', "")

        def poll(self):
            return None

    monkeypatch.setattr(cg, "make_codex_app_server_session", lambda **kwargs: BrokenSession(**kwargs))
    monkeypatch.setattr(cg.subprocess, "Popen", FakeProcess)

    task = cg.TaskRunner(cfg, cg.GatewayStore(cfg)).start_task(
        prompt="fallback please",
        workspace=str(workspace),
        mode=cg.READ_ONLY,
        wait=True,
    )

    assert task["backend"] == cg.BACKEND_EXEC
    assert task["status"] == "degraded"
    assert task["result"]["returncode"] == 0


def test_app_server_failure_without_fallback_marks_failed(tmp_path, monkeypatch):
    workspace = _workspace(tmp_path)
    cfg = _config(tmp_path, codex={"fallback_backend": None})

    class BrokenSession(FakeSession):
        def ensure_started(self):
            raise RuntimeError("native unavailable")

    monkeypatch.setattr(cg, "make_codex_app_server_session", lambda **kwargs: BrokenSession(**kwargs))

    task = cg.TaskRunner(cfg, cg.GatewayStore(cfg)).start_task(
        prompt="no fallback",
        workspace=str(workspace),
        mode=cg.READ_ONLY,
        wait=True,
    )

    assert task["status"] == "failed"
    assert "native unavailable" in task["error"]


def test_gateway_config_native_backend_validation(tmp_path):
    native = cg.GatewayConfig(home=tmp_path, raw=cg._default_config(tmp_path))
    assert native.backend == cg.BACKEND_APP_SERVER
    assert native.fallback_backend == cg.BACKEND_EXEC

    bad_backend = cg.GatewayConfig(
        home=tmp_path,
        raw=cg._deep_merge(cg._default_config(tmp_path), {"codex": {"backend": "bad"}}),
    )
    try:
        _ = bad_backend.backend
    except ValueError as exc:
        assert "Unsupported codex.backend" in str(exc)
    else:
        raise AssertionError("expected invalid backend to raise")

    bad_fallback = cg.GatewayConfig(
        home=tmp_path,
        raw=cg._deep_merge(cg._default_config(tmp_path), {"codex": {"fallback_backend": "bad"}}),
    )
    try:
        _ = bad_fallback.fallback_backend
    except ValueError as exc:
        assert "Unsupported codex.fallback_backend" in str(exc)
    else:
        raise AssertionError("expected invalid fallback to raise")


def test_read_only_defaults_to_exec_when_app_server_read_only_not_allowed(tmp_path, monkeypatch):
    workspace = _workspace(tmp_path)
    cfg = _config(tmp_path, codex={"allow_app_server_read_only": False})

    class FakeProcess:
        pid = 1234
        returncode = 0

        def __init__(self, cmd, **kwargs):
            self.cmd = cmd

        def communicate(self, timeout=None):
            return ("", "")

        def poll(self):
            return None

    monkeypatch.setattr(cg.subprocess, "Popen", FakeProcess)

    task = cg.TaskRunner(cfg, cg.GatewayStore(cfg)).start_task(
        prompt="strict read",
        workspace=str(workspace),
        mode=cg.READ_ONLY,
        wait=True,
    )

    assert task["backend"] == cg.BACKEND_EXEC
    assert task["status"] == "completed"


def test_explicit_app_server_read_only_is_rejected_without_opt_in(tmp_path):
    workspace = _workspace(tmp_path)
    cfg = _config(tmp_path, codex={"allow_app_server_read_only": False})

    try:
        cg.TaskRunner(cfg, cg.GatewayStore(cfg)).start_task(
            prompt="strict read",
            workspace=str(workspace),
            mode=cg.READ_ONLY,
            backend=cg.BACKEND_APP_SERVER,
            wait=True,
        )
    except PermissionError as exc:
        assert "cannot enforce gateway read_only" in str(exc)
    else:
        raise AssertionError("expected explicit app-server read-only rejection")
