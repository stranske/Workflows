from __future__ import annotations

import json
from pathlib import Path

import pytest
from tools import llm_registry as registry


def _write_registry(path: Path, *, selected: str = "model-balanced") -> None:
    path.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "provider": "openai",
                        "model_id": "model-frontier",
                        "lifecycle": "current",
                    },
                    {
                        "provider": "openai",
                        "model_id": "model-balanced",
                        "lifecycle": "current",
                    },
                ],
                "selections": [
                    {
                        "profile": "verifier-balanced",
                        "provider": "openai",
                        "model_id": selected,
                        "status": "approved",
                        "review_by": "2026-12-31",
                        "evidence_ids": ["benchmark-1"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


def _write_slots(
    path: Path,
    *,
    model: str | None = None,
    profile: str = "verifier-balanced",
) -> None:
    slot = {
        "name": "slot1",
        "provider": "openai",
        "profile": profile,
    }
    if model:
        slot["model"] = model
    path.write_text(
        json.dumps({"slots": [slot]}),
        encoding="utf-8",
    )


def test_profile_selection_uses_explicit_decision_not_model_position(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    _write_registry(registry_path)
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))

    assert registry.select_model_for_profile(provider="openai") == "model-balanced"


def test_profile_selection_normalizes_whitespace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    _write_registry(registry_path)
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))

    assert (
        registry.select_model_for_profile(provider="openai", profile=" verifier-balanced ")
        == "model-balanced"
    )


def test_configured_model_ignores_legacy_tier_when_profile_is_explicit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    _write_registry(registry_path)
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))

    assert (
        registry.configured_model_for_provider(
            "openai", profile="verifier-balanced", tier="legacy-low"
        )
        == "model-balanced"
    )
    assert (
        registry.configured_model_for_provider(
            "openai", profile="verifier-balanced", tier="legacy-high"
        )
        == "model-balanced"
    )


def test_unapproved_or_ambiguous_decisions_do_not_select_a_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A registry decision is usable only when it is singular and reviewed."""
    registry_path = tmp_path / "registry.json"
    _write_registry(registry_path)
    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    payload["selections"][0]["status"] = "draft"
    registry_path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))

    assert registry.select_model_for_profile(provider="openai") is None

    payload["selections"][0]["status"] = "approved"
    payload["selections"].append(dict(payload["selections"][0]))
    registry_path.write_text(json.dumps(payload), encoding="utf-8")
    with caplog.at_level("WARNING"):
        assert registry.select_model_for_profile(provider="openai") is None
    assert "Ambiguous model selections" in caplog.text


def test_deprecated_tier_adapter_and_slot_allowlist_missing_provider_fail_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path)
    _write_slots(slots_path, model="model-balanced", profile="")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, str(slots_path))

    with caplog.at_level("WARNING"):
        assert registry.select_model_for_tier(provider="openai", tier="legacy") == "model-balanced"
    assert "quality tier legacy is deprecated" in caplog.text
    assert registry.configured_model_for_provider("anthropic", fallback="unsafe-fallback") == ""


def test_loaded_registry_entries_leave_compatibility_quality_unset(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    _write_registry(registry_path)
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))

    assert registry.load_model_registry()[0].quality is None


def test_new_catalog_model_does_not_auto_promote(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    _write_registry(registry_path)
    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    payload["models"].append(
        {"provider": "openai", "model_id": "model-new", "lifecycle": "current"}
    )
    registry_path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))

    assert registry.select_model_for_profile(provider="openai") == "model-balanced"


def test_registry_decision_update_changes_slot_without_slot_edit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path)
    _write_slots(slots_path)
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, str(slots_path))

    before = registry.load_slot_config()
    _write_registry(registry_path, selected="model-frontier")
    after = registry.load_slot_config()

    assert before[0].model == "model-balanced"
    assert after[0].model == "model-frontier"
    assert "model" not in json.loads(slots_path.read_text())["slots"][0]


def test_explicit_empty_slot_model_keeps_the_profile_selection(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path)
    slots_path.write_text(
        json.dumps(
            {
                "slots": [
                    {
                        "name": "slot1",
                        "provider": "openai",
                        "profile": "verifier-balanced",
                        "model": "",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, str(slots_path))

    assert registry.load_slot_config()[0].model == "model-balanced"


def test_legacy_slot_pin_is_honored_when_current_and_unblocked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path)
    _write_slots(slots_path, model="model-frontier", profile="")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, str(slots_path))

    assert registry.load_slot_config()[0].model == "model-frontier"
    assert registry.configured_model_for_provider("openai") == "model-frontier"


def test_unknown_explicit_profile_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path)
    _write_slots(slots_path, profile="misspelled-profile")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, str(slots_path))

    # A present slot config is an allowlist; an unresolved profile fails closed.
    assert registry.load_slot_config(github_default_model="fallback-github-model") == []
    assert registry.configured_model_for_provider("openai") == ""


def test_all_unusable_slot_entries_fail_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path)
    _write_slots(slots_path, profile="misspelled-profile")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, str(slots_path))

    assert registry.load_slot_config() == []


def test_empty_slot_config_does_not_broaden_to_default_providers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path)
    slots_path.write_text(json.dumps({"slots": []}), encoding="utf-8")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, str(slots_path))

    assert registry.load_slot_config() == []
    assert registry.configured_model_for_provider("openai") == ""


def test_invalid_slot_config_fails_closed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path)
    slots_path.write_text("{not-json", encoding="utf-8")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, str(slots_path))

    assert registry.load_slot_config() == []
    assert registry.configured_model_for_provider("openai") == ""


def test_undecodable_explicit_slot_config_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path)
    slots_path.write_bytes(b"\xff")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, str(slots_path))

    assert registry.load_slot_config() == []


def test_missing_explicit_slot_config_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    _write_registry(registry_path)
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, str(tmp_path / "missing-slots.json"))
    monkeypatch.setenv("LANGCHAIN_MODEL", "emergency-model")

    assert registry.load_slot_config() == []
    assert registry.resolve_slots() == []
    assert registry.configured_model_for_provider("openai") == ""


def test_empty_explicit_slot_config_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    _write_registry(registry_path)
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, "")
    monkeypatch.setenv("LANGCHAIN_MODEL", "emergency-model")

    assert registry.load_slot_config() == []
    assert registry.resolve_slots() == []
    assert registry.configured_model_for_provider("openai") == ""


def test_empty_explicit_registry_config_uses_default_registry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, "")

    assert registry.load_model_registry()
    assert registry.select_model_for_profile(provider="openai")


def test_whitespace_slot_config_fails_closed_but_registry_uses_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, "  \t")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, "  \t")

    assert registry.load_slot_config() == []
    assert registry.load_model_registry()


def test_unusable_bundled_slot_config_fails_closed_despite_env_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path)
    slots_path.write_text(json.dumps({"slots": [{"provider": "unknown"}]}), encoding="utf-8")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.delenv(registry.ENV_SLOT_CONFIG, raising=False)
    monkeypatch.setattr(registry, "DEFAULT_SLOT_CONFIG_PATH", slots_path)
    monkeypatch.setenv("LANGCHAIN_MODEL", "emergency-model")

    assert registry.resolve_slots() == []


def test_invalid_registry_with_explicit_profile_slot_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    registry_path.write_text("{}", encoding="utf-8")
    _write_slots(slots_path)
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, str(slots_path))

    assert registry.load_slot_config(github_default_model="fallback-github-model") == []


def test_unresolved_explicit_slot_pin_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path)
    _write_slots(slots_path, model="retired-model", profile="")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, str(slots_path))

    assert registry.load_slot_config() == []
    assert registry.configured_model_for_provider("openai") == ""


def test_explicit_slot_pin_matching_reviewed_profile_is_retained(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path, selected="model-frontier")
    _write_slots(slots_path, model="model-frontier", profile="verifier-balanced")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, str(slots_path))

    assert registry.load_slot_config() == [
        registry.SlotDefinition(name="slot1", provider="openai", model="model-frontier")
    ]


def test_bundled_stale_slot_pin_uses_reviewed_registry_selection(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path)
    _write_slots(slots_path, model="retired-model", profile="")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.delenv(registry.ENV_SLOT_CONFIG, raising=False)
    monkeypatch.setattr(registry, "DEFAULT_SLOT_CONFIG_PATH", slots_path)

    slots = registry.load_slot_config()

    assert slots == [
        registry.SlotDefinition(
            name="slot1",
            provider="openai",
            model="model-balanced",
        )
    ]


def test_bundled_slots_discard_a_fallback_blocked_during_resolution(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    registry_path = tmp_path / "registry.json"
    _write_registry(registry_path)
    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    payload["models"].append(
        {"provider": "anthropic", "model_id": "claude-current", "lifecycle": "current"}
    )
    registry_path.write_text(json.dumps(payload), encoding="utf-8")
    slots_path = tmp_path / "slots.json"
    slots_path.write_text(
        json.dumps(
            {
                "slots": [
                    {"provider": "openai"},
                    {"provider": "anthropic", "model": "claude-current"},
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.delenv(registry.ENV_SLOT_CONFIG, raising=False)
    monkeypatch.setattr(registry, "DEFAULT_SLOT_CONFIG_PATH", slots_path)
    openai = registry.SlotDefinition(name="slot1", provider="openai", model="model-balanced")
    anthropic = registry.SlotDefinition(name="slot2", provider="anthropic", model="claude-current")
    assert registry.load_slot_config() == [openai, anthropic]

    default_slots = registry.default_slots

    def defaults_then_block(*, github_default_model: str) -> list[registry.SlotDefinition]:
        defaults = default_slots(github_default_model=github_default_model)
        payload["models"][1]["blocked"] = True
        registry_path.write_text(json.dumps(payload), encoding="utf-8")
        return defaults

    monkeypatch.setattr(registry, "default_slots", defaults_then_block)

    assert registry.load_slot_config() == [anthropic]
    assert "Skipping blocked LLM model in slot config: openai/model-balanced" in caplog.messages


@pytest.mark.parametrize("legacy_pin", ["gpt-5.2", "gpt-5.4"])
def test_bundled_legacy_openai_pin_uses_reviewed_terra(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, legacy_pin: str
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path, selected="gpt-5.6-terra")
    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    payload["models"].extend(
        {
            "provider": "openai",
            "model_id": model,
            "lifecycle": "current",
            "legacy_bundled_slot_pin": model == "gpt-5.4",
        }
        for model in ("gpt-5.4", "gpt-5.6-terra")
    )
    registry_path.write_text(json.dumps(payload), encoding="utf-8")
    _write_slots(slots_path, model=legacy_pin, profile="")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.delenv(registry.ENV_SLOT_CONFIG, raising=False)
    monkeypatch.setattr(registry, "DEFAULT_SLOT_CONFIG_PATH", slots_path)

    assert registry.load_slot_config()[0].model == "gpt-5.6-terra"


@pytest.mark.parametrize("modern_pin", ["gpt-5.6-sol", "gpt-6-astra"])
def test_bundled_modern_openai_pin_is_preserved(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, modern_pin: str
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path)
    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    payload["models"].append({"provider": "openai", "model_id": modern_pin, "lifecycle": "current"})
    registry_path.write_text(json.dumps(payload), encoding="utf-8")
    _write_slots(slots_path, model=modern_pin, profile="")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.delenv(registry.ENV_SLOT_CONFIG, raising=False)
    monkeypatch.setattr(registry, "DEFAULT_SLOT_CONFIG_PATH", slots_path)

    assert registry.load_slot_config()[0].model == modern_pin


def test_explicit_external_legacy_pin_is_preserved(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path)
    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    payload["models"].append(
        {
            "provider": "openai",
            "model_id": "gpt-5.4",
            "lifecycle": "current",
            "legacy_bundled_slot_pin": True,
        }
    )
    registry_path.write_text(json.dumps(payload), encoding="utf-8")
    _write_slots(slots_path, model="gpt-5.4", profile="")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, str(slots_path))

    assert registry.load_slot_config()[0].model == "gpt-5.4"


def test_bundled_stale_slot_pin_is_debug_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path)
    _write_slots(slots_path, model="retired-model", profile="")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.delenv(registry.ENV_SLOT_CONFIG, raising=False)
    monkeypatch.setattr(registry, "DEFAULT_SLOT_CONFIG_PATH", slots_path)

    with caplog.at_level("DEBUG"):
        registry.load_slot_config()

    assert "Ignoring advisory bundled slot model pin" in caplog.text
    assert "Skipping unresolved slot model pin" not in caplog.text


def test_noncurrent_selected_model_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    _write_registry(registry_path)
    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    payload["models"][1]["lifecycle"] = "compatibility"
    registry_path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))

    assert registry.select_model_for_profile(provider="openai") is None


def test_duplicate_profile_decisions_fail_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    _write_registry(registry_path)
    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    duplicate = dict(payload["selections"][0])
    duplicate["model_id"] = "model-frontier"
    payload["selections"].append(duplicate)
    registry_path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))

    assert registry.select_model_for_profile(provider="openai") is None


def test_selection_without_evidence_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    _write_registry(registry_path)
    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    payload["selections"][0]["evidence_ids"] = []
    registry_path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))

    assert registry.select_model_for_profile(provider="openai") is None


def test_selection_evidence_ids_are_normalized(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    _write_registry(registry_path)
    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    payload["selections"][0]["evidence_ids"] = ["  benchmark-1  "]
    registry_path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))

    [decision] = registry.load_selection_decisions()
    assert decision.evidence_ids == ("benchmark-1",)


def test_selection_evidence_ids_ignore_non_strings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    _write_registry(registry_path)
    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    payload["selections"][0]["evidence_ids"] = [" benchmark-1 ", 7, {"id": "bad"}, ""]
    registry_path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))

    [decision] = registry.load_selection_decisions()
    assert decision.evidence_ids == ("benchmark-1",)


@pytest.mark.parametrize("use_missing_slot_config", [False, True], ids=["defaults", "missing-file"])
@pytest.mark.parametrize("github_default_model", ["", "legacy-github-model"])
def test_default_routing_excludes_github_even_with_a_legacy_active_selection(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    use_missing_slot_config: bool,
    github_default_model: str,
) -> None:
    """Default routing must not rely on the consumer having received registry retirement."""
    registry_path = tmp_path / "registry.json"
    _write_registry(registry_path)
    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    for provider, model in (
        (registry.PROVIDER_ANTHROPIC, "anthropic-reviewed"),
        (registry.PROVIDER_GITHUB, "github-reviewed"),
    ):
        payload["models"].append({"provider": provider, "model_id": model, "lifecycle": "current"})
        payload["selections"].append(
            {**payload["selections"][0], "provider": provider, "model_id": model}
        )
    registry_path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.delenv(registry.ENV_SLOT_CONFIG, raising=False)
    monkeypatch.setattr(registry, "DEFAULT_SLOT_CONFIG_PATH", tmp_path / "missing-slots.json")

    assert registry.select_model_for_profile(provider=registry.PROVIDER_GITHUB) == "github-reviewed"
    loader = registry.load_slot_config if use_missing_slot_config else registry.default_slots
    slots = loader(github_default_model=github_default_model)

    assert [(slot.name, slot.provider, slot.model) for slot in slots] == [
        ("slot1", registry.PROVIDER_OPENAI, "model-balanced"),
        ("slot2", registry.PROVIDER_ANTHROPIC, "anthropic-reviewed"),
    ]


def test_default_slots_keep_provider_positions_when_a_selection_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        registry,
        "select_model_for_profile",
        lambda *, provider, profile=registry.DEFAULT_SELECTION_PROFILE, registry_entries=None: (
            "claude-reviewed" if provider == registry.PROVIDER_ANTHROPIC else None
        ),
    )

    slots = registry.default_slots()

    assert [(slot.name, slot.provider, slot.model) for slot in slots] == [
        ("slot1", registry.PROVIDER_OPENAI, ""),
        ("slot2", registry.PROVIDER_ANTHROPIC, "claude-reviewed"),
    ]


def test_configured_model_honors_runtime_slot_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    _write_registry(registry_path)
    _write_slots(slots_path)
    monkeypatch.setenv(registry.ENV_MODEL_REGISTRY_CONFIG, str(registry_path))
    monkeypatch.setenv(registry.ENV_SLOT_CONFIG, str(slots_path))
    monkeypatch.setenv("LANGCHAIN_MODEL", "emergency-model")

    assert registry.configured_model_for_provider("openai") == "emergency-model"


def test_runtime_helpers_contain_no_model_version_literals() -> None:
    root = Path(__file__).resolve().parents[2]
    for relative in ("tools/llm_registry.py", "tools/llm_provider.py"):
        text = (root / relative).read_text(encoding="utf-8")
        assert "gpt-5." not in text
        assert "gpt-4" not in text
        assert "claude-sonnet-" not in text
        assert "codex-mini" not in text
