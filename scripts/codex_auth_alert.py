#!/usr/bin/env python3
"""Inspect CODEX_AUTH_JSON and plan Health 46 alert issue transitions.

Pure-stdlib helper used by ``.github/workflows/health-46-codex-auth-check.yml`` so
token inspection, title/body rendering, and status-change transition logic can be
tested offline without GitHub Actions.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

ALERT_STATUSES: frozenset[str] = frozenset(
    {"expiring-soon", "expired", "missing", "invalid", "error"}
)
ALL_STATUSES: frozenset[str] = frozenset({"ok", "expiring", *ALERT_STATUSES})
ALERT_LABELS: tuple[str, ...] = ("auth-expiring", "ci", "priority:high")
ALERT_TITLE_PREFIXES: tuple[str, ...] = (
    "🚨 CODEX_AUTH_JSON has expired",
    "⚠️ CODEX_AUTH_JSON expires in ",
    "🚨 CODEX_AUTH_JSON is missing",
    "🚨 CODEX_AUTH_JSON is invalid",
    "🚨 CODEX_AUTH_JSON check error",
)

STATUS_MARKER_RE = re.compile(r"<!--\s*codex-auth-status:\s*([a-z-]+)\s*-->")
TRANSITION_SEQ_MARKER_RE = re.compile(r"<!--\s*codex-auth-transition-seq:\s*(\d+)\s*-->")
TRANSITION_MARKER_RE = re.compile(
    r"<!--\s*codex-auth-transition:\s*(\d+:\d+:[a-z-]+->[a-z-]+)\s*-->"
)


def is_genuine_codex_auth_alert(title: str, body: str = "") -> bool:
    """Return True when an open ``auth-expiring`` issue is Health 46's own CODEX alert.

    Unrelated issues (for example rotation-policy docs) may mention ``CODEX_AUTH_JSON`` in
    the title while sharing the ``auth-expiring`` label with Cursor or Muse alerts.
    """
    title_text = title or ""
    if any(title_text.startswith(prefix) for prefix in ALERT_TITLE_PREFIXES):
        return True
    body_text = body or ""
    if STATUS_MARKER_RE.search(body_text):
        return True
    return bool(
        TRANSITION_MARKER_RE.search(body_text) or TRANSITION_SEQ_MARKER_RE.search(body_text)
    )


@dataclass(frozen=True)
class TokenCheckResult:
    """Outcome of inspecting the CODEX_AUTH_JSON secret."""

    status: str
    expires_at: str = ""
    days_left: int | None = None
    hours_left: int | None = None
    detail: str = ""


@dataclass(frozen=True)
class ExistingAlert:
    """Open CODEX_AUTH_JSON alert issue currently tracked on the repository."""

    number: int
    title: str
    body: str = ""
    comment_transition_ids: frozenset[str] = frozenset()


@dataclass(frozen=True)
class AlertPlan:
    """Planned issue mutation for the current Health 46 run."""

    action: str
    status: str
    previous_status: str | None
    status_changed: bool
    issue_number: int | None
    title: str
    body: str
    comment: str | None
    reason: str
    labels: tuple[str, ...] = ALERT_LABELS
    transition_id: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "action": self.action,
            "status": self.status,
            "previous_status": self.previous_status,
            "status_changed": self.status_changed,
            "issue_number": self.issue_number,
            "title": self.title,
            "body": self.body,
            "comment": self.comment,
            "reason": self.reason,
            "labels": list(self.labels),
            "transition_id": self.transition_id,
        }


def inspect_codex_auth_json(
    raw_secret: str | None,
    *,
    now: datetime | None = None,
) -> TokenCheckResult:
    """Classify the raw CODEX_AUTH_JSON secret without writing it to disk."""
    if raw_secret is None or not raw_secret.strip():
        return TokenCheckResult(
            status="missing",
            detail="CODEX_AUTH_JSON secret is not set",
        )

    try:
        auth = json.loads(raw_secret)
    except json.JSONDecodeError:
        return TokenCheckResult(
            status="error",
            detail="Malformed JSON payload (JSONDecodeError)",
        )

    if not isinstance(auth, dict):
        return TokenCheckResult(
            status="invalid",
            detail="Auth payload is not a JSON object",
        )

    tokens = auth.get("tokens")
    if tokens is None:
        return TokenCheckResult(status="invalid", detail="No access token found")
    if not isinstance(tokens, dict):
        return TokenCheckResult(status="invalid", detail="Invalid tokens structure")

    token = tokens.get("access_token", "")
    if not isinstance(token, str) or not token.strip():
        return TokenCheckResult(status="invalid", detail="No access token found")

    parts = token.strip().split(".")
    if len(parts) != 3 or any(not part for part in parts):
        return TokenCheckResult(status="invalid", detail="Invalid JWT format")

    try:
        payload_segment = parts[1]
        padded = payload_segment + "=" * (-len(payload_segment) % 4)
        decoded = base64.urlsafe_b64decode(padded)
        data = json.loads(decoded.decode("utf-8"))
        if not isinstance(data, dict) or "exp" not in data:
            return TokenCheckResult(
                status="error",
                detail="JWT payload is missing exp claim",
            )
        exp_raw = data["exp"]
        if isinstance(exp_raw, bool) or not isinstance(exp_raw, (int, float)):
            return TokenCheckResult(
                status="error",
                detail="JWT exp claim is not numeric",
            )
        exp_time = datetime.fromtimestamp(exp_raw, tz=UTC)
    except (
        ValueError,
        TypeError,
        OverflowError,
        OSError,
        UnicodeDecodeError,
        binascii.Error,
    ) as exc:
        return TokenCheckResult(
            status="error",
            detail=f"Failed to decode JWT payload ({type(exc).__name__})",
        )

    current_time = now if now is not None else datetime.now(tz=UTC)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=UTC)
    diff = exp_time - current_time
    total_seconds = diff.total_seconds()
    days_left = diff.days
    hours_left = round(total_seconds / 3600)
    expires_at = exp_time.strftime("%Y-%m-%d %H:%M UTC")

    if total_seconds <= 0:
        status = "expired"
    elif days_left < 2:
        status = "expiring-soon"
    elif days_left < 5:
        status = "expiring"
    else:
        status = "ok"

    return TokenCheckResult(
        status=status,
        expires_at=expires_at,
        days_left=days_left,
        hours_left=hours_left,
    )


def detect_existing_status(title: str, body: str = "") -> str | None:
    """Infer the last recorded status of an open CODEX_AUTH_JSON alert issue."""
    match = STATUS_MARKER_RE.search(body or "")
    if match:
        candidate = match.group(1)
        if candidate in ALERT_STATUSES:
            return candidate

    lowered = (title or "").lower()
    if "has expired" in lowered or "expired" in lowered:
        return "expired"
    if "expires in" in lowered or "expiring" in lowered:
        return "expiring-soon"
    if "is missing" in lowered or "missing" in lowered:
        return "missing"
    if "is invalid" in lowered or "invalid" in lowered:
        return "invalid"
    if "check error" in lowered or "error" in lowered:
        return "error"
    return None


def extract_transition_ids(texts: Sequence[str]) -> frozenset[str]:
    """Collect all codex-auth transition markers present across comment bodies."""
    ids: set[str] = set()
    for text in texts:
        for match in TRANSITION_MARKER_RE.finditer(text or ""):
            ids.add(match.group(1))
    return frozenset(ids)


def detect_expected_transition_id(body: str = "") -> str | None:
    """Return the transition ID recorded in an alert issue body, if any."""
    match = TRANSITION_MARKER_RE.search(body or "")
    return match.group(1) if match else None


def parse_transition_id(transition_id: str) -> tuple[int, int, str | None, str] | None:
    """Parse '<issue_number>:<seq>:<prev_status>-><new_status>'."""
    parts = transition_id.split(":", 2)
    if len(parts) != 3 or "->" not in parts[2]:
        return None
    try:
        issue_number = int(parts[0])
        seq = int(parts[1])
    except ValueError:
        return None
    prev_raw, new_status = parts[2].split("->", 1)
    if new_status not in ALERT_STATUSES:
        return None
    previous_status = None if prev_raw == "unknown" else prev_raw
    return (issue_number, seq, previous_status, new_status)


def detect_transition_seq(body: str = "") -> int:
    """Return the last recorded transition sequence number from an issue body."""
    match = TRANSITION_SEQ_MARKER_RE.search(body or "")
    if match:
        return int(match.group(1))
    expected_id = detect_expected_transition_id(body)
    if expected_id is not None:
        parsed = parse_transition_id(expected_id)
        if parsed is not None:
            return parsed[1]
    return 0


def format_transition_id(
    *,
    issue_number: int,
    seq: int,
    previous_status: str | None,
    new_status: str,
) -> str:
    """Build a stable transition identifier scoped to issue number and sequence."""
    prev_token = previous_status if previous_status else "unknown"
    return f"{issue_number}:{seq}:{prev_token}->{new_status}"


def build_alert_title(result: TokenCheckResult) -> str:
    """Return the issue title for an alerting status."""
    if result.status == "expiring-soon":
        hours = "?" if result.hours_left is None else str(result.hours_left)
        return f"⚠️ CODEX_AUTH_JSON expires in {hours} hours"
    if result.status == "expired":
        return "🚨 CODEX_AUTH_JSON has expired - CI agents broken"
    if result.status == "missing":
        return "🚨 CODEX_AUTH_JSON is missing - CI agents broken"
    if result.status == "invalid":
        return "🚨 CODEX_AUTH_JSON is invalid - CI agents broken"
    if result.status == "error":
        return "🚨 CODEX_AUTH_JSON check error - CI agents broken"
    raise ValueError(f"Status {result.status!r} does not produce an alert title")


def _status_body_intro(result: TokenCheckResult) -> tuple[str, str]:
    """Return the status-specific Markdown heading and summary paragraph."""
    if result.status == "expiring-soon":
        hours = "?" if result.hours_left is None else str(result.hours_left)
        days = "?" if result.days_left is None else str(result.days_left)
        expires = result.expires_at or "unknown"
        return (
            "## Codex Authentication Token Expiring Soon",
            f"**Token expires:** {expires} ({hours} hours / {days} days remaining)",
        )
    if result.status == "expired":
        expired_line = f"\n\n**Expired at:** {result.expires_at}" if result.expires_at else ""
        return (
            "## Codex Authentication Token Expired",
            "**The token has already expired.** CI workflows using Codex are currently broken."
            f"{expired_line}",
        )
    if result.status == "missing":
        detail_line = f"\n\n**Check detail:** {result.detail}" if result.detail else ""
        return (
            "## Codex Authentication Secret Missing",
            "**The `CODEX_AUTH_JSON` secret is missing or empty.** "
            "CI workflows using Codex cannot authenticate until the secret is configured."
            f"{detail_line}",
        )
    if result.status == "invalid":
        detail_line = f"\n\n**Check detail:** {result.detail}" if result.detail else ""
        return (
            "## Codex Authentication Token Invalid",
            "**The `CODEX_AUTH_JSON` secret does not contain a usable JWT access token.** "
            "CI workflows using Codex cannot authenticate until a valid auth file is stored."
            f"{detail_line}",
        )
    if result.status == "error":
        detail_line = f"\n\n**Check detail:** {result.detail}" if result.detail else ""
        return (
            "## Codex Authentication Check Error",
            "**Failed to read or decode `CODEX_AUTH_JSON`.** "
            "The stored secret could not be parsed as a valid Codex auth payload, so CI "
            "workflows using Codex cannot authenticate."
            f"{detail_line}",
        )
    raise ValueError(f"Status {result.status!r} does not produce an alert body")


def build_alert_body(
    result: TokenCheckResult,
    *,
    repo: str,
    run_url: str = "",
    transition_seq: int | None = None,
    transition_id: str | None = None,
) -> str:
    """Render the full Markdown body for a Codex auth alert issue."""
    heading, intro = _status_body_intro(result)
    run_section = f"\n\n- Latest check run: {run_url}" if run_url else ""
    markers = [f"<!-- codex-auth-status: {result.status} -->"]
    if transition_seq is not None and transition_seq > 0:
        markers.append(f"<!-- codex-auth-transition-seq: {transition_seq} -->")
    if transition_id:
        markers.append(f"<!-- codex-auth-transition: {transition_id} -->")
    marker_block = "\n".join(markers)
    return (
        f"{heading}\n\n"
        f"{intro}{run_section}\n\n"
        "### Action Required\n\n"
        "Run the device authentication flow to refresh the token:\n\n"
        "```bash\n"
        "# 1. Authenticate with device code flow\n"
        "codex login --device-auth\n\n"
        "# 2. Follow the prompts:\n"
        "#    - Go to https://auth.openai.com/codex/device\n"
        "#    - Enter the code displayed in terminal\n"
        "#    - Complete authentication\n\n"
        "# 3. Copy the new auth.json content\n"
        "cat ~/.codex/auth.json\n"
        "```\n\n"
        "### Update GitHub Secret\n\n"
        "1. Go to Repository Secrets:\n\n"
        f"   https://github.com/{repo}/settings/secrets/actions\n"
        "2. Click on `CODEX_AUTH_JSON` → **Update**\n"
        "3. Paste the JSON content from step 3 above\n"
        "4. Click **Update secret**\n\n"
        "### Affected Workflows\n\n"
        "- `agents-keepalive-loop.yml` - Codex agent task processing\n"
        "- `agents-autofix-loop.yml` - Automated CI failure fixes\n"
        "- `agents-verifier.yml` - PR verification\n"
        "- `reusable-codex-run.yml` - Reusable Codex runner\n\n"
        "### Documentation\n\n"
        "Documentation link:\n\n"
        f"/{repo}/blob/main/docs/ci/CHATGPT_SUBSCRIPTION_CI.md\n\n"
        "See the linked doc for full details on ChatGPT subscription authentication in CI.\n\n"
        "---\n"
        "*This issue was automatically managed by the `health-46-codex-auth-check` workflow.*\n"
        f"{marker_block}\n"
    )


def build_transition_comment(
    result: TokenCheckResult,
    *,
    previous_status: str | None,
    run_url: str = "",
    transition_id: str | None = None,
) -> str:
    """Build a single status-change comment naming the new status."""
    if previous_status:
        transition_line = f"Status changed from `{previous_status}` to `{result.status}`."
    else:
        transition_line = f"Status is now `{result.status}`."

    if result.status == "expired":
        when = f" (was due {result.expires_at})" if result.expires_at else ""
        detail_line = (
            f"**The token has expired{when}.** CI workflows using Codex are currently broken."
        )
    elif result.status == "expiring-soon":
        hours = "?" if result.hours_left is None else str(result.hours_left)
        expires = result.expires_at or "unknown"
        detail_line = f"Token expires at {expires} ({hours} hours remaining)."
    elif result.status == "missing":
        detail_line = "The `CODEX_AUTH_JSON` secret is missing or empty."
    elif result.status == "invalid":
        reason = f" ({result.detail})" if result.detail else ""
        detail_line = f"The `CODEX_AUTH_JSON` secret has no usable JWT access token{reason}."
    elif result.status == "error":
        reason = f" ({result.detail})" if result.detail else ""
        detail_line = f"The auth check failed to read or decode `CODEX_AUTH_JSON`{reason}."
    else:
        raise ValueError(f"Status {result.status!r} does not produce a transition comment")

    run_line = f"\n\nRun: {run_url}" if run_url else ""
    marker_line = f"\n<!-- codex-auth-transition: {transition_id} -->" if transition_id else ""
    return (
        f"### Codex Auth Status Update: `{result.status}`\n\n"
        f"{transition_line}\n\n"
        f"{detail_line}{run_line}{marker_line}\n"
    )


def plan_alert_action(
    result: TokenCheckResult,
    *,
    existing: ExistingAlert | None,
    repo: str,
    force_check: bool = False,
    run_url: str = "",
) -> AlertPlan:
    """Decide whether to create, update, comment, or leave an auth alert issue unchanged."""
    if result.status not in ALERT_STATUSES:
        return AlertPlan(
            action="noop",
            status=result.status,
            previous_status=(
                detect_existing_status(existing.title, existing.body)
                if existing is not None
                else None
            ),
            status_changed=False,
            issue_number=existing.number if existing is not None else None,
            title=existing.title if existing is not None else "",
            body="",
            comment=None,
            reason="non-alert-status",
        )

    title = build_alert_title(result)

    if existing is None:
        body = build_alert_body(result, repo=repo, run_url=run_url)
        return AlertPlan(
            action="create",
            status=result.status,
            previous_status=None,
            status_changed=True,
            issue_number=None,
            title=title,
            body=body,
            comment=None,
            reason="no-open-alert",
        )

    previous_status = detect_existing_status(existing.title, existing.body)
    current_seq = detect_transition_seq(existing.body)
    expected_transition_id = detect_expected_transition_id(existing.body)
    status_changed = previous_status != result.status

    if status_changed:
        next_seq = current_seq + 1
        transition_id = format_transition_id(
            issue_number=existing.number,
            seq=next_seq,
            previous_status=previous_status,
            new_status=result.status,
        )
        body = build_alert_body(
            result,
            repo=repo,
            run_url=run_url,
            transition_seq=next_seq,
            transition_id=transition_id,
        )
        comment = (
            None
            if transition_id in existing.comment_transition_ids
            else build_transition_comment(
                result,
                previous_status=previous_status,
                run_url=run_url,
                transition_id=transition_id,
            )
        )
        return AlertPlan(
            action="update",
            status=result.status,
            previous_status=previous_status,
            status_changed=True,
            issue_number=existing.number,
            title=title,
            body=body,
            comment=comment,
            reason="status-changed",
            transition_id=transition_id,
        )

    pending_comment: str | None = None
    pending_transition_id: str | None = None
    if (
        expected_transition_id is not None
        and expected_transition_id not in existing.comment_transition_ids
    ):
        parsed = parse_transition_id(expected_transition_id)
        if parsed is not None and parsed[0] == existing.number and parsed[3] == result.status:
            pending_transition_id = expected_transition_id
            pending_comment = build_transition_comment(
                result,
                previous_status=parsed[2],
                run_url=run_url,
                transition_id=expected_transition_id,
            )

    if force_check:
        body = build_alert_body(
            result,
            repo=repo,
            run_url=run_url,
            transition_seq=current_seq if current_seq > 0 else None,
            transition_id=expected_transition_id,
        )
        return AlertPlan(
            action="update",
            status=result.status,
            previous_status=previous_status,
            status_changed=False,
            issue_number=existing.number,
            title=title,
            body=body,
            comment=pending_comment,
            reason=(
                "force-check-and-retry-comment" if pending_comment is not None else "force-check"
            ),
            transition_id=pending_transition_id or expected_transition_id,
        )

    if pending_comment is not None:
        return AlertPlan(
            action="comment",
            status=result.status,
            previous_status=previous_status,
            status_changed=False,
            issue_number=existing.number,
            title=existing.title,
            body="",
            comment=pending_comment,
            reason="retry-transition-comment",
            transition_id=pending_transition_id,
        )

    return AlertPlan(
        action="noop",
        status=result.status,
        previous_status=previous_status,
        status_changed=False,
        issue_number=existing.number,
        title=existing.title,
        body="",
        comment=None,
        reason="status-unchanged",
        transition_id=expected_transition_id,
    )


def _parse_bool(value: str | bool | None) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_optional_int(value: str | None) -> int | None:
    if value is None or not str(value).strip():
        return None
    return int(str(value).strip())


def _write_github_output(path: str | None, values: dict[str, str]) -> None:
    if not path:
        return
    with Path(path).open("a", encoding="utf-8") as handle:
        for key, value in values.items():
            clean = str(value).replace("\r", " ").replace("\n", " ")
            handle.write(f"{key}={clean}\n")


def _load_existing_issue(path: str | None) -> ExistingAlert | None:
    if not path:
        return None
    file_path = Path(path)
    if not file_path.is_file():
        return None
    payload = json.loads(file_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not payload.get("number"):
        return None
    raw_comments = payload.get("comments")
    comment_texts = (
        [str(item) for item in raw_comments if isinstance(item, str)]
        if isinstance(raw_comments, list)
        else []
    )
    return ExistingAlert(
        number=int(payload["number"]),
        title=str(payload.get("title") or ""),
        body=str(payload.get("body") or ""),
        comment_transition_ids=extract_transition_ids(comment_texts),
    )


def _cmd_check(args: argparse.Namespace) -> int:
    raw_secret = os.environ.get(args.secret_env)
    result = inspect_codex_auth_json(raw_secret)

    if result.status == "missing":
        print("::error::CODEX_AUTH_JSON secret is not set")
    elif result.status in {"invalid", "error"}:
        print(f"CODEX_AUTH_JSON {result.status}: {result.detail}")
    else:
        print(f"Token expires: {result.expires_at}")
        print(f"Days until expiration: {result.days_left}")
        print(f"Hours until expiration: {result.hours_left}")

    _write_github_output(
        args.github_output,
        {
            "status": result.status,
            "expires_at": result.expires_at,
            "days_left": "" if result.days_left is None else str(result.days_left),
            "hours_left": "" if result.hours_left is None else str(result.hours_left),
            "detail": result.detail,
        },
    )
    return 0


def _cmd_plan(args: argparse.Namespace) -> int:
    status = args.status if args.status is not None else os.environ.get("AUTH_STATUS", "")
    expires_at = (
        args.expires_at if args.expires_at is not None else os.environ.get("EXPIRES_AT", "")
    )
    days_left = _parse_optional_int(
        args.days_left if args.days_left is not None else os.environ.get("DAYS_LEFT")
    )
    hours_left = _parse_optional_int(
        args.hours_left if args.hours_left is not None else os.environ.get("HOURS_LEFT")
    )
    detail = args.detail if args.detail is not None else os.environ.get("AUTH_DETAIL", "")
    existing_file = (
        args.existing_issue_file
        if args.existing_issue_file is not None
        else os.environ.get("EXISTING_ISSUE_FILE", "")
    )
    force_check = _parse_bool(
        args.force_check if args.force_check is not None else os.environ.get("FORCE_CHECK")
    )
    repo = args.repo if args.repo is not None else os.environ.get("REPO", "")
    run_url = args.run_url if args.run_url is not None else os.environ.get("RUN_URL", "")

    result = TokenCheckResult(
        status=status,
        expires_at=expires_at,
        days_left=days_left,
        hours_left=hours_left,
        detail=detail,
    )
    existing = _load_existing_issue(existing_file)
    plan = plan_alert_action(
        result,
        existing=existing,
        repo=repo,
        force_check=force_check,
        run_url=run_url,
    )

    rendered = json.dumps(plan.to_dict(), indent=2) + "\n"
    if args.output_json:
        out_path = Path(args.output_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)

    _write_github_output(
        args.github_output,
        {
            "action": plan.action,
            "previous_status": plan.previous_status or "",
            "status_changed": "true" if plan.status_changed else "false",
            "reason": plan.reason,
        },
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    check_parser = subparsers.add_parser("check", help="Inspect CODEX_AUTH_JSON from env")
    check_parser.add_argument("--secret-env", default="CODEX_AUTH_JSON")
    check_parser.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT", ""))
    check_parser.set_defaults(func=_cmd_check)

    plan_parser = subparsers.add_parser("plan", help="Plan alert issue create/update/noop")
    plan_parser.add_argument("--status", default=None)
    plan_parser.add_argument("--expires-at", default=None)
    plan_parser.add_argument("--days-left", default=None)
    plan_parser.add_argument("--hours-left", default=None)
    plan_parser.add_argument("--detail", default=None)
    plan_parser.add_argument("--existing-issue-file", default=None)
    plan_parser.add_argument("--force-check", default=None)
    plan_parser.add_argument("--repo", default=None)
    plan_parser.add_argument("--run-url", default=None)
    plan_parser.add_argument("--output-json", default="")
    plan_parser.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT", ""))
    plan_parser.set_defaults(func=_cmd_plan)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
