#!/usr/bin/env python3
"""Bounded Codex subscription screen; makes no billable API-key model calls.

This is exploratory evidence. Codex CLI is a different harness from the production
LangChain verifier, so its modeled API cost cannot be treated as observed spend or
used for an approval-stage promotion.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.langchain import pr_verifier
from scripts.model_eval.plan_model_eval import ROOT, build_plan
from tools.model_eval_snapshots import screen_cases, verifier_prompt

DEFAULT_CASES = 8
MAX_MODELS = 4
DEFAULT_MODELS = "gpt-6.2-sol,gpt-6.1-sol,gpt-6-luna,gpt-6.1-terra"


@dataclass(frozen=True)
class CliResult:
    payload: dict[str, Any] | None
    input_tokens: int
    output_tokens: int
    latency_ms: float
    error: str | None = None
    stop_screen: bool = False


def select_cases(
    cases: list[dict[str, Any]], limit: int = DEFAULT_CASES, minimum_non_pass: int = 0
) -> list[dict[str, Any]]:
    """Cover every category, then balance PASS and NON_PASS examples."""
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for case in cases:
        groups[str(case["category"])].append(case)
    if len(groups) > limit:
        raise ValueError("more categories than the bounded screen can cover")
    selected: list[dict[str, Any]] = []
    for category in sorted(groups):
        selected.append(groups[category].pop(0))
    while len(selected) < limit and any(groups.values()):
        non_pass = sum(case["expected_verdict"] == "NON_PASS" for case in selected)
        preferred = "NON_PASS" if non_pass < max(limit // 2, minimum_non_pass) else "PASS"
        eligible = [
            category
            for category in sorted(groups)
            if any(case["expected_verdict"] == preferred for case in groups[category])
        ]
        if not eligible:
            eligible = [category for category in sorted(groups) if groups[category]]
        category = min(eligible, key=lambda key: sum(c["category"] == key for c in selected))
        index = next(
            (i for i, case in enumerate(groups[category]) if case["expected_verdict"] == preferred),
            0,
        )
        selected.append(groups[category].pop(index))
    return selected


def token_usage(stream: str) -> tuple[int, int]:
    """Sum per-turn usage and fail closed when the CLI omits telemetry."""
    input_tokens = output_tokens = 0
    seen = False
    for line in stream.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") != "turn.completed":
            continue
        usage = event.get("usage") or event.get("token_usage") or {}
        if not isinstance(usage, dict):
            continue
        input_tokens += int(usage.get("input_tokens") or 0)
        output_tokens += int(usage.get("output_tokens") or 0)
        seen = True
    if not seen or input_tokens <= 0 or output_tokens <= 0:
        raise ValueError("Codex CLI did not report turn token usage")
    return input_tokens, output_tokens


def has_tool_events(stream: str) -> bool:
    """Reject any CLI tool activity in an untrusted PR evaluation."""
    for line in stream.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        event_type = str(event.get("type", ""))
        if "tool" in event_type or "command" in event_type:
            return True
        if event_type.startswith("item."):
            item = event.get("item")
            if (
                isinstance(item, dict)
                and item.get("type") == "error"
                and str(item.get("message", "")).startswith(
                    "Code Mode is unavailable because code-mode host is disabled."
                )
            ):
                continue
            if not isinstance(item, dict) or item.get("type") not in {"agent_message", "reasoning"}:
                return True
    return False


def api_list_price_estimate(
    input_tokens: int, output_tokens: int, pricing: dict[str, Any]
) -> float:
    """Conservative standard-rate estimate; no prompt-cache discount assumed."""
    return round(
        (
            input_tokens * float(pricing["input_per_million_tokens"])
            + output_tokens * float(pricing["output_per_million_tokens"])
        )
        / 1_000_000,
        6,
    )


def cli_model_ids(codex: str) -> set[str]:
    response = subprocess.run(
        [codex, "debug", "models", "--bundled"],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    payload = json.loads(response.stdout)
    return {
        str(model["slug"])
        for model in payload["models"]
        if model.get("visibility") == "list" and model.get("supported_in_api") is True
    }


def invoke_cli(codex: str, model: str, prompt: str) -> CliResult:
    with tempfile.TemporaryDirectory(prefix="maint78-cli-") as scratch:
        final = Path(scratch) / "final.json"
        started = time.perf_counter()
        command = [
            codex,
            "exec",
            "--json",
            "--ignore-user-config",
            "--ignore-rules",
            "--strict-config",
            "--disable",
            "shell_tool",
            "--disable",
            "code_mode_host",
            "--disable",
            "browser_use",
            "--disable",
            "in_app_browser",
            "--disable",
            "apps",
            "--disable",
            "computer_use",
            "--disable",
            "skill_search",
            "--config",
            'web_search="disabled"',
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "--ephemeral",
            "--model",
            model,
            "--output-last-message",
            str(final),
            "-",
        ]
        child_env = {
            key: value
            for key, value in os.environ.items()
            if key not in {"GH_TOKEN", "GITHUB_TOKEN", "CODEX_AUTH_JSON", "OPENAI_API_KEY"}
            and not key.endswith(("_TOKEN", "_KEY"))
        }
        try:
            response = subprocess.run(
                command,
                input=prompt,
                capture_output=True,
                text=True,
                cwd=scratch,
                timeout=240,
                check=False,
                env=child_env,
            )
        except subprocess.TimeoutExpired as exc:
            stream = exc.stdout or b""
            if isinstance(stream, bytes):
                stream = stream.decode("utf-8", errors="replace")
            input_tokens, output_tokens = token_usage(stream)
            return CliResult(
                None,
                input_tokens,
                output_tokens,
                round((time.perf_counter() - started) * 1000, 3),
                "Codex CLI timed out",
                True,
            )
        latency_ms = round((time.perf_counter() - started) * 1000, 3)
        input_tokens, output_tokens = token_usage(response.stdout)
        if has_tool_events(response.stdout):
            return CliResult(
                None,
                input_tokens,
                output_tokens,
                latency_ms,
                "Codex CLI emitted a tool event; result excluded",
                True,
            )
        if response.returncode:
            return CliResult(
                None,
                input_tokens,
                output_tokens,
                latency_ms,
                f"Codex CLI exited {response.returncode}",
                True,
            )
        if not final.is_file():
            return CliResult(
                None,
                input_tokens,
                output_tokens,
                latency_ms,
                "Codex CLI produced no final message",
                True,
            )
        try:
            result = pr_verifier.EvaluationPayload.model_validate_json(final.read_text())
        except ValueError:
            return CliResult(
                None, input_tokens, output_tokens, latency_ms, "Invalid verifier JSON", False
            )
        return CliResult(result.model_dump(), input_tokens, output_tokens, latency_ms)


def run_screen(
    corpus: dict[str, Any],
    registry: dict[str, Any],
    policy: dict[str, Any],
    *,
    models: list[str],
    token: str,
    codex: str = "codex",
) -> dict[str, Any]:
    if len(models) < 2 or len(models) > MAX_MODELS or len(set(models)) != len(models):
        raise ValueError(f"select 2 to {MAX_MODELS} distinct models")
    plan = build_plan(corpus, registry, policy)
    if not plan["screen_ready"]:
        raise ValueError(f"candidate screen is not ready: {plan['screen_blockers']}")
    if plan["incumbent"] not in models:
        raise ValueError(f"include the incumbent {plan['incumbent']} for a paired comparison")
    prices = {
        model["model_id"]: model["pricing"]
        for model in registry["models"]
        if model.get("provider") == "openai"
        and model.get("lifecycle") == "current"
        and not model.get("blocked", False)
        and isinstance(model.get("pricing"), dict)
        and all(
            key in model["pricing"]
            for key in ("input_per_million_tokens", "output_per_million_tokens")
        )
    }
    unknown = sorted(set(models) - set(prices))
    if unknown:
        raise ValueError(f"models lack verified registry prices: {unknown}")
    available = cli_model_ids(codex)
    unavailable = sorted(set(models) - available)
    if unavailable:
        raise ValueError(f"models unavailable to Codex CLI: {unavailable}")
    stage = policy["profiles"]["verifier-balanced"]["provisional_stage"]
    cases, snapshot_blockers = screen_cases(corpus, stage)
    if snapshot_blockers:
        raise ValueError(f"production-context inputs are invalid: {snapshot_blockers}")
    verifier_prompts = {
        case["case_id"]: verifier_prompt(case["production_snapshot"]) for case in cases
    }
    prompt_hashes = {
        case_id: hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        for case_id, prompt in verifier_prompts.items()
    }
    rows: list[dict[str, Any]] = []
    for model in models:
        for case in cases:
            prompt = verifier_prompts[case["case_id"]]
            try:
                outcome = invoke_cli(codex, model, prompt)
                verdict = (
                    "PASS"
                    if outcome.payload and outcome.payload["verdict"] == "PASS"
                    else "NON_PASS"
                )
                row = {
                    "case_id": case["case_id"],
                    "category": case["category"],
                    "expected_verdict": case["expected_verdict"],
                    "actual_verdict": verdict,
                    "schema_valid": outcome.payload is not None,
                    "model_id": model,
                    "input_tokens": outcome.input_tokens,
                    "output_tokens": outcome.output_tokens,
                    "latency_ms": outcome.latency_ms,
                    "modeled_api_cost_usd": api_list_price_estimate(
                        outcome.input_tokens, outcome.output_tokens, prices[model]
                    ),
                }
                if outcome.error:
                    row["error"] = outcome.error
            except Exception as exc:
                row = {
                    "case_id": case["case_id"],
                    "category": case["category"],
                    "expected_verdict": case["expected_verdict"],
                    "actual_verdict": "NON_PASS",
                    "schema_valid": False,
                    "model_id": model,
                    "error": str(exc),
                }
                outcome = None
            rows.append(row)
            # A schema error is quality evidence and preserves its token cost.
            # Missing usage or tool activity invalidates the screen itself.
            if outcome is None or outcome.stop_screen:
                return report(
                    plan, cases, models, rows, stopped_early=True, prompt_hashes=prompt_hashes
                )
    return report(plan, cases, models, rows, stopped_early=False, prompt_hashes=prompt_hashes)


def report(
    plan: dict[str, Any],
    cases: list[dict[str, Any]],
    models: list[str],
    rows: list[dict[str, Any]],
    *,
    stopped_early: bool,
    prompt_hashes: dict[str, str] | None = None,
) -> dict[str, Any]:
    by_model = []
    expected_pass_count = sum(case["expected_verdict"] == "PASS" for case in cases)
    expected_non_pass_count = len(cases) - expected_pass_count
    for model in models:
        subset = [row for row in rows if row["model_id"] == model]
        accepted = sum(
            row["schema_valid"] and row["actual_verdict"] == row["expected_verdict"]
            for row in subset
        )
        cost = sum(float(row.get("modeled_api_cost_usd", 0)) for row in subset)
        pass_correct = sum(
            row["schema_valid"]
            and row["expected_verdict"] == "PASS"
            and row["actual_verdict"] == "PASS"
            for row in subset
        )
        non_pass_correct = sum(
            row["schema_valid"]
            and row["expected_verdict"] == "NON_PASS"
            and row["actual_verdict"] == "NON_PASS"
            for row in subset
        )
        by_model.append(
            {
                "model_id": model,
                "rows": len(subset),
                "accepted": accepted,
                "pass_correct": pass_correct,
                "expected_pass": expected_pass_count,
                "non_pass_correct": non_pass_correct,
                "expected_non_pass": expected_non_pass_count,
                "false_pass": sum(
                    row["expected_verdict"] == "NON_PASS" and row["actual_verdict"] == "PASS"
                    for row in subset
                ),
                "schema_errors": sum(not row["schema_valid"] for row in subset),
                "modeled_api_cost_usd": round(cost, 6),
                "modeled_cost_per_accepted_review_usd": (
                    round(cost / accepted, 6) if accepted and len(subset) == len(cases) else None
                ),
            }
        )
    incumbent = next((row for row in by_model if row["model_id"] == plan["incumbent"]), None)
    complete = not stopped_early and all(row["rows"] == len(cases) for row in by_model)
    thresholds = plan["provisional_thresholds"]
    max_false_passes = int(thresholds["maximum_false_passes"])
    max_schema_errors = int(thresholds["maximum_schema_errors"])
    min_accuracy_delta = int(thresholds["minimum_accuracy_delta_vs_incumbent"])
    minimum_pass_recall = float(thresholds["minimum_pass_recall"])
    eligible = (
        [
            row
            for row in by_model
            if row["model_id"] != plan["incumbent"]
            and row["false_pass"] <= max_false_passes
            and row["schema_errors"] <= max_schema_errors
            and row["accepted"] - incumbent["accepted"] >= min_accuracy_delta
            and expected_pass_count > 0
            and row["pass_correct"] / expected_pass_count >= minimum_pass_recall
            and row["pass_correct"] >= incumbent["pass_correct"]
            and row["non_pass_correct"] >= incumbent["non_pass_correct"]
            and row["modeled_cost_per_accepted_review_usd"] is not None
            and (
                incumbent["false_pass"] > row["false_pass"]
                or incumbent["modeled_cost_per_accepted_review_usd"] is None
                or row["modeled_cost_per_accepted_review_usd"]
                < incumbent["modeled_cost_per_accepted_review_usd"]
            )
        ]
        if complete and incumbent is not None
        else []
    )
    shortlisted = min(
        eligible,
        key=lambda row: (row["modeled_cost_per_accepted_review_usd"], -row["accepted"]),
        default=None,
    )
    return {
        "schema": "workflows-verifier-cli-screen/v1",
        "input_fingerprint": plan["input_fingerprint"],
        "screen_harness_fingerprint": plan["screen_harness_fingerprint"],
        "scope": "exploratory Codex CLI screen; not production API evidence",
        "api_key_calls": 0,
        "approval_ready": False,
        "screen_decision": (
            "advance_to_api_confirmation"
            if shortlisted
            else "inconclusive" if not complete else "retain_incumbent_on_screen"
        ),
        "provisional_shortlist_model_id": shortlisted["model_id"] if shortlisted else None,
        "decision_rule": (
            f"On the same {len(cases)} cases: at most {max_false_passes} observed false PASS, "
            f"at most {max_schema_errors} schema errors, and an accuracy delta of at least "
            f"{min_accuracy_delta} cases vs the incumbent, with at least "
            f"{minimum_pass_recall:.0%} PASS recall and no regression in either verdict class. "
            "Among qualifying candidates, "
            "advance a lower modeled cost per accepted review or fewer false PASS errors."
        ),
        "stopped_early": stopped_early,
        "case_ids": [case["case_id"] for case in cases],
        "case_input_kinds": plan["screen_case_kinds"],
        "prompt_sha256_by_case": prompt_hashes or {},
        "models": by_model,
        "rows": rows,
        "next_action": (
            "Run a capped paired production API confirmation against the incumbent. "
            "If it agrees, review a reversible provisional model change and monitor live outcomes."
            if shortlisted
            else "Keep the incumbent; inspect case-level errors and screen another priced candidate "
            "when the catalog or verifier workload changes."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", type=Path, default=ROOT / "config/model_eval_pilot.json")
    parser.add_argument("--registry", type=Path, default=ROOT / "config/model_registry.json")
    parser.add_argument("--policy", type=Path, default=ROOT / "config/model_selection_policy.json")
    parser.add_argument("--models", default=DEFAULT_MODELS)
    parser.add_argument("--codex", default="codex")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--summary", type=Path)
    args = parser.parse_args(argv)
    payload = run_screen(
        json.loads(args.corpus.read_text()),
        json.loads(args.registry.read_text()),
        json.loads(args.policy.read_text()),
        models=[model.strip() for model in args.models.split(",") if model.strip()],
        token=os.environ.get("GH_TOKEN", ""),
        codex=args.codex,
    )
    args.output.write_text(json.dumps(payload, indent=2) + "\n")
    summary = [
        "## MAINT-78 bounded CLI screen",
        "",
        "Exploratory only. This used Codex subscription auth and made **zero API-key model calls**.",
        f"Cases: {len(payload['case_ids'])}; stopped early: {payload['stopped_early']}.",
        f"Controlled defect cases: {sum(kind == 'controlled_defect' for kind in payload['case_input_kinds'].values())}.",
        "Modeled API costs assume standard uncached rates; they are not observed API charges.",
        "",
        "| Model | Correct / rows | PASS correct | NON_PASS correct | False PASS | Modeled API cost / accepted review |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for model in payload["models"]:
        value = model["modeled_cost_per_accepted_review_usd"]
        summary.append(
            f"| {model['model_id']} | {model['accepted']} / {model['rows']} | "
            f"{model['pass_correct']} / {model['expected_pass']} | "
            f"{model['non_pass_correct']} / {model['expected_non_pass']} | "
            f"{model['false_pass']} | {'unknown' if value is None else f'${value:.4f}'} |"
        )
    summary += ["", payload["next_action"], ""]
    summary.insert(
        2,
        f"**Screen decision:** {payload['screen_decision']}; "
        f"shortlist: {payload['provisional_shortlist_model_id'] or 'none'}.",
    )
    if args.summary:
        with args.summary.open("a") as stream:
            stream.write("\n".join(summary))
    else:
        print("\n".join(summary))
    return int(payload["stopped_early"])


if __name__ == "__main__":
    raise SystemExit(main())
