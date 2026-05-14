"""Tests for the optional codex app-server runtime gate.

These are unit tests for the api_mode rewriter and the wire-level transport
module. They do NOT require the `codex` CLI to be installed — that's
covered by a separate live test gated on `codex --version`.
"""

from __future__ import annotations

import pytest

from hermes_cli.runtime_provider import (
    _VALID_API_MODES,
    _maybe_apply_codex_app_server_runtime,
)


class TestApiModeRegistration:
    """The new api_mode must be registered or downstream parsing rejects it."""

    def test_codex_app_server_is_a_valid_api_mode(self) -> None:
        assert "codex_app_server" in _VALID_API_MODES

    def test_existing_api_modes_still_present(self) -> None:
        # Regression guard: don't accidentally delete other api_modes when
        # touching this set.
        for mode in (
            "chat_completions",
            "codex_responses",
            "anthropic_messages",
            "bedrock_converse",
        ):
            assert mode in _VALID_API_MODES


class TestMaybeApplyCodexAppServerRuntime:
    """The opt-in helper that rewrites api_mode → codex_app_server."""

    @pytest.mark.parametrize(
        "model_cfg",
        [
            None,
            {},
            {"openai_runtime": ""},
            {"openai_runtime": "auto"},
            {"openai_runtime": "AUTO"},
            {"other_key": "codex_app_server"},  # wrong key
        ],
    )
    def test_default_off_for_openai(self, model_cfg) -> None:
        """Default behavior is preserved when the flag is unset/auto."""
        got = _maybe_apply_codex_app_server_runtime(
            provider="openai", api_mode="chat_completions", model_cfg=model_cfg
        )
        assert got == "chat_completions"

    def test_opt_in_rewrites_openai(self) -> None:
        got = _maybe_apply_codex_app_server_runtime(
            provider="openai",
            api_mode="chat_completions",
            model_cfg={"openai_runtime": "codex_app_server"},
        )
        assert got == "codex_app_server"

    def test_opt_in_rewrites_openai_codex(self) -> None:
        got = _maybe_apply_codex_app_server_runtime(
            provider="openai-codex",
            api_mode="codex_responses",
            model_cfg={"openai_runtime": "codex_app_server"},
        )
        assert got == "codex_app_server"

    def test_case_insensitive(self) -> None:
        got = _maybe_apply_codex_app_server_runtime(
            provider="openai",
            api_mode="chat_completions",
            model_cfg={"openai_runtime": "Codex_App_Server"},
        )
        assert got == "codex_app_server"

    @pytest.mark.parametrize(
        "provider",
        [
            "anthropic",
            "openrouter",
            "xai",
            "qwen-oauth",
            "google-gemini-cli",
            "opencode-zen",
            "bedrock",
            "",
        ],
    )
    def test_other_providers_never_rerouted(self, provider) -> None:
        """Non-OpenAI providers MUST NOT be rerouted even with the flag set —
        codex's app-server can only run OpenAI/Codex auth flows."""
        got = _maybe_apply_codex_app_server_runtime(
            provider=provider,
            api_mode="anthropic_messages",
            model_cfg={"openai_runtime": "codex_app_server"},
        )
        assert got == "anthropic_messages", (
            f"provider={provider!r} should not be rerouted to codex_app_server"
        )


class TestCodexAppServerModule:
    """Module-surface tests for the JSON-RPC speaker. Don't require codex CLI."""

    def test_module_imports(self) -> None:
        from agent.transports import codex_app_server

        assert codex_app_server.MIN_CODEX_VERSION >= (0, 1, 0)
        assert callable(codex_app_server.parse_codex_version)
        assert callable(codex_app_server.check_codex_binary)

    def test_parse_codex_version_valid(self) -> None:
        from agent.transports.codex_app_server import parse_codex_version

        assert parse_codex_version("codex-cli 0.130.0") == (0, 130, 0)
        assert parse_codex_version("codex-cli 1.2.3 (extra metadata)") == (1, 2, 3)
        assert parse_codex_version("codex 99.0.1\n") == (99, 0, 1)

    def test_parse_codex_version_invalid(self) -> None:
        from agent.transports.codex_app_server import parse_codex_version

        assert parse_codex_version("nope") is None
        assert parse_codex_version("") is None
        assert parse_codex_version(None) is None  # type: ignore[arg-type]

    def test_check_binary_handles_missing_executable(self) -> None:
        from agent.transports.codex_app_server import check_codex_binary

        ok, msg = check_codex_binary(codex_bin="/nonexistent/codex/binary/path")
        assert ok is False
        assert "not found" in msg.lower() or "no such" in msg.lower()

    def test_codex_error_class_is_runtimeerror(self) -> None:
        from agent.transports.codex_app_server import CodexAppServerError

        err = CodexAppServerError(code=-32600, message="boom")
        assert isinstance(err, RuntimeError)
        assert "boom" in str(err)
        assert "-32600" in str(err)


class TestSpawnEnvIsolation:
    """The codex spawn must NOT rewrite HOME — codex's shell tool spawns
    subprocesses (gh, git, npm, aws, gcloud, ...) that need to find their
    config in the real user $HOME. CODEX_HOME isolates codex's own state,
    HOME stays unchanged.

    OpenClaw hit this footgun (openclaw/openclaw#81562) — they were
    rewriting HOME to a synthetic per-agent dir alongside CODEX_HOME,
    and then `gh auth status` / git config / etc. all broke inside codex
    shell calls. We avoid the same bug by only overlaying CODEX_HOME and
    RUST_LOG on top of os.environ.copy().
    """

    def test_spawn_env_preserves_HOME(self, monkeypatch):
        """The spawn env must contain the parent process's HOME unchanged.
        Verifies via a subprocess-monkey-patch."""
        import subprocess
        from agent.transports import codex_app_server as cas

        captured = {}

        class FakePopen:
            def __init__(self, cmd, *args, **kwargs):
                captured["env"] = kwargs.get("env", {}).copy()
                # Provide minimal Popen surface so __init__ doesn't crash
                # on attribute access during construction.
                self.stdin = None
                self.stdout = None
                self.stderr = None
                self.pid = 1
                self.returncode = None

            def poll(self):
                return None

            def terminate(self):
                pass

            def wait(self, timeout=None):
                return 0

            def kill(self):
                pass

        monkeypatch.setattr(subprocess, "Popen", FakePopen)
        monkeypatch.setenv("HOME", "/users/alice")

        client = cas.CodexAppServerClient(codex_bin="codex")
        client._closed = True  # so close() is a no-op

        # The spawn env must have HOME=/users/alice unchanged
        assert captured["env"].get("HOME") == "/users/alice", (
            f"HOME got rewritten in codex spawn env: "
            f"{captured['env'].get('HOME')!r}. Codex's shell tool's "
            "subprocesses (gh, git, aws, npm) need the user's real HOME."
        )

    def test_spawn_env_sets_CODEX_HOME_when_provided(self, monkeypatch):
        """CODEX_HOME isolation must still work — that's the whole point
        of the codex_home arg."""
        import subprocess
        from agent.transports import codex_app_server as cas

        captured = {}

        class FakePopen:
            def __init__(self, cmd, *args, **kwargs):
                captured["env"] = kwargs.get("env", {}).copy()
                self.stdin = None
                self.stdout = None
                self.stderr = None
                self.pid = 1
                self.returncode = None

            def poll(self):
                return None

            def terminate(self):
                pass

            def wait(self, timeout=None):
                return 0

            def kill(self):
                pass

        monkeypatch.setattr(subprocess, "Popen", FakePopen)
        monkeypatch.setenv("HOME", "/users/alice")

        client = cas.CodexAppServerClient(
            codex_bin="codex", codex_home="/tmp/profile/codex"
        )
        client._closed = True

        assert captured["env"].get("CODEX_HOME") == "/tmp/profile/codex"
        # And HOME still passes through unchanged
        assert captured["env"].get("HOME") == "/users/alice"


class TestCodexAppServerClientWireHelpers:
    def _client(self):
        from agent.transports import codex_app_server as cas

        client = cas.CodexAppServerClient.__new__(cas.CodexAppServerClient)
        client._codex_bin = "codex"
        client._next_id = 1
        client._pending = {}
        client._pending_lock = cas.threading.Lock()
        client._notifications = cas.queue.Queue()
        client._server_requests = cas.queue.Queue()
        client._stderr_lines = []
        client._stderr_lock = cas.threading.Lock()
        client._closed = False
        client._initialized = False
        return client

    def test_request_notify_respond_and_error_response_write_jsonl(self):
        client = self._client()
        sent = []

        def send(obj):
            sent.append(obj)
            if obj.get("method") == "initialize":
                client._dispatch({"id": obj["id"], "result": {"userAgent": "fake"}})

        client._send = send

        result = client.initialize(client_name="test", client_version="1.0")
        client.respond("srv-1", {"decision": "accept"})
        client.respond_error("srv-2", -32601, "nope", data={"x": 1})

        assert result == {"userAgent": "fake"}
        assert client._initialized is True
        assert sent[0]["method"] == "initialize"
        assert sent[1]["method"] == "initialized"
        assert sent[2] == {"id": "srv-1", "result": {"decision": "accept"}}
        assert sent[3]["error"]["data"] == {"x": 1}

    def test_initialize_rejects_second_handshake(self):
        client = self._client()
        client._initialized = True

        try:
            client.initialize()
        except RuntimeError as exc:
            assert "already initialized" in str(exc)
        else:
            raise AssertionError("expected already initialized failure")

    def test_request_raises_json_rpc_error_and_timeout_cleans_pending(self):
        from agent.transports import codex_app_server as cas

        client = self._client()

        def send_error(obj):
            client._dispatch(
                {
                    "id": obj["id"],
                    "error": {"code": 7, "message": "bad", "data": {"detail": True}},
                }
            )

        client._send = send_error
        try:
            client.request("turn/start", timeout=0.1)
        except cas.CodexAppServerError as exc:
            assert exc.code == 7
            assert exc.data == {"detail": True}
            assert "bad" in str(exc)
        else:
            raise AssertionError("expected CodexAppServerError")

        client._send = lambda obj: None
        try:
            client.request("never/replies", timeout=0.01)
        except TimeoutError as exc:
            assert "never/replies" in str(exc)
        else:
            raise AssertionError("expected timeout")
        assert client._pending == {}

    def test_dispatch_routes_notifications_server_requests_and_unknown_replies(self):
        client = self._client()

        client._dispatch({"method": "turn/completed", "params": {"ok": True}})
        client._dispatch({"id": "srv", "method": "item/commandExecution/requestApproval"})
        client._dispatch({"id": 99, "result": {"ignored": True}})

        assert client.take_notification()["method"] == "turn/completed"
        assert client.take_server_request()["method"].endswith("requestApproval")
        assert client.take_notification(timeout=0.01) is None
        assert client.take_server_request(timeout=0.01) is None

    def test_send_validates_closed_stdin_and_broken_pipe(self):
        client = self._client()

        class Stdin:
            closed = False

            def __init__(self):
                self.writes = []

            def write(self, data):
                self.writes.append(data)

            def flush(self):
                pass

        class Proc:
            stdin = Stdin()

        client._proc = Proc()
        client._send({"method": "ping"})
        assert client._proc.stdin.writes[0].endswith(b"\n")

        client._closed = True
        try:
            client._send({"method": "ping"})
        except RuntimeError as exc:
            assert "closed" in str(exc)
        else:
            raise AssertionError("expected closed client failure")

        client._closed = False
        client._proc.stdin = None
        try:
            client._send({"method": "ping"})
        except RuntimeError as exc:
            assert "stdin not available" in str(exc)
        else:
            raise AssertionError("expected missing stdin failure")

        class BrokenStdin(Stdin):
            def write(self, data):
                raise BrokenPipeError("gone")

        client._proc.stdin = BrokenStdin()
        try:
            client._send({"method": "ping"})
        except RuntimeError as exc:
            assert "stdin closed unexpectedly" in str(exc)
        else:
            raise AssertionError("expected broken pipe failure")

    def test_close_terminates_and_escalates_to_kill(self):
        import subprocess

        client = self._client()

        class Stdin:
            closed = False

            def __init__(self):
                self.closed_now = False

            def close(self):
                self.closed = True

        class Proc:
            def __init__(self):
                self.stdin = Stdin()
                self.terminated = False
                self.killed = False
                self.waits = 0

            def terminate(self):
                self.terminated = True

            def wait(self, timeout=None):
                self.waits += 1
                if self.waits == 1:
                    raise subprocess.TimeoutExpired("codex", timeout)
                return 0

            def kill(self):
                self.killed = True

        proc = Proc()
        client._proc = proc

        client.close(timeout=0.01)
        client.close(timeout=0.01)

        assert proc.stdin.closed is True
        assert proc.terminated is True
        assert proc.killed is True

    def test_stderr_tail_and_is_alive(self):
        client = self._client()
        client._stderr_lines = ["a", "b", "c"]

        class Proc:
            def poll(self):
                return None

        client._proc = Proc()

        assert client.stderr_tail(2) == ["b", "c"]
        assert client.is_alive() is True
