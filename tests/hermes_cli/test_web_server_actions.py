"""Tests for dashboard background actions."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from hermes_cli import web_server


@pytest.fixture(autouse=True)
def isolate_action_state(tmp_path, monkeypatch):
    monkeypatch.setattr(web_server, "_ACTION_LOG_DIR", tmp_path)
    web_server._ACTION_PROCS.clear()
    try:
        yield
    finally:
        web_server._ACTION_PROCS.clear()


@pytest.mark.asyncio
async def test_restart_gateway_returns_spawned_action(monkeypatch):
    proc = SimpleNamespace(pid=4321)

    def fake_spawn(subcommand, name):
        assert subcommand == ["gateway", "restart"]
        assert name == "gateway-restart"
        return proc

    monkeypatch.setattr(web_server, "_spawn_hermes_action", fake_spawn)

    result = await web_server.restart_gateway()

    assert result == {"ok": True, "pid": 4321, "name": "gateway-restart"}


@pytest.mark.asyncio
async def test_action_status_reports_finished_process_and_tails_log(tmp_path):
    log_path = tmp_path / "gateway-restart.log"
    log_path.write_text("first\nsecond\nthird\n", encoding="utf-8")
    web_server._ACTION_PROCS["gateway-restart"] = SimpleNamespace(pid=4321, poll=lambda: 0)

    result = await web_server.get_action_status("gateway-restart", lines=2)

    assert result == {
        "name": "gateway-restart",
        "running": False,
        "exit_code": 0,
        "pid": 4321,
        "lines": ["second", "third"],
    }


@pytest.mark.asyncio
async def test_action_status_without_process_handle_is_terminal_unknown_exit(tmp_path):
    log_path = tmp_path / "gateway-restart.log"
    log_path.write_text("service recovered\n", encoding="utf-8")

    result = await web_server.get_action_status("gateway-restart", lines=20)

    assert result["name"] == "gateway-restart"
    assert result["running"] is False
    assert result["exit_code"] is None
    assert result["pid"] is None
    assert result["lines"] == ["service recovered"]


@pytest.mark.asyncio
async def test_action_status_rejects_unknown_action():
    with pytest.raises(HTTPException) as exc_info:
        await web_server.get_action_status("nope", lines=20)

    assert exc_info.value.status_code == 404
