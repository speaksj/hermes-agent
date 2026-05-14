"""Best-effort Kanban -> gbrain reflection.

This module deliberately depends only on stdlib pieces.  gbrain is reached
through a small sink interface so Kanban imports and transactions never depend
on a Python gbrain package or a live brain.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional, Protocol


logger = logging.getLogger(__name__)

REFLECTION_SCHEMA_VERSION = "kanban-gbrain-v1"
DEFAULT_MAX_EVENTS = 20
DEFAULT_MAX_COMMENTS = 20
DEFAULT_MAX_RUNS = 8
DEFAULT_TIMEOUT_SECONDS = 5.0

_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off"}
_DEFAULT_SINK: Optional["GBrainSink"] = None


class GBrainSink(Protocol):
    """Minimal write surface used by the Kanban reflector."""

    def put_page(self, slug: str, content: str) -> None:
        """Create or update ``slug`` with ``content``."""


@dataclass(frozen=True)
class ReflectionConfig:
    enabled: bool = False
    gbrain_bin: str = "gbrain"
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    max_events: int = DEFAULT_MAX_EVENTS
    max_comments: int = DEFAULT_MAX_COMMENTS
    max_runs: int = DEFAULT_MAX_RUNS
    reflect_board_page: bool = True


@dataclass(frozen=True)
class GBrainPage:
    slug: str
    content: str


class GBrainCliSink:
    """gbrain CLI-backed sink.

    ``gbrain put <slug>`` reads markdown content from stdin and performs an
    upsert, which gives Kanban idempotent task_id -> page reflection without
    storing gbrain-specific state in the board DB.
    """

    def __init__(self, gbrain_bin: str = "gbrain", timeout_seconds: float = 5.0):
        self.gbrain_bin = gbrain_bin or "gbrain"
        self.timeout_seconds = float(timeout_seconds or DEFAULT_TIMEOUT_SECONDS)

    def put_page(self, slug: str, content: str) -> None:
        cmd = self._resolve_cmd()
        proc = subprocess.run(
            [cmd, "put", slug],
            input=content,
            text=True,
            capture_output=True,
            timeout=self.timeout_seconds,
            check=False,
        )
        if proc.returncode != 0:
            stderr = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(
                f"gbrain put {slug!r} failed with exit {proc.returncode}: "
                f"{stderr[:500]}"
            )

    def _resolve_cmd(self) -> str:
        if os.sep in self.gbrain_bin:
            return self.gbrain_bin
        resolved = shutil.which(self.gbrain_bin)
        if not resolved:
            raise RuntimeError(f"gbrain executable not found: {self.gbrain_bin!r}")
        return resolved


def set_default_sink(sink: Optional[GBrainSink]) -> None:
    """Install a process-local sink override for tests or embedders."""

    global _DEFAULT_SINK
    _DEFAULT_SINK = sink


def task_page_slug(task_id: str) -> str:
    return f"kanban/tasks/{task_id}"


def board_page_slug(board: str) -> str:
    return f"kanban/boards/{board or 'default'}"


def load_reflection_config() -> ReflectionConfig:
    """Load reflection config, with env vars as explicit overrides."""

    raw_cfg: dict[str, Any] = {}
    try:
        from hermes_cli.config import load_config

        cfg = load_config()
        kanban_cfg = cfg.get("kanban", {}) if isinstance(cfg, dict) else {}
        raw = kanban_cfg.get("gbrain_reflection", {})
        if isinstance(raw, bool):
            raw_cfg = {"enabled": raw}
        elif isinstance(raw, dict):
            raw_cfg = dict(raw)
    except Exception:
        raw_cfg = {}

    enabled = _bool_value(raw_cfg.get("enabled"), default=False)
    gbrain_bin = str(raw_cfg.get("gbrain_bin") or "gbrain")
    timeout = _float_value(raw_cfg.get("timeout_seconds"), DEFAULT_TIMEOUT_SECONDS)
    max_events = _int_value(raw_cfg.get("max_events"), DEFAULT_MAX_EVENTS)
    max_comments = _int_value(raw_cfg.get("max_comments"), DEFAULT_MAX_COMMENTS)
    max_runs = _int_value(raw_cfg.get("max_runs"), DEFAULT_MAX_RUNS)
    reflect_board_page = _bool_value(
        raw_cfg.get("reflect_board_page"), default=True
    )

    env_enabled = (
        os.environ.get("HERMES_KANBAN_GBRAIN_REFLECTION_ENABLED")
        or os.environ.get("HERMES_KANBAN_GBRAIN_REFLECTION")
    )
    if env_enabled is not None and env_enabled.strip():
        enabled = _bool_value(env_enabled, default=enabled)
    env_bin = os.environ.get("HERMES_KANBAN_GBRAIN_BIN", "").strip()
    if env_bin:
        gbrain_bin = env_bin

    return ReflectionConfig(
        enabled=enabled,
        gbrain_bin=gbrain_bin,
        timeout_seconds=timeout,
        max_events=max(1, max_events),
        max_comments=max(1, max_comments),
        max_runs=max(1, max_runs),
        reflect_board_page=reflect_board_page,
    )


def collect_task_payload(
    conn: sqlite3.Connection,
    task_id: str,
    *,
    board: str = "default",
    source_db_path: Optional[str] = None,
    max_events: int = DEFAULT_MAX_EVENTS,
    max_comments: int = DEFAULT_MAX_COMMENTS,
    max_runs: int = DEFAULT_MAX_RUNS,
) -> dict[str, Any]:
    task_row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if task_row is None:
        raise ValueError(f"unknown kanban task {task_id}")
    task = _row_dict(task_row)
    task["skills"] = _json_loads(task.get("skills"), default=None)

    parents = [
        r["parent_id"]
        for r in conn.execute(
            "SELECT parent_id FROM task_links WHERE child_id = ? ORDER BY parent_id",
            (task_id,),
        ).fetchall()
    ]
    children = [
        r["child_id"]
        for r in conn.execute(
            "SELECT child_id FROM task_links WHERE parent_id = ? ORDER BY child_id",
            (task_id,),
        ).fetchall()
    ]
    comments = [
        _row_dict(r)
        for r in conn.execute(
            """
            SELECT * FROM task_comments
             WHERE task_id = ?
             ORDER BY created_at DESC, id DESC
             LIMIT ?
            """,
            (task_id, int(max_comments)),
        ).fetchall()
    ]
    events = []
    for row in conn.execute(
        """
        SELECT * FROM task_events
         WHERE task_id = ?
         ORDER BY created_at DESC, id DESC
         LIMIT ?
        """,
        (task_id, int(max_events)),
    ).fetchall():
        ev = _row_dict(row)
        ev["payload"] = _json_loads(ev.get("payload"), default=None)
        events.append(ev)
    runs = []
    for row in conn.execute(
        """
        SELECT * FROM task_runs
         WHERE task_id = ?
         ORDER BY COALESCE(ended_at, started_at, 0) DESC, id DESC
         LIMIT ?
        """,
        (task_id, int(max_runs)),
    ).fetchall():
        run = _row_dict(row)
        run["metadata"] = _json_loads(run.get("metadata"), default=None)
        runs.append(run)

    latest_completed = next(
        (r for r in runs if r.get("outcome") == "completed" and r.get("summary")),
        None,
    )
    latest_run = runs[0] if runs else None
    latest_result = (
        task.get("result")
        or (latest_completed or {}).get("summary")
        or (latest_run or {}).get("summary")
        or (latest_run or {}).get("error")
    )

    changed_candidates = [
        task.get("created_at"),
        task.get("started_at"),
        task.get("completed_at"),
    ]
    changed_candidates.extend(ev.get("created_at") for ev in events)
    changed_candidates.extend(c.get("created_at") for c in comments)
    changed_candidates.extend(r.get("ended_at") or r.get("started_at") for r in runs)
    last_changed_at = max(
        (int(v) for v in changed_candidates if v is not None),
        default=int(task.get("created_at") or 0),
    )

    return {
        "schema_version": REFLECTION_SCHEMA_VERSION,
        "slug": task_page_slug(task_id),
        "board_slug": board or "default",
        "board_page_slug": board_page_slug(board or "default"),
        "task": task,
        "parents": parents,
        "children": children,
        "comments": comments,
        "events": events,
        "runs": runs,
        "latest_result": latest_result,
        "source": {
            "kind": "hermes-kanban",
            "db_path": source_db_path,
            "latest_event_id": max((int(e["id"]) for e in events), default=None),
            "last_changed_at": last_changed_at,
        },
    }


def collect_board_payload(
    conn: sqlite3.Connection,
    *,
    board: str = "default",
    source_db_path: Optional[str] = None,
    limit: int = 20,
) -> dict[str, Any]:
    status_counts = {
        r["status"]: int(r["n"])
        for r in conn.execute(
            "SELECT status, COUNT(*) AS n FROM tasks GROUP BY status ORDER BY status"
        ).fetchall()
    }
    recent_tasks = [
        _row_dict(r)
        for r in conn.execute(
            """
            SELECT id, title, status, assignee, tenant, created_at, completed_at
              FROM tasks
             WHERE status != 'archived'
             ORDER BY created_at DESC
             LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
    ]
    latest_event = conn.execute("SELECT MAX(id) AS id FROM task_events").fetchone()
    return {
        "schema_version": REFLECTION_SCHEMA_VERSION,
        "slug": board_page_slug(board or "default"),
        "board_slug": board or "default",
        "status_counts": status_counts,
        "recent_tasks": recent_tasks,
        "source": {
            "kind": "hermes-kanban",
            "db_path": source_db_path,
            "latest_event_id": latest_event["id"] if latest_event else None,
        },
    }


def render_task_page(payload: dict[str, Any]) -> str:
    task = payload["task"]
    status = str(task.get("status") or "unknown")
    board = str(payload.get("board_slug") or "default")
    title = _heading(task.get("title") or task.get("id"))
    frontmatter = {
        "type": "kanban_task",
        "schema": payload["schema_version"],
        "title": task.get("title"),
        "task_id": task.get("id"),
        "board": board,
        "status": status,
        "assignee": task.get("assignee"),
        "tenant": task.get("tenant"),
        "workspace_kind": task.get("workspace_kind"),
        "workspace_path": task.get("workspace_path"),
        "parents": payload.get("parents", []),
        "children": payload.get("children", []),
        "latest_event_id": payload.get("source", {}).get("latest_event_id"),
        "updated_at_unix": payload.get("source", {}).get("last_changed_at"),
        "source": "hermes-kanban",
        "source_db_path": payload.get("source", {}).get("db_path"),
        "tags": [
            "hermes-kanban",
            f"kanban-board-{board}",
            f"kanban-status-{status}",
        ],
    }
    lines = [
        _frontmatter(frontmatter),
        f"# {title}",
        "",
        "## State",
        f"- Task ID: `{task.get('id')}`",
        f"- Board: `[[{payload.get('board_page_slug')}|{board}]]`",
        f"- Status: `{status}`",
        f"- Assignee: {_inline_code_or_none(task.get('assignee'))}",
        f"- Tenant: {_inline_code_or_none(task.get('tenant'))}",
        f"- Priority: `{task.get('priority')}`",
        f"- Created by: {_inline_code_or_none(task.get('created_by'))}",
        f"- Created at: {_ts(task.get('created_at'))}",
        f"- Started at: {_ts(task.get('started_at'))}",
        f"- Completed at: {_ts(task.get('completed_at'))}",
        "",
        "## Workspace",
        f"- Kind: `{task.get('workspace_kind')}`",
        f"- Path: {_inline_code_or_none(task.get('workspace_path'))}",
        "",
        "## Body",
        _block_text(task.get("body")),
        "",
        "## Parents",
        _link_list(payload.get("parents", [])),
        "",
        "## Children",
        _link_list(payload.get("children", [])),
        "",
        "## Latest Result",
        _block_text(payload.get("latest_result")),
        "",
        "## Latest Runs",
        _runs_markdown(payload.get("runs", [])),
        "",
        "## Recent Comments",
        _comments_markdown(payload.get("comments", [])),
        "",
        "## Recent Events",
        _events_markdown(payload.get("events", [])),
        "",
        "## Source Metadata",
        f"- Reflector schema: `{payload['schema_version']}`",
        f"- Source: `{payload.get('source', {}).get('kind')}`",
        f"- Source DB: {_inline_code_or_none(payload.get('source', {}).get('db_path'))}",
        f"- Latest event ID: {_inline_code_or_none(payload.get('source', {}).get('latest_event_id'))}",
        f"- Last changed: {_ts(payload.get('source', {}).get('last_changed_at'))}",
        "",
    ]
    return "\n".join(lines)


def render_board_page(payload: dict[str, Any]) -> str:
    board = str(payload.get("board_slug") or "default")
    counts = payload.get("status_counts") or {}
    frontmatter = {
        "type": "kanban_board",
        "schema": payload["schema_version"],
        "title": f"Hermes Kanban Board: {board}",
        "board": board,
        "latest_event_id": payload.get("source", {}).get("latest_event_id"),
        "source": "hermes-kanban",
        "source_db_path": payload.get("source", {}).get("db_path"),
        "tags": ["hermes-kanban", f"kanban-board-{board}"],
    }
    status_lines = [
        f"- `{status}`: {counts[status]}"
        for status in sorted(counts)
    ] or ["_No tasks._"]
    recent = []
    for task in payload.get("recent_tasks", []):
        recent.append(
            "- "
            f"[[{task_page_slug(task['id'])}|{task['id']}]] "
            f"`{task.get('status')}` "
            f"{task.get('title') or ''}"
            + (f" - {task.get('assignee')}" if task.get("assignee") else "")
        )
    lines = [
        _frontmatter(frontmatter),
        f"# Hermes Kanban Board: {board}",
        "",
        "## Status Counts",
        "\n".join(status_lines),
        "",
        "## Recent Tasks",
        "\n".join(recent) if recent else "_No active tasks._",
        "",
        "## Source Metadata",
        f"- Reflector schema: `{payload['schema_version']}`",
        f"- Source DB: {_inline_code_or_none(payload.get('source', {}).get('db_path'))}",
        f"- Latest event ID: {_inline_code_or_none(payload.get('source', {}).get('latest_event_id'))}",
        "",
    ]
    return "\n".join(lines)


def build_pages(
    conn: sqlite3.Connection,
    task_id: str,
    *,
    board: str = "default",
    source_db_path: Optional[str] = None,
    config: Optional[ReflectionConfig] = None,
) -> list[GBrainPage]:
    cfg = config or load_reflection_config()
    task_payload = collect_task_payload(
        conn,
        task_id,
        board=board,
        source_db_path=source_db_path,
        max_events=cfg.max_events,
        max_comments=cfg.max_comments,
        max_runs=cfg.max_runs,
    )
    pages = [GBrainPage(task_payload["slug"], render_task_page(task_payload))]
    if cfg.reflect_board_page:
        board_payload = collect_board_payload(
            conn,
            board=board,
            source_db_path=source_db_path,
            limit=cfg.max_events,
        )
        pages.append(GBrainPage(board_payload["slug"], render_board_page(board_payload)))
    return pages


def reflect_task(
    conn: sqlite3.Connection,
    task_id: str,
    *,
    board: str = "default",
    source_db_path: Optional[str] = None,
    sink: Optional[GBrainSink] = None,
    config: Optional[ReflectionConfig] = None,
) -> list[GBrainPage]:
    cfg = config or load_reflection_config()
    target = sink or _DEFAULT_SINK or GBrainCliSink(
        gbrain_bin=cfg.gbrain_bin,
        timeout_seconds=cfg.timeout_seconds,
    )
    pages = build_pages(
        conn,
        task_id,
        board=board,
        source_db_path=source_db_path,
        config=cfg,
    )
    for page in pages:
        target.put_page(page.slug, page.content)
    return pages


def reflect_task_if_enabled(
    conn: sqlite3.Connection,
    task_id: str,
    *,
    board: str = "default",
    source_db_path: Optional[str] = None,
) -> bool:
    cfg = load_reflection_config()
    if not cfg.enabled:
        return False
    reflect_task(
        conn,
        task_id,
        board=board,
        source_db_path=source_db_path,
        config=cfg,
    )
    return True


def reflect_task_best_effort(
    conn: sqlite3.Connection,
    task_id: str,
    *,
    board: str = "default",
    source_db_path: Optional[str] = None,
    sink: Optional[GBrainSink] = None,
) -> bool:
    try:
        if sink is not None:
            reflect_task(
                conn,
                task_id,
                board=board,
                source_db_path=source_db_path,
                sink=sink,
            )
            return True
        return reflect_task_if_enabled(
            conn,
            task_id,
            board=board,
            source_db_path=source_db_path,
        )
    except Exception as exc:
        logger.warning(
            "kanban gbrain reflection failed for %s: %s",
            task_id,
            exc,
            exc_info=True,
        )
        return False


def _row_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {key: row[key] for key in row.keys()}


def _json_loads(raw: Any, *, default: Any) -> Any:
    if raw in (None, ""):
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except Exception:
        return default


def _bool_value(value: Any, *, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in _TRUE_VALUES:
        return True
    if text in _FALSE_VALUES:
        return False
    return default


def _int_value(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _float_value(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _frontmatter(values: dict[str, Any]) -> str:
    lines = ["---"]
    for key, value in values.items():
        lines.append(f"{key}: {_yaml_value(value)}")
    lines.append("---")
    return "\n".join(lines)


def _yaml_value(value: Any) -> str:
    if value is None:
        return "null"
    return json.dumps(value, ensure_ascii=False)


def _heading(value: Any) -> str:
    text = str(value or "").strip().replace("\n", " ")
    return text or "Untitled Kanban Task"


def _inline_code_or_none(value: Any) -> str:
    if value is None or value == "":
        return "_None_"
    return f"`{str(value).replace('`', '')}`"


def _block_text(value: Any, *, max_chars: int = 12_000) -> str:
    if value is None or str(value).strip() == "":
        return "_None._"
    text = str(value).strip()
    if len(text) > max_chars:
        text = text[:max_chars] + "\n\n[truncated]"
    return text


def _link_list(task_ids: list[str]) -> str:
    if not task_ids:
        return "_None._"
    return "\n".join(
        f"- [[{task_page_slug(task_id)}|{task_id}]]" for task_id in task_ids
    )


def _runs_markdown(runs: list[dict[str, Any]]) -> str:
    if not runs:
        return "_None._"
    lines: list[str] = []
    for run in runs:
        lines.append(
            "- "
            f"Run `{run.get('id')}` "
            f"status=`{run.get('status')}` "
            f"outcome={_inline_code_or_none(run.get('outcome'))} "
            f"profile={_inline_code_or_none(run.get('profile'))} "
            f"started={_ts(run.get('started_at'))} "
            f"ended={_ts(run.get('ended_at'))}"
        )
        if run.get("summary"):
            lines.append(f"  - Summary: {_short(run.get('summary'))}")
        if run.get("error"):
            lines.append(f"  - Error: {_short(run.get('error'))}")
        if run.get("metadata") is not None:
            lines.append(f"  - Metadata: `{_inline_json(run.get('metadata'))}`")
    return "\n".join(lines)


def _comments_markdown(comments: list[dict[str, Any]]) -> str:
    if not comments:
        return "_None._"
    lines: list[str] = []
    for comment in comments:
        lines.append(
            "- "
            f"{_ts(comment.get('created_at'))} "
            f"comment_id=`{comment.get('id')}` "
            f"author={_inline_code_or_none(comment.get('author'))} "
            "source=`hermes-kanban`"
        )
        lines.append(f"  - {_short(comment.get('body'), max_chars=2000)}")
    return "\n".join(lines)


def _events_markdown(events: list[dict[str, Any]]) -> str:
    if not events:
        return "_None._"
    lines: list[str] = []
    for event in events:
        lines.append(
            "- "
            f"{_ts(event.get('created_at'))} "
            f"event_id=`{event.get('id')}` "
            f"kind=`{event.get('kind')}` "
            f"run_id={_inline_code_or_none(event.get('run_id'))} "
            "source=`hermes-kanban`"
        )
        if event.get("payload") is not None:
            lines.append(f"  - Payload: `{_inline_json(event.get('payload'))}`")
    return "\n".join(lines)


def _inline_json(value: Any, *, max_chars: int = 2000) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    if len(text) > max_chars:
        text = text[:max_chars] + "...[truncated]"
    return text.replace("`", "'")


def _short(value: Any, *, max_chars: int = 1000) -> str:
    text = str(value or "").strip().replace("\r\n", "\n")
    if len(text) > max_chars:
        text = text[:max_chars] + "...[truncated]"
    return text


def _ts(value: Any) -> str:
    if value is None or value == "":
        return "_None_"
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc).isoformat()
    except Exception:
        return str(value)
