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
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TABLE_PATH = _REPO_ROOT / ".github" / "agents" / "model-table.json"
DEFAULT_REGISTRY_PATH = _REPO_ROOT / ".github" / "agents" / "registry.yml"
DEFAULT_MODEL_REGISTRY_PATH = _REPO_ROOT / "config" / "model_registry.json"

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

# Exact regex from Orchestrator `src/codex_family_update.py`:
# Named versions only. Full trailing suffix is the family, so `-healthcare` is distinct.
OPENAI_MODEL_ID_RE = re.compile(r"gpt-(\d+(?:\.\d+)*)-([a-z][a-z0-9]*(?:-[a-z0-9]+)*)")

# Anthropic model ids: `claude-<family>-<major>[-<minor>][-YYYYMMDD]`.
# The trailing 8-digit date suffix is not part of the version.
ANTHROPIC_MODEL_ID_RE = re.compile(r"claude-([a-z][a-z0-9]*)-(\d+)(?:-(\d{1,7}))?(?:-(\d{8}))?")

# Gemini API ids: `gemini-<version>-<family>` (gemini-4-argon, gemini-3.8-flash). agy ids add an
# effort rung (gemini-4-argon-high) and are a different id space.
GOOGLE_MODEL_ID_RE = re.compile(r"gemini-(\d+(?:\.\d+)*)-([a-z][a-z0-9]*(?:-[a-z0-9]+)*)")

# Any model id of the three providers inside free text (YAML, Python, JavaScript).
MODEL_ID_IN_TEXT_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])("
    r"gpt-\d+(?:\.\d+)*-[a-z][a-z0-9]*(?:-[a-z0-9]+)*"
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
    "scripts/langchain/progress_reviewer.py": "api",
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
    "scripts/model_eval/run_model_eval_api_confirm.py": "an id-prefix guard, not a selection",
    "tools/langchain_client.py": "per-model API quirks keyed on ids, not a selection",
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
            family=match.group(2),
            version=version,
            has_date=False,
            date=None,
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


def files_naming_models(root: Path, roots: tuple[str, ...]) -> set[str]:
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
                or path.suffix not in {".json", ".yml", ".yaml", ".py", ".js", ".toml"}
                or parts & {"tests", "__tests__", "node_modules", "fixtures", "__pycache__"}
                or path.name.startswith("test_")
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


def is_listed(provider: str, model_id: str, catalog_ids: set[str]) -> bool:
    """True when the catalog serves this id, directly or (for an undated alias) as a dated snapshot.

    A pin to one dated snapshot needs that exact snapshot: another snapshot of the same version
    does not make the pinned one callable.
    """
    if model_id in catalog_ids:
        return True
    parsed = parse_model_id(provider, model_id)
    if parsed is None or parsed.has_date:
        return False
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
    pins_checked = int(report.get("pins_checked") or 0)
    stale_count = int(report.get("stale_count") or len(stale_items))
    summary = str(
        report.get("summary") or f"pinned models: {stale_count} stale of {pins_checked} pins"
    )

    touched_files = sorted({str(item["file"]) for item in stale_items})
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
    else:
        lines.append(
            "- [ ] No stale pins detected; confirm `tools/check_model_pins.py` reports `0 stale`."
        )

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

    rendered_json = json.dumps(report, indent=2) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered_json, encoding="utf-8")

    if args.issue_body is not None:
        args.issue_body.parent.mkdir(parents=True, exist_ok=True)
        args.issue_body.write_text(render_issue_body(report), encoding="utf-8")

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

    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
