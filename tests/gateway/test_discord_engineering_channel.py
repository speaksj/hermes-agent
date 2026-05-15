"""Regression tests for the trusted Discord #dept-eng routing contract."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import sys

import pytest

from gateway.config import PlatformConfig


DEPT_ENG_CHANNEL_ID = "1504325971132813312"
GENERAL_CHANNEL_ID = "1504183414784528396"
ENG_PROMPT = "Department context: ENG (eng).\nTreat this as engineering intake."


def _ensure_discord_mock():
    """Install a mock discord module when discord.py isn't available."""
    if "discord" in sys.modules and hasattr(sys.modules["discord"], "__file__"):
        return

    discord_mod = MagicMock()
    discord_mod.Intents.default.return_value = MagicMock()
    discord_mod.Client = MagicMock
    discord_mod.File = MagicMock
    discord_mod.DMChannel = type("DMChannel", (), {})
    discord_mod.Thread = type("Thread", (), {})
    discord_mod.ForumChannel = type("ForumChannel", (), {})
    discord_mod.MessageType = SimpleNamespace(default="default", reply="reply")
    discord_mod.ui = SimpleNamespace(View=object, button=lambda *a, **k: (lambda fn: fn), Button=object)
    discord_mod.ButtonStyle = SimpleNamespace(
        success=1,
        primary=2,
        secondary=2,
        danger=3,
        green=1,
        grey=2,
        blurple=2,
        red=3,
    )
    discord_mod.Color = SimpleNamespace(
        orange=lambda: 1,
        green=lambda: 2,
        blue=lambda: 3,
        red=lambda: 4,
        purple=lambda: 5,
    )
    discord_mod.Interaction = object
    discord_mod.Embed = MagicMock
    discord_mod.app_commands = SimpleNamespace(
        describe=lambda **kwargs: (lambda fn: fn),
        choices=lambda **kwargs: (lambda fn: fn),
        Choice=lambda **kwargs: SimpleNamespace(**kwargs),
    )

    ext_mod = MagicMock()
    commands_mod = MagicMock()
    commands_mod.Bot = MagicMock
    ext_mod.commands = commands_mod

    sys.modules.setdefault("discord", discord_mod)
    sys.modules.setdefault("discord.ext", ext_mod)
    sys.modules.setdefault("discord.ext.commands", commands_mod)


_ensure_discord_mock()

import gateway.platforms.discord as discord_platform  # noqa: E402
from gateway.config import GatewayConfig, Platform, load_gateway_config  # noqa: E402
from gateway.platforms.base import MessageEvent, MessageType  # noqa: E402
from gateway.platforms.discord import DiscordAdapter  # noqa: E402
from gateway.run import GatewayRunner  # noqa: E402
from gateway.session import SessionSource  # noqa: E402


class FakeTextChannel:
    def __init__(self, channel_id: str = DEPT_ENG_CHANNEL_ID, name: str = "dept-eng"):
        self.id = int(channel_id)
        self.name = name
        self.guild = SimpleNamespace(id=100, name="sj_agents_server")
        self.topic = None


class FakeThread:
    def __init__(self, channel_id: str = "1504327000000000000", name: str = "thread", parent=None):
        self.id = int(channel_id)
        self.name = name
        self.parent = parent
        self.parent_id = getattr(parent, "id", None)
        self.guild = getattr(parent, "guild", None) or SimpleNamespace(id=100, name="sj_agents_server")
        self.topic = None


@pytest.fixture
def adapter(monkeypatch):
    monkeypatch.setattr(discord_platform.discord, "Thread", FakeThread, raising=False)

    config = PlatformConfig(enabled=True, token="fake-token")
    adapter = DiscordAdapter(config)
    adapter._client = SimpleNamespace(user=SimpleNamespace(id=999, bot=True))
    adapter._text_batch_delay_seconds = 0
    adapter.config.extra = {
        "require_mention": True,
        "free_response_channels": [DEPT_ENG_CHANNEL_ID],
        "channel_skill_bindings": [
            {"id": DEPT_ENG_CHANNEL_ID, "skills": ["engineering-department"]},
        ],
        "channel_prompts": {
            DEPT_ENG_CHANNEL_ID: ENG_PROMPT,
        },
    }
    adapter.handle_message = AsyncMock()
    return adapter


def make_message(*, channel, content: str, mentions=None):
    author = SimpleNamespace(id=42, display_name="smartwater_goldfish", name="smartwater_goldfish", bot=False)
    return SimpleNamespace(
        id=123,
        content=content,
        mentions=list(mentions or []),
        attachments=[],
        reference=None,
        created_at=datetime.now(timezone.utc),
        channel=channel,
        author=author,
        guild=getattr(channel, "guild", None),
        type=discord_platform.discord.MessageType.default,
    )


def _set_department_env(monkeypatch, *, allowed=True, no_thread=False):
    allowed_channels = [GENERAL_CHANNEL_ID]
    if allowed:
        allowed_channels.append(DEPT_ENG_CHANNEL_ID)

    monkeypatch.setenv("DISCORD_ALLOWED_CHANNELS", ",".join(allowed_channels))
    monkeypatch.setenv("DISCORD_NO_THREAD_CHANNELS", DEPT_ENG_CHANNEL_ID if no_thread else "")
    monkeypatch.setenv("DISCORD_STRICT_THREAD_CHANNELS", DEPT_ENG_CHANNEL_ID)
    monkeypatch.setenv("DISCORD_IGNORED_CHANNELS", "")
    monkeypatch.setenv("DISCORD_AUTO_THREAD", "true")
    monkeypatch.setenv("DISCORD_REQUIRE_MENTION", "true")


@pytest.mark.asyncio
async def test_dept_eng_accepts_unmentioned_message_with_skill_prompt_and_threaded_reply(adapter, monkeypatch):
    _set_department_env(monkeypatch)
    parent = FakeTextChannel()
    thread = FakeThread(parent=parent)
    adapter._auto_create_thread = AsyncMock(return_value=thread)

    message = make_message(
        channel=parent,
        content="investigate a Hermes gateway bug",
    )

    await adapter._handle_message(message)

    adapter._auto_create_thread.assert_awaited_once()
    adapter.handle_message.assert_awaited_once()
    event = adapter.handle_message.await_args.args[0]
    assert event.text == "investigate a Hermes gateway bug"
    assert event.source.chat_id == str(thread.id)
    assert event.source.thread_id == str(thread.id)
    assert event.source.parent_chat_id == DEPT_ENG_CHANNEL_ID
    assert event.source.chat_type == "thread"
    assert event.source.message_id == "123"
    assert event.auto_skill == ["engineering-department"]
    assert event.channel_prompt == ENG_PROMPT


@pytest.mark.asyncio
async def test_dept_eng_allowed_channel_drift_blocks_even_when_free_response(adapter, monkeypatch):
    _set_department_env(monkeypatch, allowed=False)

    message = make_message(
        channel=FakeTextChannel(),
        content="this should be blocked by the env allowlist",
    )

    await adapter._handle_message(message)

    adapter.handle_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_dept_eng_free_response_drift_blocks_unmentioned_messages(adapter, monkeypatch):
    _set_department_env(monkeypatch)
    adapter.config.extra["free_response_channels"] = []

    message = make_message(
        channel=FakeTextChannel(),
        content="this should still need a bot mention",
    )

    await adapter._handle_message(message)

    adapter.handle_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_dept_eng_parent_thread_inherits_skill_prompt_and_free_response(adapter, monkeypatch):
    _set_department_env(monkeypatch)
    parent = FakeTextChannel()
    thread = FakeThread(name="follow-up", parent=parent)

    message = make_message(
        channel=thread,
        content="follow-up from an engineering thread",
    )

    await adapter._handle_message(message)

    adapter.handle_message.assert_awaited_once()
    event = adapter.handle_message.await_args.args[0]
    assert event.source.chat_id == str(thread.id)
    assert event.source.parent_chat_id == DEPT_ENG_CHANNEL_ID
    assert event.source.chat_type == "thread"
    assert event.auto_skill == ["engineering-department"]
    assert event.channel_prompt == ENG_PROMPT


def test_config_bridges_dept_eng_discord_contract(monkeypatch, tmp_path):
    import os

    config_file = tmp_path / "config.yaml"
    config_file.write_text(
        "\n".join(
            [
                "discord:",
                "  require_mention: true",
                "  free_response_channels:",
                f"    - '{DEPT_ENG_CHANNEL_ID}'",
                "  allowed_channels:",
                f"    - '{GENERAL_CHANNEL_ID}'",
                f"    - '{DEPT_ENG_CHANNEL_ID}'",
                "  strict_thread_channels:",
                f"    - '{DEPT_ENG_CHANNEL_ID}'",
                "  channel_skill_bindings:",
                f"    - id: '{DEPT_ENG_CHANNEL_ID}'",
                "      skills:",
                "        - engineering-department",
                "  channel_kanban_bindings:",
                f"    - id: '{DEPT_ENG_CHANNEL_ID}'",
                "      board: default",
                "      tenant: dept-eng",
                "      required: true",
                "      track_status: true",
                "  channel_prompts:",
                f"    '{DEPT_ENG_CHANNEL_ID}': |",
                "      Department context: ENG (eng).",
                "      Treat this as engineering intake.",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    # Use empty setenv calls rather than delenv so pytest restores variables
    # that load_gateway_config writes directly into os.environ.
    monkeypatch.setenv("DISCORD_FREE_RESPONSE_CHANNELS", "")
    monkeypatch.setenv("DISCORD_ALLOWED_CHANNELS", "")
    monkeypatch.setenv("DISCORD_NO_THREAD_CHANNELS", "")
    monkeypatch.setenv("DISCORD_STRICT_THREAD_CHANNELS", "")
    monkeypatch.setenv("DISCORD_REQUIRE_MENTION", "")

    config = load_gateway_config()
    extra = config.platforms[Platform.DISCORD].extra

    assert extra["require_mention"] is True
    assert extra["free_response_channels"] == [DEPT_ENG_CHANNEL_ID]
    assert extra["strict_thread_channels"] == [DEPT_ENG_CHANNEL_ID]
    assert extra["channel_skill_bindings"] == [
        {"id": DEPT_ENG_CHANNEL_ID, "skills": ["engineering-department"]},
    ]
    assert extra["channel_kanban_bindings"] == [
        {
            "id": DEPT_ENG_CHANNEL_ID,
            "board": "default",
            "tenant": "dept-eng",
            "required": True,
            "track_status": True,
        },
    ]
    assert extra["channel_prompts"][DEPT_ENG_CHANNEL_ID].startswith("Department context: ENG")
    assert os.getenv("DISCORD_ALLOWED_CHANNELS") == f"{GENERAL_CHANNEL_ID},{DEPT_ENG_CHANNEL_ID}"
    assert os.getenv("DISCORD_NO_THREAD_CHANNELS") == ""
    assert os.getenv("DISCORD_STRICT_THREAD_CHANNELS") == DEPT_ENG_CHANNEL_ID


@pytest.mark.asyncio
async def test_manual_kanban_board_creates_ticket_without_status_automation(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_KANBAN_HOME", str(tmp_path))
    import hermes_cli.config as config_mod
    from hermes_cli import kanban_db as kb

    monkeypatch.setattr(
        config_mod,
        "load_config",
        lambda: {"kanban": {"manual_boards": ["personal"]}},
    )
    kb.create_board("personal", name="Personal")

    config = GatewayConfig()
    config.platforms[Platform.DISCORD] = PlatformConfig(enabled=True, token="fake-token")
    config.platforms[Platform.DISCORD].extra = {
        "channel_kanban_bindings": [
            {
                "id": DEPT_ENG_CHANNEL_ID,
                "board": "personal",
                "tenant": "personal",
                "required": True,
                "track_status": True,
            }
        ]
    }
    runner = GatewayRunner.__new__(GatewayRunner)
    runner.config = config
    runner.adapters = {}
    runner._kanban_notifier_profile = "default"

    source = SessionSource(
        platform=Platform.DISCORD,
        chat_id="1504327000000000000",
        chat_name="personal tracker thread",
        chat_type="thread",
        user_id="42",
        user_name="smartwater_goldfish",
        thread_id="1504327000000000000",
        parent_chat_id=DEPT_ENG_CHANNEL_ID,
        message_id="123",
    )
    event = MessageEvent(
        text="Track a personal project manually",
        message_type=MessageType.TEXT,
        source=source,
        message_id="123",
    )

    sync = await runner._ensure_gateway_kanban_sync(event, source)
    assert sync is not None
    assert sync["board"] == "personal"
    assert sync["manual_board"] is True
    assert sync["track_status"] is False
    assert sync["run_id"] is None
    assert "manual/passive" in runner._kanban_context_note(sync)
    await runner._complete_gateway_kanban_sync(sync, "Not auto-completing this tracker card.")

    with kb.connect(board="personal") as conn:
        task = kb.get_task(conn, sync["task_id"])
        assert task is not None
        assert task.status == "ready"
        assert task.tenant == "personal"
        assert task.current_run_id is None
        comments = kb.list_comments(conn, task.id)
        assert any("Track a personal project manually" in c.body for c in comments)
        assert any("Not auto-completing this tracker card" in c.body for c in comments)


@pytest.mark.asyncio
async def test_manual_kanban_gateway_sync_detects_env_pinned_db_alias(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_KANBAN_HOME", str(tmp_path))
    import hermes_cli.config as config_mod
    from hermes_cli import kanban_db as kb

    personal_db = kb.kanban_db_path(board="personal")
    monkeypatch.setenv("HERMES_KANBAN_DB", str(personal_db))
    monkeypatch.setattr(
        config_mod,
        "load_config",
        lambda: {"kanban": {"manual_boards": ["personal"]}},
    )
    kb.create_board("personal", name="Personal")

    config = GatewayConfig()
    config.platforms[Platform.DISCORD] = PlatformConfig(enabled=True, token="fake-token")
    config.platforms[Platform.DISCORD].extra = {
        "channel_kanban_bindings": [
            {
                "id": DEPT_ENG_CHANNEL_ID,
                # Binding intentionally omits board/default. HERMES_KANBAN_DB
                # makes it resolve to the same physical DB as manual board
                # "personal", so status automation must still stay off.
                "tenant": "personal",
                "required": True,
                "track_status": True,
            }
        ]
    }
    runner = GatewayRunner.__new__(GatewayRunner)
    runner.config = config
    runner.adapters = {}
    runner._kanban_notifier_profile = "default"

    source = SessionSource(
        platform=Platform.DISCORD,
        chat_id="1504327000000000001",
        chat_name="personal tracker alias thread",
        chat_type="thread",
        user_id="42",
        user_name="smartwater_goldfish",
        thread_id="1504327000000000001",
        parent_chat_id=DEPT_ENG_CHANNEL_ID,
        message_id="123",
    )
    event = MessageEvent(
        text="Track another personal project manually",
        message_type=MessageType.TEXT,
        source=source,
        message_id="123",
    )

    sync = await runner._ensure_gateway_kanban_sync(event, source)
    assert sync is not None
    assert sync["board"] is None
    assert sync["manual_board"] is True
    assert sync["track_status"] is False
    assert sync["run_id"] is None
    await runner._complete_gateway_kanban_sync(sync, "Should remain manually tracked.")

    with kb.connect(board="personal") as conn:
        task = kb.get_task(conn, sync["task_id"])
        assert task is not None
        assert task.status == "ready"
        assert task.current_run_id is None


@pytest.mark.asyncio
async def test_dept_eng_kanban_sync_maps_thread_to_ticket_and_closes_run(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_KANBAN_HOME", str(tmp_path))

    config = GatewayConfig()
    config.platforms[Platform.DISCORD] = PlatformConfig(enabled=True, token="fake-token")
    config.platforms[Platform.DISCORD].extra = {
        "channel_kanban_bindings": [
            {
                "id": DEPT_ENG_CHANNEL_ID,
                "board": "default",
                "tenant": "dept-eng",
                "required": True,
                "track_status": True,
            }
        ]
    }
    runner = GatewayRunner.__new__(GatewayRunner)
    runner.config = config
    runner.adapters = {}
    runner._kanban_notifier_profile = "default"

    source = SessionSource(
        platform=Platform.DISCORD,
        chat_id="1504327000000000000",
        chat_name="sj_agents_server / #dept-eng / bug thread",
        chat_type="thread",
        user_id="42",
        user_name="smartwater_goldfish",
        thread_id="1504327000000000000",
        parent_chat_id=DEPT_ENG_CHANNEL_ID,
        message_id="123",
    )
    event = MessageEvent(
        text="Fix dept-eng ticket tracking",
        message_type=MessageType.TEXT,
        source=source,
        message_id="123",
    )

    sync = await runner._ensure_gateway_kanban_sync(event, source)
    assert sync is not None
    assert sync["created"] is True
    assert sync["run_id"]
    await runner._complete_gateway_kanban_sync(sync, "Done: fixed and tested.")

    from hermes_cli import kanban_db as kb

    with kb.connect() as conn:
        task = kb.get_task(conn, sync["task_id"])
        assert task is not None
        assert task.status == "done"
        assert task.tenant == "dept-eng"
        assert task.idempotency_key == "gateway:discord:thread:1504325971132813312:1504327000000000000"
        comments = kb.list_comments(conn, task.id)
        assert any("Fix dept-eng ticket tracking" in c.body for c in comments)
        assert any("Done: fixed and tested" in c.body for c in comments)
        subs = kb.list_notify_subs(conn, task.id)
        assert subs == [
            {
                "task_id": task.id,
                "platform": "discord",
                "chat_id": "1504327000000000000",
                "thread_id": "1504327000000000000",
                "user_id": "42",
                "notifier_profile": "default",
                "created_at": subs[0]["created_at"],
                "last_event_id": 0,
            }
        ]


@pytest.mark.asyncio
async def test_dept_eng_kanban_sync_reuses_existing_thread_ticket(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_KANBAN_HOME", str(tmp_path))

    config = GatewayConfig()
    config.platforms[Platform.DISCORD] = PlatformConfig(enabled=True, token="fake-token")
    config.platforms[Platform.DISCORD].extra = {
        "channel_kanban_bindings": [{"id": DEPT_ENG_CHANNEL_ID, "tenant": "dept-eng"}]
    }
    runner = GatewayRunner.__new__(GatewayRunner)
    runner.config = config
    runner.adapters = {}
    runner._kanban_notifier_profile = "default"

    source = SessionSource(
        platform=Platform.DISCORD,
        chat_id="1504327000000000000",
        chat_name="bug thread",
        chat_type="thread",
        user_id="42",
        user_name="smartwater_goldfish",
        thread_id="1504327000000000000",
        parent_chat_id=DEPT_ENG_CHANNEL_ID,
        message_id="123",
    )
    first = MessageEvent(
        text="Initial request",
        message_type=MessageType.TEXT,
        source=source,
        message_id="123",
    )
    second = MessageEvent(
        text="Follow-up status update",
        message_type=MessageType.TEXT,
        source=source,
        message_id="124",
    )

    sync1 = await runner._ensure_gateway_kanban_sync(first, source)
    await runner._complete_gateway_kanban_sync(sync1, "Initial response")
    sync2 = await runner._ensure_gateway_kanban_sync(second, source)

    assert sync1["task_id"] == sync2["task_id"]
    assert sync2["created"] is False

    from hermes_cli import kanban_db as kb

    with kb.connect() as conn:
        task = kb.get_task(conn, sync2["task_id"])
        assert task.status == "running"
        comments = kb.list_comments(conn, task.id)
        assert any("Initial request" in c.body for c in comments)
        assert any("Follow-up status update" in c.body for c in comments)
