"""Deterministic turn-level model and token-budget routing.

This module is intentionally heuristic and local-only: it must be cheap,
predictable, and safe to call before every model request. It does not call an
LLM. The goal is to keep routine Hermes/Gateway work off expensive frontier
routes while preserving escalation for genuinely hard or high-risk tasks.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


DISCORD_CONCISE_STYLE_PROMPT = """Discord communication policy:
- Be clear, concise, and intellectually honest at all times.
- Lead with the answer/status first; avoid long preambles.
- Prefer short bullets over essays. Include only the detail needed for the user's decision.
- State uncertainty, blockers, verification, and residual risk plainly.
- Do not overclaim. If work is not verified, say so.
""".strip()


OPENROUTER_MODEL_PROVIDERS = frozenset({"openrouter", "nous"})


@dataclass(frozen=True)
class ModelRouteDecision:
    """Routing decision for one user turn."""

    task_type: str
    model: str | None = None
    max_tokens: int | None = None
    reasoning_effort: str | None = None
    service_tier: str | None = None
    provider_sort: str | None = None
    explanation: str = ""


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _as_int(value: Any, default: int) -> int:
    try:
        if isinstance(value, bool):
            raise ValueError
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _word_hit(text: str, words: tuple[str, ...]) -> bool:
    return any(w in text for w in words)


def _provider_allows_default_model_switch(provider: str, cfg: Mapping[str, Any]) -> bool:
    """Return whether built-in route model IDs are valid for this provider.

    The built-in model table uses OpenRouter/Nous-style IDs such as
    ``openai/gpt-5.5``. Sending those IDs to direct providers like Anthropic or
    OpenAI would break otherwise-valid configs. Users can still override
    ``models_by_task`` explicitly for any provider; this guard only controls the
    built-in fallback table.
    """

    provider = (provider or "").strip().lower()
    raw_enabled = cfg.get("enabled_providers")
    if isinstance(raw_enabled, (list, tuple, set)) and raw_enabled:
        enabled = {str(p).strip().lower() for p in raw_enabled if str(p).strip()}
    else:
        enabled = set(OPENROUTER_MODEL_PROVIDERS)
    return provider in enabled


def classify_task(user_message: str, *, platform: str = "", channel_prompt: str = "") -> str:
    """Classify a turn into a small deterministic task taxonomy.

    The taxonomy is deliberately coarse: it controls output caps and model tier,
    not correctness semantics. Keep this function side-effect-free and cheap.
    """

    msg = (user_message or "").lower()
    ctx = (channel_prompt or "").lower()
    hay = f"{msg}\n{ctx}"

    if _word_hit(hay, ("security", "secret", "credential", "auth", "permission", "approval", "danger", "destructive", "force push", "sudo")):
        return "sensitive_review"

    if _word_hit(hay, ("eng (eng)", "engineering department", "code", "bug", "test", "pytest", "typecheck", "build", "repo", "pull request", "pr review", "codex", "kanban", "workspace_write", "patch")):
        if _word_hit(msg, ("architecture", "design", "root cause", "systematic", "gateway", "provider", "routing", "model selection", "token", "cost", "config", "schema")):
            return "engineering_architecture"
        return "engineering_implementation"

    if _word_hit(msg, ("research", "study", "analyze", "compare", "evaluate", "rigorous", "conclusive", "objective", "intellectually honest", "briefing", "summarize latest")):
        return "research_synthesis"

    if _word_hit(hay, ("department context", "office hours", "dept/", "speak-departure", "doug", "keith", "real-estate", "uplevel-speak")):
        return "department_ops"

    if _word_hit(msg, ("status", "what happened", "progress", "blocked", "done", "update", "summary")):
        return "status_update"

    if len(msg) < 220 and not _word_hit(msg, ("explain", "why", "how", "plan", "implement", "build", "write")):
        return "quick_reply"

    return "general"


def select_model_route(
    user_message: str,
    *,
    platform: str = "",
    channel_prompt: str = "",
    config: Mapping[str, Any] | None = None,
    current_model: str | None = None,
    current_provider: str | None = None,
) -> ModelRouteDecision:
    """Return the model/output-token policy for a user turn.

    Config shape::

      model_routing:
        enabled: true
        enabled_providers: [openrouter, nous]
        default_model: openai/gpt-5.1
        max_tokens_by_task: {quick_reply: 768, ...}
        models_by_task: {engineering_implementation: openai/gpt-5.1, ...}
        reasoning_effort_by_task: {quick_reply: low, ...}
        provider_sort_by_task: {quick_reply: price, ...}
        service_tier_by_task: { ... }

    Unknown or missing values fall back to conservative built-ins.
    """

    cfg = dict(config or {})
    if not _as_bool(cfg.get("enabled"), default=False):
        return ModelRouteDecision(task_type="disabled")

    task_type = classify_task(user_message, platform=platform, channel_prompt=channel_prompt)

    default_max_tokens = {
        "quick_reply": 768,
        "status_update": 1200,
        "general": 2500,
        "department_ops": 3000,
        "engineering_implementation": 4500,
        "engineering_architecture": 9000,
        "research_synthesis": 7000,
        "sensitive_review": 9000,
    }
    default_reasoning = {
        "quick_reply": "low",
        "status_update": "low",
        "general": "medium",
        "department_ops": "medium",
        "engineering_implementation": "medium",
        "engineering_architecture": "high",
        "research_synthesis": "high",
        "sensitive_review": "high",
    }
    # OpenRouter/Nous dynamic routers keep this useful even before a local DGX
    # route exists. Users can replace these with custom provider-local model
    # names through models_by_task.
    default_models = {
        "quick_reply": cfg.get("default_model") or "openai/gpt-5.1-mini",
        "status_update": cfg.get("default_model") or "openai/gpt-5.1-mini",
        "general": cfg.get("default_model") or "openai/gpt-5.1",
        "department_ops": cfg.get("department_model") or cfg.get("default_model") or "openai/gpt-5.1",
        "engineering_implementation": cfg.get("coding_model") or "openrouter/auto",
        "engineering_architecture": cfg.get("frontier_model") or "openai/gpt-5.5",
        "research_synthesis": cfg.get("research_model") or "openai/gpt-5.5",
        "sensitive_review": cfg.get("frontier_model") or "openai/gpt-5.5",
    }

    max_tokens_by_task = _as_mapping(cfg.get("max_tokens_by_task"))
    models_by_task = _as_mapping(cfg.get("models_by_task"))
    reasoning_by_task = _as_mapping(cfg.get("reasoning_effort_by_task"))
    sort_by_task = _as_mapping(cfg.get("provider_sort_by_task"))
    tier_by_task = _as_mapping(cfg.get("service_tier_by_task"))

    hard_cap = max(256, _as_int(cfg.get("hard_max_tokens"), 16000))
    selected_tokens = _as_int(max_tokens_by_task.get(task_type), default_max_tokens[task_type])
    selected_tokens = max(256, min(selected_tokens, hard_cap))

    explicit_model = models_by_task.get(task_type)
    if explicit_model:
        selected_model = explicit_model
    elif _provider_allows_default_model_switch(current_provider or "", cfg):
        selected_model = default_models[task_type]
    else:
        selected_model = current_model
    if selected_model == "current":
        selected_model = current_model

    provider_sort = str(sort_by_task.get(task_type) or cfg.get("provider_sort") or "") or None
    if (current_provider or "").strip().lower() not in OPENROUTER_MODEL_PROVIDERS:
        provider_sort = None

    raw_tier_value = str(tier_by_task.get(task_type) or "").strip().lower()
    if raw_tier_value in {"fast", "priority", "on"}:
        service_tier = "priority"
    elif raw_tier_value in {"", "normal", "default", "standard", "off", "none"}:
        service_tier = None
    else:
        service_tier = None

    return ModelRouteDecision(
        task_type=task_type,
        model=str(selected_model) if selected_model else None,
        max_tokens=selected_tokens,
        reasoning_effort=str(reasoning_by_task.get(task_type) or default_reasoning[task_type]),
        service_tier=service_tier,
        provider_sort=provider_sort,
        explanation=f"task={task_type}, max_tokens={selected_tokens}, model={selected_model}",
    )
