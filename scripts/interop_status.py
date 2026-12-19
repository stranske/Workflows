#!/usr/bin/env python3
"""Report interop joins, recipes, producer levels and standards stages."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import api_client  # noqa: E402
from scripts.interop_self_check import STATUS_CONTEXT, parse_status  # noqa: E402

DEFAULT_READERS_CONFIG = ROOT / "config" / "interop_readers.json"
DEFAULT_PROGRAM_CONFIG = ROOT / "config" / "interop_program.json"
PRODUCER_LEVELS = ("2", "1", "0", "none", "unmeasured")
STAGE_FIXTURES = "fixtures"
STAGE_REAL_DOCUMENTS = "real_documents"
COUNTED_STAGES = frozenset({STAGE_FIXTURES, STAGE_REAL_DOCUMENTS})
_HTTP_ERROR_RE = re.compile(r"GitHub API error (\d+): (.*)", re.DOTALL)


class ReaderUnreadable(Exception):
    """An interop source could not be read."""

    def __init__(self, repo: str, reason: str) -> None:
        self.repo = repo
        self.reason = reason
        super().__init__(f"{repo}: {reason}")


def _api_token() -> str:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("GH_TOKEN or GITHUB_TOKEN is required")
    return token


def _github_response(
    method: str,
    path: str,
    *,
    accept: str = "application/vnd.github+json",
    payload: dict[str, Any] | None = None,
) -> tuple[int, str]:
    """Return HTTP status and response body text."""
    token = _api_token()
    url = f"{api_client.GITHUB_API}{path}"
    try:
        response = api_client._request_response(
            method,
            url,
            token,
            payload,
            accept=accept,
        )
        return response.status_code, response.text
    except RuntimeError as exc:
        match = _HTTP_ERROR_RE.match(str(exc))
        if match:
            return int(match.group(1)), match.group(2)
        raise


def _split_repo(repo: str) -> tuple[str, str]:
    owner, name = repo.split("/", 1)
    return owner, name


def read_joins(repo: str) -> dict[str, Any] | None:
    """Return joins payload, None when the repo declares no joins (HTTP 404)."""
    owner, name = _split_repo(repo)
    path = f"/repos/{owner}/{name}/contents/interop/joins.json"
    try:
        status, body = _github_response(
            "GET",
            path,
            accept="application/vnd.github.raw",
        )
    except RuntimeError as exc:
        raise ReaderUnreadable(repo, f"reading interop/joins.json failed: {exc}") from exc
    if status == 404:
        return None
    if status != 200:
        raise ReaderUnreadable(repo, f"HTTP {status} reading interop/joins.json: {body}")
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ReaderUnreadable(repo, f"interop/joins.json is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ReaderUnreadable(repo, "interop/joins.json body is not a JSON object")
    joins = payload.get("joins")
    if not isinstance(joins, list):
        raise ReaderUnreadable(repo, "interop/joins.json missing a joins list")
    for index, join in enumerate(joins):
        if not isinstance(join, dict):
            raise ReaderUnreadable(repo, f"interop/joins.json joins[{index}] is not an object")
        stage = join.get("stage")
        if stage is not None and not isinstance(stage, str):
            raise ReaderUnreadable(
                repo, f"interop/joins.json joins[{index}].stage must be a string"
            )
    return payload


def path_exists(repo: str, path: str, *, ref: str | None = None) -> bool:
    owner, name = _split_repo(repo)
    api_path = f"/repos/{owner}/{name}/contents/{path}"
    if ref:
        api_path = f"{api_path}?ref={quote(ref, safe='')}"
    try:
        status, body = _github_response("GET", api_path)
    except RuntimeError as exc:
        raise ReaderUnreadable(repo, f"checking path {path} failed: {exc}") from exc
    if status == 404:
        return False
    if status != 200:
        raise ReaderUnreadable(repo, f"HTTP {status} checking path {path}")
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ReaderUnreadable(repo, f"path {path} response is not valid JSON: {exc}") from exc
    if isinstance(payload, list):
        return False
    if not isinstance(payload, dict) or not isinstance(payload.get("type"), str):
        raise ReaderUnreadable(repo, f"path {path} response is not a file metadata object")
    return payload.get("type") == "file"


def main_state(repo: str, *, main_only: bool = False) -> tuple[str, str]:
    owner, name = _split_repo(repo)
    branch_field = (
        'defaultBranchRef: ref(qualifiedName: "refs/heads/main")'
        if main_only
        else "defaultBranchRef"
    )
    query = f"""
query($owner: String!, $name: String!) {{
  repository(owner: $owner, name: $name) {{
    {branch_field} {{
      target {{
        ... on Commit {{
          oid
          statusCheckRollup {{ state }}
        }}
      }}
    }}
  }}
}}
"""
    try:
        status, body = _github_response(
            "POST",
            "/graphql",
            payload={"query": query, "variables": {"owner": owner, "name": name}},
        )
    except RuntimeError as exc:
        raise ReaderUnreadable(repo, f"GraphQL main state failed: {exc}") from exc
    if status != 200:
        raise ReaderUnreadable(repo, f"GraphQL HTTP {status}: {body}")
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ReaderUnreadable(repo, f"GraphQL response is not valid JSON: {exc}") from exc

    if not isinstance(payload, dict):
        raise ReaderUnreadable(repo, "GraphQL response is not a JSON object")
    if payload.get("errors"):
        raise ReaderUnreadable(repo, f"GraphQL errors: {payload['errors']}")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ReaderUnreadable(repo, "GraphQL response missing data object")
    repository = data.get("repository")
    if not isinstance(repository, dict):
        raise ReaderUnreadable(repo, "GraphQL returned no repository")
    default_ref = repository.get("defaultBranchRef")
    if not isinstance(default_ref, dict):
        raise ReaderUnreadable(repo, "GraphQL defaultBranchRef missing")
    target = default_ref.get("target")
    if not isinstance(target, dict):
        raise ReaderUnreadable(repo, "GraphQL default branch target missing")
    oid = target.get("oid")
    if not isinstance(oid, str) or not oid:
        raise ReaderUnreadable(repo, "GraphQL default branch commit oid missing")
    rollup = target.get("statusCheckRollup")
    if rollup is None and "statusCheckRollup" in target:
        return "NO_STATUS", oid
    if not isinstance(rollup, dict):
        raise ReaderUnreadable(repo, "GraphQL statusCheckRollup missing")
    state = rollup.get("state")
    if not isinstance(state, str):
        raise ReaderUnreadable(repo, "default branch statusCheckRollup.state missing")
    return state, oid


def read_self_check(repo: str) -> dict[str, Any]:
    owner, name = _split_repo(repo)
    _, oid = main_state(repo, main_only=True)
    path = f"/repos/{owner}/{name}/commits/{oid}/status?per_page=100"
    try:
        status, body = _github_response("GET", path)
    except RuntimeError as exc:
        raise ReaderUnreadable(repo, f"reading {STATUS_CONTEXT} failed: {exc}") from exc

    if status == 404:
        statuses = []
    elif status == 200:
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            raise ReaderUnreadable(
                repo, f"commit status response is not valid JSON: {exc}"
            ) from exc
        statuses = payload.get("statuses") if isinstance(payload, dict) else None
        if not isinstance(statuses, list) or not all(isinstance(row, dict) for row in statuses):
            raise ReaderUnreadable(repo, "commit status response missing a valid statuses list")
    else:
        raise ReaderUnreadable(repo, f"HTTP {status} reading {STATUS_CONTEXT} on main {oid[:7]}")

    match = next((row for row in statuses if row.get("context") == STATUS_CONTEXT), None)
    if match is None:
        return {
            "repo": repo,
            "kind": "not_graded",
            "reason": f"no {STATUS_CONTEXT} status on main {oid[:7]}",
        }

    description = match.get("description")
    try:
        parsed = parse_status(description if isinstance(description, str) else "")
        if parsed["level"] not in PRODUCER_LEVELS or not parsed["next"]:
            raise ValueError(f"invalid level or next rule in {description!r}")
    except ValueError as exc:
        raise ReaderUnreadable(repo, f"invalid {STATUS_CONTEXT} description: {exc}") from exc
    updated_at = match.get("updated_at")
    if not isinstance(updated_at, str) or not updated_at:
        raise ReaderUnreadable(repo, f"{STATUS_CONTEXT} status missing updated_at")
    return {"repo": repo, "kind": "graded", **parsed, "sha": oid, "updated_at": updated_at}


def _test_file_path(test_ref: str) -> str:
    if "::" in test_ref:
        return test_ref.split("::", 1)[0]
    return test_ref


def _load_readers_config(path: Path) -> tuple[list[str], dict[str, Any] | None]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"invalid readers config: {path}: {exc}") from exc
    readers = payload.get("readers") if isinstance(payload, dict) else None
    if not isinstance(readers, list) or not all(isinstance(r, str) for r in readers):
        raise SystemExit(f"invalid readers config: {path}")
    if "recipes" not in payload:
        return readers, None
    recipes = payload["recipes"]
    if (
        not isinstance(recipes, dict)
        or not all(
            isinstance(recipes.get(key), str)
            for key in ("repo", "dir", "workflow", "job_prefix", "branch")
        )
        or not isinstance(recipes.get("unattended_events"), list)
        or not all(isinstance(event, str) for event in recipes["unattended_events"])
    ):
        raise SystemExit(f"invalid readers config: {path}: invalid recipes settings")
    return readers, recipes


def _load_program_config(path: Path) -> dict[str, Any]:
    def is_repo(value: Any) -> bool:
        return isinstance(value, str) and re.fullmatch(r"[\w.-]+/[\w.-]+", value) is not None

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"invalid program config: {path}: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != "interop-program/v1":
        raise SystemExit(f"invalid program config: {path}: expected interop-program/v1")

    producers = payload.get("producers")
    if (
        not isinstance(producers, list)
        or not all(is_repo(repo) for repo in producers)
        or len(set(producers)) != len(producers)
    ):
        raise SystemExit(f"invalid program config: {path}: expected distinct producer repositories")

    pairs = payload.get("stage2_joins")
    if not isinstance(pairs, list) or not all(
        isinstance(pair, dict)
        and isinstance(pair.get("name"), str)
        and pair["name"].strip()
        and is_repo(pair.get("reader"))
        and is_repo(pair.get("upstream"))
        for pair in pairs
    ):
        raise SystemExit(f"invalid program config: {path}: expected named stage 2 join pairs")
    if len({pair["name"] for pair in pairs}) != len(pairs):
        raise SystemExit(f"invalid program config: {path}: duplicate stage 2 join names")

    threshold = payload.get("stage3_real_document_joins")
    if type(threshold) is not int or threshold < 1:
        raise SystemExit(f"invalid program config: {path}: expected a positive stage 3 threshold")
    return payload


def assess_producers(producers: list[str]) -> dict[str, Any]:
    by_level = dict.fromkeys(PRODUCER_LEVELS, 0)
    rows = []
    for repo in producers:
        try:
            row = read_self_check(repo)
        except ReaderUnreadable as exc:
            row = {"repo": repo, "kind": "unreadable", "reason": exc.reason}
        if row["kind"] == "graded":
            by_level[row["level"]] += 1
        rows.append(row)
    return {
        "graded": sum(by_level.values()),
        "total": len(producers),
        "by_level": by_level,
        "rows": rows,
    }


def assess_stage(report: dict[str, Any], program: dict[str, Any]) -> dict[str, Any]:
    """Assess independent stages and record stage 2 source errors in the report."""
    declared: dict[str, bool | None] = {}
    unreadable = []
    for pair in program["stage2_joins"]:
        reader = pair["reader"]
        try:
            payload = read_joins(reader)
        except ReaderUnreadable as exc:
            declared[pair["name"]] = None
            if reader not in unreadable:
                unreadable.append(reader)
            entry = {"repo": reader, "reason": exc.reason}
            if entry not in report["unreadable"]:
                report["unreadable"].append(entry)
            continue
        declared[pair["name"]] = payload is not None and any(
            join.get("upstream") == pair["upstream"] for join in payload["joins"]
        )

    in_force = [1]
    stage2 = None if unreadable else bool(declared) and all(declared.values())
    if stage2 is None:
        reason = f"unreadable: {', '.join(unreadable)}"
    elif stage2:
        in_force.append(2)
        reason = "in force"
    else:
        missing = ", ".join(name for name, present in declared.items() if present is False)
        reason = f"not yet: {missing} not declared" if missing else "not yet: no pairs configured"

    stage3 = report["real_documents"]["passing"] >= program["stage3_real_document_joins"]
    if stage3:
        in_force.append(3)
    return {
        "in_force": in_force,
        "stage2": stage2,
        "stage3": stage3,
        "reason": reason,
        "stage2_declared": declared,
    }


def assess_readers(readers: list[str]) -> dict[str, Any]:
    totals = {
        STAGE_REAL_DOCUMENTS: {"declared": 0, "passing": 0},
        STAGE_FIXTURES: {"declared": 0, "passing": 0},
    }
    reader_rows: list[dict[str, Any]] = []
    unreadable: list[dict[str, str]] = []

    for repo in readers:
        try:
            joins_payload = read_joins(repo)
        except ReaderUnreadable as exc:
            unreadable.append({"repo": repo, "reason": exc.reason})
            reader_rows.append({"repo": repo, "kind": "unreadable", "reason": exc.reason})
            continue

        if joins_payload is None:
            reader_rows.append({"repo": repo, "kind": "none"})
            continue

        try:
            state, ref_sha = main_state(repo)
        except ReaderUnreadable as exc:
            unreadable.append({"repo": repo, "reason": exc.reason})
            reader_rows.append({"repo": repo, "kind": "unreadable", "reason": exc.reason})
            continue

        joins = joins_payload["joins"]
        declared = 0
        passing = 0
        main_ok = state == "SUCCESS"
        reader_broke = False
        stage_deltas = {
            STAGE_REAL_DOCUMENTS: {"declared": 0, "passing": 0},
            STAGE_FIXTURES: {"declared": 0, "passing": 0},
        }

        for join in joins:
            if not isinstance(join, dict):
                continue
            stage = join.get("stage")
            if stage not in COUNTED_STAGES:
                continue
            declared += 1
            stage_deltas[stage]["declared"] += 1
            test_ref = join.get("test")
            if not isinstance(test_ref, str):
                continue
            if not main_ok:
                continue
            try:
                if path_exists(repo, _test_file_path(test_ref), ref=ref_sha):
                    passing += 1
                    stage_deltas[stage]["passing"] += 1
            except ReaderUnreadable as exc:
                unreadable.append({"repo": repo, "reason": exc.reason})
                reader_rows.append({"repo": repo, "kind": "unreadable", "reason": exc.reason})
                reader_broke = True
                break

        if reader_broke:
            continue

        for counted_stage in COUNTED_STAGES:
            totals[counted_stage]["declared"] += stage_deltas[counted_stage]["declared"]
            totals[counted_stage]["passing"] += stage_deltas[counted_stage]["passing"]

        reader_rows.append(
            {
                "repo": repo,
                "kind": "ok",
                "declared": declared,
                "passing": passing,
                "main": state,
            }
        )

    return {
        "real_documents": totals[STAGE_REAL_DOCUMENTS],
        "fixtures": totals[STAGE_FIXTURES],
        "readers": reader_rows,
        "unreadable": unreadable,
    }


def _read_recipe_json(
    repo: str,
    path: str,
    *,
    raw: bool = False,
    if_missing: list[Any] | dict[str, Any] | None = None,
) -> Any:
    try:
        if raw:
            status, body = _github_response("GET", path, accept="application/vnd.github.raw")
        else:
            status, body = _github_response("GET", path)
    except RuntimeError as exc:
        raise ReaderUnreadable(repo, f"reading {path} failed: {exc}") from exc
    if status == 404 and if_missing is not None:
        return if_missing
    if status != 200:
        raise ReaderUnreadable(repo, f"HTTP {status} reading {path}")

    def reject_non_json_number(value: str) -> None:
        raise ValueError(f"invalid numeric literal {value}")

    try:
        return json.loads(body, parse_constant=reject_non_json_number)
    except ValueError as exc:
        raise ReaderUnreadable(repo, f"{path} is not valid JSON: {exc}") from exc


def assess_recipes(cfg: dict[str, Any]) -> dict[str, Any]:
    """Count recipe stages and match recipe jobs from the latest unattended run."""
    repo = cfg["repo"]
    base = f"/repos/{quote(repo, safe='/')}"
    directory = f"{base}/contents/{quote(cfg['dir'], safe='/')}"
    entries = _read_recipe_json(repo, directory, if_missing=[])
    if not isinstance(entries, list):
        raise ReaderUnreadable(repo, f"{directory} response is not a list")

    recipes = []
    for entry in entries:
        if not isinstance(entry, dict) or not all(
            isinstance(entry.get(key), str) for key in ("name", "type")
        ):
            raise ReaderUnreadable(repo, f"{directory} entry missing a name or type")
        name = entry["name"]
        if entry["type"] != "file" or not name.endswith(".json"):
            continue
        path = f"{directory}/{quote(name, safe='')}"
        recipe = _read_recipe_json(repo, path, raw=True)
        stage = recipe.get("stage") if isinstance(recipe, dict) else None
        if not isinstance(stage, str):
            raise ReaderUnreadable(repo, f"{path} missing a stage string")
        recipes.append({"id": name.removesuffix(".json"), "stage": stage, "conclusion": None})

    workflow = quote(cfg["workflow"], safe="")
    branch = quote(cfg["branch"], safe="")
    runs_base = f"{base}/actions/workflows/{workflow}/runs?branch={branch}&status=completed"

    run = None
    for event in cfg["unattended_events"]:
        runs_path = f"{runs_base}&event={quote(event, safe='')}&per_page=1"
        payload = _read_recipe_json(repo, runs_path, if_missing={"workflow_runs": []})
        runs = payload.get("workflow_runs") if isinstance(payload, dict) else None
        if not isinstance(runs, list):
            raise ReaderUnreadable(repo, f"{runs_path} response missing a workflow_runs list")
        if not runs:
            continue
        candidate = runs[0]
        if not isinstance(candidate, dict) or not isinstance(candidate.get("event"), str):
            raise ReaderUnreadable(repo, f"{runs_path} run missing an event")
        text_fields = ("event", "created_at", "conclusion", "html_url")
        if type(candidate.get("id")) is not int or not all(
            isinstance(candidate.get(field), str) for field in text_fields
        ):
            raise ReaderUnreadable(repo, f"{runs_path} run missing required metadata")
        candidate_run = {field: candidate[field] for field in ("id", *text_fields)}
        if run is None or candidate_run["created_at"] >= run["created_at"]:
            run = candidate_run

    conclusions = {}
    if run is not None:
        page = 1
        jobs_read = 0
        total_count: int | None = None
        while True:
            jobs_path = f"{base}/actions/runs/{run['id']}/jobs?per_page=100&page={page}"
            payload = _read_recipe_json(repo, jobs_path)
            jobs = payload.get("jobs") if isinstance(payload, dict) else None
            if not isinstance(jobs, list):
                raise ReaderUnreadable(repo, f"{jobs_path} response missing a jobs list")
            if total_count is None:
                raw_total = payload.get("total_count") if isinstance(payload, dict) else None
                if isinstance(raw_total, int):
                    total_count = raw_total
            for job in jobs:
                if (
                    not isinstance(job, dict)
                    or not isinstance(job.get("name"), str)
                    or "conclusion" not in job
                    or (job["conclusion"] is not None and not isinstance(job["conclusion"], str))
                ):
                    raise ReaderUnreadable(repo, f"{jobs_path} job missing a name or conclusion")
                if job["name"].startswith(cfg["job_prefix"]):
                    conclusions[job["name"]] = job["conclusion"]
            jobs_read += len(jobs)
            if len(jobs) < 100:
                break
            if total_count is not None and jobs_read >= total_count:
                break
            page += 1

    totals = {stage: {"declared": 0, "passing": 0} for stage in COUNTED_STAGES}
    for recipe in recipes:
        conclusion = conclusions.get(f"{cfg['job_prefix']}{recipe['id']}")
        recipe["conclusion"] = conclusion
        if recipe["stage"] in totals:
            counts = totals[recipe["stage"]]
            counts["declared"] += 1
            if conclusion == "success":
                counts["passing"] += 1

    return {
        **totals[STAGE_REAL_DOCUMENTS],
        "fixtures": totals[STAGE_FIXTURES],
        "run": run,
        "recipes": recipes,
    }


def format_text(report: dict[str, Any]) -> str:
    rd = report["real_documents"]
    fx = report["fixtures"]
    first = (
        f"joins passing on real documents {rd['passing']} / {rd['declared']}; "
        f"on reference runs {fx['passing']} / {fx['declared']}"
    )
    unreadable = report["unreadable"]
    if unreadable:
        repos = ", ".join(item["repo"] for item in unreadable)
        first += f"; unreadable {len(unreadable)} ({repos})"

    recipes = report["recipes"]
    if recipes is None:
        recipes_line = "recipes: not configured"
    elif "unreadable" in recipes:
        recipes_line = f"recipes: UNREADABLE: {recipes['unreadable']}"
    else:
        recipes_line = f"recipes passing: {recipes['passing']} / {recipes['declared']}"
        run = recipes["run"]
        if run is None:
            recipes_line += "; no unattended run yet"
        else:
            recipes_line += (
                f"; last unattended run {run['created_at'][:10]} {run['event']} {run['conclusion']}"
            )

    stage = report["stage"]
    stages = [str(number) for number in stage["in_force"]]
    stage_list = stages[0] if len(stages) == 1 else f"{', '.join(stages[:-1])} and {stages[-1]}"
    producers = report["producers"]
    levels = producers["by_level"]
    lines = [
        first,
        recipes_line,
        f"standards stages in force: {stage_list}; stage 2: {stage['reason']}",
        f"producers graded {producers['graded']} of {producers['total']}; "
        f"at Level 2: {levels['2']}; at Level 1: {levels['1']}; "
        f"at Level 0: {levels['0']}; below Level 0: {levels['none']}; "
        f"not graded: {producers['total'] - producers['graded']}",
    ]
    for row in producers["rows"]:
        repo = row["repo"]
        if row["kind"] == "graded":
            date = row["updated_at"][:10]
            lines.append(f"{repo}  level {row['level']}  next {row['next']}  checked {date}")
        elif row["kind"] == "not_graded":
            lines.append(f"{repo}  not graded: {row['reason']}")
        else:
            lines.append(f"{repo}  UNREADABLE: {row['reason']}")
    for row in report["readers"]:
        repo = row["repo"]
        kind = row["kind"]
        if kind == "unreadable":
            lines.append(f"{repo}  UNREADABLE: {row['reason']}")
        elif kind == "none":
            lines.append(f"{repo}  declares no joins")
        else:
            lines.append(
                f"{repo}  declared {row['declared']}  passing {row['passing']}  main {row['main']}"
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Interop joins, recipes, producer levels and standards stages."
    )
    parser.add_argument(
        "--readers-config",
        type=Path,
        default=DEFAULT_READERS_CONFIG,
        help="Path to interop_readers.json",
    )
    parser.add_argument(
        "--program-config",
        type=Path,
        default=DEFAULT_PROGRAM_CONFIG,
        help="Path to interop_program.json",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--text", action="store_true", help="Print human-readable report (default).")
    group.add_argument("--json", action="store_true", help="Print JSON report.")
    args = parser.parse_args(argv)

    readers, recipes = _load_readers_config(args.readers_config)
    program = _load_program_config(args.program_config)
    report = assess_readers(readers)
    report["recipes"] = None
    if recipes is not None:
        try:
            report["recipes"] = assess_recipes(recipes)
        except ReaderUnreadable as exc:
            report["recipes"] = {"unreadable": exc.reason}
            report["unreadable"].append({"repo": exc.repo, "reason": exc.reason})
    report["producers"] = assess_producers(program["producers"])
    report["stage"] = assess_stage(report, program)
    for row in report["producers"]["rows"]:
        if row["kind"] == "unreadable":
            entry = {"repo": row["repo"], "reason": row["reason"]}
            if entry not in report["unreadable"]:
                report["unreadable"].append(entry)

    if args.json:
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
    else:
        sys.stdout.write(format_text(report))

    return 2 if report["unreadable"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
