#!/usr/bin/env python3
"""Deterministic freshness and retirement check for pinned OpenAI, Anthropic and Gemini API models.

Every pin carries its pathway: `cli` when a provider CLI runs the model (Codex, Claude Code),
`api` when it is called on a provider API key. Checks pinned model ids across:
  1. `.github/agents/model-table.json` (Codex/OpenAI and Claude/Anthropic worker pins, cli)
  2. `.github/agents/registry.yml` (active `execution_profiles` and `subscription_analysis`, cli)
  3. `config/model_registry.json` (`selections`, api, plus `models` retirement metadata and
     `catalog_baselines`)
  4. Every other file that selects a model at run time, declared in `JSON_PIN_SOURCES` and
     `TEXT_PIN_SOURCES`. A file that names a model and is in neither list nor in
     `NOT_PIN_SOURCES` fails tests/tools/test_check_model_pins.py, so a new pin cannot sit
     outside this check (owner decision 2026-12-06 on stranske/Workflows#5356: every model moves
     to its current version, repo-wide).

A pin is stale when the registry marks its model retiring, when its provider lists a newer
version of the same family, or (api pins only) when the provider's API catalog read THIS run no
longer lists it. CLI pins are not judged missing: CLI catalogs differ from API catalogs (the
Codex subscription catalog, agy's advertised models) and are read by stranske/Orchestrator on
the machine that runs those CLIs. agy (Gemini CLI) ids are reported as unchecked here.

Pure Python standard library only so Maint 77 can run it without installing packages.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TABLE_PATH = _REPO_ROOT / ".github" / "agents" / "model-table.json"
DEFAULT_REGISTRY_PATH = _REPO_ROOT / ".github" / "agents" / "registry.yml"
DEFAULT_MODEL_REGISTRY_PATH = _REPO_ROOT / "config" / "model_registry.json"
DEFAULT_FLEET_CONFIG_PATH = _REPO_ROOT / "config" / "fleet_model_pins.json"
DEFAULT_SYNC_MANIFEST_PATH = _REPO_ROOT / ".github" / "sync-manifest.yml"
PINNED_MODELS_ISSUE_TITLE = "Move pinned models to current catalog versions"
FLEET_SCHEMA = "workflows-fleet-model-pins/v1"

SCHEMA = "workflows-model-pin-check/v1"
SUPPORTED_PROVIDERS = frozenset({"openai", "anthropic", "google"})
AGENT_TO_PROVIDER: dict[str, str] = {
    "codex": "openai",
    "openai": "openai",
    "claude": "anthropic",
    "anthropic": "anthropic",
    # Gemini API ids. The table's `gemini` agent is agy, whose ids are not API ids.
    "google": "google",
    "gemini-api": "google",
}
PATHWAYS = ("cli", "api")

# OpenAI ids: `gpt-<version>[o][-<family>][-<YYYY-MM-DD>]`. The family is the whole named suffix,
# so `-healthcare` is distinct, and an id with no suffix (gpt-5.2, gpt-4o) is the unnamed family
# "". Wider than Orchestrator `src/codex_family_update.py`, which reads named CLI versions only:
# API code pins ids like gpt-4o-mini and gpt-5.2 that the CLI catalog never lists.
OPENAI_MODEL_ID_RE = re.compile(
    r"gpt-(\d+(?:\.\d+)*)o?(?:-([a-z][a-z0-9]*(?:-[a-z][a-z0-9]*)*))?(?:-(\d{4}-\d{2}-\d{2}))?"
)

# Anthropic model ids: `claude-<family>-<major>[-<minor>][-YYYYMMDD]`.
# The trailing 8-digit date suffix is not part of the version.
ANTHROPIC_MODEL_ID_RE = re.compile(r"claude-([a-z][a-z0-9]*)-(\d+)(?:-(\d{1,7}))?(?:-(\d{8}))?")

# Gemini API ids: `gemini-<version>-<family>` (gemini-4-argon, gemini-3.8-flash). agy ids add an
# effort rung (gemini-4-argon-high) and are a different id space.
GOOGLE_MODEL_ID_RE = re.compile(r"gemini-(\d+(?:\.\d+)*)-([a-z][a-z0-9]*(?:-[a-z0-9]+)*)")

# Any model id of the three providers inside free text (YAML, Python, JavaScript).
MODEL_ID_IN_TEXT_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])("
    r"gpt-\d+(?:\.\d+)*o?(?:-[a-z][a-z0-9]*)*(?:-\d{4}-\d{2}-\d{2})?"
    r"|claude-[a-z][a-z0-9]*-\d+(?:-\d{1,7})?(?:-\d{8})?"
    r"|gemini-\d+(?:\.\d+)*-[a-z][a-z0-9]*(?:-[a-z0-9]+)*"
    r")(?![A-Za-z0-9_])"
)
# A line that names a model on purpose without pinning it (a version table, a recognition
# list, a guard keyed on one id) carries this marker and is not read as a pin.
NOT_A_PIN_MARKER = "model-pin: not-a-pin"

# Where tests/tools/test_check_model_pins.py looks for files that name a model.
PIN_SCAN_ROOTS = (
    ".github/workflows",
    ".github/scripts",
    ".github/agents",
    "config",
    "scripts",
    "tools",
    "templates/consumer-repo",
)

# Files outside the three structured sources that select a model at run time, by pathway.
JSON_PIN_SOURCES: dict[str, str] = {
    "config/llm_slots.json": "api",
    "templates/consumer-repo/config/llm_slots.json": "api",
    "config/verifier_shadow.json": "api",
    "config/verify_paired/representative-policy.json": "api",
    "config/verify_paired/representative-slots.json": "api",
}
TEXT_PIN_SOURCES: dict[str, str] = {
    ".github/workflows/agents-issue-optimizer.yml": "api",
    "templates/consumer-repo/.github/workflows/agents-issue-optimizer.yml": "api",
    "scripts/langchain/followup_issue_generator.py": "api",
    "scripts/verifier/run_verify_paired.py": "api",
    ".github/workflows/reusable-agents-verifier.yml": "cli",
    ".github/workflows/agents-autofix-loop.yml": "cli",
    "templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml": "cli",
    ".github/workflows/maint-90-sync-finding-assessment.yml": "cli",
    ".github/workflows/maint-78-model-evaluation-pilot.yml": "cli",
    "scripts/repo_review_round2_runner.py": "cli",
    "scripts/model_eval/run_judge_backend_screen.py": "cli",
    "scripts/model_eval/run_model_eval_cli_screen.py": "cli",
    "scripts/model_eval/agy_pilot.py": "cli",
    "scripts/model_eval/agy_judge_replay.py": "cli",
}
# Paired-screen model lists that must name the registry incumbent (run_screen rejects a list
# without it). There the incumbent's id follows `selections` and is not stale on its own: the
# evidence-gated selection pin carries that staleness. Other ids on those lines are still checked.
SELECTION_FOLLOWER_SOURCES = frozenset(
    {
        ".github/workflows/maint-78-model-evaluation-pilot.yml",
        "scripts/model_eval/run_model_eval_cli_screen.py",
    }
)
# Files that name models without selecting one, each with the reason. Structured sources
# 1-3 above are listed here too, because they are read by their own collectors.
NOT_PIN_SOURCES: dict[str, str] = {
    ".github/agents/model-table.json": "structured source 1",
    ".github/agents/registry.yml": "structured source 2",
    "templates/consumer-repo/.github/agents/registry.yml": "byte copy of structured source 2",
    "config/model_registry.json": "structured source 3 (selections); its models rows are catalog metadata",
    "templates/consumer-repo/config/model_registry.json": "byte copy of structured source 3",
    ".github/workflows/reusable-codex-run.yml": "scripts/check_model_tables.py holds it equal to the table",
    "config/model_eval_candidates.json": "derived evaluation candidates (refresh_model_eval_candidates.py)",
    "config/model_eval_corpus_staging.json": "recorded verifier identities of past cases",
    "config/verify_paired/historical-square/PROPOSAL.json": "immutable historical trial",
    "config/verify_paired/historical-square/slots.json": "immutable historical trial",
    "config/verify_paired/historical-square/trial-policy.json": "immutable historical trial",
    "scripts/model_profile_trial_contract.py": "immutable trial profile contract",
    ".github/scripts/terminal_disposition_coverage.js": "list of retired Codex ids it refuses",
    "templates/consumer-repo/.github/scripts/terminal_disposition_coverage.js": "list of retired Codex ids it refuses",
    "scripts/aggregate_agent_metrics.py": "list of retired verifier ids it refuses",
    "scripts/model_eval/prepare_model_promotion.py": "ids in docstring examples",
    "scripts/model_eval/refresh_model_eval_candidates.py": "ids in docstring examples",
    "scripts/langchain/pr_verifier.py": "ids in help-text and docstring examples",
    "scripts/model_eval/run_model_eval_api_confirm.py": "an id-prefix guard, not a selection",
    "tools/langchain_client.py": "per-model API quirks keyed on ids, not a selection",
    "tools/apply_verifier_corpus_registry_promotion.py": "ids in operator CLI help and docstring examples",
    "tools/verifier_corpus_fetch_run.py": "ids in operator CLI help and docstring examples",
    "tools/verifier_corpus_trial_status.py": "ids in operator CLI help and docstring examples",
}

_YAML_KEY_RE = re.compile(r"^([^:#]+?):(?:\s+(.*))?$")


@dataclass(frozen=True)
class ParsedModelId:
    provider: str
    family: str
    version: tuple[int, ...]
    has_date: bool
    date: str | None
    model_id: str


@dataclass(frozen=True)
class PinnedModel:
    file: str
    path: str
    provider: str
    model_id: str
    kind: str  # "worker_pin" | "profile_pin" | "selection" | "config_pin" | "literal_pin"
    profile: str | None = None
    pathway: str = "cli"  # "cli": a provider CLI runs it; "api": called on an API key

    @property
    def location(self) -> str:
        return f"{self.file}:{self.path}"


def _normalize_version(parts: tuple[int, ...]) -> tuple[int, ...]:
    trimmed = list(parts)
    while len(trimmed) > 1 and trimmed[-1] == 0:
        trimmed.pop()
    return tuple(trimmed)


def parse_model_id(provider: str, model_id: str) -> ParsedModelId | None:
    """Parse an OpenAI, Anthropic or Gemini API model id into `(family, version)` or None."""
    slug = model_id.strip()
    if provider == "openai":
        match = OPENAI_MODEL_ID_RE.fullmatch(slug)
        if not match:
            return None
        version = _normalize_version(tuple(int(part) for part in match.group(1).split(".")))
        return ParsedModelId(
            provider="openai",
            family=match.group(2) or "",
            version=version,
            has_date=match.group(3) is not None,
            date=match.group(3),
            model_id=slug,
        )
    if provider == "anthropic":
        match = ANTHROPIC_MODEL_ID_RE.fullmatch(slug)
        if not match:
            return None
        major = int(match.group(2))
        minor_str = match.group(3)
        date_str = match.group(4)
        parts = (major, int(minor_str)) if minor_str is not None else (major,)
        return ParsedModelId(
            provider="anthropic",
            family=match.group(1),
            version=_normalize_version(parts),
            has_date=date_str is not None,
            date=date_str,
            model_id=slug,
        )
    if provider == "google":
        match = GOOGLE_MODEL_ID_RE.fullmatch(slug)
        if not match:
            return None
        return ParsedModelId(
            provider="google",
            family=match.group(2),
            version=_normalize_version(tuple(int(part) for part in match.group(1).split("."))),
            has_date=False,
            date=None,
            model_id=slug,
        )
    return None


def _normalize_provider(raw: str) -> str | None:
    key = raw.strip().lower()
    return AGENT_TO_PROVIDER.get(key)


def _display_path(path: Path, repo_root: Path = _REPO_ROOT) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _strip_yaml_comment(value: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(value):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif (
            ch == "#" and not in_single and not in_double and (idx == 0 or value[idx - 1].isspace())
        ):
            return value[:idx].rstrip()
    return value.rstrip()


def _parse_yaml_scalar(raw: str) -> Any:
    text = _strip_yaml_comment(raw).strip()
    if not text:
        return ""
    if (text.startswith("'") and text.endswith("'")) or (
        text.startswith('"') and text.endswith('"')
    ):
        return text[1:-1]
    lowered = text.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if lowered in {"null", "~"}:
        return None
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    return text


def parse_simple_yaml(text: str) -> dict[str, Any]:
    """Stdlib-only block YAML parser sufficient for `.github/agents/registry.yml`."""
    root: dict[str, Any] = {}
    # Each stack frame is (indent, container, parent_dict, parent_key).
    stack: list[tuple[int, Any, dict[str, Any] | None, str | None]] = [(-1, root, None, None)]

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        content = stripped

        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()

        top_indent, container, parent_dict, parent_key = stack[-1]

        if content.startswith("- ") or content == "-":
            item_raw = content[2:].strip() if len(content) > 1 else ""
            if (
                isinstance(container, dict)
                and not container
                and parent_dict is not None
                and parent_key is not None
            ):
                new_list: list[Any] = []
                parent_dict[parent_key] = new_list
                stack[-1] = (top_indent, new_list, parent_dict, parent_key)
                container = new_list
            if not isinstance(container, list):
                raise ValueError(f"YAML parse error at line {line_no}: unexpected list item")
            container.append(_parse_yaml_scalar(item_raw))
            continue

        match = _YAML_KEY_RE.match(content)
        if not match:
            raise ValueError(f"YAML parse error at line {line_no}: cannot parse {content!r}")
        if not isinstance(container, dict):
            raise ValueError(f"YAML parse error at line {line_no}: mapping entry inside list")

        key = str(_parse_yaml_scalar(match.group(1)))
        val_raw = match.group(2)
        if val_raw is None or not _strip_yaml_comment(val_raw).strip():
            child: dict[str, Any] = {}
            container[key] = child
            stack.append((indent, child, container, key))
        else:
            container[key] = _parse_yaml_scalar(val_raw)

    return root


def _load_json_object(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def collect_table_pins(table: dict[str, Any], file_label: str) -> list[PinnedModel]:
    pins: list[PinnedModel] = []
    providers = table.get("providers")
    if not isinstance(providers, dict):
        return pins

    for agent_name, spec in providers.items():
        # Every table agent runs a CLI. One without an API-id catalog here (gemini is agy) is
        # kept as `<agent>-cli` so the report counts it as unchecked rather than dropping it.
        provider = _normalize_provider(str(agent_name)) or f"{agent_name}-cli"
        if provider == "google":
            provider = "gemini-cli"
        if not isinstance(spec, dict):
            continue

        models = spec.get("models")
        if isinstance(models, dict):
            for tier, model_id in models.items():
                if isinstance(model_id, str) and model_id.strip():
                    pins.append(
                        PinnedModel(
                            file=file_label,
                            path=f"providers.{agent_name}.models.{tier}",
                            provider=provider,
                            model_id=model_id.strip(),
                            kind="worker_pin",
                        )
                    )

        surface_models = spec.get("surface_models")
        if isinstance(surface_models, dict):
            for surface, tiers in surface_models.items():
                if not isinstance(tiers, dict):
                    continue
                for tier, model_id in tiers.items():
                    if isinstance(model_id, str) and model_id.strip():
                        pins.append(
                            PinnedModel(
                                file=file_label,
                                path=f"providers.{agent_name}.surface_models.{surface}.{tier}",
                                provider=provider,
                                model_id=model_id.strip(),
                                kind="worker_pin",
                            )
                        )

        fallback = spec.get("fallback")
        if isinstance(fallback, str) and fallback.strip():
            pins.append(
                PinnedModel(
                    file=file_label,
                    path=f"providers.{agent_name}.fallback",
                    provider=provider,
                    model_id=fallback.strip(),
                    kind="worker_pin",
                )
            )

        tier_fallbacks = spec.get("tier_fallbacks")
        if isinstance(tier_fallbacks, dict):
            for tier, model_id in tier_fallbacks.items():
                if isinstance(model_id, str) and model_id.strip():
                    pins.append(
                        PinnedModel(
                            file=file_label,
                            path=f"providers.{agent_name}.tier_fallbacks.{tier}",
                            provider=provider,
                            model_id=model_id.strip(),
                            kind="worker_pin",
                        )
                    )

        surface_fallbacks = spec.get("surface_fallbacks")
        if isinstance(surface_fallbacks, dict):
            for surface, model_id in surface_fallbacks.items():
                if isinstance(model_id, str) and model_id.strip():
                    pins.append(
                        PinnedModel(
                            file=file_label,
                            path=f"providers.{agent_name}.surface_fallbacks.{surface}",
                            provider=provider,
                            model_id=model_id.strip(),
                            kind="worker_pin",
                        )
                    )

        effort = spec.get("effort")
        if isinstance(effort, dict) and isinstance(effort.get("models"), list):
            for idx, model_id in enumerate(effort["models"]):
                if isinstance(model_id, str) and model_id.strip():
                    pins.append(
                        PinnedModel(
                            file=file_label,
                            path=f"providers.{agent_name}.effort.models[{idx}]",
                            provider=provider,
                            model_id=model_id.strip(),
                            kind="worker_pin",
                        )
                    )

    return pins


def collect_registry_pins(registry: dict[str, Any], file_label: str) -> list[PinnedModel]:
    pins: list[PinnedModel] = []

    sub_analysis = registry.get("subscription_analysis")
    if isinstance(sub_analysis, dict):
        for agent_name, entry in sub_analysis.items():
            provider = _normalize_provider(str(agent_name))
            if provider not in SUPPORTED_PROVIDERS or not isinstance(entry, dict):
                continue
            for field in ("model", "fallback_model"):
                model_id = entry.get(field)
                if isinstance(model_id, str) and model_id.strip():
                    pins.append(
                        PinnedModel(
                            file=file_label,
                            path=f"subscription_analysis.{agent_name}.{field}",
                            provider=provider,
                            model_id=model_id.strip(),
                            kind="profile_pin",
                        )
                    )

    profiles = registry.get("execution_profiles")
    if isinstance(profiles, dict):
        for profile_id, profile in profiles.items():
            if not isinstance(profile, dict):
                continue
            if str(profile.get("lifecycle") or "").strip().lower() != "active":
                continue
            provider = _normalize_provider(str(profile.get("agent") or ""))
            if provider not in SUPPORTED_PROVIDERS:
                continue
            for field in ("model", "fallback_model"):
                model_id = profile.get(field)
                if isinstance(model_id, str) and model_id.strip():
                    pins.append(
                        PinnedModel(
                            file=file_label,
                            path=f"execution_profiles.{profile_id}.{field}",
                            provider=provider,
                            model_id=model_id.strip(),
                            kind="profile_pin",
                            profile=str(profile_id),
                        )
                    )

    return pins


def collect_selection_pins(model_registry: dict[str, Any], file_label: str) -> list[PinnedModel]:
    pins: list[PinnedModel] = []
    selections = model_registry.get("selections")
    if not isinstance(selections, list):
        return pins

    for idx, entry in enumerate(selections):
        if not isinstance(entry, dict):
            continue
        provider = _normalize_provider(str(entry.get("provider") or ""))
        if provider not in SUPPORTED_PROVIDERS:
            continue
        model_id = entry.get("model_id")
        if isinstance(model_id, str) and model_id.strip():
            pins.append(
                PinnedModel(
                    file=file_label,
                    path=f"selections[{idx}].model_id",
                    provider=provider,
                    model_id=model_id.strip(),
                    kind="selection",
                    profile=str(entry.get("profile") or "") or None,
                    pathway="api",
                )
            )
    return pins


def _provider_of_id(model_id: str, pathway: str) -> str:
    """The catalog a literal id is checked against; `gemini-cli` (agy) has none here."""
    if model_id.startswith("gpt-"):
        return "openai"
    if model_id.startswith("claude-"):
        return "anthropic"
    return "google" if pathway == "api" else "gemini-cli"


def collect_json_config_pins(
    payload: Any, file_label: str, pathway: str, path: str = ""
) -> list[PinnedModel]:
    """Every object carrying `provider` and `model`/`model_id`, at any depth.

    Pins of providers this tool has no catalog for (muse-api, cursor-cli) are returned too, with
    their raw provider, so the report can count them as unchecked instead of dropping them.
    """
    pins: list[PinnedModel] = []
    if isinstance(payload, dict):
        raw_provider = str(payload.get("provider") or "").strip()
        for field in ("model", "model_id", "fallback_model"):
            model_id = payload.get(field)
            if raw_provider and isinstance(model_id, str) and model_id.strip():
                provider = _normalize_provider(raw_provider) or raw_provider.lower()
                pins.append(
                    PinnedModel(
                        file=file_label,
                        path=f"{path}.{field}".lstrip("."),
                        provider=provider,
                        model_id=model_id.strip(),
                        kind="config_pin",
                        pathway=pathway,
                    )
                )
        for key, value in payload.items():
            pins.extend(collect_json_config_pins(value, file_label, pathway, f"{path}.{key}"))
    elif isinstance(payload, list):
        for idx, value in enumerate(payload):
            pins.extend(collect_json_config_pins(value, file_label, pathway, f"{path}[{idx}]"))
    return pins


# JSON has no comments, so prose sits under these keys: an id there explains a decision and
# selects nothing. Every other string and key naming a model is read as a pin.
JSON_PROSE_KEYS = frozenset(
    {"about", "comment", "description", "note", "notes", "purpose", "reason", "why"}
)


def collect_json_literal_pins(
    payload: Any, file_label: str, pathway: str, checked_paths: set[str], path: str = ""
) -> list[PinnedModel]:
    """Model ids in JSON keys and strings that `collect_json_config_pins` did not return.

    `checked_paths` holds the paths it did return: those keep the provider the file names, which
    may be one with no catalog here. A string carrying NOT_A_PIN_MARKER is skipped, and so is a
    key whose value is such a string.
    """
    pins: list[PinnedModel] = []

    def add(text: str, where: str) -> None:
        for model_id in dict.fromkeys(MODEL_ID_IN_TEXT_RE.findall(text)):
            pins.append(
                PinnedModel(
                    file=file_label,
                    path=where.lstrip("."),
                    provider=_provider_of_id(model_id, pathway),
                    model_id=model_id,
                    kind="literal_pin",
                    pathway=pathway,
                )
            )

    if isinstance(payload, dict):
        for key, value in payload.items():
            lines = value if isinstance(value, list) else [value]
            if key.lower() in JSON_PROSE_KEYS and all(isinstance(line, str) for line in lines):
                continue
            child = f"{path}.{key}"
            if not (isinstance(value, str) and NOT_A_PIN_MARKER in value):
                add(key, child)
            pins.extend(collect_json_literal_pins(value, file_label, pathway, checked_paths, child))
    elif isinstance(payload, list):
        for idx, value in enumerate(payload):
            pins.extend(
                collect_json_literal_pins(
                    value, file_label, pathway, checked_paths, f"{path}[{idx}]"
                )
            )
    elif (
        isinstance(payload, str)
        and NOT_A_PIN_MARKER not in payload
        and path.lstrip(".") not in checked_paths
    ):
        add(payload, path)
    return pins


def _code_part(line: str, suffix: str) -> str:
    """The line without its comment, so prose in comments is not read as a pin."""
    if suffix in {".js", ".mjs", ".cjs", ".ts"}:
        stripped = line.lstrip()
        if stripped.startswith(("//", "*", "/*")):
            return ""
        return line.split(" //", 1)[0]
    return _strip_yaml_comment(line)


def collect_text_pins(text: str, file_label: str, pathway: str) -> list[PinnedModel]:
    """Model ids written in a workflow or script, one pin per id per line."""
    pins: list[PinnedModel] = []
    suffix = Path(file_label).suffix
    for line_no, line in enumerate(text.splitlines(), start=1):
        if NOT_A_PIN_MARKER in line:
            continue
        seen: set[str] = set()
        for match in MODEL_ID_IN_TEXT_RE.finditer(_code_part(line, suffix)):
            model_id = match.group(1)
            if model_id in seen:
                continue
            seen.add(model_id)
            pins.append(
                PinnedModel(
                    file=file_label,
                    path=f"L{line_no}",
                    provider=_provider_of_id(model_id, pathway),
                    model_id=model_id,
                    kind="literal_pin",
                    pathway=pathway,
                )
            )
    return pins


def collect_source_pins(root: Path) -> tuple[list[PinnedModel], list[str]]:
    """Pins from JSON_PIN_SOURCES and TEXT_PIN_SOURCES under `root`, plus missing sources.

    A declared source that no longer exists is returned, not skipped: a renamed file would
    otherwise take its pins out of the check without a word.
    """
    pins: list[PinnedModel] = []
    missing: list[str] = []
    for rel, pathway in JSON_PIN_SOURCES.items():
        path = root / rel
        if not path.is_file():
            missing.append(rel)
            continue
        pins.extend(collect_json_config_pins(_load_json_object(path), rel, pathway))
    for rel, pathway in TEXT_PIN_SOURCES.items():
        path = root / rel
        if not path.is_file():
            missing.append(rel)
            continue
        pins.extend(collect_text_pins(path.read_text(encoding="utf-8"), rel, pathway))
    return pins, missing


SCAN_SUFFIXES = frozenset({".json", ".yml", ".yaml", ".py", ".js", ".toml"})
SCAN_SKIP_PARTS = frozenset({"tests", "__tests__", "node_modules", "fixtures", "__pycache__"})
# Fleet repositories also hold TypeScript apps, virtualenvs and build output.
FLEET_SCAN_SUFFIXES = SCAN_SUFFIXES | {".mjs", ".cjs", ".ts", ".tsx"}
FLEET_SCAN_SKIP_PARTS = SCAN_SKIP_PARTS | {
    ".git",
    ".venv",
    "venv",
    "dist",
    "build",
    "site-packages",
}
FLEET_SKIP_NAME_SUFFIXES = (".test.ts", ".test.tsx", ".test.js", ".spec.ts", ".spec.tsx")


def files_naming_models(
    root: Path,
    roots: tuple[str, ...],
    *,
    suffixes: frozenset[str] = SCAN_SUFFIXES,
    skip_parts: frozenset[str] = SCAN_SKIP_PARTS,
    skip_name_suffixes: tuple[str, ...] = (),
) -> set[str]:
    """Repo-relative files under `roots` with a model id outside comments (tests excluded)."""
    found: set[str] = set()
    for top in roots:
        base = root / top
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            rel = path.relative_to(root).as_posix()
            parts = set(rel.split("/"))
            if (
                not path.is_file()
                or path.suffix not in suffixes
                or parts & skip_parts
                or path.name.startswith("test_")
                or (skip_name_suffixes and path.name.endswith(skip_name_suffixes))
            ):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if path.suffix == ".json":
                if MODEL_ID_IN_TEXT_RE.search(text):
                    found.add(rel)
                continue
            if collect_text_pins(text, rel, "cli"):
                found.add(rel)
    return found


# Sections of .github/sync-manifest.yml that name no file Workflows writes into a consumer.
_MANIFEST_NON_SYNC_SECTIONS = frozenset({"version", "removals", "excluded"})


def manifest_synced_paths(manifest: dict[str, Any], repo: str) -> tuple[set[str], tuple[str, ...]]:
    """Files and directory prefixes Workflows overwrites in `repo` on every sync.

    Their pins are checked at the source in this repository. A `create_only` entry is the
    consumer's own after the first sync (Workflows never updates it again), so it is not
    returned unless `repo` is in the entry's `overwrite_repos`.
    """
    files: set[str] = set()
    prefixes: list[str] = []
    for section, entries in manifest.items():
        if section in _MANIFEST_NON_SYNC_SECTIONS or not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            path = str(entry.get("target") or entry.get("source") or "").strip()
            if not path:
                continue
            include = entry.get("include_repos") or []
            if include and repo not in include:
                continue
            skipped = {
                item.get("repo") if isinstance(item, dict) else item
                for item in entry.get("skip_repos") or []
            }
            if repo in skipped:
                continue
            if entry.get("sync_mode") == "create_only" and repo not in (
                entry.get("overwrite_repos") or []
            ):
                continue
            if entry.get("is_directory"):
                prefixes.append(path.rstrip("/") + "/")
            else:
                files.add(path)
    return files, tuple(sorted(prefixes))


def load_fleet_config(path: Path) -> dict[str, Any]:
    """Read config/fleet_model_pins.json and check its shape (ValueError on a bad entry)."""
    config = _load_json_object(path)
    if config.get("schema") != FLEET_SCHEMA:
        raise ValueError(f"{path}: schema must be {FLEET_SCHEMA!r}")
    repos = config.get("repos")
    if not isinstance(repos, dict) or not repos:
        raise ValueError(f"{path}: `repos` must be a non-empty object")
    for repo, entry in repos.items():
        if "/" not in repo or not isinstance(entry, dict):
            raise ValueError(f"{path}: {repo!r} must be owner/name with an object entry")
        for field in ("pin_sources", "not_pin_sources", "not_pin_prefixes"):
            if not isinstance(entry.get(field, {}), dict):
                raise ValueError(f"{path}: {repo}.{field} must be an object")
        for rel, pathway in (entry.get("pin_sources") or {}).items():
            if pathway not in PATHWAYS:
                raise ValueError(f"{path}: {repo}.pin_sources[{rel!r}] must be one of {PATHWAYS}")
        for field in ("not_pin_sources", "not_pin_prefixes"):
            for rel, reason in (entry.get(field) or {}).items():
                if not str(reason).strip():
                    raise ValueError(f"{path}: {repo}.{field}[{rel!r}] needs a reason")
        overlap = set(entry.get("pin_sources") or {}) & set(entry.get("not_pin_sources") or {})
        if overlap:
            raise ValueError(f"{path}: {repo} declares {sorted(overlap)} as pin and not-pin")
    return config


def collect_fleet_pins(
    repo_dir: Path, pin_sources: dict[str, str]
) -> tuple[list[PinnedModel], list[str]]:
    """Pins in one fleet repository's declared sources, plus the declared sources it lacks."""
    pins: list[PinnedModel] = []
    missing: list[str] = []
    for rel, pathway in sorted(pin_sources.items()):
        path = repo_dir / rel
        if not path.is_file():
            missing.append(rel)
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if path.suffix == ".json":
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                pass  # Not parseable: read it as text below rather than reporting no pins.
            else:
                found = collect_json_config_pins(payload, rel, pathway)
                checked = {pin.path for pin in found}
                pins.extend(found)
                pins.extend(collect_json_literal_pins(payload, rel, pathway, checked))
                continue
        pins.extend(collect_text_pins(text, rel, pathway))
    return pins, missing


def evaluate_fleet(
    fleet_root: Path,
    fleet_config: dict[str, Any],
    manifest: dict[str, Any],
    model_registry: dict[str, Any],
    catalog_discovery: dict[str, Any] | None,
    *,
    catalog_source: str = "catalog_baselines",
) -> dict[str, Any]:
    """Check each fleet repository's own pins; `fleet_root/<name>` holds a checkout of each.

    Three things put the Workflows issue's declaration tasks in front of an agent here: a repo
    not read this run, a declared source the repo no longer has, and a file that names a model
    but is neither declared nor synced from Workflows. Unknown is never counted as current.
    """
    repos: dict[str, Any] = {}
    gaps: list[dict[str, str]] = []
    for repo, entry in sorted(fleet_config["repos"].items()):
        repo_dir = fleet_root / repo.split("/", 1)[1]
        if not repo_dir.is_dir():
            repos[repo] = {"read": False, "stale_count": 0, "stale": []}
            gaps.append({"repo": repo, "kind": "not_read", "path": ""})
            continue
        pin_sources = entry.get("pin_sources") or {}
        pins, missing = collect_fleet_pins(repo_dir, pin_sources)
        synced_files, synced_prefixes = manifest_synced_paths(manifest, repo)
        declared = set(pin_sources) | set(entry.get("not_pin_sources") or {})
        skip_prefixes = synced_prefixes + tuple(entry.get("not_pin_prefixes") or {})
        found = files_naming_models(
            repo_dir,
            (".",),
            suffixes=FLEET_SCAN_SUFFIXES,
            skip_parts=FLEET_SCAN_SKIP_PARTS,
            skip_name_suffixes=FLEET_SKIP_NAME_SUFFIXES,
        )
        unclassified = sorted(
            rel
            for rel in (item.removeprefix("./") for item in found)
            if rel not in declared and rel not in synced_files and not rel.startswith(skip_prefixes)
        )
        report = evaluate_pins(
            pins, model_registry, catalog_discovery, catalog_source=catalog_source
        )
        report.update(read=True, missing_sources=missing, unclassified=unclassified)
        repos[repo] = report
        gaps.extend({"repo": repo, "kind": "missing_source", "path": rel} for rel in missing)
        gaps.extend({"repo": repo, "kind": "unclassified", "path": rel} for rel in unclassified)

    read = [repo for repo, report in repos.items() if report["read"]]
    stale = sum(int(report["stale_count"]) for report in repos.values())
    pins_checked = sum(int(report.get("pins_checked") or 0) for report in repos.values())
    summary = (
        f"fleet: {stale} stale of {pins_checked} pins in {len(read)} of {len(repos)} repos read; "
        f"{len(gaps)} declaration gaps"
    )
    return {
        "summary": summary,
        "stale_count": stale,
        "pins_checked": pins_checked,
        "repos_read": read,
        "repos_not_read": [repo for repo in repos if repo not in read],
        "declaration_gaps": gaps,
        "repos": repos,
    }


def load_observed_catalog(
    model_registry: dict[str, Any],
    catalog_discovery: dict[str, Any] | None = None,
) -> dict[str, set[str]]:
    """Build observed catalog model ids per provider.

    When `catalog_discovery` is provided:
      - If a provider entry explicitly supplies `model_ids`, that list replaces the baseline
        (with any `added_candidates` added and `removed_from_catalog` removed).
      - Otherwise (standard `workflows-model-catalog-discovery/v1` output from
        `tools/discover_model_catalog.py`), start from `model_registry.catalog_baselines` and
        apply `added_candidates` and `removed_from_catalog`.
    When `catalog_discovery` is None, fall back to `model_registry.catalog_baselines`.
    """
    observed: dict[str, set[str]] = {provider: set() for provider in SUPPORTED_PROVIDERS}

    baselines = model_registry.get("catalog_baselines")
    if isinstance(baselines, dict):
        for raw_provider, entry in baselines.items():
            provider = _normalize_provider(str(raw_provider))
            if provider not in SUPPORTED_PROVIDERS or not isinstance(entry, dict):
                continue
            model_ids = entry.get("model_ids")
            if isinstance(model_ids, list):
                observed[provider].update(str(m).strip() for m in model_ids if str(m).strip())

    if catalog_discovery is None:
        return observed

    providers_list = catalog_discovery.get("providers")
    if isinstance(providers_list, list):
        for entry in providers_list:
            if not isinstance(entry, dict):
                continue
            provider = _normalize_provider(str(entry.get("provider") or ""))
            if provider not in SUPPORTED_PROVIDERS:
                continue
            if isinstance(entry.get("model_ids"), list):
                current = {str(m).strip() for m in entry["model_ids"] if str(m).strip()}
            else:
                current = set(observed[provider])
            added = entry.get("added_candidates")
            if isinstance(added, list):
                current.update(str(m).strip() for m in added if str(m).strip())
            removed = entry.get("removed_from_catalog")
            if isinstance(removed, list):
                current.difference_update(str(m).strip() for m in removed if str(m).strip())
            observed[provider] = current
    elif isinstance(catalog_discovery.get("catalog_baselines"), dict):
        for raw_provider, entry in catalog_discovery["catalog_baselines"].items():
            provider = _normalize_provider(str(raw_provider))
            if provider not in SUPPORTED_PROVIDERS or not isinstance(entry, dict):
                continue
            if isinstance(entry.get("model_ids"), list):
                observed[provider] = {str(m).strip() for m in entry["model_ids"] if str(m).strip()}

    return observed


def find_newer_same_family(
    provider: str,
    model_id: str,
    catalog_ids: set[str],
) -> str | None:
    """Return the highest-version catalog id in the exact same family, or None."""
    current = parse_model_id(provider, model_id)
    if current is None:
        return None

    candidates: list[ParsedModelId] = []
    for candidate_id in catalog_ids:
        parsed = parse_model_id(provider, candidate_id)
        if parsed is None:
            continue
        if parsed.family != current.family:
            continue
        if parsed.version > current.version:
            candidates.append(parsed)

    if not candidates:
        return None

    highest_version = max(item.version for item in candidates)
    top = [item for item in candidates if item.version == highest_version]
    # Prefer the undated canonical alias over a dated snapshot; otherwise latest date.
    best = max(top, key=lambda item: (not item.has_date, item.date or "", item.model_id))
    return best.model_id


def index_model_rows(model_registry: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    models = model_registry.get("models")
    if not isinstance(models, list):
        return rows
    for row in models:
        if not isinstance(row, dict):
            continue
        provider = _normalize_provider(str(row.get("provider") or ""))
        model_id = str(row.get("model_id") or "").strip()
        if provider in SUPPORTED_PROVIDERS and model_id:
            rows[(provider, model_id)] = row
    return rows


def fresh_catalogs(catalog_discovery: dict[str, Any] | None) -> dict[str, set[str]]:
    """Provider API catalogs read THIS run (discovery entries that carry `model_ids`)."""
    fresh: dict[str, set[str]] = {}
    for entry in (catalog_discovery or {}).get("providers") or []:
        if not isinstance(entry, dict):
            continue
        provider = _normalize_provider(str(entry.get("provider") or ""))
        ids = entry.get("model_ids")
        if (
            provider in SUPPORTED_PROVIDERS
            and isinstance(ids, list)
            and entry.get("status") in {"current", "drift", "first_observation"}
        ):
            fresh[provider] = {str(m).strip() for m in ids if str(m).strip()}
    return fresh


def _openai_alias_base(model_id: str) -> str | None:
    """OpenAI id with any recognized snapshot date suffix removed."""
    parsed = parse_model_id("openai", model_id)
    if parsed is None:
        return None
    slug = model_id.strip()
    if parsed.date:
        suffix = f"-{parsed.date}"
        if slug.endswith(suffix):
            return slug[: -len(suffix)]
    return slug


def is_listed(provider: str, model_id: str, catalog_ids: set[str]) -> bool:
    """True when the catalog serves this id, directly or (for an undated alias) as a dated snapshot.

    A pin to one dated snapshot needs that exact snapshot: another snapshot of the same version
    does not make the pinned one callable.

    OpenAI availability matches exact ids or the same literal alias base after stripping a
    catalog snapshot date; it does not use the family grouping from `find_newer_same_family`.
    """
    if model_id in catalog_ids:
        return True
    parsed = parse_model_id(provider, model_id)
    if parsed is None or parsed.has_date:
        return False
    if provider == "openai":
        pin_base = _openai_alias_base(model_id)
        if pin_base is None:
            return False
        return any(_openai_alias_base(candidate) == pin_base for candidate in catalog_ids)
    for candidate in catalog_ids:
        other = parse_model_id(provider, candidate)
        if other and (other.family, other.version) == (parsed.family, parsed.version):
            return True
    return False


UNCHECKED_REASONS = {
    "gemini-cli": "agy id; stranske/Orchestrator checks it against agy's advertised models",
}


def evaluate_pins(
    pins: list[PinnedModel],
    model_registry: dict[str, Any],
    catalog_discovery: dict[str, Any] | None = None,
    *,
    catalog_source: str = "catalog_baselines",
) -> dict[str, Any]:
    observed = load_observed_catalog(model_registry, catalog_discovery)
    fresh = fresh_catalogs(catalog_discovery)
    model_rows = index_model_rows(model_registry)
    selected = {
        (pin.provider, pin.model_id)
        for pin in collect_selection_pins(model_registry, "selections")
        if pin.profile == "verifier-balanced" and pin.provider == "openai"
    }

    evaluated: list[dict[str, Any]] = []
    stale_items: list[dict[str, Any]] = []
    unchecked: list[dict[str, Any]] = []
    not_read: set[str] = set()

    for pin in pins:
        if pin.provider not in SUPPORTED_PROVIDERS:
            unchecked.append(
                {
                    "location": pin.location,
                    "provider": pin.provider,
                    "model_id": pin.model_id,
                    "pathway": pin.pathway,
                    "reason": UNCHECKED_REASONS.get(
                        pin.provider, "no catalog check for this provider here"
                    ),
                }
            )
            continue
        row = model_rows.get((pin.provider, pin.model_id), {})
        retires_at = str(row.get("retires_at") or "").strip()
        upgrade_model = str(row.get("upgrade_model") or "").strip()

        record: dict[str, Any] = {
            "file": pin.file,
            "path": pin.path,
            "location": pin.location,
            "provider": pin.provider,
            "kind": pin.kind,
            "pathway": pin.pathway,
            "model_id": pin.model_id,
            "stale": False,
            "reason": None,
            "successor": None,
        }
        if pin.profile:
            record["profile"] = pin.profile
        if pin.file in SELECTION_FOLLOWER_SOURCES and (pin.provider, pin.model_id) in selected:
            record["follows_selection"] = True
            evaluated.append(record)
            continue
        newer = find_newer_same_family(
            pin.provider, pin.model_id, observed.get(pin.provider, set())
        )

        if retires_at:
            record["stale"] = True
            record["reason"] = "retiring"
            record["retires_at"] = retires_at
            record["successor"] = upgrade_model or newer
        elif (
            pin.pathway == "api"
            and pin.provider in fresh
            and not is_listed(pin.provider, pin.model_id, fresh[pin.provider])
        ):
            # The API key can no longer call it. CLI pins are never judged here: their catalogs
            # are not the API catalog.
            record["stale"] = True
            record["reason"] = "missing_from_catalog"
            record["successor"] = upgrade_model or newer
        elif newer is not None:
            record["stale"] = True
            record["reason"] = "newer_version"
            record["successor"] = newer
        if pin.pathway == "api" and pin.provider not in fresh:
            record["catalog"] = "not read this run"
            not_read.add(pin.provider)
        if record["stale"]:
            stale_items.append(record)
        evaluated.append(record)

    by_pathway = {
        pathway: sum(1 for item in evaluated if item["pathway"] == pathway) for pathway in PATHWAYS
    }
    summary = (
        f"pinned models: {len(stale_items)} stale of {len(evaluated)} pins "
        f"({by_pathway['api']} api, {by_pathway['cli']} cli); {len(unchecked)} unchecked"
    )
    if not_read:
        summary += f"; api catalog not read this run: {', '.join(sorted(not_read))}"
    return {
        "schema": SCHEMA,
        "summary": summary,
        "pins_checked": len(evaluated),
        "stale_count": len(stale_items),
        "pins_by_pathway": by_pathway,
        "api_catalogs_read": sorted(fresh),
        "api_catalogs_not_read": sorted(not_read),
        "unchecked_count": len(unchecked),
        "catalog_source": catalog_source,
        "pins": evaluated,
        "stale": stale_items,
        "unchecked": unchecked,
    }


def render_issue_body(report: dict[str, Any]) -> str:
    """Render an AGENT_ISSUE_FORMAT markdown issue body for stale pinned models."""
    stale_items: list[dict[str, Any]] = list(report.get("stale") or [])
    declaration_tasks = render_declaration_tasks(report.get("fleet") or {})
    pins_checked = int(report.get("pins_checked") or 0)
    stale_count = int(report.get("stale_count") or len(stale_items))
    summary = str(
        report.get("summary") or f"pinned models: {stale_count} stale of {pins_checked} pins"
    )

    touched_files = sorted({str(item["file"]) for item in stale_items})
    if declaration_tasks:
        touched_files.append("config/fleet_model_pins.json")
    scope_files = touched_files or [
        ".github/agents/model-table.json",
        ".github/agents/registry.yml",
        "config/model_registry.json",
        *JSON_PIN_SOURCES,
        *TEXT_PIN_SOURCES,
    ]

    lines: list[str] = [
        "## Why",
        "",
        (
            "Maint 77 ran `tools/check_model_pins.py` and detected pinned OpenAI, Anthropic or "
            "Gemini API models, on CLI and API pathways, that are retiring, no longer served "
            f"by their provider's API, or behind the current catalog version (`{summary}`). "
            "Owner decision 2026-12-06 (stranske/Workflows#5356): every model moves to its "
            "current version, repo-wide."
        ),
        "",
        "## Scope",
        "",
        "Update or evaluate the stale pins reported in:",
    ]
    for path_str in scope_files:
        lines.append(f"- `{path_str}`")

    lines.extend(
        [
            "",
            "## Non-Goals",
            "",
            (
                "- Auto-selecting verifier judges: `selections` in `config/model_registry.json` "
                "remain evidence-gated under `docs/MODEL_SELECTION_POLICY.md`."
            ),
            (
                "- Changing agy (Gemini CLI), Muse, Mistral or Cursor model ids, which have no "
                "catalog check here (stranske/Orchestrator checks agy ids), `lifecycle: trial` "
                "profiles, or the files `NOT_PIN_SOURCES` in `tools/check_model_pins.py` names."
            ),
            "",
            "## Tasks",
            "",
        ]
    )

    if stale_items:
        for item in stale_items:
            location = str(item["location"])
            model_id = str(item["model_id"])
            successor = item.get("successor")
            reason = str(item["reason"])
            retires_at = item.get("retires_at")
            reason_detail = (
                f"reason: `{reason}`, retires_at: `{retires_at}`"
                if reason == "retiring" and retires_at
                else f"reason: `{reason}`"
            )
            reason_detail += f", {item.get('pathway', 'cli')} pathway"
            if item.get("kind") == "selection":
                target_phrase = f"`{successor}`" if successor else "a replacement candidate"
                lines.append(
                    f"- [ ] Run the verifier corpus trial under `docs/MODEL_SELECTION_POLICY.md` "
                    f"for {location} (`{model_id}` -> {target_phrase}, {reason_detail}); "
                    f"do not edit the selection without trial evidence."
                )
            elif successor:
                lines.append(
                    f"- [ ] Update {location} from `{model_id}` to `{successor}` "
                    f"({reason_detail})."
                )
            elif reason == "missing_from_catalog":
                lines.append(
                    f"- [ ] Replace `{model_id}` at {location}: the {item['provider']} API no "
                    f"longer lists it ({reason_detail}). Use the model "
                    "`.github/agents/model-table.json` gives the same role, or the provider's "
                    "current model of that tier."
                )
            else:
                lines.append(
                    f"- [ ] Replace retiring model `{model_id}` at {location} ({reason_detail})."
                )
    elif not declaration_tasks:
        lines.append(
            "- [ ] No stale pins detected; confirm `tools/check_model_pins.py` reports `0 stale`."
        )
    lines.extend(declaration_tasks)

    lines.extend(
        [
            "",
            "## Acceptance Criteria",
            "",
            (
                "- [ ] Verify `python3 tools/check_model_pins.py` exits 0 and prints "
                "`pinned models: 0 stale of <N> pins`."
            ),
            (
                "- [ ] Verify `python3 scripts/check_model_tables.py --skip-orchestrator` "
                "exits 0 and prints `0 mismatches`."
            ),
            *(
                [
                    "- [ ] Verify `python3 -m pytest tests/tools/test_check_model_pins.py` passes "
                    "with the updated `config/fleet_model_pins.json`."
                ]
                if declaration_tasks
                else []
            ),
            "",
            "## Implementation Notes",
            "",
            (
                "- Worker pins follow the current catalog version; check `scripts/agent_model_table.py` "
                "when updating `fallback`, because it clears `fallback_model` whenever the resolved "
                "fallback equals a tier's primary model. Use only fallback fields that "
                "`scripts/agent_model_table.py` resolves (such as `fallback` or `surface_fallbacks`), "
                "or choose a distinct same-provider fallback so every tier keeps a working fallback."
            ),
            (
                "- Keep `.github/agents/registry.yml` active `execution_profiles` and "
                "`subscription_analysis` aligned with `.github/agents/model-table.json` "
                "(validated by `scripts/check_model_tables.py`)."
            ),
            "",
        ]
    )
    return "\n".join(lines)


FLEET_ISSUE_MARKER = "<!-- maint-77:fleet-pinned-models -->"


def _stale_task(item: dict[str, Any]) -> str:
    location = str(item["location"])
    model_id = str(item["model_id"])
    successor = item.get("successor")
    reason = str(item["reason"])
    detail = f"reason: `{reason}`"
    if reason == "retiring" and item.get("retires_at"):
        detail += f", retires_at: `{item['retires_at']}`"
    detail += f", {item.get('pathway', 'cli')} pathway"
    if successor:
        return f"- [ ] Update `{location}` from `{model_id}` to `{successor}` ({detail})."
    return (
        f"- [ ] Replace `{model_id}` at `{location}` with the {item['provider']} model that "
        f"serves the same role today ({detail})."
    )


def render_fleet_issue_body(repo: str, report: dict[str, Any], entry: dict[str, Any]) -> str:
    """AGENT_ISSUE_FORMAT body for one fleet repository's stale pins (repo-relative paths)."""
    stale_items: list[dict[str, Any]] = list(report.get("stale") or [])
    files = sorted({str(item["file"]) for item in stale_items})
    old_ids: dict[str, set[str]] = {}
    for item in stale_items:
        old_ids.setdefault(str(item["model_id"]), set()).add(str(item["file"]))
    listing_files = sorted(entry.get("not_pin_sources") or {})
    lines = [
        FLEET_ISSUE_MARKER,
        "## Why",
        "",
        (
            "stranske/Workflows Maint 77 read this repository's own model pins "
            "(`tools/check_model_pins.py` with `config/fleet_model_pins.json` in stranske/Workflows) "
            "and found models that are retiring, no longer served by their provider's API, or "
            f"behind the current catalog version (`{report.get('summary', '')}`). Owner decision "
            "2026-12-06 (stranske/Workflows#5356): every model moves to its current version."
        ),
        "",
        "## Scope",
        "",
        "Update the stale pins in:",
        *(f"- `{rel}`" for rel in files),
        "",
        "## Non-Goals",
        "",
        (
            "- Files stranske/Workflows syncs into this repository on every sync: they are "
            "checked and updated at their source there."
        ),
        "- Changing which provider a feature uses, or its prompts.",
        "",
        "## Tasks",
        "",
        *(_stale_task(item) for item in stale_items),
        "",
        "## Acceptance Criteria",
        "",
        *(
            f"- [ ] Verify `grep -nF '{model_id}' {' '.join(sorted(paths))}` prints no line "
            "that lacks the marker `model-pin: not-a-pin`."
            for model_id, paths in sorted(old_ids.items())
        ),
        "- [ ] Verify the pull request's `Gate` check passes.",
        "",
        "## Implementation Notes",
        "",
        (
            "- A line that names a model without choosing one (a docstring example, a help "
            "text) may keep the old id if it carries the comment `model-pin: not-a-pin`."
        ),
    ]
    if listing_files:
        lines.append(
            "- These files list models without choosing one (price tables, capability lists); "
            "add the new id where a moved pin needs an entry: "
            + ", ".join(f"`{rel}`" for rel in listing_files)
            + "."
        )
    lines.append(
        "- Maint 77 rewrites this issue each week and closes it when this repository reports "
        "`0 stale`."
    )
    lines.append("")
    return "\n".join(lines)


def _corpus_trial_ref() -> str:
    """Best-effort ref for Maint 89 corpus dispatch hints (PR branch or current branch)."""
    head = (os.environ.get("GITHUB_HEAD_REF") or "").strip()
    if head:
        return head
    ref_name = (os.environ.get("GITHUB_REF_NAME") or "").strip()
    if ref_name:
        return ref_name
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return "<branch-or-tag>"
    ref = (proc.stdout or "").strip()
    if not ref or ref == "HEAD":
        return ref_name or "<branch-or-tag>"
    return ref


def selection_corpus_operator_hints(stale_items: list[dict[str, Any]]) -> list[str]:
    """Lines for stdout when a registry selection pin needs a verifier corpus trial first."""
    selection_items = [
        item for item in stale_items if item.get("kind") == "selection" and item.get("successor")
    ]
    if not selection_items:
        return []
    ref = _corpus_trial_ref()
    lines: list[str] = []
    for item in selection_items:
        successor = item.get("successor")
        provider = str(item.get("provider") or "").strip().lower() or "anthropic"
        candidates = f"{provider}:{successor}"
        location = item.get("location", "selection")
        lines.extend(
            [
                "",
                f"OPERATOR: verifier corpus trial required before updating {location}.",
                "  Check dispatch vs session-adjudication progress:",
                f"    python3 tools/verifier_corpus_trial_status.py --ref {ref} "
                f"--candidate {candidates}",
                "  Dispatch and session-adjudication runbook:",
                f"    python3 tools/dispatch_verifier_corpus_trial.py --ref {ref} "
                f"--candidates {candidates} --print-runbook",
            ]
        )
    return lines


def render_declaration_tasks(fleet: dict[str, Any]) -> list[str]:
    """Workflows-issue tasks for fleet files and repos the declaration does not account for."""
    tasks: list[str] = []
    for gap in fleet.get("declaration_gaps") or []:
        repo, kind, rel = gap["repo"], gap["kind"], gap["path"]
        if kind == "not_read":
            tasks.append(
                f"- [ ] {repo} was not read this run: confirm its name in "
                "`config/fleet_model_pins.json` and that Maint 77 can clone it."
            )
        elif kind == "missing_source":
            tasks.append(
                f"- [ ] {repo} no longer has declared pin source `{rel}`: update its entry in "
                "`config/fleet_model_pins.json` to the file that now holds those pins."
            )
        else:
            tasks.append(
                f"- [ ] {repo} file `{rel}` names a model but is not declared: add it to that "
                "repository's `pin_sources` or, with a reason, `not_pin_sources` in "
                "`config/fleet_model_pins.json`."
            )
    return tasks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check pinned OpenAI, Anthropic and Gemini API model ids, on CLI and API "
        "pathways, against catalog versions and retirements."
    )
    parser.add_argument(
        "--catalog-discovery",
        type=Path,
        default=None,
        help="Path to catalog-discovery.json from tools/discover_model_catalog.py.",
    )
    parser.add_argument(
        "--table",
        type=Path,
        default=DEFAULT_TABLE_PATH,
        help="Path to .github/agents/model-table.json.",
    )
    parser.add_argument(
        "--registry",
        type=Path,
        default=DEFAULT_REGISTRY_PATH,
        help="Path to .github/agents/registry.yml.",
    )
    parser.add_argument(
        "--model-registry",
        type=Path,
        default=DEFAULT_MODEL_REGISTRY_PATH,
        help="Path to config/model_registry.json.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Write structured JSON report to this path.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print structured JSON report to stdout instead of text lines.",
    )
    parser.add_argument(
        "--issue-body",
        type=Path,
        default=None,
        help="Write an AGENT_ISSUE_FORMAT markdown issue body to this path.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=_REPO_ROOT,
        help="Repository root for JSON_PIN_SOURCES and TEXT_PIN_SOURCES.",
    )
    parser.add_argument(
        "--fleet-root",
        type=Path,
        default=None,
        help="Directory with a checkout of each fleet repository, named by repository name. "
        "Checks the pins config/fleet_model_pins.json declares there (needs PyYAML).",
    )
    parser.add_argument(
        "--fleet-config",
        type=Path,
        default=DEFAULT_FLEET_CONFIG_PATH,
        help="Path to config/fleet_model_pins.json.",
    )
    parser.add_argument(
        "--sync-manifest",
        type=Path,
        default=DEFAULT_SYNC_MANIFEST_PATH,
        help="Path to .github/sync-manifest.yml (files synced from Workflows are checked here).",
    )
    parser.add_argument(
        "--fleet-issue-dir",
        type=Path,
        default=None,
        help="Write one issue body per fleet repository with stale pins (<owner>__<name>.md).",
    )
    args = parser.parse_args(argv)

    try:
        table = _load_json_object(args.table)
        registry = parse_simple_yaml(args.registry.read_text(encoding="utf-8"))
        model_registry = _load_json_object(args.model_registry)
        catalog_discovery = (
            _load_json_object(args.catalog_discovery)
            if args.catalog_discovery is not None
            else None
        )
        source_pins, missing_sources = collect_source_pins(args.root)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2

    pins = (
        collect_table_pins(table, _display_path(args.table))
        + collect_registry_pins(registry, _display_path(args.registry))
        + collect_selection_pins(model_registry, _display_path(args.model_registry))
        + source_pins
    )
    catalog_source = (
        _display_path(args.catalog_discovery)
        if args.catalog_discovery is not None
        else "catalog_baselines"
    )
    report = evaluate_pins(
        pins,
        model_registry,
        catalog_discovery,
        catalog_source=catalog_source,
    )
    report["missing_sources"] = missing_sources

    fleet_config: dict[str, Any] | None = None
    if args.fleet_root is not None:
        try:
            import yaml  # Only fleet mode reads the sync manifest.

            fleet_config = load_fleet_config(args.fleet_config)
            manifest = yaml.safe_load(args.sync_manifest.read_text(encoding="utf-8")) or {}
        except (ImportError, OSError, ValueError) as exc:
            print(f"config error: {exc}", file=sys.stderr)
            return 2
        report["fleet"] = evaluate_fleet(
            args.fleet_root,
            fleet_config,
            manifest,
            model_registry,
            catalog_discovery,
            catalog_source=catalog_source,
        )
    fleet_report = report.get("fleet") or {}
    # The Workflows issue carries this repository's stale pins and the fleet declaration gaps.
    report["issue_items"] = report["stale_count"] + len(fleet_report.get("declaration_gaps") or [])

    rendered_json = json.dumps(report, indent=2) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered_json, encoding="utf-8")

    if args.issue_body is not None:
        args.issue_body.parent.mkdir(parents=True, exist_ok=True)
        args.issue_body.write_text(render_issue_body(report), encoding="utf-8")

    if args.fleet_issue_dir is not None and fleet_config is not None:
        args.fleet_issue_dir.mkdir(parents=True, exist_ok=True)
        for repo, repo_report in fleet_report["repos"].items():
            if repo_report.get("stale_count"):
                body = render_fleet_issue_body(repo, repo_report, fleet_config["repos"][repo])
                (args.fleet_issue_dir / (repo.replace("/", "__") + ".md")).write_text(
                    body, encoding="utf-8"
                )

    if args.json:
        print(rendered_json, end="")
    else:
        for item in report["stale"]:
            successor = item.get("successor") or "<none>"
            reason = item["reason"]
            if reason == "retiring" and item.get("retires_at"):
                reason_text = f"retiring at {item['retires_at']}"
            else:
                reason_text = str(reason)
            print(
                f"STALE {item['location']} {item['model_id']} -> {successor} "
                f"({reason_text}, {item['pathway']})"
            )
        for rel in report["missing_sources"]:
            print(f"MISSING declared pin source {rel}: its pins are not checked")
        print(report["summary"])
        for line in selection_corpus_operator_hints(report["stale"]):
            print(line)
        if fleet_report:
            for repo, repo_report in fleet_report["repos"].items():
                for item in repo_report.get("stale") or []:
                    print(
                        f"FLEET STALE {repo} {item['location']} {item['model_id']} -> "
                        f"{item.get('successor') or '<none>'} ({item['reason']}, {item['pathway']})"
                    )
            for gap in fleet_report["declaration_gaps"]:
                print(f"FLEET GAP {gap['repo']} {gap['kind']} {gap['path']}".rstrip())
            print(fleet_report["summary"])

    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
