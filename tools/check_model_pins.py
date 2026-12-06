#!/usr/bin/env python3
"""Deterministic freshness and retirement check for pinned OpenAI/Anthropic models.

Checks pinned model ids across:
  1. `.github/agents/model-table.json` (Codex/OpenAI and Claude/Anthropic worker pins)
  2. `.github/agents/registry.yml` (active `execution_profiles` and `subscription_analysis`)
  3. `config/model_registry.json` (`selections`, plus `models` retirement metadata and
     `catalog_baselines`)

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
SUPPORTED_PROVIDERS = frozenset({"openai", "anthropic"})
AGENT_TO_PROVIDER: dict[str, str] = {
    "codex": "openai",
    "openai": "openai",
    "claude": "anthropic",
    "anthropic": "anthropic",
}

# Exact regex from Orchestrator `src/codex_family_update.py`:
# Named versions only. Full trailing suffix is the family, so `-healthcare` is distinct.
OPENAI_MODEL_ID_RE = re.compile(r"gpt-(\d+(?:\.\d+)*)-([a-z][a-z0-9]*(?:-[a-z0-9]+)*)")

# Anthropic model ids: `claude-<family>-<major>[-<minor>][-YYYYMMDD]`.
# The trailing 8-digit date suffix is not part of the version.
ANTHROPIC_MODEL_ID_RE = re.compile(r"claude-([a-z][a-z0-9]*)-(\d+)(?:-(\d{1,7}))?(?:-(\d{8}))?")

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
    kind: str  # "worker_pin" | "profile_pin" | "selection"
    profile: str | None = None

    @property
    def location(self) -> str:
        return f"{self.file}:{self.path}"


def _normalize_version(parts: tuple[int, ...]) -> tuple[int, ...]:
    trimmed = list(parts)
    while len(trimmed) > 1 and trimmed[-1] == 0:
        trimmed.pop()
    return tuple(trimmed)


def parse_model_id(provider: str, model_id: str) -> ParsedModelId | None:
    """Parse an OpenAI or Anthropic model id into `(family, version)` or return None."""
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
        provider = _normalize_provider(str(agent_name))
        if provider not in SUPPORTED_PROVIDERS or not isinstance(spec, dict):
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
                )
            )
    return pins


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


def validate_upgrade_model(
    provider: str,
    model_id: str,
    upgrade_model: str,
) -> bool:
    """Validate that upgrade_model is same-provider and same-family as model_id."""
    if not upgrade_model:
        return False
    current = parse_model_id(provider, model_id)
    if current is None:
        return False
    proposed = parse_model_id(provider, upgrade_model)
    if proposed is None:
        return False
    return proposed.family == current.family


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


def evaluate_pins(
    pins: list[PinnedModel],
    model_registry: dict[str, Any],
    catalog_discovery: dict[str, Any] | None = None,
    *,
    catalog_source: str = "catalog_baselines",
) -> dict[str, Any]:
    observed = load_observed_catalog(model_registry, catalog_discovery)
    model_rows = index_model_rows(model_registry)

    evaluated: list[dict[str, Any]] = []
    stale_items: list[dict[str, Any]] = []

    for pin in pins:
        row = model_rows.get((pin.provider, pin.model_id), {})
        retires_at = str(row.get("retires_at") or "").strip()
        upgrade_model = str(row.get("upgrade_model") or "").strip()

        record: dict[str, Any] = {
            "file": pin.file,
            "path": pin.path,
            "location": pin.location,
            "provider": pin.provider,
            "kind": pin.kind,
            "model_id": pin.model_id,
            "stale": False,
            "reason": None,
            "successor": None,
        }
        if pin.profile:
            record["profile"] = pin.profile

        if retires_at:
            # Validate upgrade_model: must be same-provider and same-family
            if upgrade_model and validate_upgrade_model(pin.provider, pin.model_id, upgrade_model):
                # Valid explicit metadata: preserve even if target is absent from catalog
                successor = upgrade_model
            else:
                # Invalid metadata (empty, cross-provider, or cross-family): fall back
                successor = find_newer_same_family(
                    pin.provider, pin.model_id, observed.get(pin.provider, set())
                )
            record["stale"] = True
            record["reason"] = "retiring"
            record["retires_at"] = retires_at
            record["successor"] = successor
            stale_items.append(record)
        else:
            newer = find_newer_same_family(
                pin.provider, pin.model_id, observed.get(pin.provider, set())
            )
            if newer is not None:
                record["stale"] = True
                record["reason"] = "newer_version"
                record["successor"] = newer
                stale_items.append(record)

        evaluated.append(record)

    summary = f"pinned models: {len(stale_items)} stale of {len(evaluated)} pins"
    return {
        "schema": SCHEMA,
        "summary": summary,
        "pins_checked": len(evaluated),
        "stale_count": len(stale_items),
        "catalog_source": catalog_source,
        "pins": evaluated,
        "stale": stale_items,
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
    ]

    lines: list[str] = [
        "## Why",
        "",
        (
            "Maint 77 ran `tools/check_model_pins.py` and detected pinned OpenAI/Anthropic "
            f"models that are retiring or behind the current catalog version (`{summary}`)."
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
            "- Changing Gemini, Muse, Mistral, or Cursor model ids, or `lifecycle: trial` profiles.",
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
        description="Check pinned OpenAI/Anthropic model ids against catalog versions and retirements."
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
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2

    pins = (
        collect_table_pins(table, _display_path(args.table))
        + collect_registry_pins(registry, _display_path(args.registry))
        + collect_selection_pins(model_registry, _display_path(args.model_registry))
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
            print(f"STALE {item['location']} {item['model_id']} -> {successor} ({reason_text})")
        print(report["summary"])

    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
