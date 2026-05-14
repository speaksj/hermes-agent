"""Tests for Kanban -> gbrain reflection."""

from __future__ import annotations

from pathlib import Path

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_gbrain_reflection as reflection


class FakeSink:
    def __init__(self, *, fail: bool = False):
        self.fail = fail
        self.puts: list[tuple[str, str]] = []
        self.pages: dict[str, str] = {}

    def put_page(self, slug: str, content: str) -> None:
        if self.fail:
            raise RuntimeError("fake gbrain down")
        self.puts.append((slug, content))
        self.pages[slug] = content


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    kb._INITIALIZED_PATHS.clear()
    kb.init_db()
    return home


@pytest.fixture
def fake_reflection(monkeypatch):
    sink = FakeSink()
    monkeypatch.setenv("HERMES_KANBAN_GBRAIN_REFLECTION", "1")
    monkeypatch.setattr(reflection, "_DEFAULT_SINK", sink)
    return sink


def test_create_update_block_complete_reflects_same_task_slug(
    kanban_home, fake_reflection
):
    with kb.connect() as conn:
        task_id = kb.create_task(
            conn,
            title="Reflect K4",
            body="Mirror this task into gbrain.",
            assignee="Backend-Engineer",
            tenant="hermes-agent",
            workspace_kind="dir",
            workspace_path=str(kanban_home),
        )
        slug = reflection.task_page_slug(task_id)
        assert slug in fake_reflection.pages
        assert "status: \"ready\"" in fake_reflection.pages[slug]
        assert "Mirror this task into gbrain." in fake_reflection.pages[slug]

        assert kb.assign_task(conn, task_id, "Reviewer")
        assert "assignee: \"reviewer\"" in fake_reflection.pages[slug]

        kb.add_comment(conn, task_id, "operator", "needs a fake-sink test")
        assert "needs a fake-sink test" in fake_reflection.pages[slug]

        assert kb.block_task(conn, task_id, reason="waiting for review")
        assert "status: \"blocked\"" in fake_reflection.pages[slug]
        assert "waiting for review" in fake_reflection.pages[slug]

        assert kb.complete_task(
            conn,
            task_id,
            result="done",
            summary="reflection path shipped",
            metadata={"tests": ["fake-sink"]},
        )
        page = fake_reflection.pages[slug]
        assert "status: \"done\"" in page
        assert "reflection path shipped" in page
        assert "done" in page

    assert set(fake_reflection.pages) == {
        slug,
        reflection.board_page_slug("default"),
    }
    task_writes = [s for s, _ in fake_reflection.puts if s == slug]
    assert len(task_writes) >= 5


def test_reflection_payload_contains_relations_runs_events_and_comments(kanban_home):
    with kb.connect() as conn:
        parent = kb.create_task(conn, title="Parent")
        child = kb.create_task(
            conn,
            title="Child",
            body="Child body",
            assignee="Worker",
            parents=[parent],
        )
        kb.add_comment(conn, child, "operator", "comment body")
        kb.complete_task(conn, parent, summary="parent done")

        payload = reflection.collect_task_payload(conn, child, board="default")
        page_a = reflection.render_task_page(payload)
        page_b = reflection.render_task_page(payload)

    assert payload["slug"] == reflection.task_page_slug(child)
    assert payload["parents"] == [parent]
    assert payload["children"] == []
    assert any(e["kind"] == "commented" for e in payload["events"])
    assert "comment body" in page_a
    assert f"[[kanban/tasks/{parent}|{parent}]]" in page_a
    assert page_a == page_b


def test_reflection_rerun_upserts_the_same_slug(kanban_home):
    sink = FakeSink()
    with kb.connect() as conn:
        task_id = kb.create_task(conn, title="Idempotent")
        first = reflection.reflect_task(conn, task_id, sink=sink)
        second = reflection.reflect_task(conn, task_id, sink=sink)

    assert [p.slug for p in first] == [p.slug for p in second]
    assert set(sink.pages) == {
        reflection.task_page_slug(task_id),
        reflection.board_page_slug("default"),
    }
    task_writes = [
        slug for slug, _ in sink.puts if slug == reflection.task_page_slug(task_id)
    ]
    assert len(task_writes) == 2


def test_reflection_failure_does_not_break_kanban_lifecycle(
    kanban_home, monkeypatch, caplog
):
    sink = FakeSink(fail=True)
    monkeypatch.setenv("HERMES_KANBAN_GBRAIN_REFLECTION", "1")
    monkeypatch.setattr(reflection, "_DEFAULT_SINK", sink)

    with kb.connect() as conn:
        task_id = kb.create_task(conn, title="Survives gbrain outage")
        assert kb.get_task(conn, task_id).status == "ready"
        assert kb.block_task(conn, task_id, reason="still commits")
        assert kb.get_task(conn, task_id).status == "blocked"

    assert any(
        "kanban gbrain reflection failed" in rec.getMessage()
        for rec in caplog.records
    )
