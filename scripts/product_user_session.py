#!/usr/bin/env python3
"""Product user sessions: use a product as its owner would, then doubt every claim.

The weekly review reads the products; this lane runs them. One agent (the user)
runs the product with its own inputs and records each wrong or missing result as
a claim. A second agent (the doubter) gets only the claims and tries to disprove
each with its own input. Only what the doubter confirms becomes a review item.

Commands:

- ``next``: print the up to 3 products whose last session is oldest and more than
  28 days ago. Products without any session come first.
- ``check``: validate the user's and the doubter's result files. Every claim needs a
  command, a raw output line, ``path:line`` and a verdict.
- ``queue``: turn confirmed claims into review items in the format that
  ``scripts/upload_repo_review_issues.py`` files. Refuted, unconfirmed and
  intended claims, and claims matching an open issue, are left out. A claim
  matching a closed issue is kept and names that issue, because it reproduced again.
- ``report``: products used, claims, confirmed, already known, new, filed, and
  closed with a merged pull request, plus the stop-rule result.

The script starts no agents and checks no model capacity; the local caller does
that, as it does for the weekly review. See ``docs/ops/REPO_REVIEW_PROCESS.md``.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shlex
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

try:
    from scripts import upload_repo_review_issues as uploader
except ModuleNotFoundError:  # pragma: no cover - supports direct script execution.
    import upload_repo_review_issues as uploader  # type: ignore[no-redef]

DEFAULT_CONFIG = Path("config/product_user_sessions.json")
SESSION_SCHEMA = "product-user-session/v1"
SECOND_TESTER_SCHEMA = "product-second-tester/v1"
QUEUE_SCHEMA = "product-user-session-queue/v1"
SOURCE = "product-user-session"

USER_VERDICTS = ("wrong", "missing", "crash")
DOUBTER_VERDICTS = ("confirmed", "partly_confirmed", "refuted")
QUEUED_VERDICTS = ("confirmed", "partly_confirmed")
PRIORITIES = ("high", "normal", "low")
# Every claim, in both files, must carry these.
CLAIM_FIELDS = ("command", "raw_output", "location", "verdict")
SESSION_CLAIM_FIELDS = ("id", "title", "expected", *CLAIM_FIELDS)
SECOND_TESTER_CLAIM_FIELDS = ("id", *CLAIM_FIELDS)
LOCATION_RE = re.compile(r"^[^\s:]+:\d+(?:-\d+)?$")
# Share of the claim's distinctive title words that must appear in an issue citing the same file.
MATCH_TOKEN_SHARE = 0.5


# --- next -------------------------------------------------------------------


def load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def parse_date(value: str, *, where: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{where}: {value!r} is not a YYYY-MM-DD date") from exc


def due_products(config: dict[str, Any], today: dt.date) -> list[dict[str, Any]]:
    """Products due for a session, never-used first, then oldest session first."""
    if config.get("enabled") is not True:
        return []
    interval = int(config.get("interval_days", 28))
    limit = int(config.get("max_products_per_run", 3))
    due: list[tuple[tuple[int, str, str], dict[str, Any]]] = []
    for product in config.get("products", []):
        repo = str(product["repo"])
        last = product.get("last_session")
        if last is None:
            due.append(((0, "", repo.lower()), product))
            continue
        last_date = parse_date(str(last), where=f"{repo} last_session")
        if (today - last_date).days > interval:
            due.append(((1, last_date.isoformat(), repo.lower()), product))
    due.sort(key=lambda row: row[0])
    return [product for _, product in due[:limit]]


def format_next(config: dict[str, Any], today: dt.date) -> str:
    due = due_products(config, today)
    lines = [f"{len(due)} products due"]
    if config.get("enabled") is not True:
        lines[0] += " (switched off: enabled is false)"
    for product in due:
        last = product.get("last_session") or "never"
        commit = product.get("pinned_commit") or "none: pin the default-branch HEAD and record it"
        lines.append(f"{product['repo']}\tlast session: {last}\tpinned commit: {commit}")
    return "\n".join(lines)


# --- check ------------------------------------------------------------------


def _missing(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def claim_errors(claim: Any, *, label: str, index: int, fields: tuple[str, ...]) -> list[str]:
    if not isinstance(claim, dict):
        return [f"{label} claim {index}: not an object"]
    name = f"{label} claim {claim.get('id') or index}"
    errors = [f"{name}: missing {field}" for field in fields if _missing(claim.get(field))]
    location = claim.get("location")
    if not _missing(location) and not LOCATION_RE.match(str(location).strip()):
        errors.append(f"{name}: location {location!r} is not path:line")
    priority = claim.get("priority")
    if priority is not None and priority not in PRIORITIES:
        errors.append(f"{name}: priority {priority!r} is not one of {', '.join(PRIORITIES)}")
    return errors


def _claims(data: dict[str, Any], *, label: str, errors: list[str]) -> list[Any]:
    claims = data.get("claims")
    if not isinstance(claims, list):
        errors.append(f"{label}: missing claims list")
        return []
    return claims


def session_errors(session: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Problems in the user's session file, and the claim ids it defines."""
    errors = [
        f"session: missing {field}"
        for field in ("repo", "commit", "date")
        if _missing(session.get(field))
    ]
    ids: list[str] = []
    for index, claim in enumerate(_claims(session, label="session", errors=errors), start=1):
        errors.extend(
            claim_errors(claim, label="session", index=index, fields=SESSION_CLAIM_FIELDS)
        )
        if not isinstance(claim, dict):
            continue
        verdict = claim.get("verdict")
        if not _missing(verdict) and verdict not in USER_VERDICTS:
            errors.append(
                f"session claim {claim.get('id') or index}: verdict {verdict!r} is not one of "
                f"{', '.join(USER_VERDICTS)}"
            )
        if not _missing(claim.get("id")):
            if str(claim["id"]) in ids:
                errors.append(f"session claim {claim['id']}: duplicate id")
            ids.append(str(claim["id"]))
    return errors, ids


def second_tester_errors(
    second: dict[str, Any], session_repo: Any, session_ids: list[str]
) -> list[str]:
    """Problems in the doubter's file, including claims it skipped or invented."""
    errors: list[str] = []
    if _missing(second.get("repo")):
        errors.append("second tester: missing repo")
    elif not _missing(session_repo) and second["repo"] != session_repo:
        errors.append(
            f"second tester: repo {second['repo']!r} is not the session repo {session_repo!r}"
        )
    judged: set[str] = set()
    for index, claim in enumerate(_claims(second, label="second tester", errors=errors), start=1):
        errors.extend(
            claim_errors(
                claim, label="second tester", index=index, fields=SECOND_TESTER_CLAIM_FIELDS
            )
        )
        if not isinstance(claim, dict):
            continue
        name = f"second tester claim {claim.get('id') or index}"
        verdict = claim.get("verdict")
        if not _missing(verdict) and verdict not in DOUBTER_VERDICTS:
            errors.append(
                f"{name}: verdict {verdict!r} is not one of {', '.join(DOUBTER_VERDICTS)}"
            )
        if verdict == "partly_confirmed" and _missing(claim.get("confirmed_part")):
            errors.append(f"{name}: missing confirmed_part")
        if "intended_by" not in claim:
            errors.append(f"{name}: missing intended_by (null, or the document path:line)")
        elif claim["intended_by"] is not None and not LOCATION_RE.match(
            str(claim["intended_by"]).strip()
        ):
            errors.append(f"{name}: intended_by {claim['intended_by']!r} is not path:line")
        cid = claim.get("id")
        if _missing(cid):
            continue
        if str(cid) in judged:
            errors.append(f"{name}: duplicate id")
        judged.add(str(cid))
        if str(cid) not in session_ids:
            errors.append(f"{name}: not a claim in the session")
    errors.extend(
        f"second tester: no verdict for session claim {cid}"
        for cid in session_ids
        if cid not in judged
    )
    return errors


def check_results(session: dict[str, Any], second: dict[str, Any] | None) -> list[str]:
    """Every problem in the result files; an empty list means they are usable.

    Without the second tester's file only the session is checked (the user's own step).
    """
    errors, ids = session_errors(session)
    if second is not None:
        errors.extend(second_tester_errors(second, session.get("repo"), ids))
    return errors


# --- queue ------------------------------------------------------------------


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def _fence(text: str) -> str:
    fence = "~~~~" if "```" in text else "```"
    return f"{fence}\n{text.rstrip()}\n{fence}"


def _code(text: str) -> str:
    text = str(text).strip()
    return f"`` {text} ``" if "`" in text else f"`{text}`"


def find_known_issue(
    repo: str, title: str, location: str, issues: list[dict[str, Any]]
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Return (open match, closed match) for one claim.

    An issue matches on the uploader's per-item marker, on the exact title, or when it
    cites the claim's file and contains at least half of the claim title's distinctive
    words. Word overlap alone is not enough: on 2026-12-23 it matched different defects.
    """
    marker = uploader.item_marker(repo, title)
    path = location.split(":", 1)[0]
    wanted = uploader.duplicate_tokens(title)
    best: dict[str, tuple[float, dict[str, Any]]] = {}
    for issue in issues:
        body = str(issue.get("body") or "")
        issue_title = str(issue.get("title") or "")
        if uploader.body_has_item_marker(body, marker) or _norm(issue_title) == _norm(title):
            score = 2.0
        elif path and (path in body or path in issue_title) and wanted:
            share = len(wanted & uploader.duplicate_tokens(f"{issue_title}\n{body}")) / len(wanted)
            if share < MATCH_TOKEN_SHARE:
                continue
            score = share
        else:
            continue
        state = "open" if str(issue.get("state") or "").upper() == "OPEN" else "closed"
        if state not in best or score > best[state][0]:
            best[state] = (score, issue)
    return (
        best["open"][1] if "open" in best else None,
        best["closed"][1] if "closed" in best else None,
    )


def issue_ref(issue: dict[str, Any]) -> str:
    number = issue.get("number")
    url = issue.get("url")
    text = f"#{number}" if number is not None else str(issue.get("title") or "an issue")
    return f"{text} ({url})" if url else text


def build_item(
    session: dict[str, Any],
    claim: dict[str, Any],
    doubt: dict[str, Any],
    closed_match: dict[str, Any] | None,
) -> dict[str, Any]:
    repo = str(session["repo"])
    commit = str(session["commit"])
    statement = str(
        doubt["confirmed_part"] if doubt["verdict"] == "partly_confirmed" else claim["title"]
    ).strip()
    priority = str(claim.get("priority") or "normal")
    documented_at = str(claim.get("documented_at") or "README.md")
    location = str(claim["location"]).strip()
    why = (
        f"A product user session on {session['date']} at `{commit}` ran the product as its "
        f"owner would, with an expected result worked out before the run, and got a "
        f"{claim['verdict']} result. A second tester, given only the claim, reproduced it "
        f"with its own input ({doubt['verdict'].replace('_', ' ')})."
    )
    if closed_match is not None:
        why += (
            f"\n\nThis reproduced again after {issue_ref(closed_match)} was closed; "
            "treat that issue's fix as incomplete or regressed."
        )
    body = f"""## Why

{why}

## Scope

{statement}

- Documented behaviour: `{documented_at}`
- Fault location: `{location}`
- Expected (worked out before the run): {claim['expected']}
- User's command: {_code(claim['command'])}

User's raw output:

{_fence(str(claim['raw_output']))}

- Second tester's command: {_code(doubt['command'])}

Second tester's raw output:

{_fence(str(doubt['raw_output']))}

## Non-Goals

- Do not change the expected value or the documentation to match the current output.
- Do not fix only the scenario's own input; fix the documented class of inputs.
- Do not replace the wrong result with a warning while still writing the wrong value.

## Tasks

- [ ] Reproduce the fault: run {_code(claim['command'])} at the current default branch.
- [ ] Correct the behaviour at `{location}` so the output matches the documented expectation.
- [ ] Add a regression test for `{location}` that runs the scenario input and asserts the expected value.
- [ ] Run {_code(doubt['command'])} and confirm its output matches the expectation too.

## Acceptance Criteria

- [ ] Verified by rerun: {_code(claim['command'])} prints the expected value, not the raw output in Scope.
- [ ] The new regression test for `{location}` fails on the current code and passes after the fix.
- [ ] {_code(doubt['command'])} also gives the expected result after the fix.

## Implementation Notes

- Fault located at `{location}`; documented behaviour at `{documented_at}`.
- Found by `scripts/product_user_session.py` in stranske/Workflows, session claim {claim['id']} at `{commit}`.
"""
    title = statement
    if closed_match is not None:
        # The uploader skips a marker or exact-title match even when that issue is closed,
        # so a fault that reproduced after its issue closed needs a title of its own.
        number = closed_match.get("number")
        title = f"{statement} (reproduced again after #{number})" if number else statement
    item: dict[str, Any] = {
        "repo": repo,
        "title": title,
        "body": body,
        "labels": ["repo-review-approved", f"priority:{priority}", SOURCE],
        "priority": priority,
        "source": SOURCE,
        "claim_id": str(claim["id"]),
        "review_evidence_trace": {
            "gap": statement,
            "current_state": f"{claim['command']} printed: {claim['raw_output']}",
            "required_change": f"Expected (worked out before the run): {claim['expected']}",
            "design_refs": [documented_at],
            "implementation_refs": [location],
            "readiness_refs": [
                str(doubt["location"]).strip(),
                f"product user session {session['date']} claim {claim['id']}",
            ],
            "candidate_titles": [title],
        },
    }
    if closed_match is not None:
        item["reproduced_after_closed_issue"] = issue_ref(closed_match)
    return item


def build_queue(
    session: dict[str, Any], second: dict[str, Any], existing_issues: list[dict[str, Any]]
) -> dict[str, Any]:
    """Review items for the claims that survived the doubter, intent and open issues."""
    repo = str(session["repo"])
    doubts = {str(row["id"]): row for row in second.get("claims", [])}
    issues: list[dict[str, Any]] = []
    left_out: list[dict[str, Any]] = []
    counts = {
        "claims": 0,
        "confirmed": 0,
        "already_known": 0,
        "new": 0,
        "reproduced_after_close": 0,
    }
    for claim in session.get("claims", []):
        counts["claims"] += 1
        cid = str(claim["id"])
        doubt = doubts.get(cid)
        if doubt is None or doubt.get("verdict") not in QUEUED_VERDICTS:
            verdict = doubt.get("verdict") if doubt else "no verdict"
            left_out.append(
                {"claim_id": cid, "reason": f"not confirmed by the second tester ({verdict})"}
            )
            continue
        if doubt.get("intended_by"):
            left_out.append(
                {"claim_id": cid, "reason": f"declared intended at {doubt['intended_by']}"}
            )
            continue
        counts["confirmed"] += 1
        title = str(
            doubt["confirmed_part"] if doubt["verdict"] == "partly_confirmed" else claim["title"]
        ).strip()
        open_match, closed_match = find_known_issue(
            repo, title, str(claim["location"]), existing_issues
        )
        if open_match is not None:
            counts["already_known"] += 1
            left_out.append(
                {
                    "claim_id": cid,
                    "reason": f"matches open issue {issue_ref(open_match)}",
                    "issue": open_match.get("number"),
                }
            )
            continue
        if closed_match is not None:
            counts["reproduced_after_close"] += 1
        counts["new"] += 1
        issues.append(build_item(session, claim, doubt, closed_match))
    uploader.validate_issue_queue(issues)
    return {
        "schema": QUEUE_SCHEMA,
        "source": SOURCE,
        "repo": repo,
        "commit": session["commit"],
        "session_date": session["date"],
        "counts": counts,
        "issues": issues,
        "left_out": left_out,
    }


# --- report -----------------------------------------------------------------


def fetch_report_issues(repo: str, prefix: list[str]) -> list[dict[str, Any]]:
    result = uploader.run_command_with_retry(
        [
            *prefix,
            "issue",
            "list",
            "--repo",
            repo,
            "--state",
            "all",
            "--limit",
            "500",
            "--json",
            "number,title,url,body,state,stateReason,closedByPullRequestsReferences",
        ],
        label=f"issue-list[{repo}]",
    )
    return json.loads(result.stdout or "[]")


def ref_is_merged(ref: dict[str, Any]) -> bool:
    return bool(ref.get("mergedAt")) or ref.get("merged") is True


def recorded_ref_merger(_repo: str, ref: dict[str, Any]) -> bool:
    """Merge state as recorded in an issues file (``mergedAt`` or ``merged``)."""
    return ref_is_merged(ref)


def gh_ref_merger(prefix: list[str]) -> Callable[[str, dict[str, Any]], bool]:
    def merged(repo: str, ref: dict[str, Any]) -> bool:
        if "mergedAt" in ref or "merged" in ref:
            return ref_is_merged(ref)
        owner = (ref.get("repository") or {}).get("owner", {}).get("login")
        name = (ref.get("repository") or {}).get("name")
        target = f"{owner}/{name}" if owner and name else repo
        result = subprocess.run(
            [*prefix, "pr", "view", str(ref.get("number")), "--repo", target, "--json", "mergedAt"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            return False
        return bool(json.loads(result.stdout or "{}").get("mergedAt"))

    return merged


def closed_with_merged_pr(
    repo: str, issue: dict[str, Any], merged: Callable[[str, dict[str, Any]], bool]
) -> bool:
    if str(issue.get("state") or "").upper() != "CLOSED":
        return False
    if str(issue.get("stateReason") or "COMPLETED").upper() != "COMPLETED":
        return False
    return any(merged(repo, ref) for ref in issue.get("closedByPullRequestsReferences") or [])


def build_report(
    config: dict[str, Any],
    queues: list[dict[str, Any]],
    issues_by_repo: dict[str, list[dict[str, Any]]],
    merged: Callable[[str, dict[str, Any]], bool] = recorded_ref_merger,
) -> dict[str, Any]:
    keys = ("claims", "confirmed", "already_known", "new", "filed", "closed_with_merged_pr")
    totals = dict.fromkeys(keys, 0)
    per_product: dict[str, dict[str, int]] = {}
    for queue in queues:
        repo = str(queue["repo"])
        row = per_product.setdefault(repo, dict.fromkeys(keys, 0))
        for key in ("claims", "confirmed", "already_known", "new"):
            row[key] += int(queue.get("counts", {}).get(key, 0))
        existing = issues_by_repo.get(repo, [])
        for item in queue.get("issues", []):
            marker = uploader.item_marker(repo, str(item["title"]))
            filed = next(
                (
                    issue
                    for issue in existing
                    if uploader.body_has_item_marker(str(issue.get("body") or ""), marker)
                ),
                None,
            )
            if filed is None:
                continue
            row["filed"] += 1
            if closed_with_merged_pr(repo, filed, merged):
                row["closed_with_merged_pr"] += 1
    for row in per_product.values():
        for key in keys:
            totals[key] += row[key]

    rule = config.get("stop_rule") or {}
    rule_products = [str(repo) for repo in rule.get("products", [])]
    threshold = int(rule.get("min_new_confirmed_faults", 0))
    used = [repo for repo in rule_products if repo in per_product]
    rule_new = sum(per_product[repo]["new"] for repo in used)
    if not rule_products:
        verdict = "no stop rule configured"
    elif rule_new >= threshold:
        verdict = "pass: continue monthly"
    elif len(used) < len(rule_products):
        verdict = "pending: not all named products used yet"
    else:
        verdict = "below the pass number: set enabled to false"
    return {
        "products_used": len(per_product),
        "totals": totals,
        "per_product": per_product,
        "stop_rule": {
            "products_used": len(used),
            "products_named": len(rule_products),
            "new": rule_new,
            "pass_number": threshold,
            "verdict": verdict,
        },
    }


LABELS = {
    "claims": "claims",
    "confirmed": "confirmed",
    "already_known": "already known",
    "new": "new",
    "filed": "filed",
    "closed_with_merged_pr": "closed with a merged pull request",
}


def format_report(report: dict[str, Any]) -> str:
    lines = [f"products used: {report['products_used']}"]
    for key, label in LABELS.items():
        lines.append(f"{label}: {report['totals'][key]}")
    for repo, row in sorted(report["per_product"].items()):
        lines.append(
            f"{repo}: " + ", ".join(f"{label} {row[key]}" for key, label in LABELS.items())
        )
    rule = report["stop_rule"]
    lines.append(
        f"stop rule: {rule['new']} new confirmed faults from {rule['products_used']} of "
        f"{rule['products_named']} named products (pass number {rule['pass_number']}): "
        f"{rule['verdict']}"
    )
    return "\n".join(lines)


# --- CLI --------------------------------------------------------------------


def load_issue_file(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def cmd_next(args: argparse.Namespace) -> int:
    today = parse_date(args.today, where="--today") if args.today else dt.date.today()
    print(format_next(load_json(args.config), today))
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    second = load_json(args.second_tester) if args.second_tester else None
    errors = check_results(load_json(args.session), second)
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        return 1
    print("result files are complete")
    return 0


def cmd_queue(args: argparse.Namespace) -> int:
    session = load_json(args.session)
    second = load_json(args.second_tester)
    errors = check_results(session, second)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    if args.issues:
        existing = load_issue_file(args.issues)
        if isinstance(existing, dict):
            existing = existing.get(str(session["repo"]), [])
    else:
        existing = uploader.fetch_open_issues(str(session["repo"]), shlex.split(args.gh_prefix))
    queue = build_queue(session, second, existing)
    text = json.dumps(queue, indent=2) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    counts = queue["counts"]
    print(
        f"{queue['repo']}: {counts['claims']} claims, {counts['confirmed']} confirmed, "
        f"{counts['already_known']} already known, {counts['new']} queued",
        file=sys.stderr,
    )
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    config = load_json(args.config)
    queues = [load_json(path) for path in args.queue]
    prefix = shlex.split(args.gh_prefix)
    if args.issues:
        issues_by_repo = load_issue_file(args.issues)
        merged = recorded_ref_merger
    else:
        repos = sorted({str(queue["repo"]) for queue in queues})
        issues_by_repo = {repo: fetch_report_issues(repo, prefix) for repo in repos}
        merged = gh_ref_merger(prefix)
    report = build_report(config, queues, issues_by_repo, merged)
    print(json.dumps(report, indent=2) if args.json else format_report(report))
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    next_parser = sub.add_parser("next", help="Print the products due for a session.")
    next_parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    next_parser.add_argument("--today", help="Override today's date (YYYY-MM-DD).")
    next_parser.set_defaults(func=cmd_next)

    for name, func, text in (
        ("check", cmd_check, "Validate the user's and the second tester's result files."),
        ("queue", cmd_queue, "Write review items for the confirmed claims."),
    ):
        command = sub.add_parser(name, help=text)
        command.add_argument("--session", type=Path, required=True, help="User's result file.")
        command.add_argument(
            "--second-tester",
            type=Path,
            required=name == "queue",
            help="Second tester's result file (optional for check: session only).",
        )
        command.set_defaults(func=func)
    queue_parser = sub.choices["queue"]
    queue_parser.add_argument("--output", type=Path, help="Queue file to write (default stdout).")
    queue_parser.add_argument(
        "--issues",
        type=Path,
        help="Existing issues as JSON (a list, or {repo: list}) instead of asking GitHub.",
    )
    queue_parser.add_argument("--gh-prefix", default="gh")

    report_parser = sub.add_parser("report", help="Summarise sessions, filing and closures.")
    report_parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    report_parser.add_argument(
        "--queue", type=Path, action="append", required=True, help="Queue file from `queue`."
    )
    report_parser.add_argument(
        "--issues", type=Path, help="Issues as JSON {repo: list} instead of asking GitHub."
    )
    report_parser.add_argument("--gh-prefix", default="gh")
    report_parser.add_argument("--json", action="store_true")
    report_parser.set_defaults(func=cmd_report)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        return int(args.func(args))
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
