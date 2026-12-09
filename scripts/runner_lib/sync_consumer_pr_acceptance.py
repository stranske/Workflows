"""Pure helpers for issue #5836 / Trend_Model_Project#6300 live sync acceptance checks."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from typing import Any

STALE_HEAD_PREFIX = "5865cf6757bd"
INTEROP_SELF_CHECK_PATH = "scripts/interop_self_check.py"
CONSUMER_PR_REF = "stranske/Trend_Model_Project#6300"
BLOCKED_DISCUSSION_ID = "discussion_r4851080309"
HANDOFF_ISSUE = "stranske/Workflows"
HANDOFF_ISSUE_NUMBER = 5809
HANDOFF_BODY_RE = re.compile(r"sync-core/v1 handoff")
# Exact query from issue #5836 / PR task list (gh api graphql …).
TASK_ACCEPTANCE_GRAPHQL_QUERY = (
    'query { repository(owner:"stranske", name:"Trend_Model_Project") {'
    " pullRequest(number:6300) { headRefOid"
    " reviewThreads(first:20) { nodes { isResolved path"
    " comments(first:1) { nodes { url } } } } } } }"
)


def normalize_graphql_query(query: str) -> str:
    """Collapse whitespace so PR-body and module query strings can be compared."""
    return " ".join((query or "").split())


def workflow_run_database_id(run: dict[str, Any]) -> int:
    """Database ID used by ``gh run view`` (matches ``gh run list --json databaseId``)."""
    for key in ("database_id", "databaseId", "id"):
        value = run.get(key)
        if value is not None and str(value).strip():
            return int(value)
    raise ValueError("workflow run object has no database id field")


# Superset used by live probes (adds head commit time for handoff-timing).
CONSUMER_PR_ACCEPTANCE_QUERY = (
    'query { repository(owner:"stranske", name:"Trend_Model_Project") {'
    " pullRequest(number:6300) { headRefOid"
    " commits(last:1) { nodes { commit { committedDate } } }"
    " reviewThreads(first:20) { nodes { isResolved path"
    " comments(first:1) { nodes { url } } } } } } }"
)


def _interop_threads(threads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [thread for thread in threads if thread.get("path") == INTEROP_SELF_CHECK_PATH]


def interop_self_check_threads_satisfied(threads: list[dict[str, Any]]) -> bool:
    """True when no interop_self_check thread exists or every such thread is resolved."""
    matching = _interop_threads(threads)
    if not matching:
        return True
    return all(bool(thread.get("isResolved")) for thread in matching)


def head_ref_advanced(head_ref_oid: str, *, stale_prefix: str = STALE_HEAD_PREFIX) -> bool:
    """True when headRefOid is present and no longer matches the known stale prefix."""
    oid = (head_ref_oid or "").strip()
    if not oid:
        return False
    return not oid.startswith(stale_prefix)


def parse_graphql_pull_request(payload: dict[str, Any]) -> dict[str, Any]:
    """Return pullRequest object from a GitHub GraphQL API JSON body."""
    pull_request = payload.get("data", {}).get("repository", {}).get("pullRequest")
    if not isinstance(pull_request, dict):
        raise ValueError("graphql payload missing data.repository.pullRequest")
    return pull_request


def graphql_task_snapshot(payload: dict[str, Any]) -> dict[str, Any]:
    """Fields operators inspect from the task-1 ``gh api graphql`` response."""
    facts = consumer_pr_acceptance_facts(payload)
    return {
        "headRefOid": facts["head_ref_oid"],
        "interop_self_check_threads": facts["interop_self_check_threads"],
        "acceptance_met": facts["acceptance_met"],
    }


def format_graphql_task_snapshot(payload: dict[str, Any]) -> str:
    """Human-readable lines for keepalive comments and operator reconciliation."""
    snapshot = graphql_task_snapshot(payload)
    lines = [
        f"headRefOid: {snapshot['headRefOid']}",
        f"acceptance_met: {snapshot['acceptance_met']}",
    ]
    threads = snapshot.get("interop_self_check_threads") or []
    if not threads:
        lines.append(f"interop {INTEROP_SELF_CHECK_PATH}: (no review thread)")
    else:
        for thread in threads:
            lines.append(
                "interop {path}: isResolved={resolved} url={url}".format(
                    path=thread.get("path"),
                    resolved=thread.get("isResolved"),
                    url=thread.get("comment_url"),
                ),
            )
    return "\n".join(lines)


def consumer_pr_acceptance_facts(
    payload: dict[str, Any],
    *,
    stale_head_prefix: str = STALE_HEAD_PREFIX,
    interop_path: str = INTEROP_SELF_CHECK_PATH,
) -> dict[str, Any]:
    """Structured fields for Trend_Model_Project#6300 GraphQL acceptance criteria."""
    pull_request = parse_graphql_pull_request(payload)
    head = str(pull_request.get("headRefOid") or "")
    threads_nodes = pull_request.get("reviewThreads", {}).get("nodes", [])
    if not isinstance(threads_nodes, list):
        raise ValueError("reviewThreads.nodes must be a list")
    threads = [node for node in threads_nodes if isinstance(node, dict)]
    interop_threads: list[dict[str, Any]] = []
    for thread in threads:
        if thread.get("path") != interop_path:
            continue
        comment_nodes = (thread.get("comments") or {}).get("nodes") or []
        first_comment = comment_nodes[0] if comment_nodes else {}
        interop_threads.append(
            {
                "path": thread.get("path"),
                "isResolved": thread.get("isResolved"),
                "comment_url": (
                    first_comment.get("url") if isinstance(first_comment, dict) else None
                ),
            },
        )
    head_advanced = head_ref_advanced(head, stale_prefix=stale_head_prefix)
    interop_satisfied = interop_self_check_threads_satisfied(threads)
    return {
        "head_ref_oid": head,
        "head_ref_advanced": head_advanced,
        "stale_head_prefix": stale_head_prefix,
        "interop_self_check_threads": interop_threads,
        "interop_threads_satisfied": interop_satisfied,
        "acceptance_met": head_advanced and interop_satisfied,
    }


def evaluate_consumer_pr_graphql(
    payload: dict[str, Any],
    *,
    stale_head_prefix: str = STALE_HEAD_PREFIX,
    interop_path: str = INTEROP_SELF_CHECK_PATH,
) -> tuple[bool, list[str]]:
    """Check Trend_Model_Project#6300 head and interop_self_check review-thread acceptance."""
    reasons: list[str] = []
    pull_request = parse_graphql_pull_request(payload)
    head = str(pull_request.get("headRefOid") or "")
    threads_nodes = pull_request.get("reviewThreads", {}).get("nodes", [])
    if not isinstance(threads_nodes, list):
        raise ValueError("reviewThreads.nodes must be a list")
    threads = [node for node in threads_nodes if isinstance(node, dict)]

    if not head_ref_advanced(head, stale_prefix=stale_head_prefix):
        reasons.append(
            f"headRefOid {head or '<empty>'!r} still matches stale prefix {stale_head_prefix!r}",
        )

    interop_threads = [thread for thread in threads if thread.get("path") == interop_path]
    if interop_threads and not all(thread.get("isResolved") for thread in interop_threads):
        unresolved = [
            f"{thread.get('path')!r} isResolved={thread.get('isResolved')!r}"
            for thread in interop_threads
            if not thread.get("isResolved")
        ]
        reasons.append(f"unresolved interop review thread(s): {', '.join(unresolved)}")

    return (not reasons, reasons)


def _comment_created_at(comment: dict[str, Any]) -> str | None:
    """REST uses created_at; some jq snippets incorrectly say createdAt."""
    for key in ("created_at", "createdAt"):
        value = comment.get(key)
        if value:
            return str(value)
    return None


def latest_handoff_created_at(comments: list[dict[str, Any]]) -> str | None:
    """Return created_at of the last sync-core handoff comment on the tracking issue."""
    matching = [
        comment for comment in comments if HANDOFF_BODY_RE.search(str(comment.get("body") or ""))
    ]
    if not matching:
        return None
    return _comment_created_at(matching[-1])


def handoff_created_at_for_task_jq(comments: list[dict[str, Any]]) -> str | None:
    """Mirror ``map(select(.body|test(...))) | .[-1].createdAt`` on REST issue comments."""
    return latest_handoff_created_at(comments)


# PR #5836 task list: exact operator commands (for reports and keepalive reconciliation).
ACCEPTANCE_CHECKLIST: tuple[dict[str, str], ...] = (
    {
        "id": "ac_consumer_pr_graphql",
        "title": (
            "Trend_Model_Project#6300 GraphQL: interop thread resolved/absent and head advanced"
        ),
        "shell_command": (
            'gh api graphql -f query=\'query { repository(owner:"stranske", '
            'name:"Trend_Model_Project") { pullRequest(number:6300) { headRefOid '
            "reviewThreads(first:20) { nodes { isResolved path "
            "comments(first:1) { nodes { url } } } } } } }'"
        ),
    },
    {
        "id": "ac_maint71_log",
        "title": "Latest maint-71 run succeeded and log omits blocked discussion",
        "shell_command": (
            "gh run list --repo stranske/Workflows --workflow maint-71-merge-sync-prs.yml "
            "--limit 1 --json databaseId -q '.[0].databaseId' && "
            "gh run view <id> --repo stranske/Workflows --log | "
            "rg 'Trend_Model_Project#6300|discussion_r4851080309'"
        ),
    },
)


TASK_CHECKLIST: tuple[dict[str, str], ...] = (
    {
        "id": "consumer_pr_graphql",
        "title": "Test PR #6300 head and review-thread state (GraphQL)",
        "shell_command": (
            'gh api graphql -f query=\'query { repository(owner:"stranske", '
            'name:"Trend_Model_Project") { pullRequest(number:6300) { headRefOid '
            "reviewThreads(first:20) { nodes { isResolved path "
            "comments(first:1) { nodes { url } } } } } } }'"
        ),
    },
    {
        "id": "maint71_log",
        "title": "Test latest maint-71-merge-sync-prs.yml log",
        "shell_command": (
            "gh run list --repo stranske/Workflows --workflow maint-71-merge-sync-prs.yml "
            "--limit 1 --json databaseId -q '.[0].databaseId' && "
            "gh run view <id> --repo stranske/Workflows --log | "
            "rg 'Trend_Model_Project#6300|discussion_r4851080309'"
        ),
    },
    {
        "id": "handoff_timing",
        "title": "Test handoff timing vs PR #6300 head update",
        "shell_command": (
            "gh api repos/stranske/Workflows/issues/5809/comments --jq "
            "'map(select(.body|test(\"sync-core/v1 handoff\"))) | .[-1].createdAt'"
        ),
    },
)


def head_commit_updated_at(payload: dict[str, Any]) -> str | None:
    """Read committedDate for the PR head commit from a GraphQL pullRequest payload."""
    pull_request = parse_graphql_pull_request(payload)
    nodes = pull_request.get("commits", {}).get("nodes", [])
    if not isinstance(nodes, list) or not nodes:
        return None
    head = nodes[-1]
    if not isinstance(head, dict):
        return None
    commit = head.get("commit")
    if not isinstance(commit, dict):
        return None
    committed = commit.get("committedDate")
    return str(committed) if committed else None


def evaluate_maint71_run(
    conclusion: str,
    log_text: str,
    *,
    consumer_ref: str = CONSUMER_PR_REF,
    blocked_discussion: str = BLOCKED_DISCUSSION_ID,
) -> tuple[bool, list[str]]:
    """Check maint-71 run succeeded and its log satisfies the consumer PR acceptance."""
    reasons: list[str] = []
    if (conclusion or "").strip().lower() != "success":
        reasons.append(f"maint-71 run conclusion is {conclusion!r}, expected 'success'")
    ok_log, log_reasons = evaluate_maint71_merge_log(
        log_text,
        consumer_ref=consumer_ref,
        blocked_discussion=blocked_discussion,
    )
    if not ok_log:
        reasons.extend(log_reasons)
    return (not reasons, reasons)


def evaluate_maint71_merge_log(
    log_text: str,
    *,
    consumer_ref: str = CONSUMER_PR_REF,
    blocked_discussion: str = BLOCKED_DISCUSSION_ID,
) -> tuple[bool, list[str]]:
    """Check maint-71 log lines for consumer PR presence and absence of the blocked thread."""
    reasons: list[str] = []
    if consumer_ref not in log_text:
        reasons.append(f"log missing consumer reference {consumer_ref!r}")
    if blocked_discussion in log_text:
        reasons.append(f"log still mentions blocked thread {blocked_discussion!r}")
    return (not reasons, reasons)


def _parse_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError(f"timestamp must include timezone: {value!r}")
    return parsed


def handoff_predates_head_update(
    handoff_created_at: str,
    head_updated_at: str,
) -> bool:
    """True when the sync-core handoff comment was posted before the PR head moved."""
    return _parse_utc(handoff_created_at) <= _parse_utc(head_updated_at)


def evaluate_handoff_timing(
    comments: list[dict[str, Any]],
    graphql_payload: dict[str, Any],
) -> tuple[bool, list[str], dict[str, Any]]:
    """Compare latest sync-core handoff time with the consumer PR head commit time."""
    details: dict[str, Any] = {
        "handoff_issue": f"{HANDOFF_ISSUE}#{HANDOFF_ISSUE_NUMBER}",
        "consumer_pr": CONSUMER_PR_REF,
    }
    reasons: list[str] = []
    handoff_at = latest_handoff_created_at(comments)
    details["handoff_created_at"] = handoff_at
    if not handoff_at:
        reasons.append("no sync-core/v1 handoff comment found on issue #5809")
        return False, reasons, details

    pull_request = parse_graphql_pull_request(graphql_payload)
    details["head_ref_oid"] = str(pull_request.get("headRefOid") or "")
    head_updated_at = head_commit_updated_at(graphql_payload)
    details["head_committed_at"] = head_updated_at
    if not head_updated_at:
        reasons.append("could not read PR #6300 head commit committedDate from GraphQL")
        return False, reasons, details

    details["handoff_predates_head"] = handoff_predates_head_update(handoff_at, head_updated_at)
    if not details["handoff_predates_head"]:
        reasons.append(
            f"handoff {handoff_at!r} is after head commit {head_updated_at!r}",
        )
    return (not reasons, reasons, details)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    graphql_cmd = sub.add_parser("graphql", help="Evaluate GraphQL pullRequest JSON from stdin")
    graphql_cmd.add_argument(
        "--stale-head-prefix",
        default=STALE_HEAD_PREFIX,
        help="headRefOid prefix that indicates the consumer sync PR has not refreshed yet",
    )

    log_cmd = sub.add_parser("maint71-log", help="Evaluate maint-71 run log text from stdin")
    log_cmd.add_argument("--consumer-ref", default=CONSUMER_PR_REF)
    log_cmd.add_argument("--blocked-discussion", default=BLOCKED_DISCUSSION_ID)

    handoff_cmd = sub.add_parser(
        "handoff-timing",
        help="Compare handoff comment time vs PR head update time (ISO-8601)",
    )
    handoff_cmd.add_argument("handoff_created_at")
    handoff_cmd.add_argument("head_updated_at")

    args = parser.parse_args(argv)
    if args.command == "graphql":
        payload = json.load(sys.stdin)
        ok, reasons = evaluate_consumer_pr_graphql(
            payload,
            stale_head_prefix=args.stale_head_prefix,
        )
    elif args.command == "maint71-log":
        log_text = sys.stdin.read()
        ok, reasons = evaluate_maint71_merge_log(
            log_text,
            consumer_ref=args.consumer_ref,
            blocked_discussion=args.blocked_discussion,
        )
    else:
        ok = handoff_predates_head_update(args.handoff_created_at, args.head_updated_at)
        reasons = [] if ok else ["handoff comment is after the PR head update"]

    if reasons:
        for reason in reasons:
            print(reason, file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
