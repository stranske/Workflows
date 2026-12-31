#!/usr/bin/env python3
"""Discover provider catalog drift without changing model selections.

OpenAI, Anthropic and Google (Gemini API) discovery run only when their API keys
are available. These are the API catalogs: the models a provider serves on an API
key. CLI catalogs (the Codex subscription catalog, agy's advertised models) are
read by the Orchestrator on the machine that runs those CLIs.
Newly observed models are review candidates, not evidence that they are better
than an approved selection. (GitHub Models was retired on 2026-10-31.)

``--record-baselines`` writes what was observed back into the registry's
``catalog_baselines``, so the next run reports only additions since this one.
When every provider was observed it also renews the registry-wide ``review_by``
(the catalog review). It never touches a selection or a selection's
``review_by``: those are owner decisions.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

_OSERROR_OVERFLOW_VALUE_ERRORS = (OSError, OverflowError, ValueError)
_OSERROR_URL_VALUE_ERRORS = (OSError, URLError, ValueError)
_OSERROR_VALUE_JSON_ERRORS = (OSError, ValueError, json.JSONDecodeError)


_REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REGISTRY_PATH = _REPO_ROOT / "config" / "model_registry.json"
PROVIDERS = ("openai", "anthropic", "google")
# The registry-wide review_by covers the verifier selections, which come from these
# providers. A Gemini catalog that was not read is reported by tools/check_model_pins.py
# as unverified API pins; it does not hold the selection review open.
REVIEW_PROVIDERS = ("openai", "anthropic")
GOOGLE_CATALOG_URL = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000"
GOOGLE_MAX_PAGES = 10
# docs/MODEL_SELECTION_POLICY.md: "Review at least every 30 days".
REVIEW_INTERVAL_DAYS = 30
# A quiet week writes nothing; the review date is renewed only once fewer than
# this many days remain, so a weekly run renews it well before it lapses.
RENEW_WITHIN_DAYS = 14
CATALOG_URLS = frozenset(
    {
        "https://api.openai.com/v1/models",
        "https://api.anthropic.com/v1/models?limit=1000",
        GOOGLE_CATALOG_URL,
    }
)
_PAGE_TOKEN = "&pageToken="


@dataclass(frozen=True)
class CatalogModel:
    model_id: str
    created_at: dt.datetime | None = None


def _request_json(url: str, headers: dict[str, str]) -> Any:
    if url.split(_PAGE_TOKEN, 1)[0] not in CATALOG_URLS:
        raise ValueError(f"unsupported catalog URL: {url}")
    request = Request(url, headers=headers)
    # Allowlisted in CATALOG_URLS above; pageToken is the only dynamic suffix.
    # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def _parse_timestamp(value: object) -> dt.datetime | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return dt.datetime.fromtimestamp(value, tz=dt.UTC)
        except _OSERROR_OVERFLOW_VALUE_ERRORS:
            return None
    if isinstance(value, str) and value.strip():
        normalized = value.strip().replace("Z", "+00:00")
        try:
            parsed = dt.datetime.fromisoformat(normalized)
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.UTC)
    return None


def parse_catalog(provider: str, payload: Any) -> list[CatalogModel]:
    if provider == "google":
        # Gemini API: {"models": [{"name": "models/gemini-4-argon", ...}], "nextPageToken"}.
        if not isinstance(payload, dict) or not isinstance(payload.get("models", []), list):
            raise ValueError("google catalog must contain a models list")
        return [
            CatalogModel(str(item["name"]).removeprefix("models/"))
            for item in payload.get("models", [])
            if isinstance(item, dict) and item.get("name")
        ]
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError(f"{provider} catalog must contain a data list")
    return [
        CatalogModel(
            str(item["id"]),
            _parse_timestamp(item.get("created") or item.get("created_at")),
        )
        for item in payload["data"]
        if isinstance(item, dict) and item.get("id")
    ]


def catalog_diff(
    *,
    provider: str,
    models: list[CatalogModel],
    baseline: dict[str, Any],
) -> dict[str, Any]:
    known = {str(item) for item in baseline.get("model_ids", [])}
    checked_at = _parse_timestamp(baseline.get("checked_at"))
    current = {model.model_id for model in models}
    additions = []
    for model in models:
        if model.model_id in known:
            continue
        # Credentialed provider APIs contain long-lived historical catalogs.
        # Only post-baseline additions are actionable. A missing timestamp is
        # retained because silently ignoring it would hide real drift.
        if checked_at and model.created_at and model.created_at <= checked_at:
            continue
        additions.append(model.model_id)
    removed = sorted(known - current)
    return {
        "provider": provider,
        "status": "drift" if additions or removed else "current",
        "added_candidates": sorted(set(additions)),
        "removed_from_catalog": removed,
        "observed_count": len(current),
        # The whole catalog as read this run, so tools/check_model_pins.py can tell a pin
        # the provider no longer serves from one it merely has no baseline for.
        "model_ids": sorted(current),
        "note": "Catalog changes require benchmark review; they do not auto-promote models.",
    }


def first_observation(*, provider: str, models: list[CatalogModel]) -> dict[str, Any]:
    """A provider read for the first time: record it, report no additions.

    With no baseline every model would look new, and a first read is not news.
    """
    current = sorted({model.model_id for model in models})
    return {
        "provider": provider,
        "status": "first_observation",
        "added_candidates": [],
        "removed_from_catalog": [],
        "observed_count": len(current),
        "model_ids": current,
        "note": "First read of this catalog: recorded as the baseline, nothing reported as new.",
    }


def fetch_provider(provider: str) -> tuple[list[CatalogModel] | None, str | None]:
    try:
        if provider == "openai":
            token = os.environ.get("OPENAI_API_KEY")
            if not token:
                return None, "OPENAI_API_KEY unavailable"
            payload = _request_json(
                "https://api.openai.com/v1/models",
                {"Authorization": f"Bearer {token}"},
            )
        elif provider == "anthropic":
            token = os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("CLAUDE_API_STRANSKE")
            if not token:
                return None, "ANTHROPIC_API_KEY/CLAUDE_API_STRANSKE unavailable"
            payload = _request_json(
                "https://api.anthropic.com/v1/models?limit=1000",
                {"x-api-key": token, "anthropic-version": "2023-06-01"},
            )
        elif provider == "google":
            token = os.environ.get("VERIFIER_GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY")
            if not token:
                return None, "VERIFIER_GEMINI_API_KEY/GEMINI_API_KEY unavailable"
            # The key goes in a header, never in the URL.
            headers = {"x-goog-api-key": token}
            models: list[CatalogModel] = []
            url = GOOGLE_CATALOG_URL
            for _ in range(GOOGLE_MAX_PAGES):
                page = _request_json(url, headers)
                models.extend(parse_catalog(provider, page))
                token_next = page.get("nextPageToken") if isinstance(page, dict) else None
                if not token_next:
                    return models, None
                url = f"{GOOGLE_CATALOG_URL}{_PAGE_TOKEN}{quote(str(token_next), safe='')}"
            return None, f"google catalog has more than {GOOGLE_MAX_PAGES} pages"
        else:  # pragma: no cover - argparse constrains values
            raise ValueError(f"unsupported provider: {provider}")
        return parse_catalog(provider, payload), None
    except _OSERROR_URL_VALUE_ERRORS as exc:
        return None, str(exc)


def build_report(
    registry: dict[str, Any],
    providers: list[str],
    observed: dict[str, list[CatalogModel]] | None = None,
) -> dict[str, Any]:
    """Diff each provider against its recorded baseline.

    ``observed`` (when given) receives every catalog that was actually fetched,
    so the caller can record exactly what this report was computed from.
    """
    baselines = registry.get("catalog_baselines", {})
    results: list[dict[str, Any]] = []
    for provider in providers:
        baseline = baselines.get(provider) if isinstance(baselines, dict) else None
        models, error = fetch_provider(provider)
        if models is None:
            results.append({"provider": provider, "status": "skipped", "reason": error})
            continue
        if observed is not None:
            observed[provider] = models
        if not isinstance(baseline, dict):
            results.append(first_observation(provider=provider, models=models))
            continue
        results.append(catalog_diff(provider=provider, models=models, baseline=baseline))
    return {
        "schema": "workflows-model-catalog-discovery/v1",
        "generated_at": dt.datetime.now(tz=dt.UTC).isoformat(),
        "drift": any(item.get("status") == "drift" for item in results),
        "providers": results,
    }


def record_observation(
    registry: dict[str, Any],
    observed: dict[str, list[CatalogModel]],
    providers: list[str],
    now: dt.datetime,
) -> list[str]:
    """Record observed catalogs as the new baselines; return what changed.

    A provider whose catalog could not be fetched keeps its old baseline. The
    registry-wide ``review_by`` is renewed only when every REVIEW_PROVIDERS catalog was observed:
    a catalog that was not read has not been reviewed, so a lapsed credential
    lets the date expire and the finding appear, rather than hiding it.
    """
    baselines = registry.setdefault("catalog_baselines", {})
    changes: list[str] = []
    for provider in providers:
        if provider not in observed:
            continue
        model_ids = sorted({model.model_id for model in observed[provider]})
        previous = baselines.get(provider)
        known = previous.get("model_ids", []) if isinstance(previous, dict) else []
        if sorted(str(item) for item in known) == model_ids:
            continue
        baselines[provider] = {
            "checked_at": now.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "model_ids": model_ids,
        }
        changes.append(f"{provider}: recorded {len(model_ids)} observed model id(s)")

    # Every selection provider, not only the ones requested on the command line.
    if all(provider in observed for provider in REVIEW_PROVIDERS):
        today = now.astimezone(dt.UTC).date()
        try:
            current = dt.date.fromisoformat(str(registry.get("review_by", "")))
        except ValueError:
            current = None
        renew_to = today + dt.timedelta(days=REVIEW_INTERVAL_DAYS)
        due_soon = current is None or (current - today).days < RENEW_WITHIN_DAYS
        if (changes or due_soon) and (current is None or renew_to > current):
            registry["review_by"] = renew_to.isoformat()
            changes.append(
                f"review_by: {current or 'unset'} -> {renew_to} (every provider catalog observed)"
            )
    return changes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Discover model catalog drift.")
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY_PATH)
    parser.add_argument("--provider", action="append", choices=PROVIDERS)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--record-baselines",
        action="store_true",
        help="Write the observed catalogs into the registry's catalog_baselines.",
    )
    args = parser.parse_args(argv)
    try:
        registry = json.loads(args.registry.read_text(encoding="utf-8"))
        if not isinstance(registry, dict):
            raise ValueError("registry must be a JSON object")
    except _OSERROR_VALUE_JSON_ERRORS as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2

    providers = args.provider or list(PROVIDERS)
    observed: dict[str, list[CatalogModel]] = {}
    # The recorded `checked_at` is taken BEFORE any fetch. catalog_diff ignores unknown
    # models created at or before it, so a later cutoff would hide a model released
    # while the catalogs were being read.
    cutoff = dt.datetime.now(tz=dt.UTC)
    report = build_report(registry, providers, observed)
    if args.record_baselines:
        report["baseline_changes"] = record_observation(registry, observed, providers, cutoff)
        if report["baseline_changes"]:
            args.registry.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")
    rendered = json.dumps(report, indent=2)
    print(rendered)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    return 1 if report["drift"] else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
