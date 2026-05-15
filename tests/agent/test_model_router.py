from agent.model_router import DISCORD_CONCISE_STYLE_PROMPT, classify_task, select_model_route


def test_quick_reply_routes_to_small_cap_and_mini_model():
    decision = select_model_route(
        "ok?",
        config={"enabled": True},
        current_model="openai/gpt-5.5",
        current_provider="openrouter",
    )

    assert decision.task_type == "quick_reply"
    assert decision.model == "openai/gpt-5.1-mini"
    assert decision.max_tokens == 768
    assert decision.reasoning_effort == "low"


def test_engineering_architecture_gets_frontier_and_bounded_tokens():
    decision = select_model_route(
        "In the engineering department, design a model selection routing architecture and token budget policy",
        platform="discord",
        channel_prompt="Department context: ENG (eng).",
        config={"enabled": True},
        current_model="openai/gpt-5.1",
        current_provider="openrouter",
    )

    assert decision.task_type == "engineering_architecture"
    assert decision.model == "openai/gpt-5.5"
    assert decision.max_tokens == 9000
    assert decision.reasoning_effort == "high"


def test_hard_cap_clamps_overlarge_task_budget():
    decision = select_model_route(
        "write a rigorous research synthesis",
        config={
            "enabled": True,
            "hard_max_tokens": 4096,
            "max_tokens_by_task": {"research_synthesis": 65000},
        },
    )

    assert decision.task_type == "research_synthesis"
    assert decision.max_tokens == 4096


def test_tiny_hard_cap_normalizes_to_minimum_safe_budget():
    decision = select_model_route(
        "ok?",
        config={"enabled": True, "hard_max_tokens": 128},
    )

    assert decision.max_tokens == 256


def test_service_tier_aliases_are_normalized():
    decision = select_model_route(
        "ok?",
        config={
            "enabled": True,
            "service_tier_by_task": {"quick_reply": "fast"},
        },
    )

    assert decision.service_tier == "priority"


def test_disabled_routing_leaves_model_unchanged():
    decision = select_model_route("hello", config={"enabled": False}, current_model="x")

    assert decision.task_type == "disabled"
    assert decision.model is None
    assert decision.max_tokens is None


def test_direct_provider_keeps_current_model_but_still_caps_tokens():
    decision = select_model_route(
        "ok?",
        config={"enabled": True},
        current_model="claude-sonnet-4.6",
        current_provider="anthropic",
    )

    assert decision.task_type == "quick_reply"
    assert decision.model == "claude-sonnet-4.6"
    assert decision.max_tokens == 768
    assert decision.provider_sort is None


def test_explicit_task_model_override_applies_to_direct_provider():
    decision = select_model_route(
        "ok?",
        config={
            "enabled": True,
            "models_by_task": {"quick_reply": "claude-haiku-4.5"},
        },
        current_model="claude-sonnet-4.6",
        current_provider="anthropic",
    )

    assert decision.model == "claude-haiku-4.5"


def test_discord_style_policy_is_concise_and_honest():
    prompt = DISCORD_CONCISE_STYLE_PROMPT.lower()

    assert "clear" in prompt
    assert "concise" in prompt
    assert "honest" in prompt
    assert "do not overclaim" in prompt
