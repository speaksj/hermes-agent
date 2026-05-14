"""Local Hermes-to-Codex gateway.

This module implements the first safe control loop for the Hermes Codex
Gateway ticket:

* a local state/audit store,
* a bounded ``codex exec --json`` backend,
* a loopback-only HTTP API,
* and a stdio MCP server that Hermes can register as tools.

It deliberately does not bypass Codex approvals or sandboxing. The bridge is
an orchestration layer around supported Codex surfaces, not a privilege
escalation path.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlparse

try:
    import yaml
except Exception:  # pragma: no cover - PyYAML is a core dependency.
    yaml = None  # type: ignore[assignment]

try:
    import psutil
except Exception:  # pragma: no cover - psutil is a core dependency.
    psutil = None  # type: ignore[assignment]

logger = logging.getLogger("hermes.codex_gateway")

VERSION = "0.1.0"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
TASK_PREFIX = "ct_"
LOCAL_OWNER_ID = "local:cli"
MCP_OWNER_ID = "mcp:stdio"

READ_ONLY = "read_only"
WORKSPACE_WRITE = "workspace_write"
SUPPORTED_MODES = {READ_ONLY, WORKSPACE_WRITE}
BACKEND_APP_SERVER = "codex_app_server"
BACKEND_EXEC = "codex_exec"
BACKEND_AUTO = "auto"
SUPPORTED_BACKENDS = {BACKEND_APP_SERVER, BACKEND_EXEC, BACKEND_AUTO}
TERMINAL_STATUSES = {"completed", "failed", "cancelled", "denied", "degraded"}
ACTIVE_STATUSES = {"queued", "preflight", "running", "waiting_approval", "waiting_input"}

_SECRET_SUFFIXES = (
    "_API_KEY",
    "_TOKEN",
    "_SECRET",
    "_PASSWORD",
    "_CREDENTIALS",
    "_ACCESS_KEY",
    "_SECRET_ACCESS_KEY",
    "_PRIVATE_KEY",
    "_OAUTH_TOKEN",
    "_WEBHOOK_SECRET",
    "_ENCRYPT_KEY",
    "_APP_SECRET",
    "_CLIENT_SECRET",
)

_SECRET_ENV_NAMES = {
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "ANTHROPIC_API_KEY",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "DISCORD_BOT_TOKEN",
    "SLACK_BOT_TOKEN",
    "TELEGRAM_BOT_TOKEN",
    "API_SERVER_KEY",
    "GATEWAY_PROXY_KEY",
    "SUDO_PASSWORD",
}

_SAFE_ENV_PASSTHROUGH = {
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "SHELL",
    "TMPDIR",
    "TEMP",
    "TMP",
    "LANG",
    "LC_ALL",
    "TERM",
}

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[A-Za-z0-9._~+/=-]+"),
        r"\1[REDACTED]",
    ),
    (
        re.compile(r"(?i)\b([A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|API_KEY|PRIVATE_KEY|ACCESS_KEY)[A-Z0-9_]*=)([^\s]+)"),
        r"\1[REDACTED]",
    ),
    (
        re.compile(r"(?i)([?&](?:token|api_key|key|signature|sig|code|access_token|refresh_token)=)[^&#\s]+"),
        r"\1[REDACTED]",
    ),
    (
        re.compile(
            r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----",
            re.DOTALL,
        ),
        "[REDACTED_PRIVATE_KEY]",
    ),
)


def _now() -> float:
    return time.time()


def _iso(ts: Optional[float] = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(_now() if ts is None else ts))


def _json_dumps(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def _hash_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def redact_secret_text(text: Any, *, max_chars: Optional[int] = None) -> str:
    """Return a redacted, optionally truncated text preview."""
    if text is None:
        return ""
    rendered = str(text)
    for pattern, replacement in _SECRET_PATTERNS:
        rendered = pattern.sub(replacement, rendered)
    if max_chars is not None and len(rendered) > max_chars:
        return rendered[: max(0, max_chars)] + "...[truncated]"
    return rendered


def _looks_like_secret_env(name: str) -> bool:
    upper = name.upper()
    return upper in _SECRET_ENV_NAMES or any(upper.endswith(suffix) for suffix in _SECRET_SUFFIXES)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def gateway_home() -> Path:
    raw = os.environ.get("HERMES_CODEX_GATEWAY_HOME")
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".hermes-codex-gateway"


def _chmod_best_effort(path: Path, mode: int) -> None:
    try:
        path.chmod(mode)
    except OSError:
        logger.debug("chmod failed for %s", path, exc_info=True)


def _ensure_dir(path: Path, mode: int = 0o700) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _chmod_best_effort(path, mode)
    return path


def _write_private_text(path: Path, text: str) -> None:
    _ensure_dir(path.parent)
    path.write_text(text, encoding="utf-8")
    _chmod_best_effort(path, 0o600)


def _default_config(home: Optional[Path] = None) -> dict[str, Any]:
    resolved_home = home or gateway_home()
    return {
        "server": {
            "host": DEFAULT_HOST,
            "port": DEFAULT_PORT,
            "token_file": str(resolved_home / "tokens" / "gateway-http.token"),
        },
        "codex": {
            "bin": shutil.which("codex") or "codex",
            "home": str(Path.home() / ".codex"),
            "backend": BACKEND_APP_SERVER,
            "fallback_backend": BACKEND_EXEC,
            "allow_app_server_read_only": False,
            "default_model": None,
            "timeout_seconds": 1800,
            "approval_timeout_seconds": 60,
            "max_prompt_chars": 20000,
            "default_approval_policy": "on-request",
            "read_only_sandbox": "read-only",
            "write_sandbox": "workspace-write",
        },
        "policy": {
            "allowed_workspaces": [],
            "allow_workspace_write": False,
            "allow_dirty_worktree": False,
            "require_git_workspace": True,
            "max_concurrent_tasks": 1,
        },
        "audit": {
            "redact_prompt": True,
            "prompt_preview_chars": 240,
            "event_preview_chars": 1000,
        },
    }


@dataclass(frozen=True)
class GatewayConfig:
    home: Path
    raw: dict[str, Any]

    @property
    def server_host(self) -> str:
        return str(self.raw["server"].get("host") or DEFAULT_HOST)

    @property
    def server_port(self) -> int:
        return int(self.raw["server"].get("port") or DEFAULT_PORT)

    @property
    def token_file(self) -> Path:
        return Path(str(self.raw["server"].get("token_file"))).expanduser()

    @property
    def codex_bin(self) -> str:
        return str(self.raw["codex"].get("bin") or "codex")

    @property
    def codex_home(self) -> Optional[Path]:
        raw = self.raw["codex"].get("home")
        return Path(str(raw)).expanduser() if raw else None

    @property
    def backend(self) -> str:
        backend = str(self.raw["codex"].get("backend") or BACKEND_APP_SERVER)
        if backend not in SUPPORTED_BACKENDS:
            raise ValueError(f"Unsupported codex.backend: {backend}")
        return backend

    @property
    def fallback_backend(self) -> Optional[str]:
        raw = self.raw["codex"].get("fallback_backend")
        if raw in (None, "", False):
            return None
        backend = str(raw)
        if backend not in {BACKEND_EXEC}:
            raise ValueError(f"Unsupported codex.fallback_backend: {backend}")
        return backend

    @property
    def allow_app_server_read_only(self) -> bool:
        return bool(self.raw["codex"].get("allow_app_server_read_only", False))

    @property
    def timeout_seconds(self) -> int:
        return max(1, int(self.raw["codex"].get("timeout_seconds") or 1800))

    @property
    def approval_timeout_seconds(self) -> float:
        return max(0.05, float(self.raw["codex"].get("approval_timeout_seconds") or 60))

    @property
    def max_prompt_chars(self) -> int:
        return max(1, int(self.raw["codex"].get("max_prompt_chars") or 20000))

    @property
    def default_model(self) -> Optional[str]:
        model = self.raw["codex"].get("default_model")
        return str(model) if model else None

    @property
    def default_approval_policy(self) -> str:
        policy = str(self.raw["codex"].get("default_approval_policy") or "on-request")
        if policy == "never":
            raise ValueError("codex.default_approval_policy=never is not allowed for the gateway")
        return policy

    @property
    def read_only_sandbox(self) -> str:
        return str(self.raw["codex"].get("read_only_sandbox") or "read-only")

    @property
    def write_sandbox(self) -> str:
        return str(self.raw["codex"].get("write_sandbox") or "workspace-write")

    @property
    def allowed_workspaces(self) -> list[Path]:
        raw = self.raw["policy"].get("allowed_workspaces") or []
        return [Path(str(item)).expanduser().resolve() for item in raw if str(item).strip()]

    @property
    def allow_workspace_write(self) -> bool:
        return bool(self.raw["policy"].get("allow_workspace_write", False))

    @property
    def allow_dirty_worktree(self) -> bool:
        return bool(self.raw["policy"].get("allow_dirty_worktree", False))

    @property
    def require_git_workspace(self) -> bool:
        return bool(self.raw["policy"].get("require_git_workspace", True))

    @property
    def max_concurrent_tasks(self) -> int:
        return max(1, int(self.raw["policy"].get("max_concurrent_tasks") or 1))

    @property
    def redact_prompt(self) -> bool:
        return bool(self.raw["audit"].get("redact_prompt", True))

    @property
    def prompt_preview_chars(self) -> int:
        return max(0, int(self.raw["audit"].get("prompt_preview_chars") or 240))

    @property
    def event_preview_chars(self) -> int:
        return max(0, int(self.raw["audit"].get("event_preview_chars") or 1000))


def load_config(config_path: Optional[Path] = None) -> GatewayConfig:
    path = Path(config_path).expanduser() if config_path else (gateway_home() / "config.yaml")
    home = path.parent if config_path else gateway_home()
    raw = _default_config(home)
    if path.exists():
        if yaml is None:
            raise RuntimeError("PyYAML is required to load gateway config")
        loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(loaded, dict):
            raise ValueError(f"Invalid config file: {path}")
        raw = _deep_merge(raw, loaded)
    return GatewayConfig(home=home, raw=raw)


def write_default_config(
    *,
    workspace: Optional[Path] = None,
    allow_write: bool = False,
    force: bool = False,
) -> Path:
    home = gateway_home()
    _ensure_dir(home)
    for child in ("tokens", "db", "logs", "run", "schema", "artifacts"):
        _ensure_dir(home / child)
    cfg = _default_config(home)
    if workspace is not None:
        cfg["policy"]["allowed_workspaces"] = [str(workspace.expanduser().resolve())]
    cfg["policy"]["allow_workspace_write"] = bool(allow_write)
    path = home / "config.yaml"
    if path.exists() and not force:
        return path
    if yaml is None:
        raise RuntimeError("PyYAML is required to write gateway config")
    _write_private_text(path, yaml.safe_dump(cfg, sort_keys=False))
    ensure_gateway_token(load_config(path), rotate=False)
    return path


def ensure_gateway_token(config: GatewayConfig, *, rotate: bool = False) -> str:
    path = config.token_file
    if path.exists() and not rotate:
        return path.read_text(encoding="utf-8").strip()
    token = secrets.token_urlsafe(48)
    _write_private_text(path, token + "\n")
    return token


def read_gateway_token(config: GatewayConfig) -> Optional[str]:
    try:
        token = config.token_file.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    return token or None


def _http_owner_id(token: str) -> str:
    return "http:" + _hash_text(token)[:16]


@dataclass(frozen=True)
class PreflightResult:
    workspace: Path
    sandbox: str
    approval_policy: str
    model: Optional[str]


class PolicyEngine:
    def __init__(self, config: GatewayConfig):
        self.config = config

    def preflight(
        self,
        *,
        prompt: str,
        workspace: str,
        mode: str,
        model: Optional[str] = None,
        approval_policy: Optional[str] = None,
    ) -> PreflightResult:
        if mode not in SUPPORTED_MODES:
            raise ValueError(f"Unsupported mode: {mode}")
        if not prompt or not prompt.strip():
            raise ValueError("prompt is required")
        if len(prompt) > self.config.max_prompt_chars:
            raise ValueError(
                f"Prompt exceeds max_prompt_chars={self.config.max_prompt_chars}"
            )
        resolved_workspace = self._validate_workspace(workspace)
        if self.config.require_git_workspace:
            self._require_git_repo(resolved_workspace)
        if mode == WORKSPACE_WRITE:
            if not self.config.allow_workspace_write:
                raise PermissionError("workspace_write mode is disabled by policy")
            if not self.config.allow_dirty_worktree:
                self._require_clean_worktree(resolved_workspace)
            sandbox = self.config.write_sandbox
        else:
            sandbox = self.config.read_only_sandbox
        if sandbox == "danger-full-access":
            raise PermissionError("danger-full-access sandbox is not allowed")

        resolved_approval = approval_policy or self.config.default_approval_policy
        if resolved_approval == "never":
            raise PermissionError("approval_policy=never is not allowed")
        return PreflightResult(
            workspace=resolved_workspace,
            sandbox=sandbox,
            approval_policy=resolved_approval,
            model=model or self.config.default_model,
        )

    def _validate_workspace(self, workspace: str) -> Path:
        if not workspace or not str(workspace).strip():
            raise ValueError("workspace is required")
        path = Path(workspace).expanduser().resolve()
        if not path.exists() or not path.is_dir():
            raise ValueError(f"workspace does not exist or is not a directory: {path}")
        allowed = self.config.allowed_workspaces
        if not allowed:
            raise PermissionError(
                "No policy.allowed_workspaces configured; run init or add an allowlist"
            )
        if not any(path == root or root in path.parents for root in allowed):
            raise PermissionError(f"workspace is outside allowed_workspaces: {path}")
        return path

    def _require_git_repo(self, workspace: Path) -> None:
        proc = subprocess.run(
            ["git", "-C", str(workspace), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode != 0:
            raise PermissionError(f"workspace is not a git repository: {workspace}")

    def _require_clean_worktree(self, workspace: Path) -> None:
        proc = subprocess.run(
            ["git", "-C", str(workspace), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or "git status failed")
        if proc.stdout.strip():
            raise PermissionError("workspace has uncommitted changes; refusing write mode")


class GatewayStore:
    def __init__(self, config: GatewayConfig):
        self.config = config
        self.db_path = config.home / "db" / "gateway.sqlite3"
        self.audit_path = config.home / "logs" / "audit.jsonl"
        self.events_path = config.home / "logs" / "events.jsonl"
        for child in ("db", "logs", "run", "schema", "artifacts", "tokens"):
            _ensure_dir(config.home / child)
        self._lock = threading.RLock()
        self._init_db()
        self.reconcile_orphaned_tasks()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), isolation_level=None, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    prompt_hash TEXT NOT NULL,
                    prompt_preview TEXT NOT NULL,
                    backend TEXT NOT NULL,
                    model TEXT,
                    sandbox TEXT NOT NULL,
                    approval_policy TEXT NOT NULL,
                    owner_id TEXT NOT NULL DEFAULT 'legacy',
                    caller TEXT,
                    created_at REAL NOT NULL,
                    started_at REAL,
                    completed_at REAL,
                    process_pid INTEGER,
                    process_create_time REAL,
                    codex_thread_id TEXT,
                    codex_turn_id TEXT,
                    result_json TEXT,
                    error TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_tasks_created_at ON tasks(created_at);
                CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    ts REAL NOT NULL,
                    type TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    FOREIGN KEY(task_id) REFERENCES tasks(id)
                );
                CREATE INDEX IF NOT EXISTS idx_events_task_id ON events(task_id, id);

                CREATE TABLE IF NOT EXISTS approvals (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    risk_tier INTEGER NOT NULL,
                    request_json TEXT NOT NULL,
                    response_json TEXT,
                    created_at REAL NOT NULL,
                    decided_at REAL,
                    FOREIGN KEY(task_id) REFERENCES tasks(id)
                );
                """
            )
            self._ensure_tasks_columns(conn)

    def _ensure_tasks_columns(self, conn: sqlite3.Connection) -> None:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(tasks)").fetchall()}
        if "owner_id" not in columns:
            conn.execute("ALTER TABLE tasks ADD COLUMN owner_id TEXT NOT NULL DEFAULT 'legacy'")
        if "process_create_time" not in columns:
            conn.execute("ALTER TABLE tasks ADD COLUMN process_create_time REAL")
        if "codex_thread_id" not in columns:
            conn.execute("ALTER TABLE tasks ADD COLUMN codex_thread_id TEXT")
        if "codex_turn_id" not in columns:
            conn.execute("ALTER TABLE tasks ADD COLUMN codex_turn_id TEXT")

    def create_task(
        self,
        *,
        mode: str,
        workspace: Path,
        prompt: str,
        backend: str,
        model: Optional[str],
        sandbox: str,
        approval_policy: str,
        caller: Optional[str],
        owner_id: str = LOCAL_OWNER_ID,
        max_active: Optional[int] = None,
    ) -> dict[str, Any]:
        self.reconcile_orphaned_tasks()
        task_id = TASK_PREFIX + uuid.uuid4().hex[:16]
        prompt_preview = (
            redact_secret_text(prompt, max_chars=self.config.prompt_preview_chars)
            if self.config.redact_prompt
            else prompt[: self.config.prompt_preview_chars]
        )
        resolved_owner = owner_id or LOCAL_OWNER_ID
        row = {
            "id": task_id,
            "status": "queued",
            "mode": mode,
            "workspace": str(workspace),
            "prompt_hash": _hash_text(prompt),
            "prompt_preview": prompt_preview,
            "backend": backend,
            "model": model,
            "sandbox": sandbox,
            "approval_policy": approval_policy,
            "owner_id": resolved_owner,
            "caller": caller,
            "created_at": _now(),
            "started_at": None,
            "completed_at": None,
            "process_pid": None,
            "process_create_time": None,
            "codex_thread_id": None,
            "codex_turn_id": None,
            "result_json": None,
            "error": None,
        }
        with self._lock, self._connect() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                if max_active is not None:
                    placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
                    active = conn.execute(
                        f"SELECT COUNT(*) AS n FROM tasks WHERE status IN ({placeholders})",
                        tuple(ACTIVE_STATUSES),
                    ).fetchone()
                    if int(active["n"] if active else 0) >= max_active:
                        raise RuntimeError(f"max_concurrent_tasks={max_active} reached")
                conn.execute(
                    """
                    INSERT INTO tasks (
                        id, status, mode, workspace, prompt_hash, prompt_preview,
                        backend, model, sandbox, approval_policy, owner_id, caller,
                        created_at, started_at, completed_at, process_pid,
                        process_create_time, codex_thread_id, codex_turn_id,
                        result_json, error
                    ) VALUES (
                        :id, :status, :mode, :workspace, :prompt_hash, :prompt_preview,
                        :backend, :model, :sandbox, :approval_policy, :owner_id, :caller,
                        :created_at, :started_at, :completed_at, :process_pid,
                        :process_create_time, :codex_thread_id, :codex_turn_id,
                        :result_json, :error
                    )
                    """,
                    row,
                )
            except Exception:
                conn.execute("ROLLBACK")
                raise
            else:
                conn.execute("COMMIT")
        self.add_event(task_id, "task_queued", {"mode": mode, "workspace": str(workspace)})
        self.audit(
            "task_created",
            {
                "task_id": task_id,
                "mode": mode,
                "workspace": str(workspace),
                "caller": caller,
                "owner_id": resolved_owner,
                "prompt_hash": row["prompt_hash"],
                "prompt_preview": prompt_preview,
            },
        )
        return row

    def update_task(self, task_id: str, **fields: Any) -> None:
        if not fields:
            return
        assignments = ", ".join(f"{key} = ?" for key in fields)
        values = list(fields.values()) + [task_id]
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE tasks SET {assignments} WHERE id = ?", values)

    def add_event(self, task_id: str, event_type: str, data: dict[str, Any]) -> None:
        line = {
            "ts": _iso(),
            "task_id": task_id,
            "type": event_type,
            "data": self._redact_data(data),
        }
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO events (task_id, ts, type, data_json) VALUES (?, ?, ?, ?)",
                (task_id, _now(), event_type, _json_dumps(line["data"])),
            )
        self._append_jsonl(self.events_path, line)

    def audit(self, action: str, data: dict[str, Any]) -> None:
        self._append_jsonl(
            self.audit_path,
            {"ts": _iso(), "action": action, "data": self._redact_data(data)},
        )

    def get_task(
        self,
        task_id: str,
        *,
        owner_id: Optional[str] = None,
        reconcile: bool = True,
    ) -> Optional[dict[str, Any]]:
        if reconcile:
            self.reconcile_orphaned_tasks()
        with self._connect() as conn:
            if owner_id is None:
                row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM tasks WHERE id = ? AND owner_id = ?",
                    (task_id, owner_id),
                ).fetchone()
        return self._task_row(row) if row else None

    def list_tasks(
        self,
        *,
        limit: int = 20,
        owner_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        self.reconcile_orphaned_tasks()
        limit = max(1, min(int(limit), 200))
        with self._connect() as conn:
            if owner_id is None:
                rows = conn.execute(
                    "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE owner_id = ? ORDER BY created_at DESC LIMIT ?",
                    (owner_id, limit),
                ).fetchall()
        return [self._task_row(row) for row in rows]

    def count_active_tasks(self) -> int:
        self.reconcile_orphaned_tasks()
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT COUNT(*) AS n FROM tasks WHERE status IN ({','.join('?' for _ in ACTIVE_STATUSES)})",
                tuple(ACTIVE_STATUSES),
            ).fetchone()
        return int(row["n"] if row else 0)

    def reconcile_orphaned_tasks(self) -> int:
        """Mark running tasks failed when their recorded process disappeared."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, process_pid, process_create_time FROM tasks WHERE status = 'running'"
            ).fetchall()
        reconciled = 0
        for row in rows:
            pid = row["process_pid"]
            process_create_time = row["process_create_time"]
            if pid is None or process_create_time is None:
                continue
            if pid and _pid_identity_matches(
                int(pid),
                float(process_create_time),
            ):
                continue
            task_id = row["id"]
            self.update_task(
                task_id,
                status="failed",
                completed_at=_now(),
                error="codex process exited before gateway recorded completion",
            )
            self.add_event(
                task_id,
                "task_reconciled",
                {
                    "status": "failed",
                    "reason": "process_missing_or_reused",
                    "pid": pid,
                    "process_create_time": process_create_time,
                },
            )
            self.audit(
                "task_reconciled",
                {
                    "task_id": task_id,
                    "status": "failed",
                    "reason": "process_missing_or_reused",
                    "pid": pid,
                    "process_create_time": process_create_time,
                },
            )
            reconciled += 1
        return reconciled

    def create_approval(
        self,
        task_id: str,
        *,
        request: dict[str, Any],
        risk_tier: int = 1,
    ) -> dict[str, Any]:
        approval_id = "ca_" + uuid.uuid4().hex[:16]
        row = {
            "id": approval_id,
            "task_id": task_id,
            "status": "pending",
            "risk_tier": int(risk_tier),
            "request_json": _json_dumps(self._redact_data(request)),
            "response_json": None,
            "created_at": _now(),
            "decided_at": None,
        }
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO approvals (
                    id, task_id, status, risk_tier, request_json,
                    response_json, created_at, decided_at
                ) VALUES (
                    :id, :task_id, :status, :risk_tier, :request_json,
                    :response_json, :created_at, :decided_at
                )
                """,
                row,
            )
        self.add_event(
            task_id,
            "approval_requested",
            {
                "approval_id": approval_id,
                "risk_tier": int(risk_tier),
                "request": request,
            },
        )
        self.audit(
            "approval_requested",
            {"task_id": task_id, "approval_id": approval_id, "risk_tier": int(risk_tier)},
        )
        return self._approval_row(row)

    def respond_approval(
        self,
        approval_id: str,
        *,
        decision: str,
        responder: Optional[str] = None,
    ) -> dict[str, Any]:
        normalized = str(decision or "").strip().lower()
        if normalized in {"approve", "approved", "accept", "allow", "once"}:
            normalized = "approved"
            codex_choice = "once"
        elif normalized in {"session", "always", "approve_session"}:
            normalized = "approved"
            codex_choice = "session"
        elif normalized in {"deny", "denied", "decline", "reject"}:
            normalized = "denied"
            codex_choice = "deny"
        else:
            raise ValueError("decision must be approve, session, or deny")
        response = {
            "decision": normalized,
            "codex_choice": codex_choice,
            "responder": responder,
        }
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM approvals WHERE id = ?",
                (approval_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"approval not found: {approval_id}")
            if row["status"] != "pending":
                return self._approval_row(row)
            conn.execute(
                """
                UPDATE approvals
                SET status = ?, response_json = ?, decided_at = ?
                WHERE id = ?
                """,
                (normalized, _json_dumps(response), _now(), approval_id),
            )
            row = conn.execute(
                "SELECT * FROM approvals WHERE id = ?",
                (approval_id,),
            ).fetchone()
        approval = self._approval_row(row)
        self.add_event(
            approval["task_id"],
            "approval_decided",
            {
                "approval_id": approval_id,
                "decision": normalized,
                "responder": responder,
            },
        )
        self.audit(
            "approval_decided",
            {"task_id": approval["task_id"], "approval_id": approval_id, "decision": normalized},
        )
        return approval

    def list_approvals(
        self,
        *,
        task_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if task_id:
            clauses.append("task_id = ?")
            params.append(task_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(int(limit), 200)))
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM approvals {where} ORDER BY created_at DESC LIMIT ?",
                tuple(params),
            ).fetchall()
        return [self._approval_row(row) for row in rows]

    def wait_for_approval(
        self,
        approval_id: str,
        *,
        timeout_seconds: float,
        poll_interval: float = 0.05,
    ) -> Optional[dict[str, Any]]:
        deadline = _now() + max(0.0, float(timeout_seconds))
        while _now() <= deadline:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM approvals WHERE id = ?",
                    (approval_id,),
                ).fetchone()
            if row is None:
                return None
            approval = self._approval_row(row)
            if approval["status"] != "pending":
                return approval
            time.sleep(min(max(poll_interval, 0.01), 0.5))
        return None

    def list_events(
        self,
        task_id: str,
        *,
        after_id: int = 0,
        limit: int = 100,
        owner_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        if owner_id is not None and self.get_task(task_id, owner_id=owner_id) is None:
            return []
        limit = max(1, min(int(limit), 1000))
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, task_id, ts, type, data_json
                FROM events
                WHERE task_id = ? AND id > ?
                ORDER BY id ASC
                LIMIT ?
                """,
                (task_id, int(after_id), limit),
            ).fetchall()
        result = []
        for row in rows:
            result.append(
                {
                    "id": row["id"],
                    "task_id": row["task_id"],
                    "ts": row["ts"],
                    "type": row["type"],
                    "data": json.loads(row["data_json"]),
                }
            )
        return result

    def _task_row(self, row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        data["result"] = json.loads(data.pop("result_json")) if data.get("result_json") else None
        return data

    def _approval_row(self, row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        data = dict(row)
        data["request"] = json.loads(data.pop("request_json")) if data.get("request_json") else None
        data["response"] = json.loads(data.pop("response_json")) if data.get("response_json") else None
        return data

    def _redact_data(self, data: Any) -> Any:
        if isinstance(data, dict):
            result = {}
            for key, value in data.items():
                if _looks_like_secret_env(str(key)):
                    result[key] = "[REDACTED]"
                else:
                    result[key] = self._redact_data(value)
            return result
        if isinstance(data, list):
            return [self._redact_data(item) for item in data]
        if isinstance(data, str):
            return redact_secret_text(data, max_chars=self.config.event_preview_chars)
        return data

    def _append_jsonl(self, path: Path, payload: dict[str, Any]) -> None:
        _ensure_dir(path.parent)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, sort_keys=True) + "\n")
        _chmod_best_effort(path, 0o600)


def build_codex_env(config: GatewayConfig) -> dict[str, str]:
    """Build a subprocess environment with credential-shaped vars stripped."""
    env: dict[str, str] = {}
    for key, value in os.environ.items():
        if key in _SAFE_ENV_PASSTHROUGH and not _looks_like_secret_env(key):
            env[key] = value
    env.setdefault("PATH", os.defpath)
    if config.codex_home is not None:
        env["CODEX_HOME"] = str(config.codex_home)
    return env


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if psutil is not None:
        try:
            proc = psutil.Process(pid)
            return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
        except psutil.Error:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _process_create_time(pid: int) -> Optional[float]:
    if pid <= 0 or psutil is None:
        return None
    try:
        return float(psutil.Process(pid).create_time())
    except psutil.Error:
        return None


def _pid_identity_matches(pid: int, process_create_time: Optional[float]) -> bool:
    if pid <= 0 or process_create_time is None:
        return False
    actual = _process_create_time(pid)
    return actual is not None and actual == process_create_time


def _terminate_pid(pid: int, process_create_time: Optional[float]) -> bool:
    if pid <= 0:
        return False
    if not _pid_identity_matches(pid, process_create_time):
        return False
    if psutil is not None:
        try:
            proc = psutil.Process(pid)
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except psutil.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            return True
        except psutil.Error:
            return False
    try:
        os.kill(pid, 15)
        return True
    except OSError:
        return False


def make_codex_app_server_session(**kwargs: Any) -> Any:
    from agent.transports.codex_app_server_session import CodexAppServerSession

    return CodexAppServerSession(**kwargs)


@dataclass
class TaskRunner:
    config: GatewayConfig
    store: GatewayStore
    _processes: dict[str, subprocess.Popen[str]] = field(default_factory=dict)
    _sessions: dict[str, Any] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def start_task(
        self,
        *,
        prompt: str,
        workspace: str,
        mode: str = READ_ONLY,
        model: Optional[str] = None,
        approval_policy: Optional[str] = None,
        backend: Optional[str] = None,
        caller: Optional[str] = None,
        owner_id: str = LOCAL_OWNER_ID,
        wait: bool = False,
    ) -> dict[str, Any]:
        preflight = PolicyEngine(self.config).preflight(
            prompt=prompt,
            workspace=workspace,
            mode=mode,
            model=model,
            approval_policy=approval_policy,
        )
        selected_backend = self._resolve_backend(backend, mode=mode)
        task = self.store.create_task(
            mode=mode,
            workspace=preflight.workspace,
            prompt=prompt,
            backend=selected_backend,
            model=preflight.model,
            sandbox=preflight.sandbox,
            approval_policy=preflight.approval_policy,
            caller=caller,
            owner_id=owner_id,
            max_active=self.config.max_concurrent_tasks,
        )
        thread = threading.Thread(
            target=self._run_task,
            args=(task["id"], prompt, preflight),
            daemon=True,
        )
        thread.start()
        if wait:
            thread.join()
            return self.store.get_task(task["id"], owner_id=owner_id) or task
        return task

    def cancel_task(self, task_id: str, *, owner_id: Optional[str] = None) -> dict[str, Any]:
        with self._lock:
            proc = self._processes.get(task_id)
        task = self.store.get_task(
            task_id,
            owner_id=owner_id,
            reconcile=proc is None,
        )
        if task is None:
            return {"ok": False, "error": f"task not found: {task_id}"}
        if task["status"] in TERMINAL_STATUSES:
            return {"ok": True, "status": task["status"], "already_terminal": True}
        session = None
        with self._lock:
            session = self._sessions.get(task_id)
        if session is not None:
            try:
                session.request_interrupt()
                self.store.add_event(task_id, "app_server_interrupt_requested", {})
            except Exception as exc:
                self.store.add_event(
                    task_id,
                    "app_server_interrupt_failed",
                    {"error": redact_secret_text(str(exc), max_chars=500)},
                )
            self.store.update_task(task_id, status="cancelled", completed_at=_now())
            try:
                session.close()
            except Exception:
                logger.debug("codex app-server close failed during cancel", exc_info=True)
        if proc and proc.poll() is None:
            proc.terminate()
            self.store.add_event(task_id, "process_terminate_requested", {"pid": proc.pid})
        elif task.get("process_pid"):
            terminated = _terminate_pid(
                int(task["process_pid"]),
                float(task["process_create_time"]) if task.get("process_create_time") is not None else None,
            )
            self.store.add_event(
                task_id,
                "process_terminate_requested",
                {
                    "pid": task["process_pid"],
                    "process_create_time": task.get("process_create_time"),
                    "terminated": terminated,
                    "source": "pid",
                },
            )
        self.store.update_task(task_id, status="cancelled", completed_at=_now())
        self.store.add_event(task_id, "task_cancelled", {})
        self.store.audit("task_cancelled", {"task_id": task_id})
        return {"ok": True, "status": "cancelled"}

    def _run_task(self, task_id: str, prompt: str, preflight: PreflightResult) -> None:
        task = self.store.get_task(task_id, reconcile=False)
        backend = task["backend"] if task else self.config.backend
        if backend == BACKEND_APP_SERVER:
            try:
                self._run_app_server_task(task_id, prompt, preflight)
                return
            except Exception as exc:
                logger.exception("codex app-server backend failed")
                self.store.add_event(
                    task_id,
                    "app_server_failed",
                    {"error": redact_secret_text(str(exc), max_chars=500)},
                )
                fallback = self.config.fallback_backend
                if fallback == BACKEND_EXEC and not self._task_is_cancelled(task_id):
                    self.store.update_task(task_id, backend=BACKEND_EXEC)
                    self.store.add_event(task_id, "backend_degraded", {"fallback": BACKEND_EXEC})
                    self._run_exec_task(task_id, prompt, preflight, degraded=True)
                    return
                self._finish_failed(task_id, f"codex app-server failed: {exc}")
                return
        self._run_exec_task(task_id, prompt, preflight)

    def _resolve_backend(self, backend: Optional[str], *, mode: str) -> str:
        selected = backend or self.config.backend
        if selected not in SUPPORTED_BACKENDS:
            raise ValueError(f"Unsupported backend: {selected}")
        if mode == READ_ONLY:
            # Codex app-server currently inherits permissions from
            # ~/.codex/config.toml. Until stable thread/start permissions can
            # enforce a per-task read-only profile, strict gateway read-only
            # tasks must stay on codex exec -s read-only by default.
            if selected == BACKEND_APP_SERVER and not self.config.allow_app_server_read_only:
                if backend == BACKEND_APP_SERVER:
                    raise PermissionError(
                        "codex_app_server cannot enforce gateway read_only mode; "
                        "use codex_exec or enable codex.allow_app_server_read_only only "
                        "for controlled tests"
                    )
                return BACKEND_EXEC
            if selected == BACKEND_AUTO and not self.config.allow_app_server_read_only:
                return BACKEND_EXEC
        if selected == BACKEND_AUTO:
            return BACKEND_APP_SERVER
        return selected

    def _run_app_server_task(
        self,
        task_id: str,
        prompt: str,
        preflight: PreflightResult,
    ) -> None:
        artifacts = _ensure_dir(self.config.home / "artifacts" / task_id)
        events_file = artifacts / "codex-events.jsonl"

        def on_event(event: dict[str, Any]) -> None:
            self.store.add_event(task_id, "codex_app_server_event", event)
            _ensure_dir(events_file.parent)
            with events_file.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(self.store._redact_data(event), sort_keys=True) + "\n")
            _chmod_best_effort(events_file, 0o600)

        approval_callback = self._approval_callback(task_id)
        session = make_codex_app_server_session(
            cwd=str(preflight.workspace),
            codex_bin=self.config.codex_bin,
            codex_home=str(self.config.codex_home) if self.config.codex_home else None,
            approval_callback=approval_callback,
            on_event=on_event,
        )
        self.store.update_task(task_id, status="running", started_at=_now())
        self.store.add_event(
            task_id,
            "app_server_start",
            {"cwd": str(preflight.workspace), "sandbox": preflight.sandbox},
        )
        with self._lock:
            self._sessions[task_id] = session
        try:
            thread_id = session.ensure_started()
            self.store.update_task(task_id, codex_thread_id=thread_id)
            proc = getattr(getattr(session, "_client", None), "_proc", None)
            if proc is not None:
                self.store.update_task(
                    task_id,
                    process_pid=getattr(proc, "pid", None),
                    process_create_time=_process_create_time(getattr(proc, "pid", 0)),
                )
            turn = session.run_turn(
                user_input=prompt,
                turn_timeout=float(self.config.timeout_seconds),
            )
        finally:
            with self._lock:
                self._sessions.pop(task_id, None)
            try:
                session.close()
            except Exception:
                logger.debug("codex app-server close failed", exc_info=True)
        if self._task_is_cancelled(task_id):
            self._record_process_exit_after_cancel(task_id, None)
            return
        if turn.thread_id or turn.turn_id:
            self.store.update_task(
                task_id,
                codex_thread_id=turn.thread_id,
                codex_turn_id=turn.turn_id,
            )
        final_message = artifacts / "final-message.md"
        if turn.final_text:
            _write_private_text(final_message, turn.final_text)
        result = {
            "backend": BACKEND_APP_SERVER,
            "codex_thread_id": turn.thread_id,
            "codex_turn_id": turn.turn_id,
            "tool_iterations": turn.tool_iterations,
            "interrupted": turn.interrupted,
            "events_path": str(events_file) if events_file.exists() else None,
            "final_message_path": str(final_message) if final_message.exists() else None,
            "final_message_preview": redact_secret_text(
                turn.final_text,
                max_chars=self.config.event_preview_chars,
            ),
        }
        status = "completed" if not turn.interrupted and turn.error is None else "failed"
        self.store.update_task(
            task_id,
            status=status,
            completed_at=_now(),
            result_json=_json_dumps(result),
            error=redact_secret_text(turn.error, max_chars=500) if turn.error else None,
        )
        self.store.add_event(task_id, "task_finished", result | {"status": status})
        self.store.audit(
            "task_finished",
            {"task_id": task_id, "status": status, "backend": BACKEND_APP_SERVER},
        )

    def _approval_callback(self, task_id: str) -> Callable[..., str]:
        def callback(command: str, description: str, allow_permanent: bool = False) -> str:
            risk_tier = self._risk_tier_for_approval(command, description)
            request = {
                "command": command,
                "description": description,
                "allow_permanent": bool(allow_permanent),
                "risk_tier": risk_tier,
            }
            approval = self.store.create_approval(
                task_id,
                request=request,
                risk_tier=risk_tier,
            )
            self.store.update_task(task_id, status="waiting_approval")
            decided = self.store.wait_for_approval(
                approval["id"],
                timeout_seconds=self.config.approval_timeout_seconds,
            )
            if decided is None or decided["status"] == "pending":
                try:
                    decided = self.store.respond_approval(
                        approval["id"],
                        decision="deny",
                        responder="timeout",
                    )
                except Exception:
                    decided = None
            if not self._task_is_cancelled(task_id):
                self.store.update_task(task_id, status="running")
            response = decided.get("response") if decided else None
            if isinstance(response, dict):
                return str(response.get("codex_choice") or "deny")
            return "deny"

        return callback

    def _risk_tier_for_approval(self, command: str, description: str) -> int:
        text = f"{command}\n{description}".lower()
        tier4 = ("sudo", "rm -rf", "security ", "keychain", "payment", "bank", "password")
        tier3 = ("git push --force", "launchctl", "chmod 777", "curl | sh", "ssh-key", ".env")
        if any(token in text for token in tier4):
            return 4
        if any(token in text for token in tier3):
            return 3
        if any(token in text for token in ("apply_patch", "write", "delete", "modify")):
            return 2
        return 1

    def _run_exec_task(
        self,
        task_id: str,
        prompt: str,
        preflight: PreflightResult,
        *,
        degraded: bool = False,
    ) -> None:
        artifacts = _ensure_dir(self.config.home / "artifacts" / task_id)
        last_message = artifacts / "final-message.md"
        cmd = [
            self.config.codex_bin,
            "exec",
            "--json",
            "-C",
            str(preflight.workspace),
            "-s",
            preflight.sandbox,
            "-c",
            f'ask_for_approval="{preflight.approval_policy}"',
            "-c",
            'approvals_reviewer="user"',
            "-o",
            str(last_message),
        ]
        if preflight.model:
            cmd.extend(["-m", preflight.model])
        cmd.extend(["--", prompt])
        safe_cmd = [redact_secret_text(part, max_chars=300) for part in cmd]
        if len(safe_cmd) >= 2 and safe_cmd[-2] == "--":
            safe_cmd[-1] = f"[PROMPT sha256={_hash_text(prompt)[:16]} chars={len(prompt)}]"
        self.store.update_task(task_id, status="running", started_at=_now())
        self.store.add_event(task_id, "process_start", {"argv": safe_cmd})
        self.store.audit("process_start", {"task_id": task_id, "argv": safe_cmd})
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(preflight.workspace),
                env=build_codex_env(self.config),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
            )
        except Exception as exc:
            self._finish_failed(task_id, f"failed to start codex: {exc}")
            return

        with self._lock:
            self._processes[task_id] = proc
        self.store.update_task(
            task_id,
            process_pid=proc.pid,
            process_create_time=_process_create_time(proc.pid),
        )
        try:
            stdout, stderr = proc.communicate(timeout=self.config.timeout_seconds)
        except subprocess.TimeoutExpired:
            proc.kill()
            stdout, stderr = proc.communicate()
            if self._task_is_cancelled(task_id):
                self._record_process_exit_after_cancel(task_id, proc.returncode)
                return
            self.store.add_event(task_id, "process_timeout", {"timeout_seconds": self.config.timeout_seconds})
            self._finish_failed(task_id, "codex task timed out", stdout=stdout, stderr=stderr)
            return
        finally:
            with self._lock:
                self._processes.pop(task_id, None)

        self._record_jsonl_stdout(task_id, stdout)
        if stderr.strip():
            self.store.add_event(
                task_id,
                "stderr",
                {"preview": redact_secret_text(stderr, max_chars=self.config.event_preview_chars)},
            )
        if self._task_is_cancelled(task_id):
            self._record_process_exit_after_cancel(task_id, proc.returncode)
            return

        final_text = ""
        if last_message.exists():
            final_text = last_message.read_text(encoding="utf-8", errors="replace")
            _chmod_best_effort(last_message, 0o600)
        result = {
            "returncode": proc.returncode,
            "final_message_path": str(last_message) if last_message.exists() else None,
            "final_message_preview": redact_secret_text(final_text, max_chars=self.config.event_preview_chars),
            "stdout_sha256": _hash_text(stdout),
            "stderr_sha256": _hash_text(stderr),
        }
        status = "degraded" if degraded and proc.returncode == 0 else "completed" if proc.returncode == 0 else "failed"
        self.store.update_task(
            task_id,
            status=status,
            completed_at=_now(),
            result_json=_json_dumps(result),
            error=None if proc.returncode == 0 else f"codex exited with {proc.returncode}",
        )
        self.store.add_event(task_id, "task_finished", result | {"status": status})
        self.store.audit("task_finished", {"task_id": task_id, "status": status, "returncode": proc.returncode})

    def _task_is_cancelled(self, task_id: str) -> bool:
        task = self.store.get_task(task_id, reconcile=False)
        return bool(task and task["status"] == "cancelled")

    def _record_process_exit_after_cancel(self, task_id: str, returncode: Optional[int]) -> None:
        payload = {"returncode": returncode}
        self.store.add_event(task_id, "process_exit_after_cancel", payload)
        self.store.audit("process_exit_after_cancel", {"task_id": task_id, **payload})

    def _record_jsonl_stdout(self, task_id: str, stdout: str) -> None:
        for line in stdout.splitlines():
            text = line.strip()
            if not text:
                continue
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                payload = {"text": redact_secret_text(text, max_chars=self.config.event_preview_chars)}
            self.store.add_event(task_id, "codex_event", payload)

    def _finish_failed(
        self,
        task_id: str,
        error: str,
        *,
        stdout: str = "",
        stderr: str = "",
    ) -> None:
        if self._task_is_cancelled(task_id):
            return
        result = {
            "stdout_sha256": _hash_text(stdout),
            "stderr_sha256": _hash_text(stderr),
            "stderr_preview": redact_secret_text(stderr, max_chars=self.config.event_preview_chars),
        }
        self.store.update_task(
            task_id,
            status="failed",
            completed_at=_now(),
            result_json=_json_dumps(result),
            error=redact_secret_text(error, max_chars=500),
        )
        self.store.add_event(task_id, "task_failed", {"error": error, **result})
        self.store.audit("task_failed", {"task_id": task_id, "error": error})


def health_check(config: GatewayConfig) -> dict[str, Any]:
    codex_version = None
    codex_ok = False
    error = None
    try:
        proc = subprocess.run(
            [config.codex_bin, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            env=build_codex_env(config),
        )
        codex_version = (proc.stdout or proc.stderr).strip()
        codex_ok = proc.returncode == 0
        if not codex_ok:
            error = proc.stderr.strip() or f"codex exited with {proc.returncode}"
    except Exception as exc:
        error = str(exc)
    token_present = read_gateway_token(config) is not None
    return {
        "ok": bool(codex_ok and token_present),
        "version": VERSION,
        "home": str(config.home),
        "codex_bin": config.codex_bin,
        "codex_home": str(config.codex_home) if config.codex_home else None,
        "codex_version": codex_version,
        "codex_ok": codex_ok,
        "token_present": token_present,
        "allowed_workspaces": [str(p) for p in config.allowed_workspaces],
        "allow_workspace_write": config.allow_workspace_write,
        "error": error,
    }


def capabilities(config: GatewayConfig) -> dict[str, Any]:
    return {
        "modes": sorted(SUPPORTED_MODES),
        "backends": [BACKEND_APP_SERVER, BACKEND_EXEC],
        "default_backend": config.backend,
        "fallback_backend": config.fallback_backend,
        "http": {
            "host": config.server_host,
            "port": config.server_port,
            "auth": "bearer",
        },
        "mcp_tools": [
            "codex_health",
            "codex_capabilities",
            "codex_task_start",
            "codex_task_status",
            "codex_task_events",
            "codex_task_list",
            "codex_task_cancel",
            "codex_approval_list",
            "codex_approval_respond",
        ],
        "security": {
            "shell": False,
            "danger_full_access_allowed": False,
            "approval_policy_never_allowed": False,
            "workspace_allowlist_required": True,
            "raw_app_server_network_exposed": False,
            "read_only_uses_exec_by_default": not config.allow_app_server_read_only,
            "max_concurrent_tasks": config.max_concurrent_tasks,
        },
    }


def generate_app_server_schema(config: GatewayConfig) -> dict[str, Any]:
    out = _ensure_dir(config.home / "schema")
    proc = subprocess.run(
        [
            config.codex_bin,
            "app-server",
            "generate-json-schema",
            "--experimental",
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        env=build_codex_env(config),
    )
    schema_file = out / "codex_app_server_protocol.v2.schemas.json"
    ok = proc.returncode == 0 and schema_file.exists()
    return {
        "ok": ok,
        "schema_dir": str(out),
        "schema_file": str(schema_file) if schema_file.exists() else None,
        "returncode": proc.returncode,
        "stdout": redact_secret_text(proc.stdout, max_chars=1000),
        "stderr": redact_secret_text(proc.stderr, max_chars=1000),
    }


def _runner(config: Optional[GatewayConfig] = None) -> TaskRunner:
    cfg = config or load_config()
    return TaskRunner(cfg, GatewayStore(cfg))


def create_mcp_server(config: Optional[GatewayConfig] = None):
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:  # pragma: no cover - covered by CLI error path.
        raise RuntimeError("MCP server requires the mcp package") from exc

    cfg = config or load_config()
    runner = _runner(cfg)
    mcp = FastMCP("Hermes Codex Gateway", json_response=True)

    @mcp.tool()
    def codex_health() -> str:
        """Return gateway readiness and Codex CLI availability."""
        return json.dumps(health_check(cfg), indent=2)

    @mcp.tool()
    def codex_capabilities() -> str:
        """Return supported gateway modes, backends, and security controls."""
        return json.dumps(capabilities(cfg), indent=2)

    @mcp.tool()
    def codex_task_start(
        prompt: str,
        workspace: str,
        mode: str = READ_ONLY,
        model: Optional[str] = None,
        backend: Optional[str] = None,
        wait: bool = False,
    ) -> str:
        """Start a local Codex task in an allowlisted workspace.

        Args:
            prompt: Instructions to give Codex.
            workspace: Absolute path to an allowlisted git workspace.
            mode: read_only or workspace_write.
            model: Optional Codex model override.
            backend: codex_app_server, codex_exec, or auto. Defaults to config.
            wait: If true, wait for completion before returning.
        """
        try:
            task = runner.start_task(
                prompt=prompt,
                workspace=workspace,
                mode=mode,
                model=model,
                backend=backend,
                caller="mcp",
                owner_id=MCP_OWNER_ID,
                wait=wait,
            )
            return json.dumps({"ok": True, "task": task}, indent=2)
        except Exception as exc:
            return json.dumps({"ok": False, "error": redact_secret_text(str(exc), max_chars=500)}, indent=2)

    @mcp.tool()
    def codex_task_status(task_id: str) -> str:
        """Return task state and final result metadata."""
        task = runner.store.get_task(task_id, owner_id=MCP_OWNER_ID)
        if not task:
            return json.dumps({"ok": False, "error": f"task not found: {task_id}"}, indent=2)
        return json.dumps({"ok": True, "task": task}, indent=2)

    @mcp.tool()
    def codex_task_events(task_id: str, after_id: int = 0, limit: int = 100) -> str:
        """Return task events after an event id cursor."""
        events = runner.store.list_events(
            task_id,
            after_id=after_id,
            limit=limit,
            owner_id=MCP_OWNER_ID,
        )
        return json.dumps({"ok": True, "events": events}, indent=2)

    @mcp.tool()
    def codex_task_list(limit: int = 20) -> str:
        """List recent Codex gateway tasks."""
        return json.dumps(
            {"ok": True, "tasks": runner.store.list_tasks(limit=limit, owner_id=MCP_OWNER_ID)},
            indent=2,
        )

    @mcp.tool()
    def codex_task_cancel(task_id: str) -> str:
        """Cancel a running Codex task."""
        return json.dumps(runner.cancel_task(task_id, owner_id=MCP_OWNER_ID), indent=2)

    @mcp.tool()
    def codex_approval_list(task_id: Optional[str] = None, status: str = "pending", limit: int = 20) -> str:
        """List pending Codex gateway approval requests."""
        approvals = runner.store.list_approvals(
            task_id=task_id,
            status=status or None,
            limit=limit,
        )
        return json.dumps({"ok": True, "approvals": approvals}, indent=2)

    @mcp.tool()
    def codex_approval_respond(
        approval_id: str,
        decision: str,
        responder: str = "mcp",
    ) -> str:
        """Approve or deny a pending Codex gateway approval request."""
        try:
            approval = runner.store.respond_approval(
                approval_id,
                decision=decision,
                responder=responder,
            )
            return json.dumps({"ok": True, "approval": approval}, indent=2)
        except Exception as exc:
            return json.dumps(
                {"ok": False, "error": redact_secret_text(str(exc), max_chars=500)},
                indent=2,
            )

    return mcp


def run_mcp_server(verbose: bool = False) -> None:
    logging.basicConfig(level=logging.DEBUG if verbose else logging.WARNING, stream=sys.stderr)
    server = create_mcp_server()
    server.run(transport="stdio")


class _GatewayHTTPHandler(BaseHTTPRequestHandler):
    runner: TaskRunner
    config: GatewayConfig
    token: str
    owner_id: str

    server_version = "HermesCodexGateway/0.1"

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/readyz":
            self._send_json(health_check(self.config))
            return
        if not self._authorized():
            return
        if parsed.path == "/v1/capabilities":
            self._send_json(capabilities(self.config))
            return
        if parsed.path == "/v1/tasks":
            self._send_json({"tasks": self.runner.store.list_tasks(owner_id=self.owner_id)})
            return
        if parsed.path == "/v1/approvals":
            self._send_json({"approvals": self.runner.store.list_approvals(status="pending")})
            return
        match = re.fullmatch(r"/v1/tasks/([^/]+)", parsed.path)
        if match:
            task = self.runner.store.get_task(match.group(1), owner_id=self.owner_id)
            if not task:
                self._send_json({"error": "task not found"}, status=HTTPStatus.NOT_FOUND)
                return
            self._send_json({"task": task})
            return
        match = re.fullmatch(r"/v1/tasks/([^/]+)/events", parsed.path)
        if match:
            self._send_json(
                {"events": self.runner.store.list_events(match.group(1), owner_id=self.owner_id)}
            )
            return
        self._send_json({"error": "not found"}, status=HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        if not self._authorized():
            return
        parsed = urlparse(self.path)
        if parsed.path == "/v1/tasks":
            body = self._read_json()
            if body is None:
                return
            try:
                task = self.runner.start_task(
                    prompt=str(body.get("prompt") or ""),
                    workspace=str(body.get("workspace") or ""),
                    mode=str(body.get("mode") or READ_ONLY),
                    model=body.get("model"),
                    backend=body.get("backend"),
                    caller="http",
                    owner_id=self.owner_id,
                    wait=bool(body.get("wait", False)),
                )
            except Exception as exc:
                self._send_json(
                    {"ok": False, "error": redact_secret_text(str(exc), max_chars=500)},
                    status=HTTPStatus.BAD_REQUEST,
                )
                return
            self._send_json({"ok": True, "task": task}, status=HTTPStatus.ACCEPTED)
            return
        match = re.fullmatch(r"/v1/tasks/([^/]+)/cancel", parsed.path)
        if match:
            self._send_json(self.runner.cancel_task(match.group(1), owner_id=self.owner_id))
            return
        match = re.fullmatch(r"/v1/approvals/([^/]+)/respond", parsed.path)
        if match:
            body = self._read_json()
            if body is None:
                return
            try:
                approval = self.runner.store.respond_approval(
                    match.group(1),
                    decision=str(body.get("decision") or ""),
                    responder="http",
                )
            except Exception as exc:
                self._send_json(
                    {"ok": False, "error": redact_secret_text(str(exc), max_chars=500)},
                    status=HTTPStatus.BAD_REQUEST,
                )
                return
            self._send_json({"ok": True, "approval": approval})
            return
        self._send_json({"error": "not found"}, status=HTTPStatus.NOT_FOUND)

    def log_message(self, fmt: str, *args: Any) -> None:
        logger.info("http %s", fmt, *args)

    def _authorized(self) -> bool:
        header = self.headers.get("Authorization", "")
        expected = f"Bearer {self.token}"
        if secrets.compare_digest(header, expected):
            return True
        self._send_json({"error": "unauthorized"}, status=HTTPStatus.UNAUTHORIZED)
        return False

    def _read_json(self) -> Optional[dict[str, Any]]:
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0:
            self._send_json({"error": "empty request body"}, status=HTTPStatus.BAD_REQUEST)
            return None
        max_body = max(8192, self.config.max_prompt_chars + 8192)
        if length > max_body:
            self._send_json(
                {"error": "request body too large"},
                status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            )
            return None
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json({"error": "invalid JSON"}, status=HTTPStatus.BAD_REQUEST)
            return None
        if not isinstance(data, dict):
            self._send_json({"error": "JSON body must be an object"}, status=HTTPStatus.BAD_REQUEST)
            return None
        return data

    def _send_json(self, payload: dict[str, Any], *, status: HTTPStatus = HTTPStatus.OK) -> None:
        encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
        self.send_response(int(status))
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


def run_http_server(config: Optional[GatewayConfig] = None) -> None:
    cfg = config or load_config()
    if cfg.server_host not in {"127.0.0.1", "localhost", "::1"}:
        raise SystemExit("Refusing to bind non-loopback host")
    token = ensure_gateway_token(cfg, rotate=False)
    runner = _runner(cfg)

    class Handler(_GatewayHTTPHandler):
        pass

    Handler.runner = runner
    Handler.config = cfg
    Handler.token = token
    Handler.owner_id = _http_owner_id(token)

    server = ThreadingHTTPServer((cfg.server_host, cfg.server_port), Handler)
    print(f"hermes-codex-gateway listening on http://{cfg.server_host}:{cfg.server_port}", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hermes-codex-gateway")
    parser.add_argument("--config", help="Path to config.yaml")
    sub = parser.add_subparsers(dest="command")

    init_p = sub.add_parser("init", help="Create gateway home/config/token files")
    init_p.add_argument("--workspace", default=os.getcwd(), help="Workspace to allowlist")
    init_p.add_argument("--allow-write", action="store_true", help="Enable workspace_write mode")
    init_p.add_argument("--force", action="store_true", help="Overwrite existing config")

    sub.add_parser("health", help="Check Codex and gateway readiness")
    sub.add_parser("capabilities", help="Show supported gateway capabilities")
    sub.add_parser("probe", help="Generate Codex app-server schemas and run readiness checks")
    serve_p = sub.add_parser("serve", help="Run loopback HTTP API")
    serve_p.add_argument("--verbose", action="store_true")
    mcp_p = sub.add_parser("mcp", help="Run stdio MCP server")
    mcp_p.add_argument("--verbose", action="store_true")

    task_p = sub.add_parser("task", help="Manage tasks")
    task_sub = task_p.add_subparsers(dest="task_command")
    start_p = task_sub.add_parser("start", help="Start a task")
    start_p.add_argument("prompt")
    start_p.add_argument("--workspace", required=True)
    start_p.add_argument("--mode", choices=sorted(SUPPORTED_MODES), default=READ_ONLY)
    start_p.add_argument("--model")
    start_p.add_argument("--backend", choices=sorted(SUPPORTED_BACKENDS))
    start_p.add_argument("--wait", action="store_true")
    status_p = task_sub.add_parser("status", help="Show a task")
    status_p.add_argument("task_id")
    events_p = task_sub.add_parser("events", help="Show task events")
    events_p.add_argument("task_id")
    events_p.add_argument("--after-id", type=int, default=0)
    events_p.add_argument("--limit", type=int, default=100)
    list_p = task_sub.add_parser("list", help="List tasks")
    list_p.add_argument("--limit", type=int, default=20)
    cancel_p = task_sub.add_parser("cancel", help="Cancel a task")
    cancel_p.add_argument("task_id")

    approval_p = sub.add_parser("approval", help="Manage approval requests")
    approval_sub = approval_p.add_subparsers(dest="approval_command")
    approval_list = approval_sub.add_parser("list", help="List approval requests")
    approval_list.add_argument("--task-id")
    approval_list.add_argument("--status", default="pending")
    approval_list.add_argument("--limit", type=int, default=20)
    approval_respond = approval_sub.add_parser("respond", help="Approve or deny an approval")
    approval_respond.add_argument("approval_id")
    approval_respond.add_argument("decision", choices=["approve", "session", "deny"])
    approval_respond.add_argument("--responder", default="cli")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 2

    config_path = Path(args.config).expanduser() if args.config else None
    if args.command == "init":
        path = write_default_config(
            workspace=Path(args.workspace),
            allow_write=bool(args.allow_write),
            force=bool(args.force),
        )
        cfg = load_config(path)
        token = ensure_gateway_token(cfg, rotate=False)
        _print_json({"ok": True, "config": str(path), "token_file": str(cfg.token_file), "token_sha256": _hash_text(token)})
        return 0

    cfg = load_config(config_path)
    if args.command == "health":
        _print_json(health_check(cfg))
        return 0
    if args.command == "capabilities":
        _print_json(capabilities(cfg))
        return 0
    if args.command == "probe":
        schema = generate_app_server_schema(cfg)
        _print_json({"health": health_check(cfg), "schema": schema})
        return 0 if schema["ok"] else 1
    if args.command == "serve":
        logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, stream=sys.stderr)
        run_http_server(cfg)
        return 0
    if args.command == "mcp":
        run_mcp_server(verbose=bool(args.verbose))
        return 0
    if args.command == "task":
        runner = _runner(cfg)
        if args.task_command == "start":
            _print_json(
                runner.start_task(
                    prompt=args.prompt,
                    workspace=args.workspace,
                    mode=args.mode,
                    model=args.model,
                    backend=args.backend,
                    caller="cli",
                    owner_id=LOCAL_OWNER_ID,
                    wait=bool(args.wait),
                )
            )
            return 0
        if args.task_command == "status":
            _print_json(runner.store.get_task(args.task_id) or {"error": "task not found"})
            return 0
        if args.task_command == "events":
            _print_json(runner.store.list_events(args.task_id, after_id=args.after_id, limit=args.limit))
            return 0
        if args.task_command == "list":
            _print_json(runner.store.list_tasks(limit=args.limit))
            return 0
        if args.task_command == "cancel":
            _print_json(runner.cancel_task(args.task_id))
            return 0
    if args.command == "approval":
        store = GatewayStore(cfg)
        if args.approval_command == "list":
            _print_json(
                store.list_approvals(
                    task_id=args.task_id,
                    status=args.status or None,
                    limit=args.limit,
                )
            )
            return 0
        if args.approval_command == "respond":
            _print_json(
                store.respond_approval(
                    args.approval_id,
                    decision=args.decision,
                    responder=args.responder,
                )
            )
            return 0
    parser.print_help()
    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
