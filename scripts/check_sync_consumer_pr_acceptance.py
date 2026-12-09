#!/usr/bin/env python3
"""Live acceptance probes for Trend_Model_Project#6300 (Workflows issue #5836)."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import api_client  # noqa: E402
from scripts.runner_lib import sync_consumer_pr_acceptance as scpa  # noqa: E402

WORKFLOWS_REPO = "stranske/Workflows"
MAINT71_WORKFLOW = "maint-71-merge-sync-prs.yml"
DEFAULT_FIXTURES_DIR = ROOT / "tests" / "fixtures" / "issue_5836"
_TOKEN_ENV_KEYS = (
    "GH_TOKEN",
    "GITHUB_TOKEN",
    "AGENTS_AUTOMATION_PAT",
    "WORKFLOWS_TOKEN",
)


def _github_token() -> str:
    for key in _TOKEN_ENV_KEYS:
        token = os.environ.get(key)
        if token:
            return token
    result = subprocess.run(
        ["gh", "auth", "token"],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _graphql(query: str, token: str) -> dict[str, Any]:
    payload = api_client._request_json(
        "POST", f"{api_client.GITHUB_API}/graphql", token, {"query": query}
    )
    if not isinstance(payload, dict):
        raise RuntimeError("GraphQL response is not a JSON object")
    if payload.get("errors"):
        raise RuntimeError(f"GraphQL errors: {payload['errors']}")
    return payload


def fetch_consumer_pr_graphql(token: str) -> dict[str, Any]:
    return _graphql(scpa.CONSUMER_PR_ACCEPTANCE_QUERY, token)


def fetch_consumer_pr_graphql_task_query(token: str) -> dict[str, Any]:
    """Run the PR task GraphQL query via the REST GraphQL endpoint."""
    return _graphql(scpa.TASK_ACCEPTANCE_GRAPHQL_QUERY, token)


def fetch_consumer_pr_graphql_task_query_via_gh(token: str) -> dict[str, Any]:
    """Run the exact ``gh api graphql -f query=…`` probe from the #5836 task list."""
    return _gh_graphql_json(scpa.TASK_ACCEPTANCE_GRAPHQL_QUERY, token)


def task1_gh_api_argv() -> list[str]:
    """Argv for the checklist ``gh api graphql`` command (token via GH_TOKEN)."""
    return ["gh", "api", "graphql", "-f", f"query={scpa.TASK_ACCEPTANCE_GRAPHQL_QUERY}"]


def _gh_graphql_json(query: str, token: str) -> dict[str, Any]:
    env = {**os.environ, "GH_TOKEN": token}
    result = subprocess.run(
        ["gh", "api", "graphql", "-f", f"query={query}"],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    payload = json.loads(result.stdout)
    if not isinstance(payload, dict):
        raise RuntimeError("gh graphql output is not a JSON object")
    if payload.get("errors"):
        raise RuntimeError(f"GraphQL errors: {payload['errors']}")
    return payload


def probe_consumer_pr(
    token: str,
    *,
    graphql_payload: dict[str, Any] | None = None,
) -> tuple[bool, list[str], dict[str, Any]]:
    payload = graphql_payload if graphql_payload is not None else fetch_consumer_pr_graphql(token)
    ok, reasons = scpa.evaluate_consumer_pr_graphql(payload)
    facts = scpa.consumer_pr_acceptance_facts(payload)
    pull_request = scpa.parse_graphql_pull_request(payload)
    threads = pull_request.get("reviewThreads", {}).get("nodes", [])
    thread_summaries: list[dict[str, Any]] = []
    if isinstance(threads, list):
        for node in threads:
            if not isinstance(node, dict):
                continue
            comment_nodes = (node.get("comments") or {}).get("nodes") or []
            first_comment = comment_nodes[0] if comment_nodes else {}
            thread_summaries.append(
                {
                    "path": node.get("path"),
                    "isResolved": node.get("isResolved"),
                    "comment_url": (
                        first_comment.get("url") if isinstance(first_comment, dict) else None
                    ),
                },
            )
    details = {
        **facts,
        "review_threads": thread_summaries,
    }
    return ok, reasons, details


def probe_consumer_pr_task_graphql(
    token: str,
    *,
    graphql_payload: dict[str, Any] | None = None,
) -> tuple[bool, list[str], dict[str, Any]]:
    """Run PR task #1 fields only (exact TASK_ACCEPTANCE_GRAPHQL_QUERY)."""
    fetch_source = "fixture" if graphql_payload is not None else "gh_cli"
    if graphql_payload is not None:
        payload = graphql_payload
    else:
        payload = fetch_consumer_pr_graphql_task_query_via_gh(token)
    ok, reasons = scpa.evaluate_consumer_pr_graphql(payload)
    reasons = list(reasons)
    facts = scpa.consumer_pr_acceptance_facts(payload)
    details = {
        **facts,
        "query": "TASK_ACCEPTANCE_GRAPHQL_QUERY",
        "fetch_source": fetch_source,
        "gh_api_argv": task1_gh_api_argv(),
    }
    if graphql_payload is None:
        rest_head: str | None = None
        rest_error: str | None = None
        try:
            rest_payload = fetch_consumer_pr_graphql_task_query(token)
            rest_head = str(
                scpa.parse_graphql_pull_request(rest_payload).get("headRefOid") or "",
            )
            task_head = str(scpa.parse_graphql_pull_request(payload).get("headRefOid") or "")
            details["rest_head_ref_oid"] = rest_head
            if rest_head and task_head and rest_head != task_head:
                ok = False
                reasons.append(
                    f"REST GraphQL headRefOid {rest_head!r} != gh cli headRefOid {task_head!r}",
                )
        except (OSError, RuntimeError, ValueError) as exc:
            rest_error = str(exc)
        if rest_error:
            details["rest_graphql_error"] = rest_error
    return ok, reasons, details


def _gh_latest_maint71_database_id(token: str) -> int:
    """Mirror PR task #2: gh run list … --json databaseId -q '.[0].databaseId'."""
    env = {**os.environ, "GH_TOKEN": token}
    result = subprocess.run(
        [
            "gh",
            "run",
            "list",
            "--repo",
            WORKFLOWS_REPO,
            "--workflow",
            MAINT71_WORKFLOW,
            "--limit",
            "1",
            "--json",
            "databaseId",
            "-q",
            ".[0].databaseId",
        ],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    text = (result.stdout or "").strip()
    if not text:
        raise RuntimeError("gh run list returned empty databaseId")
    return int(text)


def _latest_maint71_run(token: str) -> dict[str, Any]:
    owner, repo = WORKFLOWS_REPO.split("/", 1)
    path = f"/repos/{owner}/{repo}/actions/workflows/{MAINT71_WORKFLOW}/runs?per_page=1"
    data = api_client._request_json("GET", f"{api_client.GITHUB_API}{path}", token, payload=None)
    if not isinstance(data, dict):
        raise RuntimeError("workflow runs response is not a JSON object")
    runs = data.get("workflow_runs")
    if not isinstance(runs, list) or not runs:
        raise RuntimeError("no maint-71 workflow runs found")
    run = runs[0]
    if not isinstance(run, dict):
        raise RuntimeError("workflow run entry is not an object")
    return run


def _maint71_run_log(database_id: int, token: str) -> str:
    env = {**os.environ, "GH_TOKEN": token}
    result = subprocess.run(
        [
            "gh",
            "run",
            "view",
            str(database_id),
            "--repo",
            WORKFLOWS_REPO,
            "--log",
        ],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    return result.stdout


def probe_maint71(token: str) -> tuple[bool, list[str], dict[str, Any]]:
    run = _latest_maint71_run(token)
    database_id = scpa.workflow_run_database_id(run)
    conclusion = str(run.get("conclusion") or "")
    log_text = _maint71_run_log(database_id, token)
    ok, reasons = scpa.evaluate_maint71_run(conclusion, log_text)
    gh_cli_database_id: int | None = None
    gh_cli_error: str | None = None
    try:
        gh_cli_database_id = _gh_latest_maint71_database_id(token)
    except (
        OSError,
        subprocess.CalledProcessError,
        ValueError,
        RuntimeError,
    ) as exc:
        gh_cli_error = str(exc)
    details = {
        "database_id": database_id,
        "conclusion": conclusion,
        "mentions_consumer_pr": scpa.CONSUMER_PR_REF in log_text,
        "mentions_blocked_discussion": scpa.BLOCKED_DISCUSSION_ID in log_text,
        "gh_cli_database_id": gh_cli_database_id,
    }
    if gh_cli_error:
        details["gh_cli_database_id_error"] = gh_cli_error
    elif gh_cli_database_id is not None and gh_cli_database_id != database_id:
        ok = False
        reasons = list(reasons)
        reasons.append(
            f"REST database_id {database_id} != gh run list databaseId {gh_cli_database_id}",
        )
    return ok, reasons, details


def _all_issue_comments(repo: str, issue_number: int, token: str) -> list[dict[str, Any]]:
    comments: list[dict[str, Any]] = []
    page = 1
    while True:
        owner, name = repo.split("/", 1)
        path = f"/repos/{owner}/{name}/issues/{issue_number}/comments" f"?per_page=100&page={page}"
        batch = api_client._request_json(
            "GET", f"{api_client.GITHUB_API}{path}", token, payload=None
        )
        if not isinstance(batch, list) or not batch:
            break
        comments.extend(item for item in batch if isinstance(item, dict))
        if len(batch) < 100:
            break
        page += 1
    return comments


def probe_handoff_timing(token: str) -> tuple[bool, list[str], dict[str, Any]]:
    comments = _all_issue_comments(scpa.HANDOFF_ISSUE, scpa.HANDOFF_ISSUE_NUMBER, token)
    payload = fetch_consumer_pr_graphql(token)
    return scpa.evaluate_handoff_timing(comments, payload)


def replay_fixtures(fixtures_dir: Path) -> tuple[bool, list[str], dict[str, Any]]:
    """Offline replay of #5836 probes using checked-in JSON/log fixtures."""
    reports: dict[str, Any] = {}
    failures: list[str] = []

    satisfied_path = fixtures_dir / "graphql_satisfied.json"
    stale_path = fixtures_dir / "graphql_stale_unresolved.json"
    log_path = fixtures_dir / "maint71_log_good.txt"
    handoff_path = fixtures_dir / "handoff_comments_good.json"

    satisfied = json.loads(satisfied_path.read_text(encoding="utf-8"))
    stale = json.loads(stale_path.read_text(encoding="utf-8"))
    log_text = log_path.read_text(encoding="utf-8")
    handoff_comments = json.loads(handoff_path.read_text(encoding="utf-8"))

    ok_fresh, reasons_fresh = scpa.evaluate_consumer_pr_graphql(satisfied)
    reports["consumer_pr_satisfied_fixture"] = {"ok": ok_fresh, "reasons": reasons_fresh}
    if not ok_fresh:
        failures.append("graphql_satisfied.json should pass consumer-pr acceptance")

    ok_stale, reasons_stale = scpa.evaluate_consumer_pr_graphql(stale)
    reports["consumer_pr_stale_fixture"] = {"ok": ok_stale, "reasons": reasons_stale}
    if ok_stale:
        failures.append("graphql_stale_unresolved.json should fail consumer-pr acceptance")

    ok_maint71, reasons_maint71 = scpa.evaluate_maint71_run("success", log_text)
    reports["maint71_log_fixture"] = {"ok": ok_maint71, "reasons": reasons_maint71}
    if not ok_maint71:
        failures.append("maint71_log_good.txt should pass maint-71 acceptance")

    ok_handoff, reasons_handoff, details_handoff = scpa.evaluate_handoff_timing(
        handoff_comments,
        satisfied,
    )
    reports["handoff_timing_fixture"] = {
        "ok": ok_handoff,
        "reasons": reasons_handoff,
        "details": details_handoff,
    }
    if not ok_handoff:
        failures.append("handoff_comments_good.json should pass handoff-timing acceptance")

    return (not failures, failures, reports)


def _tasks_for_verify(
    task_id: str | None,
) -> tuple[list[dict[str, str]], list[tuple[str, Any]]]:
    """Return (checklist entries, live probe callables) optionally filtered by task id."""
    live_probes: list[tuple[str, Any]] = [
        ("consumer_pr_graphql", probe_consumer_pr_task_graphql),
        ("maint71_log", probe_maint71),
        ("handoff_timing", probe_handoff_timing),
    ]
    entries = list(scpa.TASK_CHECKLIST)
    if task_id is None:
        return entries, live_probes
    filtered_entries = [entry for entry in entries if entry["id"] == task_id]
    if not filtered_entries:
        known = ", ".join(entry["id"] for entry in entries)
        raise ValueError(f"unknown --task-id {task_id!r}; expected one of: {known}")
    filtered_probes = [item for item in live_probes if item[0] == task_id]
    return filtered_entries, filtered_probes


def verify_acceptance_live(token: str) -> tuple[bool, dict[str, Any]]:
    """Run the two PR acceptance criteria (live GraphQL + latest maint-71 log)."""
    graphql_ok, graphql_reasons, graphql_details = probe_consumer_pr_task_graphql(token)
    maint_ok, maint_reasons, maint_details = probe_maint71(token)
    criteria = [
        {
            **scpa.ACCEPTANCE_CHECKLIST[0],
            "ok": graphql_ok,
            "reasons": graphql_reasons,
            "details": graphql_details,
        },
        {
            **scpa.ACCEPTANCE_CHECKLIST[1],
            "ok": maint_ok,
            "reasons": maint_reasons,
            "details": maint_details,
        },
    ]
    all_ok = graphql_ok and maint_ok
    return all_ok, {"mode": "live", "ok": all_ok, "criteria": criteria}


def verify_acceptance_offline(fixtures_dir: Path) -> tuple[bool, dict[str, Any]]:
    """Offline stand-in for the two PR acceptance criteria."""
    stale = json.loads((fixtures_dir / "graphql_stale_unresolved.json").read_text(encoding="utf-8"))
    resolved_path = fixtures_dir / "graphql_resolved_advanced_head.json"
    resolved = json.loads(resolved_path.read_text(encoding="utf-8"))
    log_text = (fixtures_dir / "maint71_log_good.txt").read_text(encoding="utf-8")
    blocked_log_text = (fixtures_dir / "maint71_log_blocked_discussion.txt").read_text(
        encoding="utf-8",
    )

    graphql_ok, graphql_reasons, graphql_details = probe_consumer_pr_task_graphql(
        "offline",
        graphql_payload=resolved,
    )
    stale_ok, stale_reasons, _ = probe_consumer_pr_task_graphql(
        "offline",
        graphql_payload=stale,
    )
    graphql_acceptance = graphql_ok and not stale_ok
    graphql_reasons_out = list(graphql_reasons)
    if stale_ok:
        graphql_reasons_out.append(
            "graphql_stale_unresolved.json should fail GraphQL acceptance",
        )
    graphql_details = {
        **graphql_details,
        "positive_fixture": "graphql_resolved_advanced_head.json",
        "stale_fixture_rejected": not stale_ok,
        "stale_probe_reasons": stale_reasons,
    }

    maint_ok, maint_reasons = scpa.evaluate_maint71_run("success", log_text)
    blocked_fails = not scpa.evaluate_maint71_merge_log(blocked_log_text)[0]
    maint_acceptance = maint_ok and blocked_fails

    criteria = [
        {
            **scpa.ACCEPTANCE_CHECKLIST[0],
            "ok": graphql_acceptance,
            "reasons": graphql_reasons_out,
            "details": graphql_details,
        },
        {
            **scpa.ACCEPTANCE_CHECKLIST[1],
            "ok": maint_acceptance,
            "reasons": maint_reasons,
            "details": {
                "log_fixture": "maint71_log_good.txt",
                "blocked_log_fixture_fails": blocked_fails,
            },
        },
    ]
    all_ok = graphql_acceptance and maint_acceptance
    return all_ok, {"mode": "offline", "ok": all_ok, "criteria": criteria}


def verify_tasks_live(
    token: str,
    *,
    task_id: str | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Run the three #5836 PR tasks via probes and return a structured checklist report."""
    checklist: dict[str, Any] = {"mode": "live", "tasks": []}
    if task_id:
        checklist["task_id"] = task_id
    all_ok = True

    entries, live_probes = _tasks_for_verify(task_id)
    for entry, (_probe_id, probe_fn) in zip(entries, live_probes, strict=True):
        ok, reasons, details = probe_fn(token)
        checklist["tasks"].append(
            {
                **entry,
                "ok": ok,
                "reasons": reasons,
                "details": details,
            },
        )
        if not ok:
            all_ok = False

    checklist["ok"] = all_ok
    return all_ok, checklist


def _offline_consumer_pr_graphql_task(
    *,
    satisfied: dict[str, Any],
    stale: dict[str, Any],
    resolved: dict[str, Any] | None,
) -> tuple[bool, list[str], dict[str, Any]]:
    """Replay task #1 through the same probe used for live ``consumer-pr-task`` runs."""
    positive = resolved if resolved is not None else satisfied
    positive_name = (
        "graphql_resolved_advanced_head.json" if resolved is not None else "graphql_satisfied.json"
    )
    ok_pass, reasons_pass, details_pass = probe_consumer_pr_task_graphql(
        "offline",
        graphql_payload=positive,
    )
    ok_stale, reasons_stale, _ = probe_consumer_pr_task_graphql(
        "offline",
        graphql_payload=stale,
    )
    consumer_ok = ok_pass and not ok_stale
    reasons: list[str] = []
    if not ok_pass:
        reasons.extend(reasons_pass)
    if ok_stale:
        reasons.append("graphql_stale_unresolved.json should fail the task-1 GraphQL probe")
    details = {
        **details_pass,
        "positive_fixture": positive_name,
        "stale_fixture": "graphql_stale_unresolved.json",
        "stale_probe_passed": ok_stale,
        "stale_probe_reasons": reasons_stale,
    }
    return consumer_ok, reasons, details


def verify_tasks_offline(
    fixtures_dir: Path,
    *,
    task_id: str | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Offline stand-in for the three #5836 tasks using checked-in fixtures."""
    satisfied = json.loads((fixtures_dir / "graphql_satisfied.json").read_text(encoding="utf-8"))
    stale = json.loads((fixtures_dir / "graphql_stale_unresolved.json").read_text(encoding="utf-8"))
    resolved_path = fixtures_dir / "graphql_resolved_advanced_head.json"
    resolved = (
        json.loads(resolved_path.read_text(encoding="utf-8")) if resolved_path.is_file() else None
    )
    log_text = (fixtures_dir / "maint71_log_good.txt").read_text(encoding="utf-8")
    blocked_log_path = fixtures_dir / "maint71_log_blocked_discussion.txt"
    blocked_log_text = (
        blocked_log_path.read_text(encoding="utf-8") if blocked_log_path.is_file() else ""
    )
    handoff_comments = json.loads(
        (fixtures_dir / "handoff_comments_good.json").read_text(encoding="utf-8"),
    )

    consumer_ok, consumer_reasons, consumer_details = _offline_consumer_pr_graphql_task(
        satisfied=satisfied,
        stale=stale,
        resolved=resolved,
    )

    maint_ok, maint_reasons = scpa.evaluate_maint71_run("success", log_text)
    blocked_log_fails = True
    if blocked_log_text:
        blocked_log_fails = not scpa.evaluate_maint71_merge_log(blocked_log_text)[0]
    handoff_ok, handoff_reasons, handoff_details = scpa.evaluate_handoff_timing(
        handoff_comments,
        satisfied,
    )
    handoff_jq = scpa.handoff_created_at_for_task_jq(handoff_comments)

    tasks = [
        {
            **scpa.TASK_CHECKLIST[0],
            "ok": consumer_ok,
            "reasons": consumer_reasons,
            "details": consumer_details,
        },
        {
            **scpa.TASK_CHECKLIST[1],
            "ok": maint_ok and blocked_log_fails,
            "reasons": maint_reasons,
            "details": {
                "log_fixture": "maint71_log_good.txt",
                "blocked_log_fixture_fails": blocked_log_fails,
            },
        },
        {
            **scpa.TASK_CHECKLIST[2],
            "ok": handoff_ok,
            "reasons": handoff_reasons,
            "details": {**handoff_details, "jq_handoff_created_at": handoff_jq},
        },
    ]
    if task_id is not None:
        tasks = [task for task in tasks if task["id"] == task_id]
        if not tasks:
            known = ", ".join(entry["id"] for entry in scpa.TASK_CHECKLIST)
            raise ValueError(f"unknown --task-id {task_id!r}; expected one of: {known}")
    all_ok = all(task["ok"] for task in tasks)
    report: dict[str, Any] = {"mode": "offline", "ok": all_ok, "tasks": tasks}
    if task_id:
        report["task_id"] = task_id
    return all_ok, report


def _run_probe(name: str, ok: bool, reasons: list[str]) -> int:
    if ok:
        print(f"{name}: PASS")
        return 0
    print(f"{name}: FAIL", file=sys.stderr)
    for reason in reasons:
        print(f"  - {reason}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "probe",
        nargs="?",
        choices=("consumer-pr", "consumer-pr-task", "maint71", "handoff-timing", "all"),
        default="all",
        help="which live probe to run (default: all)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit structured JSON instead of human-readable lines",
    )
    parser.add_argument(
        "--replay-fixtures",
        action="store_true",
        help="run offline fixture replay (no GitHub token); for CI and keepalive without PAT",
    )
    parser.add_argument(
        "--verify-tasks",
        action="store_true",
        help="run the three PR task checklist probes (live with token, or offline with --offline)",
    )
    parser.add_argument(
        "--verify-acceptance",
        action="store_true",
        help="run the two PR acceptance criteria (live with token, or offline with --offline)",
    )
    parser.add_argument(
        "--snapshot",
        action="store_true",
        help="with consumer-pr-task, print human-readable GraphQL fields (uses --graphql-file if set)",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="with --verify-tasks, use fixtures instead of live GitHub APIs",
    )
    parser.add_argument(
        "--fixtures-dir",
        type=Path,
        default=DEFAULT_FIXTURES_DIR,
        help="directory with issue_5836 replay fixtures (default: tests/fixtures/issue_5836)",
    )
    parser.add_argument(
        "--task-id",
        choices=tuple(entry["id"] for entry in scpa.TASK_CHECKLIST),
        help="with --verify-tasks, run a single PR checklist task (default: all three)",
    )
    parser.add_argument(
        "--graphql-file",
        type=Path,
        help="evaluate consumer-pr / consumer-pr-task from this GraphQL JSON file (no live API)",
    )
    args = parser.parse_args(argv)

    if args.verify_acceptance:
        if args.offline:
            ok, report = verify_acceptance_offline(args.fixtures_dir)
        else:
            try:
                token = _github_token()
            except (OSError, subprocess.CalledProcessError) as exc:
                print(f"GitHub authentication required: {exc}", file=sys.stderr)
                return 2
            ok, report = verify_acceptance_live(token)
        if args.json:
            print(json.dumps({"verify_acceptance": report}, indent=2))
        else:
            for criterion in report["criteria"]:
                status = "PASS" if criterion["ok"] else "FAIL"
                print(f"{criterion['id']}: {status}")
                if criterion.get("reasons"):
                    for reason in criterion["reasons"]:
                        print(f"  - {reason}", file=sys.stderr)
        return 0 if ok else 1

    if args.verify_tasks:
        if args.offline:
            try:
                ok, report = verify_tasks_offline(args.fixtures_dir, task_id=args.task_id)
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
        else:
            try:
                token = _github_token()
            except (OSError, subprocess.CalledProcessError) as exc:
                print(f"GitHub authentication required: {exc}", file=sys.stderr)
                return 2
            try:
                ok, report = verify_tasks_live(token, task_id=args.task_id)
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
        if args.json:
            print(json.dumps({"verify_tasks": report}, indent=2))
        else:
            for task in report["tasks"]:
                status = "PASS" if task["ok"] else "FAIL"
                print(f"{task['id']}: {status}")
                if task.get("reasons"):
                    for reason in task["reasons"]:
                        print(f"  - {reason}", file=sys.stderr)
        return 0 if ok else 1

    if args.replay_fixtures:
        ok, failures, reports = replay_fixtures(args.fixtures_dir)
        if args.json:
            print(
                json.dumps({"replay_fixtures": reports, "ok": ok, "failures": failures}, indent=2)
            )
        else:
            for name, report in reports.items():
                status = "PASS" if report.get("ok") else "FAIL"
                print(f"{name}: {status}")
            for failure in failures:
                print(f"replay-fixtures: {failure}", file=sys.stderr)
        return 0 if ok else 1

    graphql_file_payload: dict[str, Any] | None = None
    if args.graphql_file:
        loaded = json.loads(args.graphql_file.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            print("--graphql-file must contain a JSON object", file=sys.stderr)
            return 2
        graphql_file_payload = loaded

    token = ""
    if graphql_file_payload is None:
        try:
            token = _github_token()
        except (OSError, subprocess.CalledProcessError) as exc:
            print(f"GitHub authentication required: {exc}", file=sys.stderr)
            return 2

    def _consumer_pr_probe(tok: str) -> tuple[bool, list[str], dict[str, Any]]:
        return probe_consumer_pr(tok, graphql_payload=graphql_file_payload)

    def _consumer_pr_task_probe(tok: str) -> tuple[bool, list[str], dict[str, Any]]:
        return probe_consumer_pr_task_graphql(tok, graphql_payload=graphql_file_payload)

    probes = {
        "consumer-pr": _consumer_pr_probe,
        "consumer-pr-task": _consumer_pr_task_probe,
        "maint71": probe_maint71,
        "handoff-timing": probe_handoff_timing,
    }
    selected = list(probes) if args.probe == "all" else [args.probe]
    if graphql_file_payload is not None:
        selected = [name for name in selected if name in ("consumer-pr", "consumer-pr-task")]
        if not selected:
            print(
                "--graphql-file only applies to consumer-pr and consumer-pr-task probes",
                file=sys.stderr,
            )
            return 2

    results: dict[str, Any] = {}
    exit_code = 0
    for name in selected:
        ok, reasons, details = probes[name](token)
        results[name] = {"ok": ok, "reasons": reasons, "details": details}
        if not args.json:
            exit_code = max(exit_code, _run_probe(name, ok, reasons))
            if args.snapshot and name == "consumer-pr-task":
                payload = graphql_file_payload
                if payload is None:
                    payload = fetch_consumer_pr_graphql_task_query_via_gh(token)
                print(scpa.format_graphql_task_snapshot(payload))
            if name == "handoff-timing" and details.get("handoff_created_at"):
                print(
                    "handoff-timing: "
                    f"handoff_created_at={details['handoff_created_at']} "
                    f"head_committed_at={details.get('head_committed_at')} "
                    f"head_ref_oid={details.get('head_ref_oid')}",
                )

    if args.json:
        print(json.dumps({"probes": results}, indent=2))
        exit_code = 0 if all(item["ok"] for item in results.values()) else 1

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
