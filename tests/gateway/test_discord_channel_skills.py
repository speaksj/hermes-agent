"""Tests for Discord channel_skill_bindings auto-skill resolution."""
from unittest.mock import MagicMock
import pytest


def _make_adapter():
    """Create a minimal DiscordAdapter with mocked config."""
    from gateway.platforms.discord import DiscordAdapter
    adapter = object.__new__(DiscordAdapter)
    adapter.config = MagicMock()
    adapter.config.extra = {}
    return adapter


class TestResolveChannelSkills:
    def test_no_bindings_returns_none(self):
        adapter = _make_adapter()
        assert adapter._resolve_channel_skills("123") is None

    def test_match_by_channel_id(self):
        adapter = _make_adapter()
        adapter.config.extra = {
            "channel_skill_bindings": [
                {"id": "100", "skills": ["skill-a", "skill-b"]},
            ]
        }
        assert adapter._resolve_channel_skills("100") == ["skill-a", "skill-b"]

    def test_match_by_parent_id(self):
        adapter = _make_adapter()
        adapter.config.extra = {
            "channel_skill_bindings": [
                {"id": "200", "skills": ["forum-skill"]},
            ]
        }
        # channel_id doesn't match, but parent_id does (forum thread)
        assert adapter._resolve_channel_skills("999", parent_id="200") == ["forum-skill"]

    def test_no_match_returns_none(self):
        adapter = _make_adapter()
        adapter.config.extra = {
            "channel_skill_bindings": [
                {"id": "100", "skills": ["skill-a"]},
            ]
        }
        assert adapter._resolve_channel_skills("999") is None

    def test_single_skill_string(self):
        adapter = _make_adapter()
        adapter.config.extra = {
            "channel_skill_bindings": [
                {"id": "100", "skill": "solo-skill"},
            ]
        }
        assert adapter._resolve_channel_skills("100") == ["solo-skill"]

    def test_dedup_preserves_order(self):
        adapter = _make_adapter()
        adapter.config.extra = {
            "channel_skill_bindings": [
                {"id": "100", "skills": ["a", "b", "a", "c", "b"]},
            ]
        }
        assert adapter._resolve_channel_skills("100") == ["a", "b", "c"]


def test_discord_session_context_enforces_concise_honest_style():
    from gateway.config import Platform
    from gateway.session import SessionContext, SessionSource, build_session_context_prompt

    source = SessionSource(
        platform=Platform.DISCORD,
        chat_id="123",
        chat_name="#general",
        chat_type="channel",
        user_id="u1",
        user_name="SJ",
    )
    prompt = build_session_context_prompt(
        SessionContext(source=source, connected_platforms=[Platform.DISCORD], home_channels={})
    ).lower()

    assert "discord communication policy" in prompt
    assert "clear" in prompt
    assert "concise" in prompt
    assert "honest" in prompt


def test_config_bridges_discord_channel_skill_bindings(monkeypatch, tmp_path):
    """Top-level discord.channel_skill_bindings becomes platform extra config."""
    import yaml
    from gateway.config import Platform, load_gateway_config

    config_file = tmp_path / "config.yaml"
    config_file.write_text(
        yaml.dump(
            {
                "discord": {
                    "channel_skill_bindings": [
                        {"id": "123", "skills": ["engineering-department"]},
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))

    config = load_gateway_config()

    assert config.platforms[Platform.DISCORD].extra["channel_skill_bindings"] == [
        {"id": "123", "skills": ["engineering-department"]},
    ]
