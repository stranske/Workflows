"""Tests for tools/langchain_client.py."""

from __future__ import annotations

import json
import os
import sys
import types
from pathlib import Path
from unittest.mock import Mock

import pytest
from tools import langchain_client, llm_registry


@pytest.fixture
def client_implementation():
    """The delivered provider-selection module (consumers receive the root copy)."""
    return langchain_client


def _reviewed_model(provider: str) -> str:
    """Return the registry's reviewed selection for ``provider``.

    Tests assert the resolver serves the *reviewed selection*, not a hardcoded
    model id. Pinning literals here made every selection change — including an
    auto-prepared maint-86 promotion PR — fail CI for no real defect.
    """
    model = llm_registry.select_model_for_profile(provider=provider)
    assert model, f"no reviewed selection for {provider}; registry/policy is misconfigured"
    return model


def _install_fake_langchain_openai(monkeypatch: pytest.MonkeyPatch):
    fake_module = types.ModuleType("langchain_openai")

    class FakeChatOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    fake_module.ChatOpenAI = FakeChatOpenAI
    monkeypatch.setitem(sys.modules, "langchain_openai", fake_module)
    return FakeChatOpenAI


def _install_fake_langchain_anthropic(monkeypatch: pytest.MonkeyPatch):
    fake_module = types.ModuleType("langchain_anthropic")

    class FakeChatAnthropic:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    fake_module.ChatAnthropic = FakeChatAnthropic
    monkeypatch.setitem(sys.modules, "langchain_anthropic", fake_module)
    return FakeChatAnthropic


def _clear_client_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for env_name in (
        "GITHUB_TOKEN",
        "OPENAI_API_KEY",
        langchain_client.ENV_ANTHROPIC_KEY,
        langchain_client.ENV_PROVIDER,
        langchain_client.ENV_MODEL,
        langchain_client.ENV_SLOT_CONFIG,
        langchain_client.ENV_MODEL_REGISTRY_CONFIG,
    ):
        monkeypatch.delenv(env_name, raising=False)
    for env_name in list(os.environ):
        if env_name.startswith(langchain_client.ENV_SLOT_PREFIX):
            monkeypatch.delenv(env_name, raising=False)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, 7), ("", 7), ("12", 12), ("not-a-number", 7)],
)
def test_env_int_uses_default_for_missing_or_invalid_values(
    monkeypatch: pytest.MonkeyPatch, value: str | None, expected: int
) -> None:
    if value is None:
        monkeypatch.delenv("TEST_LANGCHAIN_INT", raising=False)
    else:
        monkeypatch.setenv("TEST_LANGCHAIN_INT", value)

    assert langchain_client._env_int("TEST_LANGCHAIN_INT", 7) == expected


def test_provider_and_model_resolution_honor_explicit_and_environment_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(langchain_client.ENV_PROVIDER, "anthropic")
    monkeypatch.setenv(langchain_client.ENV_MODEL, "environment-model")

    assert langchain_client._resolve_provider(None, force_openai=False) == ("anthropic", False)
    assert langchain_client._resolve_provider("github", force_openai=False) == (
        "github-models",
        True,
    )
    assert langchain_client._resolve_provider(None, force_openai=True) == ("openai", True)
    assert langchain_client._resolve_model(None) == "environment-model"
    assert langchain_client._resolve_model("explicit-model") == "explicit-model"


def test_build_chat_client_prefers_openai_slot(monkeypatch: pytest.MonkeyPatch) -> None:
    """Slot 1 (OpenAI) should be preferred when both tokens are set."""
    FakeChatOpenAI = _install_fake_langchain_openai(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.delenv(langchain_client.ENV_PROVIDER, raising=False)
    monkeypatch.delenv(langchain_client.ENV_MODEL, raising=False)

    resolved = langchain_client.build_chat_client()

    assert resolved is not None
    assert resolved.provider == langchain_client.PROVIDER_OPENAI
    assert isinstance(resolved.client, FakeChatOpenAI)
    assert resolved.client.kwargs["api_key"] == "oa-token"
    assert "base_url" not in resolved.client.kwargs
    assert resolved.model == _reviewed_model(langchain_client.PROVIDER_OPENAI)


def test_build_chat_client_has_no_github_models_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """GitHub Models is retired as a fallback (2026-10-31): a GITHUB_TOKEN alone yields no client."""
    _install_fake_langchain_openai(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")

    assert langchain_client.build_chat_client() is None


def test_build_chat_client_anthropic_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Claude is used when OpenAI is unavailable and Claude is configured."""
    _install_fake_langchain_openai(monkeypatch)
    FakeChatAnthropic = _install_fake_langchain_anthropic(monkeypatch)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")
    monkeypatch.delenv(langchain_client.ENV_PROVIDER, raising=False)

    resolved = langchain_client.build_chat_client()

    assert resolved is not None
    assert resolved.provider == langchain_client.PROVIDER_ANTHROPIC
    assert isinstance(resolved.client, FakeChatAnthropic)
    assert resolved.client.kwargs["anthropic_api_key"] == "claude-token"
    assert resolved.model == _reviewed_model(langchain_client.PROVIDER_ANTHROPIC)


def test_build_chat_client_anthropic_without_openai_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Claude can run in Anthropic-only environments without langchain_openai."""
    monkeypatch.setitem(sys.modules, "langchain_openai", None)
    FakeChatAnthropic = _install_fake_langchain_anthropic(monkeypatch)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")
    monkeypatch.delenv(langchain_client.ENV_PROVIDER, raising=False)

    resolved = langchain_client.build_chat_client()

    assert resolved is not None
    assert resolved.provider == langchain_client.PROVIDER_ANTHROPIC
    assert isinstance(resolved.client, FakeChatAnthropic)
    assert resolved.client.kwargs["anthropic_api_key"] == "claude-token"


def test_build_chat_client_env_provider_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """Provider override env var should force OpenAI when set."""
    FakeChatOpenAI = _install_fake_langchain_openai(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_PROVIDER, "openai")

    resolved = langchain_client.build_chat_client()

    assert resolved is not None
    assert resolved.provider == langchain_client.PROVIDER_OPENAI
    assert isinstance(resolved.client, FakeChatOpenAI)
    assert resolved.client.kwargs["api_key"] == "oa-token"


def test_build_chat_client_env_provider_override_github(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Forcing GitHub Models finds no reviewed model since its selection was retired."""
    _install_fake_langchain_openai(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_PROVIDER, "github-models")

    assert langchain_client.build_chat_client() is None


def test_explicit_github_provider_uses_reviewed_model_when_model_is_omitted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeChatOpenAI = _install_fake_langchain_openai(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")
    monkeypatch.delenv(langchain_client.ENV_MODEL, raising=False)
    monkeypatch.setattr(
        langchain_client,
        "configured_model_for_provider",
        lambda provider: "github-reviewed" if provider == "github-models" else "",
    )

    resolved = langchain_client.build_chat_client(provider="github-models")

    assert resolved is not None
    assert resolved.provider == langchain_client.PROVIDER_GITHUB
    assert resolved.model == "github-reviewed"
    assert isinstance(resolved.client, FakeChatOpenAI)
    # github-models GA namespaces bare ids with the openai/ publisher
    assert resolved.client.kwargs["model"] == "openai/github-reviewed"


def test_build_chat_client_env_model_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """Model override env var should update the constructed model."""
    FakeChatOpenAI = _install_fake_langchain_openai(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv(langchain_client.ENV_ANTHROPIC_KEY, raising=False)
    monkeypatch.setenv(langchain_client.ENV_MODEL, "gpt-4o-mini")
    monkeypatch.delenv(langchain_client.ENV_PROVIDER, raising=False)

    resolved = langchain_client.build_chat_client()

    assert resolved is not None
    assert resolved.model == "gpt-4o-mini"
    assert isinstance(resolved.client, FakeChatOpenAI)
    assert resolved.client.kwargs["model"] == "gpt-4o-mini"


def test_build_chat_client_blocked_model_override_does_not_shift_provider(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A blocked global override must not be retried against later providers."""
    FakeChatOpenAI = _install_fake_langchain_openai(monkeypatch)
    FakeChatAnthropic = _install_fake_langchain_anthropic(monkeypatch)
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "provider": "openai",
                        "model_id": "gpt-blocked",
                        "blocked": True,
                        "lifecycle": "current",
                    },
                    {
                        "provider": "openai",
                        "model_id": "gpt-safe",
                        "lifecycle": "current",
                    },
                    {
                        "provider": "anthropic",
                        "model_id": "claude-safe",
                        "lifecycle": "current",
                    },
                ],
                "selections": [
                    {
                        "profile": "verifier-balanced",
                        "provider": "openai",
                        "model_id": "gpt-safe",
                        "status": "approved",
                        "review_by": "2026-12-31",
                        "evidence_ids": ["test"],
                    },
                    {
                        "profile": "verifier-balanced",
                        "provider": "anthropic",
                        "model_id": "claude-safe",
                        "status": "approved",
                        "review_by": "2026-12-31",
                        "evidence_ids": ["test"],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv(langchain_client.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")
    monkeypatch.setenv(langchain_client.ENV_MODEL, "gpt-blocked")
    monkeypatch.delenv(langchain_client.ENV_PROVIDER, raising=False)

    resolved = langchain_client.build_chat_client()

    assert resolved is not None
    assert resolved.provider == langchain_client.PROVIDER_OPENAI
    assert resolved.model == "gpt-safe"
    assert isinstance(resolved.client, FakeChatOpenAI)
    assert not isinstance(resolved.client, FakeChatAnthropic)


def test_build_chat_client_blocked_override_consumed_when_first_provider_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A blocked first-slot override must not shift to the next available provider."""
    _install_fake_langchain_openai(monkeypatch)
    FakeChatAnthropic = _install_fake_langchain_anthropic(monkeypatch)
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "provider": "openai",
                        "model_id": "gpt-blocked",
                        "blocked": True,
                        "lifecycle": "current",
                    },
                    {
                        "provider": "openai",
                        "model_id": "gpt-safe",
                        "lifecycle": "current",
                    },
                    {
                        "provider": "anthropic",
                        "model_id": "claude-safe",
                        "lifecycle": "current",
                    },
                ],
                "selections": [
                    {
                        "profile": "verifier-balanced",
                        "provider": "openai",
                        "model_id": "gpt-safe",
                        "status": "approved",
                        "review_by": "2026-12-31",
                        "evidence_ids": ["test"],
                    },
                    {
                        "profile": "verifier-balanced",
                        "provider": "anthropic",
                        "model_id": "claude-safe",
                        "status": "approved",
                        "review_by": "2026-12-31",
                        "evidence_ids": ["test"],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv(langchain_client.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")
    monkeypatch.setenv(langchain_client.ENV_MODEL, "gpt-blocked")
    monkeypatch.delenv(langchain_client.ENV_PROVIDER, raising=False)

    resolved = langchain_client.build_chat_client()

    assert resolved is not None
    assert resolved.provider == langchain_client.PROVIDER_ANTHROPIC
    assert resolved.model == "claude-safe"
    assert isinstance(resolved.client, FakeChatAnthropic)
    assert resolved.client.kwargs["model"] == "claude-safe"


def test_load_model_registry_ignores_malformed_nested_values(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "provider": "openai",
                        "model_id": "gpt-safe",
                        "quality": None,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv(langchain_client.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))

    entries = llm_registry.load_model_registry()

    assert len(entries) == 1
    assert entries[0].quality is None


def test_load_model_registry_rejects_non_list_models(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps({"models": None}), encoding="utf-8")
    monkeypatch.setenv(langchain_client.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))

    assert llm_registry.load_model_registry() == []


def test_load_model_registry_ignores_v1_quality_scores(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "provider": "anthropic",
                        "model_id": "claude-sonnet-4-6",
                        "quality": {"T1": True, "T2": 0.8},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv(langchain_client.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))

    [entry] = llm_registry.load_model_registry()

    assert entry.quality is None


def test_load_slot_config_ignores_tier_slot_when_registry_invalid(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(["not", "an", "object"]), encoding="utf-8")
    slot_path = tmp_path / "slots.json"
    slot_path.write_text(
        json.dumps({"slots": [{"name": "primary", "provider": "openai", "quality_tier": "T3"}]}),
        encoding="utf-8",
    )
    monkeypatch.setenv(langchain_client.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(langchain_client.ENV_SLOT_CONFIG, str(slot_path))

    slots = llm_registry.load_slot_config(github_default_model=langchain_client.DEFAULT_MODEL)

    assert slots == []


def test_load_slot_config_uses_provider_fallback_after_position_mismatch(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        llm_registry,
        "default_slots",
        lambda *, github_default_model: [
            llm_registry.SlotDefinition(
                name="slot1",
                provider=langchain_client.PROVIDER_OPENAI,
                model="gpt-default",
            ),
            llm_registry.SlotDefinition(
                name="slot2",
                provider=langchain_client.PROVIDER_ANTHROPIC,
                model="claude-sonnet-4-6",
            ),
        ],
    )
    slot_path = tmp_path / "slots.json"
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(["invalid"]), encoding="utf-8")
    slot_path.write_text(
        json.dumps({"slots": [{"name": "primary-claude", "provider": "anthropic"}]}),
        encoding="utf-8",
    )
    monkeypatch.setenv(langchain_client.ENV_SLOT_CONFIG, str(slot_path))
    monkeypatch.setenv(langchain_client.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))

    slots = llm_registry.load_slot_config(github_default_model="github-default")

    assert slots == [
        llm_registry.SlotDefinition(
            name="primary-claude",
            provider=langchain_client.PROVIDER_ANTHROPIC,
            model="claude-sonnet-4-6",
        )
    ]


def test_slot_env_override_reverts_to_original_when_override_blocked(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "provider": "openai",
                        "model_id": "gpt-blocked",
                        "blocked": True,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv(langchain_client.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(langchain_client.ENV_MODEL, "gpt-blocked")

    slots = llm_registry.apply_slot_env_overrides(
        [
            llm_registry.SlotDefinition(
                name="slot1",
                provider=langchain_client.PROVIDER_OPENAI,
                model="gpt-safe",
            ),
            llm_registry.SlotDefinition(
                name="slot2",
                provider=langchain_client.PROVIDER_ANTHROPIC,
                model="claude-safe",
            ),
        ]
    )

    assert slots == [
        llm_registry.SlotDefinition(
            name="slot1",
            provider=langchain_client.PROVIDER_OPENAI,
            model="gpt-safe",
        ),
        llm_registry.SlotDefinition(
            name="slot2",
            provider=langchain_client.PROVIDER_ANTHROPIC,
            model="claude-safe",
        ),
    ]


def test_build_chat_client_env_overrides_provider_and_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Provider+model env overrides should be honored together."""
    FakeChatOpenAI = _install_fake_langchain_openai(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_PROVIDER, "github-models")
    monkeypatch.setenv(langchain_client.ENV_MODEL, "gpt-4o-mini")

    resolved = langchain_client.build_chat_client()

    assert resolved is not None
    assert resolved.provider == langchain_client.PROVIDER_GITHUB
    assert resolved.model == "gpt-4o-mini"
    assert isinstance(resolved.client, FakeChatOpenAI)
    assert resolved.client.kwargs["base_url"] == langchain_client.GITHUB_MODELS_BASE_URL


def test_build_chat_client_invalid_env_provider_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Invalid provider overrides should fall back to auto-selection."""
    FakeChatOpenAI = _install_fake_langchain_openai(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_PROVIDER, "not-a-provider")

    resolved = langchain_client.build_chat_client()

    assert resolved is not None
    assert resolved.provider == langchain_client.PROVIDER_OPENAI
    assert isinstance(resolved.client, FakeChatOpenAI)


def test_build_chat_clients_auto_selects_openai_then_claude(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Auto selection returns OpenAI then Claude when configured."""
    FakeChatOpenAI = _install_fake_langchain_openai(monkeypatch)
    FakeChatAnthropic = _install_fake_langchain_anthropic(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")
    monkeypatch.delenv(langchain_client.ENV_PROVIDER, raising=False)
    monkeypatch.delenv(langchain_client.ENV_MODEL, raising=False)

    clients = langchain_client.build_chat_clients()

    assert [client.provider for client in clients] == [
        langchain_client.PROVIDER_OPENAI,
        langchain_client.PROVIDER_ANTHROPIC,
    ]
    assert isinstance(clients[0].client, FakeChatOpenAI)
    assert isinstance(clients[1].client, FakeChatAnthropic)


def test_build_chat_clients_env_provider_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """Provider override env var should force OpenAI for both models."""
    FakeChatOpenAI = _install_fake_langchain_openai(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_PROVIDER, "openai")

    clients = langchain_client.build_chat_clients(model1="gpt-4.1-mini", model2="gpt-4o")

    assert [client.provider for client in clients] == [
        langchain_client.PROVIDER_OPENAI,
        langchain_client.PROVIDER_OPENAI,
    ]
    assert [client.model for client in clients] == ["gpt-4.1-mini", "gpt-4o"]
    assert all(isinstance(client.client, FakeChatOpenAI) for client in clients)


@pytest.mark.parametrize(
    ("provider", "token_env", "reviewed_model", "constructed_model"),
    [
        ("openai", "OPENAI_API_KEY", "gpt-reviewed", "gpt-reviewed"),
        (
            "anthropic",
            langchain_client.ENV_ANTHROPIC_KEY,
            "claude-reviewed",
            "claude-reviewed",
        ),
        ("github-models", "GITHUB_TOKEN", "gpt-reviewed", "openai/gpt-reviewed"),
    ],
)
def test_build_chat_clients_explicit_provider_uses_reviewed_model_when_omitted(
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    token_env: str,
    reviewed_model: str,
    constructed_model: str,
) -> None:
    """An explicit provider without models must use its reviewed selection."""
    _install_fake_langchain_openai(monkeypatch)
    _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv(token_env, "provider-token")
    monkeypatch.setattr(
        langchain_client,
        "configured_model_for_provider",
        lambda selected_provider, **_kwargs: (
            reviewed_model if selected_provider == provider else ""
        ),
    )

    clients = langchain_client.build_chat_clients(provider=provider)

    assert [(client.provider, client.model) for client in clients] == [(provider, reviewed_model)]
    assert clients[0].client.kwargs["model"] == constructed_model


def test_build_chat_clients_env_provider_override_github(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Provider override env var should force GitHub Models when set."""
    FakeChatOpenAI = _install_fake_langchain_openai(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_PROVIDER, "github-models")

    clients = langchain_client.build_chat_clients(model1="gpt-4o-mini", model2="gpt-4o")

    assert [client.provider for client in clients] == [
        langchain_client.PROVIDER_GITHUB,
        langchain_client.PROVIDER_GITHUB,
    ]
    assert [client.model for client in clients] == ["gpt-4o-mini", "gpt-4o"]
    assert all(isinstance(client.client, FakeChatOpenAI) for client in clients)


def test_build_chat_clients_env_model_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """Model override env var should set the primary model when not provided."""
    FakeChatOpenAI = _install_fake_langchain_openai(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_MODEL, "gpt-4.1-mini")
    monkeypatch.delenv(langchain_client.ENV_PROVIDER, raising=False)

    clients = langchain_client.build_chat_clients()

    assert [client.model for client in clients] == ["gpt-4.1-mini"]
    assert isinstance(clients[0].client, FakeChatOpenAI)


def test_build_chat_clients_env_model_with_provider_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Model env override should apply when provider is explicitly set."""
    FakeChatOpenAI = _install_fake_langchain_openai(monkeypatch)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_PROVIDER, "openai")
    monkeypatch.setenv(langchain_client.ENV_MODEL, "gpt-4.1-mini")

    clients = langchain_client.build_chat_clients()

    assert [client.provider for client in clients] == [langchain_client.PROVIDER_OPENAI]
    assert [client.model for client in clients] == ["gpt-4.1-mini"]
    assert all(isinstance(client.client, FakeChatOpenAI) for client in clients)


def test_build_chat_clients_have_no_github_models_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """A GITHUB_TOKEN alone builds no clients: GitHub Models is not a fallback slot."""
    _install_fake_langchain_openai(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")

    assert langchain_client.build_chat_clients() == []


def test_build_chat_clients_openai_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """OpenAI fallback should be used when GitHub token is missing."""
    FakeChatOpenAI = _install_fake_langchain_openai(monkeypatch)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.delenv(langchain_client.ENV_PROVIDER, raising=False)

    clients = langchain_client.build_chat_clients()

    assert [client.provider for client in clients] == [langchain_client.PROVIDER_OPENAI]
    assert isinstance(clients[0].client, FakeChatOpenAI)
    assert "base_url" not in clients[0].client.kwargs


def test_build_chat_client_handles_initialization_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When client initialization fails, fallback to other provider."""
    fake_openai = types.ModuleType("langchain_openai")
    fake_anthropic = types.ModuleType("langchain_anthropic")

    call_count = {"openai": 0, "anthropic": 0}

    class FakeChatOpenAI:
        def __init__(self, **kwargs):
            call_count["openai"] += 1
            raise RuntimeError("OpenAI API error")

    class FakeChatAnthropic:
        def __init__(self, **kwargs):
            call_count["anthropic"] += 1
            self.kwargs = kwargs

    fake_openai.ChatOpenAI = FakeChatOpenAI
    fake_anthropic.ChatAnthropic = FakeChatAnthropic
    monkeypatch.setitem(sys.modules, "langchain_openai", fake_openai)
    monkeypatch.setitem(sys.modules, "langchain_anthropic", fake_anthropic)
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")
    monkeypatch.delenv(langchain_client.ENV_PROVIDER, raising=False)

    resolved = langchain_client.build_chat_client()

    assert resolved is not None
    assert resolved.provider == langchain_client.PROVIDER_ANTHROPIC
    assert isinstance(resolved.client, FakeChatAnthropic)
    assert resolved.client.kwargs["anthropic_api_key"] == "claude-token"
    assert call_count["openai"] == 1
    assert call_count["anthropic"] == 1


def test_build_chat_clients_handles_partial_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When one provider fails, others should still work."""
    fake_openai = types.ModuleType("langchain_openai")
    fake_anthropic = types.ModuleType("langchain_anthropic")

    class FakeChatOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class FakeChatAnthropic:
        def __init__(self, **kwargs):
            raise RuntimeError("Anthropic API error")

    fake_openai.ChatOpenAI = FakeChatOpenAI
    fake_anthropic.ChatAnthropic = FakeChatAnthropic
    monkeypatch.setitem(sys.modules, "langchain_openai", fake_openai)
    monkeypatch.setitem(sys.modules, "langchain_anthropic", fake_anthropic)
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")
    monkeypatch.delenv(langchain_client.ENV_PROVIDER, raising=False)

    clients = langchain_client.build_chat_clients()

    assert len(clients) == 1
    assert clients[0].provider == langchain_client.PROVIDER_OPENAI
    assert isinstance(clients[0].client, FakeChatOpenAI)


def test_build_chat_clients_anthropic_without_openai_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Multi-client resolution should not make Anthropic depend on OpenAI imports."""
    monkeypatch.setitem(sys.modules, "langchain_openai", None)
    FakeChatAnthropic = _install_fake_langchain_anthropic(monkeypatch)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")
    monkeypatch.delenv(langchain_client.ENV_PROVIDER, raising=False)

    clients = langchain_client.build_chat_clients()

    assert len(clients) == 1
    assert clients[0].provider == langchain_client.PROVIDER_ANTHROPIC
    assert isinstance(clients[0].client, FakeChatAnthropic)


def test_openai_clients_do_not_require_anthropic_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An absent optional Anthropic package must not disable OpenAI clients."""
    FakeChatOpenAI = _install_fake_langchain_openai(monkeypatch)
    monkeypatch.setitem(sys.modules, "langchain_anthropic", None)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")

    client = langchain_client.build_chat_client(model="gpt-explicit", provider="openai")
    clients = langchain_client.build_chat_clients(model1="gpt-explicit", provider="openai")

    assert client is not None
    assert isinstance(client.client, FakeChatOpenAI)
    assert [(item.provider, item.model) for item in clients] == [
        (langchain_client.PROVIDER_OPENAI, "gpt-explicit")
    ]


@pytest.mark.parametrize(
    ("provider", "other_token_env"),
    [
        ("openai", "GITHUB_TOKEN"),
        ("anthropic", "OPENAI_API_KEY"),
        ("github-models", "OPENAI_API_KEY"),
    ],
)
def test_explicit_provider_never_falls_back_when_its_credential_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    other_token_env: str,
) -> None:
    """A credentialed alternative must not override an explicit unavailable provider."""
    _install_fake_langchain_openai(monkeypatch)
    _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv(other_token_env, "other-provider-token")

    assert langchain_client.build_chat_client(model="requested-model", provider=provider) is None
    assert langchain_client.build_chat_clients(model1="requested-model", provider=provider) == []


@pytest.mark.parametrize(
    ("provider", "token_env"),
    [
        ("openai", "OPENAI_API_KEY"),
        ("anthropic", langchain_client.ENV_ANTHROPIC_KEY),
        ("github-models", "GITHUB_TOKEN"),
    ],
)
def test_explicit_provider_initialization_failure_is_contained(
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    token_env: str,
) -> None:
    """Client construction errors must degrade without switching providers."""
    calls: list[str] = []

    class FailingClient:
        def __init__(self, **kwargs):
            calls.append(kwargs["model"])
            raise RuntimeError("constructor failed")

    openai_module = types.ModuleType("langchain_openai")
    openai_module.ChatOpenAI = FailingClient
    anthropic_module = types.ModuleType("langchain_anthropic")
    anthropic_module.ChatAnthropic = FailingClient
    monkeypatch.setitem(sys.modules, "langchain_openai", openai_module)
    monkeypatch.setitem(sys.modules, "langchain_anthropic", anthropic_module)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv(token_env, "provider-token")

    assert langchain_client.build_chat_client(model="requested-model", provider=provider) is None
    assert langchain_client.build_chat_clients(model1="requested-model", provider=provider) == []
    assert len(calls) == 2


def test_explicit_invalid_provider_never_auto_selects(monkeypatch: pytest.MonkeyPatch) -> None:
    """An invalid provider argument is an error, not permission to choose another."""
    _install_fake_langchain_openai(monkeypatch)
    _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")

    assert langchain_client.build_chat_client(model="gpt-explicit", provider="invalid") is None
    assert langchain_client.build_chat_clients(model1="gpt-explicit", provider="invalid") == []


def test_explicit_provider_without_reviewed_model_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A missing reviewed selection must never become an empty model request."""
    _install_fake_langchain_openai(monkeypatch)
    _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setattr(
        langchain_client,
        "configured_model_for_provider",
        lambda _provider, **_kwargs: "",
    )

    assert langchain_client.build_chat_client(provider="openai") is None
    assert langchain_client.build_chat_clients(provider="openai") == []


def test_explicit_provider_refuses_any_blocked_requested_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A blocked primary or comparison model invalidates the explicit request."""
    _install_fake_langchain_openai(monkeypatch)
    _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setattr(
        langchain_client,
        "_is_model_blocked",
        lambda _provider, model, **_kwargs: model == "blocked-model",
    )

    assert langchain_client.build_chat_client(model="blocked-model", provider="openai") is None
    assert (
        langchain_client.build_chat_clients(
            model1="allowed-model",
            model2="blocked-model",
            provider="openai",
        )
        == []
    )


def test_explicit_anthropic_provider_builds_both_requested_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The explicit Anthropic comparison path preserves both model requests."""
    _install_fake_langchain_openai(monkeypatch)
    FakeChatAnthropic = _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")

    clients = langchain_client.build_chat_clients(
        model1="claude-first",
        model2="claude-second",
        provider="anthropic",
        timeout=17,
        max_retries=4,
    )

    assert [item.model for item in clients] == ["claude-first", "claude-second"]
    assert all(isinstance(item.client, FakeChatAnthropic) for item in clients)
    assert [item.client.kwargs["timeout"] for item in clients] == [17, 17]
    assert [item.client.kwargs["max_retries"] for item in clients] == [4, 4]


# --- Reasoning model temperature handling ---


@pytest.mark.parametrize(
    "model,expected",
    [
        ("o1", True),
        ("o10", True),
        ("o1-mini", True),
        ("o1-preview", True),
        ("o1-preview-2024-09-12", True),
        ("o3", True),
        ("o4", True),
        ("o3-2025-04-16", True),
        ("o3-mini", True),
        ("o3-pro", True),
        ("o4-mini", True),
        ("o4-mini-deep-research", True),
        ("o1-2025-01-01", True),
        ("O3-MINI", True),
        ("o3-mini-deep-research-v2", True),
        ("gpt-5.6-terra", True),
        ("gpt-5.6-sol", True),
        ("gpt-6.1-sol", True),
        ("gpt-6-luna", True),
        ("openai/gpt-5.6-terra", True),
        ("openai/o3-mini", True),
        ("openai/gpt-4.1", False),
        ("gpt-5.2", False),
        ("gpt-4o", False),
        ("gpt-4.1", False),
        ("claude-sonnet-4-5-20250929", False),
        ("mixtral-8x7b", False),
        ("o1x", False),
        ("o1_preview", False),
        ("o1-preview-", False),
        ("o1.2", False),
        ("o1--mini", False),
        ("o", False),
        ("o-1", False),
        ("openai-o1", False),
        ("oasis-1", False),
    ],
)
def test_is_reasoning_model(model: str, expected: bool) -> None:
    assert langchain_client._is_reasoning_model(model) is expected


def test_build_openai_client_reasoning_model_no_temperature(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reasoning models (o3-mini, etc.) must NOT receive temperature."""
    FakeChatOpenAI = _install_fake_langchain_openai(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.delenv(langchain_client.ENV_ANTHROPIC_KEY, raising=False)
    monkeypatch.setenv(langchain_client.ENV_PROVIDER, "openai")
    monkeypatch.setenv(langchain_client.ENV_MODEL, "o3-mini")

    resolved = langchain_client.build_chat_client(model="o3-mini")

    assert resolved is not None
    assert isinstance(resolved.client, FakeChatOpenAI)
    assert "temperature" not in resolved.client.kwargs


def test_build_openai_client_normal_model_has_temperature(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Normal models must receive temperature=0.1."""
    FakeChatOpenAI = _install_fake_langchain_openai(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.delenv(langchain_client.ENV_ANTHROPIC_KEY, raising=False)
    monkeypatch.setenv(langchain_client.ENV_PROVIDER, "openai")
    monkeypatch.setenv(langchain_client.ENV_MODEL, "gpt-5.2")

    resolved = langchain_client.build_chat_client(model="gpt-5.2")

    assert resolved is not None
    assert isinstance(resolved.client, FakeChatOpenAI)
    assert resolved.client.kwargs["temperature"] == 0.1


class _CaptureChatOpenAI:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class _CaptureChatAnthropic:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


def test_github_model_id_namespaces_bare_ids():
    assert langchain_client._github_model_id("codex-mini-latest") == "openai/codex-mini-latest"
    assert langchain_client._github_model_id("gpt-5") == "openai/gpt-5"


def test_github_model_id_leaves_namespaced_ids_unchanged():
    assert langchain_client._github_model_id("openai/gpt-5") == "openai/gpt-5"
    assert (
        langchain_client._github_model_id("mistral-ai/mistral-large") == "mistral-ai/mistral-large"
    )


def test_build_github_client_sends_namespaced_model():
    client = langchain_client._build_github_client(
        _CaptureChatOpenAI, model="codex-mini-latest", token="t", timeout=30, max_retries=2
    )
    assert client.kwargs["model"] == "openai/codex-mini-latest"
    assert client.kwargs["base_url"] == langchain_client.GITHUB_MODELS_BASE_URL


def test_build_github_client_preserves_already_namespaced():
    client = langchain_client._build_github_client(
        _CaptureChatOpenAI, model="openai/gpt-5", token="t", timeout=30, max_retries=2
    )
    assert client.kwargs["model"] == "openai/gpt-5"


def _build_anthropic(model: str):
    return langchain_client._build_anthropic_client(
        _CaptureChatAnthropic, model=model, token="t", timeout=30, max_retries=2
    )


def test_anthropic_rejects_temperature_matches_newer_generation():
    # Confirmed-rejecting (maint-78 pilot 2026-07-24) + Claude 5 family.
    assert langchain_client._anthropic_rejects_temperature("claude-opus-4-8")
    assert langchain_client._anthropic_rejects_temperature("claude-sonnet-5")
    assert langchain_client._anthropic_rejects_temperature("claude-fable-5")
    assert langchain_client._anthropic_rejects_temperature("claude-opus-5")
    assert langchain_client._anthropic_rejects_temperature("claude-sonnet-5-5")
    assert langchain_client._anthropic_rejects_temperature("claude-opus-5-5")


def test_anthropic_incumbent_and_minor5_still_accept_temperature():
    # Incumbent opus-4-6 and minor-version -5 suffixes must NOT be treated as rejecting.
    assert not langchain_client._anthropic_rejects_temperature("claude-opus-4-6")
    assert not langchain_client._anthropic_rejects_temperature("claude-haiku-4-5-20251001")
    assert not langchain_client._anthropic_rejects_temperature("claude-sonnet-4-6")


def test_build_anthropic_omits_temperature_for_newer_models():
    # These previously 400'd on `temperature`; now the param must be omitted.
    for model in ("claude-opus-4-8", "claude-sonnet-5"):
        client = _build_anthropic(model)
        assert "temperature" not in client.kwargs, model
        assert client.kwargs["model"] == model


def test_build_anthropic_pins_max_tokens_for_claude5_family():
    # langchain-anthropic falls back to max_tokens=4096 for models its bundled profiles do not
    # know; the always-thinking Claude 5 family would truncate there, so the ceiling is explicit.
    for model in ("claude-sonnet-5-5", "claude-opus-5-5", "claude-sonnet-5"):
        client = _build_anthropic(model)
        assert client.kwargs["max_tokens"] == langchain_client._ANTHROPIC_THINKING_MAX_TOKENS, model
    for model in ("claude-opus-4-6", "claude-opus-4-8", "claude-haiku-4-5-20251001"):
        assert "max_tokens" not in _build_anthropic(model).kwargs, model


@pytest.mark.parametrize("relative", ["tools/langchain_client.py"])
def test_template_anthropic_builder_matches_root(relative):
    import runpy
    from pathlib import Path

    module = runpy.run_path(str(Path(__file__).resolve().parents[2] / relative))
    client = module["_build_anthropic_client"](
        _CaptureChatAnthropic, model="claude-sonnet-5-5", token="t", timeout=30, max_retries=2
    )
    assert "temperature" not in client.kwargs
    assert client.kwargs["max_tokens"] == module["_ANTHROPIC_THINKING_MAX_TOKENS"]


def test_build_anthropic_keeps_temperature_for_incumbent():
    client = _build_anthropic("claude-opus-4-6")
    assert client.kwargs["temperature"] == 0.1


@pytest.mark.parametrize("relative", ["tools/langchain_client.py"])
def test_astra_client_uses_high_reasoning_responses_without_sampling_controls(relative):
    import runpy
    from pathlib import Path

    _build_openai_client = runpy.run_path(str(Path(__file__).resolve().parents[2] / relative))[
        "_build_openai_client"
    ]

    received = {}

    def client(**kwargs):
        received.update(kwargs)
        return kwargs

    _build_openai_client(client, model="gpt-6-astra", token="test", timeout=30, max_retries=0)
    assert received["use_responses_api"] is True
    assert received["reasoning"] == {"effort": "high"}
    assert "temperature" not in received
    assert "top_p" not in received


@pytest.mark.parametrize("relative", ["tools/langchain_client.py"])
@pytest.mark.parametrize(
    "model", ["gpt-5.6-terra", "gpt-5.6-sol", "openai/gpt-5.6-terra", "openai/o3-mini"]
)
def test_gpt56_clients_omit_unsupported_temperature(relative, model):
    import runpy
    from pathlib import Path

    build = runpy.run_path(str(Path(__file__).resolve().parents[2] / relative))[
        "_build_openai_client"
    ]
    received = {}

    def client(**kwargs):
        received.update(kwargs)
        return kwargs

    build(client, model=model, token="test", timeout=30, max_retries=0)
    assert "temperature" not in received
    assert received["model"] == model


@pytest.mark.parametrize("relative", ["tools/langchain_client.py"])
@pytest.mark.parametrize("model", ["gpt-6.1-sol", "gpt-6-luna"])
def test_gpt6_clients_use_responses_without_sampling_controls(relative, model):
    import runpy
    from pathlib import Path

    build = runpy.run_path(str(Path(__file__).resolve().parents[2] / relative))[
        "_build_openai_client"
    ]
    received = {}

    def client(**kwargs):
        received.update(kwargs)
        return kwargs

    build(client, model=model, token="test", timeout=30, max_retries=0)
    assert received["use_responses_api"] is True
    assert "temperature" not in received


@pytest.mark.parametrize("relative", ["tools/langchain_client.py"])
def test_prefixed_ordinary_openai_model_keeps_temperature(relative):
    import runpy
    from pathlib import Path

    build = runpy.run_path(str(Path(__file__).resolve().parents[2] / relative))[
        "_build_openai_client"
    ]
    received = {}

    def client(**kwargs):
        received.update(kwargs)
        return kwargs

    build(client, model="openai/gpt-4.1", token="test", timeout=30, max_retries=0)
    assert received["model"] == "openai/gpt-4.1"
    assert received["temperature"] == 0.1


@pytest.mark.parametrize("relative", ["tools/langchain_client.py"])
@pytest.mark.parametrize("model", ["gpt-6.1-sol", "gpt-6-luna"])
def test_gpt6_github_clients_omit_unsupported_temperature(relative, model):
    import runpy
    from pathlib import Path

    build = runpy.run_path(str(Path(__file__).resolve().parents[2] / relative))[
        "_build_github_client"
    ]
    received = {}

    def client(**kwargs):
        received.update(kwargs)
        return kwargs

    build(client, model=model, token="test", timeout=30, max_retries=0)
    assert "temperature" not in received


def test_client_info_label_and_public_registry_wrappers(monkeypatch):
    from unittest.mock import Mock

    info = langchain_client.ClientInfo(client=object(), provider="github", model="gpt-test")
    assert info.provider_label == "github/gpt-test"

    monkeypatch.setattr(langchain_client, "normalize_provider", lambda value: f"normalized:{value}")
    monkeypatch.setattr(langchain_client, "load_model_registry", lambda: ["registry"])
    entry_for = Mock(return_value="entry")
    is_blocked = Mock(return_value=True)
    select_model = Mock(return_value="selected")
    monkeypatch.setattr(langchain_client, "registry_entry_for", entry_for)
    monkeypatch.setattr(langchain_client, "is_model_blocked", is_blocked)
    monkeypatch.setattr(langchain_client, "select_model_for_tier", select_model)
    registry = [object()]

    assert langchain_client._normalize_provider("openai") == "normalized:openai"
    assert langchain_client._load_model_registry() == ["registry"]
    for supplied_registry in (None, registry):
        assert (
            langchain_client._registry_entry_for("github", "gpt", registry=supplied_registry)
            == "entry"
        )
        entry_for.assert_called_with("github", "gpt", registry=supplied_registry)
        assert langchain_client._is_model_blocked("github", "gpt", registry=supplied_registry)
        is_blocked.assert_called_with("github", "gpt", registry=supplied_registry)
        assert (
            langchain_client._select_model_for_tier(
                provider="github", tier="fast", registry=supplied_registry
            )
            == "selected"
        )
        select_model.assert_called_with(provider="github", tier="fast", registry=supplied_registry)


def test_builders_return_empty_without_credentials(monkeypatch):
    for name in ("GITHUB_TOKEN", "OPENAI_API_KEY", langchain_client.ENV_ANTHROPIC_KEY):
        monkeypatch.delenv(name, raising=False)

    assert langchain_client.build_chat_client() is None
    assert langchain_client.build_chat_clients() == []


@pytest.mark.parametrize(
    "stale_slot",
    [
        {"name": "slot3", "provider": "github-models", "profile": "verifier-balanced"},
        {"name": "slot3", "provider": "github-models", "model": "openai/gpt-5"},
    ],
)
def test_stale_consumer_slot_for_retired_github_models_never_builds_a_client(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stale_slot: dict[str, str]
) -> None:
    """A create-only consumer slot file may still name GitHub Models; runtime refuses it."""
    _install_fake_langchain_openai(monkeypatch)
    _clear_client_environment(monkeypatch)
    slots_path = tmp_path / "llm_slots.json"
    slots_path.write_text(json.dumps({"slots": [stale_slot]}), encoding="utf-8")
    monkeypatch.setenv(langchain_client.ENV_SLOT_CONFIG, str(slots_path))
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")

    assert llm_registry.load_slot_config() == []
    assert langchain_client.build_chat_client() is None
    assert langchain_client.build_chat_clients() == []


@pytest.mark.parametrize("retired_position", [0, 1, 2])
@pytest.mark.parametrize(
    "stale_selection",
    [
        {"profile": "verifier-balanced"},
        {"model": "openai/gpt-5"},
        {"profile": "verifier-balanced", "model": "openai/gpt-5"},
    ],
    ids=["profile", "legacy-pin", "profile-and-pin"],
)
@pytest.mark.parametrize(
    "available_providers", [(), ("openai",), ("anthropic",), ("openai", "anthropic")]
)
def test_mixed_consumer_slots_skip_retired_client_and_preserve_available_judges(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    retired_position: int,
    stale_selection: dict[str, str],
    available_providers: tuple[str, ...],
) -> None:
    """Retirement never consumes a paired judge's place or revives a legacy client."""
    _clear_client_environment(monkeypatch)
    _install_fake_langchain_openai(monkeypatch)
    _install_fake_langchain_anthropic(monkeypatch)
    github_builder = Mock()
    monkeypatch.setattr(langchain_client, "_build_github_client", github_builder)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-test-value")
    if "openai" in available_providers:
        monkeypatch.setenv("OPENAI_API_KEY", "openai-test-value")
    if "anthropic" in available_providers:
        monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "anthropic-test-value")

    slots = [
        {"name": "slot1", "provider": "openai", "profile": "verifier-balanced"},
        {"name": "slot2", "provider": "anthropic", "profile": "verifier-balanced"},
    ]
    slots.insert(
        retired_position,
        {"name": "slot3", "provider": "github-models", **stale_selection},
    )
    slots_path = tmp_path / "llm_slots.json"
    slots_path.write_text(json.dumps({"slots": slots}), encoding="utf-8")
    monkeypatch.setenv(langchain_client.ENV_SLOT_CONFIG, str(slots_path))

    assert [slot.provider for slot in llm_registry.load_slot_config()] == ["openai", "anthropic"]
    single = langchain_client.build_chat_client()
    if available_providers:
        assert single is not None
        assert single.provider == available_providers[0]
        assert single.model == _reviewed_model(single.provider)
    else:
        assert single is None
    paired = langchain_client.build_chat_clients()
    assert [client.provider for client in paired] == list(available_providers)
    assert [client.model for client in paired] == [
        _reviewed_model(provider) for provider in available_providers
    ]
    github_builder.assert_not_called()


@pytest.mark.parametrize("failed_providers", [("openai",), ("anthropic",), ("openai", "anthropic")])
@pytest.mark.parametrize("legacy_pin", [False, True], ids=["profile", "legacy-pin"])
def test_failed_production_clients_never_fall_back_to_retired_consumer_slot(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    failed_providers: tuple[str, ...],
    legacy_pin: bool,
) -> None:
    """Even failed production constructors cannot revive a credentialed retired slot."""
    _clear_client_environment(monkeypatch)
    _install_fake_langchain_openai(monkeypatch)
    _install_fake_langchain_anthropic(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "openai-test-value")
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "anthropic-test-value")
    monkeypatch.setenv("GITHUB_TOKEN", "github-test-value")
    github_builder = Mock()
    monkeypatch.setattr(langchain_client, "_build_github_client", github_builder)
    for provider in failed_providers:
        monkeypatch.setattr(
            langchain_client,
            f"_build_{provider}_client",
            Mock(side_effect=RuntimeError("provider unavailable")),
        )
    stale_selection = {"model": "openai/gpt-5"} if legacy_pin else {"profile": "verifier-balanced"}
    slots_path = tmp_path / "llm_slots.json"
    slots_path.write_text(
        json.dumps(
            {
                "slots": [
                    {"name": "slot1", "provider": "openai", "profile": "verifier-balanced"},
                    {"name": "slot2", "provider": "anthropic", "profile": "verifier-balanced"},
                    {"name": "slot3", "provider": "github-models", **stale_selection},
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv(langchain_client.ENV_SLOT_CONFIG, str(slots_path))
    surviving = [
        provider for provider in ("openai", "anthropic") if provider not in failed_providers
    ]

    single = langchain_client.build_chat_client()
    assert (single.provider if single else None) == (surviving[0] if surviving else None)
    assert [client.provider for client in langchain_client.build_chat_clients()] == surviving
    github_builder.assert_not_called()


def _blocked_override_registry(tmp_path: Path) -> Path:
    registry = tmp_path / "blocked-override-registry.json"
    registry.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "provider": "openai",
                        "model_id": "gpt-safe",
                        "lifecycle": "current",
                    },
                    {
                        "provider": "openai",
                        "model_id": "gpt-blocked",
                        "blocked": True,
                        "lifecycle": "current",
                    },
                    {
                        "provider": "anthropic",
                        "model_id": "claude-safe",
                        "lifecycle": "current",
                    },
                ],
                "selections": [
                    {
                        "profile": "verifier-balanced",
                        "provider": "openai",
                        "model_id": "gpt-safe",
                        "status": "approved",
                        "review_by": "2026-12-31",
                        "evidence_ids": ["slot-review"],
                    },
                    {
                        "profile": "verifier-balanced",
                        "provider": "anthropic",
                        "model_id": "claude-safe",
                        "status": "approved",
                        "review_by": "2026-12-31",
                        "evidence_ids": ["slot-review"],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    return registry


def test_explicit_anthropic_selection_returns_constructed_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An explicit Anthropic provider is a selected client, not an auto-select miss."""
    fake_anthropic = _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")

    resolved = langchain_client.build_chat_client(provider="anthropic", model="claude-explicit")

    assert resolved is not None
    assert resolved.provider == langchain_client.PROVIDER_ANTHROPIC
    assert resolved.model == "claude-explicit"
    assert isinstance(resolved.client, fake_anthropic)
    assert resolved.client.kwargs["anthropic_api_key"] == "claude-token"
    assert resolved.client.kwargs["model"] == "claude-explicit"


def test_blank_slot_model_override_does_not_become_the_default_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A blank slot-model override is a stored miss and must not invent a client."""
    _install_fake_langchain_openai(monkeypatch)
    _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(f"{langchain_client.ENV_SLOT_PREFIX}1_MODEL", "   ")

    assert langchain_client.build_chat_client() is None


def test_blank_slot_model_override_does_not_become_a_paired_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Paired auto-select skips a slot whose override resolved to no model."""
    _install_fake_langchain_openai(monkeypatch)
    _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(f"{langchain_client.ENV_SLOT_PREFIX}1_MODEL", "   ")

    assert langchain_client.build_chat_clients() == []


def test_paired_auto_select_does_not_retry_a_blocked_override(
    monkeypatch: pytest.MonkeyPatch,
    client_implementation,
    tmp_path: Path,
) -> None:
    """A blocked model1 is consumed, not rebuilt on the next provider."""
    langchain_client = client_implementation
    fake_openai = _install_fake_langchain_openai(monkeypatch)
    fake_anthropic = _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv(
        langchain_client.ENV_MODEL_REGISTRY_CONFIG, str(_blocked_override_registry(tmp_path))
    )
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")

    clients = langchain_client.build_chat_clients(model1="gpt-blocked")

    assert [(client.provider, client.model) for client in clients] == [
        (langchain_client.PROVIDER_OPENAI, "gpt-safe"),
        (langchain_client.PROVIDER_ANTHROPIC, "claude-safe"),
    ]
    assert isinstance(clients[0].client, fake_openai)
    assert isinstance(clients[1].client, fake_anthropic)
    assert clients[0].client.kwargs["model"] == "gpt-safe"
    assert clients[1].client.kwargs["model"] == "claude-safe"


def test_unblocked_model1_still_fills_both_auto_selected_slots(
    monkeypatch: pytest.MonkeyPatch,
    client_implementation,
) -> None:
    """Omitting model2 still shares an unblocked model1 across the selected slots."""
    langchain_client = client_implementation
    _install_fake_langchain_openai(monkeypatch)
    _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")

    clients = langchain_client.build_chat_clients(model1="gpt-shared-override")

    assert [(client.provider, client.model) for client in clients] == [
        (langchain_client.PROVIDER_OPENAI, "gpt-shared-override"),
        (langchain_client.PROVIDER_ANTHROPIC, "gpt-shared-override"),
    ]


def test_explicit_model2_stays_on_the_second_auto_selected_slot(
    monkeypatch: pytest.MonkeyPatch,
    client_implementation,
) -> None:
    """An explicit model2 is the second slot's request, not a copy of model1."""
    langchain_client = client_implementation
    _install_fake_langchain_openai(monkeypatch)
    _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")

    clients = langchain_client.build_chat_clients(
        model1="gpt-first-override",
        model2="claude-second-override",
    )

    assert [(client.provider, client.model) for client in clients] == [
        (langchain_client.PROVIDER_OPENAI, "gpt-first-override"),
        (langchain_client.PROVIDER_ANTHROPIC, "claude-second-override"),
    ]


def test_slot_provider_override_selects_the_github_builder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A resolved GitHub slot selects the GitHub builder on the auto-select path.

    The registry refuses to reintroduce retired github-models through
    LANGCHAIN_SLOT*_PROVIDER, so the slot is supplied directly.
    """
    fake_openai = _install_fake_langchain_openai(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")
    reviewed = _reviewed_model(langchain_client.PROVIDER_OPENAI)
    monkeypatch.setattr(
        langchain_client,
        "_resolve_slots",
        lambda: [
            llm_registry.SlotDefinition(
                name="slot1",
                provider=langchain_client.PROVIDER_GITHUB,
                model=reviewed,
            )
        ],
    )

    resolved = langchain_client.build_chat_client()

    assert resolved is not None
    assert resolved.provider == langchain_client.PROVIDER_GITHUB
    assert resolved.model == reviewed
    assert isinstance(resolved.client, fake_openai)
    assert resolved.client.kwargs["model"] == langchain_client._github_model_id(reviewed)
    assert resolved.client.kwargs["base_url"] == langchain_client.GITHUB_MODELS_BASE_URL


def test_paired_slot_provider_override_selects_the_github_builder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Paired auto-select uses the same resolved GitHub slot as the single-client path."""
    fake_openai = _install_fake_langchain_openai(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")
    reviewed = _reviewed_model(langchain_client.PROVIDER_OPENAI)
    monkeypatch.setattr(
        langchain_client,
        "_resolve_slots",
        lambda: [
            llm_registry.SlotDefinition(
                name="slot1",
                provider=langchain_client.PROVIDER_GITHUB,
                model=reviewed,
            )
        ],
    )

    clients = langchain_client.build_chat_clients()

    assert [(client.provider, client.model) for client in clients] == [
        (langchain_client.PROVIDER_GITHUB, reviewed)
    ]
    assert isinstance(clients[0].client, fake_openai)
    assert clients[0].client.kwargs["model"] == langchain_client._github_model_id(reviewed)


def test_github_slot_constructor_miss_selects_the_next_slot(
    monkeypatch: pytest.MonkeyPatch,
    client_implementation,
) -> None:
    """A GitHub constructor failure is a miss for that slot and leaves the next slot."""
    langchain_client = client_implementation
    fake_openai = types.ModuleType("langchain_openai")

    calls = []

    class FailingChatOpenAI:
        def __init__(self, **kwargs):
            calls.append(kwargs)
            raise RuntimeError("github constructor failed")

    fake_openai.ChatOpenAI = FailingChatOpenAI
    monkeypatch.setitem(sys.modules, "langchain_openai", fake_openai)
    fake_anthropic = _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")
    monkeypatch.setattr(
        langchain_client,
        "_resolve_slots",
        lambda: [
            llm_registry.SlotDefinition("slot1", langchain_client.PROVIDER_GITHUB, "gpt-reviewed"),
            llm_registry.SlotDefinition(
                "slot2", langchain_client.PROVIDER_ANTHROPIC, "claude-safe"
            ),
        ],
    )

    resolved = langchain_client.build_chat_client()

    assert len(calls) == 1
    assert calls[0]["base_url"] == langchain_client.GITHUB_MODELS_BASE_URL
    assert resolved is not None
    assert resolved.provider == langchain_client.PROVIDER_ANTHROPIC
    assert isinstance(resolved.client, fake_anthropic)
    assert resolved.client.kwargs["anthropic_api_key"] == "claude-token"


def test_resolver_blocked_slot_model_is_not_built(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A blocked slot model is a miss even when the resolver still returns the slot."""
    _install_fake_langchain_openai(monkeypatch)
    _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv(
        langchain_client.ENV_MODEL_REGISTRY_CONFIG, str(_blocked_override_registry(tmp_path))
    )
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")
    monkeypatch.setattr(
        langchain_client,
        "_resolve_slots",
        lambda: [
            llm_registry.SlotDefinition(
                name="slot1",
                provider=langchain_client.PROVIDER_OPENAI,
                model="gpt-blocked",
            )
        ],
    )

    assert langchain_client.build_chat_client() is None
    assert langchain_client.build_chat_clients() == []


def test_slot_wrappers_keep_configured_miss_distinct_from_defaults(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A missing slot file is an empty miss; defaults and a blocked override stay separate."""
    _clear_client_environment(monkeypatch)
    missing = tmp_path / "absent-slots.json"
    monkeypatch.setenv(langchain_client.ENV_SLOT_CONFIG, str(missing))

    assert langchain_client._load_slot_config() == []

    monkeypatch.delenv(langchain_client.ENV_SLOT_CONFIG, raising=False)
    defaults = langchain_client._default_slots()
    assert [slot.provider for slot in defaults] == [
        langchain_client.PROVIDER_OPENAI,
        langchain_client.PROVIDER_ANTHROPIC,
    ]
    assert all(slot.model for slot in defaults)

    monkeypatch.setenv(
        langchain_client.ENV_MODEL_REGISTRY_CONFIG, str(_blocked_override_registry(tmp_path))
    )
    monkeypatch.setenv(langchain_client.ENV_MODEL, "gpt-blocked")
    updated = langchain_client._apply_slot_env_overrides(
        [
            llm_registry.SlotDefinition(
                name="slot1",
                provider=langchain_client.PROVIDER_OPENAI,
                model="gpt-safe",
            )
        ]
    )

    assert [(slot.provider, slot.model) for slot in updated] == [
        (langchain_client.PROVIDER_OPENAI, "gpt-safe")
    ]


def test_single_blocked_override_is_consumed_before_next_provider(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, client_implementation
) -> None:
    """A constructor miss must not retry an already refused override on Claude."""
    client = client_implementation
    _install_fake_langchain_openai(monkeypatch)
    _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv(client.ENV_MODEL_REGISTRY_CONFIG, str(_blocked_override_registry(tmp_path)))
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(client.ENV_ANTHROPIC_KEY, "claude-token")
    attempts = []

    def unavailable_constructor(*args, **kwargs):
        attempts.append(kwargs["model"])
        raise RuntimeError("first provider unavailable")

    monkeypatch.setattr(client, "_build_openai_client", unavailable_constructor)
    resolved = client.build_chat_client(model="gpt-blocked")

    assert attempts == ["gpt-safe"]
    assert resolved is not None
    assert (resolved.provider, resolved.model) == (client.PROVIDER_ANTHROPIC, "claude-safe")
    assert resolved.client.kwargs["model"] == "claude-safe"


def _modelless_then_claude_slots() -> list[llm_registry.SlotDefinition]:
    return [
        llm_registry.SlotDefinition(
            name="slot1", provider=langchain_client.PROVIDER_OPENAI, model=""
        ),
        llm_registry.SlotDefinition(
            name="slot2", provider=langchain_client.PROVIDER_ANTHROPIC, model="claude-safe"
        ),
    ]


def _guard_openai_builder(monkeypatch: pytest.MonkeyPatch) -> list:
    attempts: list = []

    def record(*args, **kwargs):
        attempts.append(kwargs.get("model"))
        raise AssertionError("a slot without a resolved model must not be built")

    monkeypatch.setattr(langchain_client, "_build_openai_client", record)
    return attempts


@pytest.mark.parametrize("override", [None, "gpt-blocked"])
def test_auto_select_skips_slot_without_resolved_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, override: str | None
) -> None:
    """A slot whose model resolves empty is skipped; the next slot serves the client.

    With a blocked override the override is consumed on the first slot, which then
    falls back to its own (empty) model and must still be skipped rather than built.
    """
    _install_fake_langchain_openai(monkeypatch)
    fake_anthropic = _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv(
        langchain_client.ENV_MODEL_REGISTRY_CONFIG, str(_blocked_override_registry(tmp_path))
    )
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")
    monkeypatch.setattr(langchain_client, "_resolve_slots", _modelless_then_claude_slots)
    attempts = _guard_openai_builder(monkeypatch)

    resolved = langchain_client.build_chat_client(model=override)

    assert attempts == []
    assert resolved is not None
    assert (resolved.provider, resolved.model) == (
        langchain_client.PROVIDER_ANTHROPIC,
        "claude-safe",
    )
    assert isinstance(resolved.client, fake_anthropic)
    assert resolved.client.kwargs["model"] == "claude-safe"


def test_paired_auto_select_skips_slot_without_resolved_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """build_chat_clients drops a model-less slot with a warning and keeps the next one."""
    _install_fake_langchain_openai(monkeypatch)
    fake_anthropic = _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv(
        langchain_client.ENV_MODEL_REGISTRY_CONFIG, str(_blocked_override_registry(tmp_path))
    )
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")
    monkeypatch.setattr(langchain_client, "_resolve_slots", _modelless_then_claude_slots)
    attempts = _guard_openai_builder(monkeypatch)

    with caplog.at_level("WARNING", logger=langchain_client.logger.name):
        clients = langchain_client.build_chat_clients()

    assert attempts == []
    assert [(client.provider, client.model) for client in clients] == [
        (langchain_client.PROVIDER_ANTHROPIC, "claude-safe")
    ]
    assert isinstance(clients[0].client, fake_anthropic)
    assert "Skipping LLM slot without a resolved model: slot1" in caplog.text


def test_paired_blocked_override_on_modelless_slot_is_consumed_then_skipped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A blocked model1 on a model-less first slot is refused, and the slot is skipped."""
    _install_fake_langchain_openai(monkeypatch)
    _install_fake_langchain_anthropic(monkeypatch)
    _clear_client_environment(monkeypatch)
    monkeypatch.setenv(
        langchain_client.ENV_MODEL_REGISTRY_CONFIG, str(_blocked_override_registry(tmp_path))
    )
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setenv(langchain_client.ENV_ANTHROPIC_KEY, "claude-token")
    monkeypatch.setattr(langchain_client, "_resolve_slots", _modelless_then_claude_slots)
    attempts = _guard_openai_builder(monkeypatch)

    with caplog.at_level("WARNING", logger=langchain_client.logger.name):
        clients = langchain_client.build_chat_clients(model1="gpt-blocked")

    assert attempts == []
    # The refused override is not retried on Claude; the slot's reviewed model is used.
    assert [(client.provider, client.model) for client in clients] == [
        (langchain_client.PROVIDER_ANTHROPIC, "claude-safe")
    ]
    assert "Skipping blocked LLM model override: openai/gpt-blocked" in caplog.text
    assert "Skipping LLM slot without a resolved model: slot1" in caplog.text
