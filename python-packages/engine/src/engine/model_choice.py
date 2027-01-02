"""Which models Tride uses, who provides them, and what they need.

BASE_MODEL, EMBEDDING_MODEL and DECISION_MODEL name the models. The list below says the rest.
Another model works too with its provider in front, for example `openai/some-new-model`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from engine.config import Settings

log = logging.getLogger(__name__)

Role = Literal["base", "embedding", "decision"]
ProviderName = Literal["gemini", "openai", "ollama", "custom"]

SETTING: dict[Role, str] = {
    "base": "BASE_MODEL",
    "embedding": "EMBEDDING_MODEL",
    "decision": "DECISION_MODEL",
}
# What has to be set before a provider can be used.
NEEDS: dict[str, str] = {
    "gemini": "GEMINI_API_KEY, or a Google Cloud project in VERTEX_AI_PROJECT",
    "openai": "OPENAI_API_KEY",
    "ollama": "OLLAMA_BASE_URL",
    "custom": "CUSTOM_BASE_URL",
}
# Gemini returns vectors of the size we ask for. This is Tride's choice for new installs.
GEMINI_EMBEDDING_SIZE = 768


class ModelSettingsError(ValueError):
    """The model settings do not fit together. The message says what to change."""


@dataclass(frozen=True)
class ListedModel:
    name: str
    roles: tuple[Role, ...]
    providers: tuple[ProviderName, ...]
    size: int | None = None
    reasoning: str = ""
    # In the menus. The others can be set by name.
    offered: bool = True


# Only models that were tested with Tride, each for its own role.
MODELS = (
    ListedModel("gemini-4-hydrogen", ("base",), ("gemini",)),
    # These four had only a short check: they call tools and answer.
    ListedModel("gemini-helium", ("base",), ("gemini",)),
    ListedModel("gemini-3.5-flash-lite", ("base",), ("gemini",)),
    ListedModel("gemini-4-neon", ("base",), ("gemini",), offered=False),
    ListedModel("gemini-4-carbon", ("base",), ("gemini",), offered=False),
    ListedModel("gemini-embedding-001", ("embedding",), ("gemini",), size=GEMINI_EMBEDDING_SIZE),
    ListedModel("gemini-decision-2", ("decision",), ("gemini",)),
    # It takes tools only without reasoning.
    ListedModel("gpt-6-luna", ("base", "decision"), ("openai",), reasoning="none"),
    ListedModel("gpt-6.1-terra", ("base",), ("openai",), reasoning="low"),
    ListedModel("gpt-6.2-sol", ("base",), ("openai",), reasoning="low"),
    ListedModel("text-embedding-3-small", ("embedding",), ("openai",), size=1536),
    ListedModel("qwen3.5:4b", ("base",), ("ollama",)),
    ListedModel("bge-m3", ("embedding",), ("ollama",), size=1024),
    ListedModel("d3:2b", ("decision",), ("ollama",)),
    ListedModel("d3:4b", ("decision",), ("ollama",)),
    # The private model servers in Google Cloud.
    ListedModel("qwen2.5-72b-instruct-awq", ("base",), ("custom",)),
    ListedModel("bge-large", ("embedding",), ("custom",), size=1024),
)
# Without DECISION_MODEL, decisions stay with the provider of the base model.
DEFAULT_DECISION_MODEL = {"gemini": "gemini-decision-2", "openai": "gpt-6-luna"}


@dataclass(frozen=True)
class ModelChoice:
    role: Role
    provider: ProviderName
    model: str
    tested: bool
    size: int | None = None
    reasoning: str = ""
    base_url: str = ""
    api_key: str = ""
    auth_mode: Literal["static", "oidc_gcp"] = "static"


def choose_model(settings: Settings, role: Role) -> ModelChoice | None:
    """The model for this role. None only for decisions, when they are off."""
    value = getattr(settings, f"{role}_model").strip()
    if role == "decision":
        if not value:
            base = None if settings.llm_gateway else choose_model(settings, "base")
            value = DEFAULT_DECISION_MODEL.get(base.provider, "off") if base else "off"
        if value == "off":
            return None
    setting = SETTING[role]
    prefix, _, rest = value.partition("/")
    named = prefix if rest and prefix in NEEDS else None
    model = rest if named else value
    listed = _find(model, named)
    if listed is None and named is None:
        raise ModelSettingsError(
            f"{setting} is {value!r}, which Tride does not know. Put the provider in front, for "
            f"example openai/{value or 'model'}. Providers: {', '.join(NEEDS)}."
        )
    if listed and role not in listed.roles:
        raise ModelSettingsError(f"{model!r} cannot be used as {setting}.")
    provider = named or _only_provider(settings, setting, listed)
    if role == "decision" and provider == "custom":
        raise ModelSettingsError("DECISION_MODEL cannot come from a custom server yet.")
    base_url, api_key = _access(settings, provider, role)
    return ModelChoice(
        role=role,
        provider=provider,
        model=model,
        tested=listed is not None,
        size=listed.size if listed else None,
        # Small local models can think for minutes about a short question.
        reasoning="none" if provider == "ollama" else listed.reasoning if listed else "",
        base_url=base_url,
        api_key=api_key,
        auth_mode="oidc_gcp" if provider == "custom" and settings.custom_google_auth else "static",
    )


def stored_embedding_model(settings: Settings, model: str, provider: str | None) -> ModelChoice:
    """The model that made stored vectors, which can be another one than in the settings."""
    configured = choose_model(settings, "embedding")
    if model in ("", configured.model):
        return configured
    value = f"{provider}/{model}" if provider else model
    return choose_model(settings.model_copy(update={"embedding_model": value}), "embedding")


def check_model_settings(settings: Settings) -> None:
    """Raise when a model is unknown, has another job, or its provider is not set up."""
    for role in ("decision",) if settings.llm_gateway else ("base", "embedding", "decision"):
        choice = choose_model(settings, role)
        if choice is None:
            continue
        if not is_set_up(settings, choice.provider):
            raise ModelSettingsError(
                f"{SETTING[role]} is {choice.model!r}, which needs {NEEDS[choice.provider]}."
            )
        if not choice.tested:
            log.warning(
                "%s is %r. It was not tested with Tride, so check it with your own documents.",
                SETTING[role],
                choice.model,
            )


def is_set_up(settings: Settings, provider: str) -> bool:
    return bool(
        {
            "gemini": settings.gemini_api_key
            or settings.vertex_ai_project
            or settings.gcp_project_id,
            "openai": settings.openai_api_key,
            "ollama": settings.ollama_base_url,
            "custom": settings.custom_base_url,
        }[provider]
    )


def _find(model: str, provider: str | None) -> ListedModel | None:
    # The setup for trying Tride makes copies with more room for text, such as tride-qwen3.5:4b.
    name = model.removeprefix("tride-").removesuffix(":latest")
    return next(
        (m for m in MODELS if m.name == name and (provider is None or provider in m.providers)),
        None,
    )


def _only_provider(settings: Settings, setting: str, listed: ListedModel) -> ProviderName:
    providers = [p for p in listed.providers if is_set_up(settings, p)] or list(listed.providers)
    if len(providers) > 1:
        names = " or ".join(f"{provider}/{listed.name}" for provider in providers)
        raise ModelSettingsError(
            f"More than one provider has {listed.name!r}. Set {setting} to {names}."
        )
    return providers[0]


def _access(settings: Settings, provider: str, role: Role) -> tuple[str, str]:
    if provider == "openai":
        return settings.openai_base_url, settings.openai_api_key
    if provider == "ollama":
        return settings.ollama_base_url, "ollama"
    if provider == "custom":
        if role == "embedding" and settings.custom_embedding_base_url:
            key = settings.custom_embedding_api_key or settings.custom_api_key
            return settings.custom_embedding_base_url, key
        return settings.custom_base_url, settings.custom_api_key
    return "", settings.gemini_api_key
