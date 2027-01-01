#!/usr/bin/env python3
"""Product user sessions: use a product as its owner would, then doubt every claim.

The weekly review reads the products; this lane runs them. One agent (the user)
runs the product with its own inputs and records each wrong or missing result as
a claim. A second agent (the doubter, from a different agent family) gets only
the claims and tries to disprove each with its own input. Only what the doubter
confirms becomes a review item.

Commands:

- ``run``: run sessions side by side for the products returned by ``due_products``,
  recording each attempt start and end in ``docs/reports/repo-review/product-sessions.json``
  under an exclusive lock.
- ``next``: print the products due for a session (named ``stop_rule.products``
  first until resolved, then products oldest and more than 28 days ago).
- ``check``: validate the user's and the doubter's result files. Every claim needs a
  command, a raw output line, ``path:line`` and a verdict.
- ``queue``: turn confirmed claims into review items in the format that
  ``scripts/upload_repo_review_issues.py`` files. Refuted, unconfirmed and
  intended claims, and claims matching an open issue, are left out. A claim
  matching a closed issue is kept and names that issue, because it reproduced again.
- ``report``: products used, claims, confirmed, already known, new, filed, and
  closed with a merged pull request, plus the stop-rule result (reads
  ``docs/reports/repo-review/product-sessions.json`` by default when ``--queue``
  is not given).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

# Invoked both as ``python -m scripts.product_user_session`` and as
# ``python scripts/product_user_session.py``. The file-path form leaves the repo
# root off sys.path, and if PYTHONPATH holds any directory with a ``scripts/``
# subdirectory, ``from scripts import ...`` resolves to that foreign namespace
# package and raises ImportError (#6633). Put this repo's root first.
if not __package__:
    _ROOT = str(Path(__file__).resolve().parents[1])
    if _ROOT in sys.path:
        sys.path.remove(_ROOT)
    sys.path.insert(0, _ROOT)

from scripts import repo_review_round2_runner as round2_runner  # noqa: E402
from scripts import upload_repo_review_issues as uploader  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = Path(__file__).resolve()
DEFAULT_CONFIG = Path("config/product_user_sessions.json")
DEFAULT_REGISTRY = Path("config/repo_review_registry.json")
DEFAULT_OUTPUT_DIR = Path("docs/reports/repo-review")
DEFAULT_STATE = DEFAULT_OUTPUT_DIR / "product-sessions.json"
USER_PROMPT_FILE = REPO_ROOT / "docs/ops/PRODUCT_USER_SESSION_PROMPT.md"
SECOND_TESTER_PROMPT_FILE = REPO_ROOT / "docs/ops/PRODUCT_SECOND_TESTER_PROMPT.md"

SESSION_SCHEMA = "product-user-session/v1"
SECOND_TESTER_SCHEMA = "product-second-tester/v1"
QUEUE_SCHEMA = "product-user-session-queue/v1"
STATE_SCHEMA = "product-user-sessions-state/v1"
SOURCE = uploader.PRODUCT_SESSION_SOURCE

DEFAULT_AGENTS = ("codex", "claude")
DEFAULT_AGENT_TIMEOUT_SECONDS = 30 * 60
DEFAULT_INSTALL_TIMEOUT_SECONDS = 10 * 60
DEFAULT_GIT_TIMEOUT_SECONDS = 5 * 60
MAX_FAILED_ATTEMPTS = 3

STOP_RULE_PASS_VERDICT = "pass: continue monthly"
STOP_RULE_PENDING_VERDICT = "pending: not all named products used yet"
STOP_RULE_FAIL_VERDICT = "below the pass number: sessions stopped until stop_rule.decided changes"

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

_CAPACITY_TEXT_MARKERS = (
    "capacity",
    "session limit",
    "weekly limit",
    "usage limit",
    "rate limit",
    "quota exceeded",
)

# Indirection so tests can monkeypatch agent invocation directly on this module.
invoke_agent = round2_runner.invoke_agent


class StateLockError(RuntimeError):
    """Raised when another product-user-session run already holds the state lock."""


# --- state persistence & locking --------------------------------------------


def load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def empty_state() -> dict[str, Any]:
    return {"schema": STATE_SCHEMA, "attempts": []}


def load_state(path: Path | None) -> dict[str, Any]:
    if path is None or not path.is_file():
        return empty_state()
    data = load_json(path)
    attempts = data.get("attempts")
    if attempts is None:
        data["attempts"] = []
    elif not isinstance(attempts, list):
        raise ValueError(f"{path}: attempts must be a list")
    return data


def write_state_atomic(path: Path, state: dict[str, Any]) -> None:
    """Replace the state file atomically so concurrent readers never see partial JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(state, indent=2) + "\n"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            with suppress(OSError):
                tmp_path.unlink()


class SessionStateStore:
    """Parent-process state writer protected by an exclusive file lock and thread lock."""

    def __init__(self, state_path: Path) -> None:
        self.state_path = state_path
        self.lock_path = state_path.with_suffix(".lock")
        self._lock_fh: Any = None
        self._thread_lock = threading.Lock()
        self._state: dict[str, Any] = empty_state()

    def acquire(self) -> dict[str, Any]:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = self.lock_path.open("a+", encoding="utf-8")
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            fh.close()
            raise StateLockError(
                f"product-sessions lock is already taken: {self.lock_path}"
            ) from exc
        self._lock_fh = fh
        self._state = load_state(self.state_path)
        return self._state

    def release(self) -> None:
        if self._lock_fh is not None:
            with suppress(OSError):
                fcntl.flock(self._lock_fh.fileno(), fcntl.LOCK_UN)
            with suppress(OSError):
                self._lock_fh.close()
            self._lock_fh = None

    @property
    def state(self) -> dict[str, Any]:
        with self._thread_lock:
            return json.loads(json.dumps(self._state))

    def record_start(self, attempt: dict[str, Any]) -> None:
        with self._thread_lock:
            self._state.setdefault("schema", STATE_SCHEMA)
            self._state.setdefault("attempts", []).append(dict(attempt))
            write_state_atomic(self.state_path, self._state)

    def record_update(self, attempt_id: str, **updates: Any) -> None:
        with self._thread_lock:
            for entry in self._state.get("attempts", []):
                if entry.get("id") == attempt_id:
                    entry.update(updates)
                    break
            write_state_atomic(self.state_path, self._state)

    def mark_running_interrupted(self) -> dict[str, Any]:
        """Mark leftover ``running`` attempts as ``failed`` (``interrupted``) under lock."""
        now_iso = dt.datetime.now(dt.UTC).isoformat()
        with self._thread_lock:
            changed = False
            for entry in self._state.get("attempts", []):
                if isinstance(entry, dict) and entry.get("result") == "running":
                    entry["result"] = "failed"
                    entry["reason"] = "interrupted"
                    entry["ended_at"] = now_iso
                    changed = True
            if changed:
                self._state.setdefault("schema", STATE_SCHEMA)
                write_state_atomic(self.state_path, self._state)
            return json.loads(json.dumps(self._state))


# --- dates & stop-rule evaluation -------------------------------------------


def parse_date(value: str, *, where: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{where}: {value!r} is not a YYYY-MM-DD date") from exc


def _attempt_is_capacity(attempt: dict[str, Any]) -> bool:
    return attempt.get("result") == "capacity" or (
        attempt.get("result") == "failed" and attempt.get("reason") == "capacity"
    )


def _attempt_is_countable_failure(attempt: dict[str, Any]) -> bool:
    return attempt.get("result") == "failed" and attempt.get("reason") != "capacity"


def _attempt_queue_new_count(attempt: dict[str, Any]) -> int:
    queue_file = attempt.get("queue_file")
    if queue_file:
        path = Path(str(queue_file))
        if path.is_file():
            try:
                data = load_json(path)
                return int((data.get("counts") or {}).get("new", 0))
            except (OSError, ValueError, KeyError):
                pass
    counts = attempt.get("counts")
    if isinstance(counts, dict) and "new" in counts:
        return int(counts["new"])
    return 0


def _attempts_for_repo(
    state: dict[str, Any] | None,
    repo: str,
    *,
    since: dt.date | None = None,
) -> list[dict[str, Any]]:
    if not state:
        return []
    matched: list[dict[str, Any]] = []
    for attempt in state.get("attempts") or []:
        if not isinstance(attempt, dict) or str(attempt.get("repo") or "") != repo:
            continue
        date_raw = attempt.get("date")
        if since is not None:
            if not date_raw:
                continue
            attempt_date = parse_date(str(date_raw), where=f"{repo} attempt date")
            if attempt_date < since:
                continue
        matched.append(attempt)
    return matched


def _latest_finished_date(
    product: dict[str, Any],
    state: dict[str, Any] | None,
) -> dt.date | None:
    repo = str(product["repo"])
    dates: list[dt.date] = []
    last = product.get("last_session")
    if last is not None:
        dates.append(parse_date(str(last), where=f"{repo} last_session"))
    for attempt in _attempts_for_repo(state, repo):
        if attempt.get("result") == "finished" and attempt.get("date"):
            dates.append(parse_date(str(attempt["date"]), where=f"{repo} attempt date"))
    return max(dates) if dates else None


def _attempt_sort_key(attempt: dict[str, Any]) -> tuple[str, str]:
    return (str(attempt.get("date") or ""), str(attempt.get("started_at") or ""))


def evaluate_stop_rule(
    config: dict[str, Any],
    state: dict[str, Any] | None = None,
    queues: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate the stop rule using attempts on or after ``stop_rule.decided``."""
    rule = config.get("stop_rule") or {}
    rule_products = [str(repo) for repo in rule.get("products", [])]
    threshold = int(rule.get("min_new_confirmed_faults", 0))
    decided_raw = rule.get("decided")
    decided = parse_date(str(decided_raw), where="stop_rule.decided") if decided_raw else None

    queues_by_repo: dict[str, list[dict[str, Any]]] = {}
    for queue in queues or []:
        repo = str(queue.get("repo") or "")
        if not repo:
            continue
        session_date = queue.get("session_date")
        if (
            decided is not None
            and session_date
            and parse_date(str(session_date), where=f"{repo} session_date") < decided
        ):
            continue
        queues_by_repo.setdefault(repo, []).append(queue)

    product_states: dict[str, dict[str, Any]] = {}
    finished_named: list[str] = []
    not_measured: dict[str, str] = {}
    waiting_for_capacity: dict[str, str] = {}
    rule_new = 0

    for repo in rule_products:
        eligible = sorted(
            _attempts_for_repo(state, repo, since=decided),
            key=_attempt_sort_key,
        )
        finished = [a for a in eligible if a.get("result") == "finished"]
        failures = [a for a in eligible if _attempt_is_countable_failure(a)]
        capacity = [a for a in eligible if _attempt_is_capacity(a)]

        if finished:
            # Count only the first finished session on or after decided.
            first = finished[0]
            new_faults = _attempt_queue_new_count(first)
            finished_named.append(repo)
            rule_new += new_faults
            product_states[repo] = {
                "status": "finished",
                "new": new_faults,
                "attempts": len(eligible),
                "first_date": first.get("date"),
            }
        elif queues_by_repo.get(repo):
            first_q = queues_by_repo[repo][0]
            new_faults = int((first_q.get("counts") or {}).get("new", 0))
            finished_named.append(repo)
            rule_new += new_faults
            product_states[repo] = {
                "status": "finished",
                "new": new_faults,
                "attempts": max(len(eligible), 1),
                "first_date": first_q.get("session_date"),
            }
        elif len(failures) >= MAX_FAILED_ATTEMPTS:
            last_reason = str(failures[-1].get("reason") or "failed")
            not_measured[repo] = last_reason
            product_states[repo] = {
                "status": "not_measured",
                "new": 0,
                "attempts": len(eligible),
                "reason": last_reason,
            }
        elif capacity and not failures:
            since_date = str(capacity[0].get("date") or "")
            waiting_for_capacity[repo] = since_date
            product_states[repo] = {
                "status": "waiting_for_capacity",
                "new": 0,
                "attempts": len(eligible),
                "since": since_date,
            }
        else:
            product_states[repo] = {
                "status": "pending",
                "new": 0,
                "attempts": len(eligible),
            }

    resolved_count = len(finished_named) + len(not_measured)
    if not rule_products:
        verdict = "no stop rule configured"
    elif rule_new >= threshold:
        verdict = STOP_RULE_PASS_VERDICT
    elif resolved_count < len(rule_products):
        verdict = STOP_RULE_PENDING_VERDICT
    else:
        verdict = STOP_RULE_FAIL_VERDICT

    return {
        "decided": decided.isoformat() if decided else None,
        "products_used": len(finished_named),
        "products_named": len(rule_products),
        "products_resolved": resolved_count,
        "new": rule_new,
        "pass_number": threshold,
        "verdict": verdict,
        "not_measured": not_measured,
        "waiting_for_capacity": waiting_for_capacity,
        "product_states": product_states,
    }


# --- next -------------------------------------------------------------------


def due_products(
    config: dict[str, Any],
    today: dt.date,
    state: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Products due for a session.

    Named ``stop_rule.products`` come first until each has a finished session on or
    after ``stop_rule.decided`` or is "not measured" (fewest attempts first). The
    28-day interval applies only after that. When the stop rule fails, no products
    are due until ``stop_rule.decided`` changes.
    """
    if config.get("enabled") is not True:
        return []
    stop_eval = evaluate_stop_rule(config, state)
    if stop_eval["verdict"] == STOP_RULE_FAIL_VERDICT:
        return []

    interval = int(config.get("interval_days", 28))
    limit = int(config.get("max_products_per_run", 3))
    product_states = stop_eval["product_states"]
    not_measured = set(stop_eval["not_measured"])
    stop_pending = stop_eval["verdict"] == STOP_RULE_PENDING_VERDICT

    tier0: list[tuple[tuple[int, str], dict[str, Any]]] = []
    tier0_repos: set[str] = set()
    for product in config.get("products", []):
        repo = str(product["repo"])
        pstate = product_states.get(repo)
        if pstate is None:
            continue
        if pstate["status"] in ("pending", "waiting_for_capacity"):
            tier0.append(((int(pstate["attempts"]), repo.lower()), product))
            tier0_repos.add(repo)

    tier0.sort(key=lambda row: row[0])
    if stop_pending:
        return [product for _, product in tier0[:limit]]

    tier1: list[tuple[tuple[int, str, str], dict[str, Any]]] = []
    for product in config.get("products", []):
        repo = str(product["repo"])
        if repo in tier0_repos or repo in not_measured:
            continue
        last_date = _latest_finished_date(product, state)
        if last_date is None:
            tier1.append(((0, "", repo.lower()), product))
            continue
        if (today - last_date).days > interval:
            tier1.append(((1, last_date.isoformat(), repo.lower()), product))

    tier1.sort(key=lambda row: row[0])
    ordered = [product for _, product in tier0] + [product for _, product in tier1]
    return ordered[:limit]


def format_next(
    config: dict[str, Any],
    today: dt.date,
    state: dict[str, Any] | None = None,
) -> str:
    due = due_products(config, today, state)
    lines = [f"{len(due)} products due"]
    if config.get("enabled") is not True:
        lines[0] += " (switched off: enabled is false)"
    else:
        stop_eval = evaluate_stop_rule(config, state)
        if stop_eval["verdict"] == STOP_RULE_FAIL_VERDICT:
            lines[0] += f" ({STOP_RULE_FAIL_VERDICT})"
    for product in due:
        last_date = _latest_finished_date(product, state)
        last = last_date.isoformat() if last_date else "never"
        lines.append(f"{product['repo']}\tlast session: {last}\tcommit: default-branch HEAD")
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


def session_errors(
    session: dict[str, Any],
    *,
    require_scenarios_run: bool = False,
) -> tuple[list[str], list[str]]:
    """Problems in the user's session file, and the claim ids it defines."""
    errors = [
        f"session: missing {field}"
        for field in ("repo", "commit", "date")
        if _missing(session.get(field))
    ]
    if "scenarios_run" in session:
        scenarios = session.get("scenarios_run")
        if isinstance(scenarios, bool) or not isinstance(scenarios, int) or scenarios < 1:
            errors.append("session: scenarios_run must be an integer >= 1")
    elif require_scenarios_run:
        errors.append("session: missing scenarios_run (must be an integer >= 1)")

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


def check_results(
    session: dict[str, Any],
    second: dict[str, Any] | None,
    *,
    require_scenarios_run: bool = False,
) -> list[str]:
    """Every problem in the result files; an empty list means they are usable.

    Without the second tester's file only the session is checked (the user's own step).
    """
    enforce_scenarios = require_scenarios_run
    if (
        second is None
        and not enforce_scenarios
        and "scenarios_run" not in session
        and isinstance(session.get("claims"), list)
        and len(session["claims"]) == 0
    ):
        enforce_scenarios = True
    errors, ids = session_errors(session, require_scenarios_run=enforce_scenarios)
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
    # Duplicate matching reads the confirmed statement at the start of Scope.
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


# --- run --------------------------------------------------------------------


def agent_family(label: str) -> str:
    base = label.strip().lower()
    if base.startswith("pilot-"):
        base = base[len("pilot-") :]
    return base.split("-", 1)[0]


def _terminate_process_group(proc: subprocess.Popen[Any]) -> None:
    if proc.poll() is not None:
        return
    try:
        pgid = os.getpgid(proc.pid)
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        with suppress(ProcessLookupError):
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        with suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=5)


class ProcessTracker:
    """Tracks live subprocesses started in their own process groups for clean teardown."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._procs: set[subprocess.Popen[Any]] = set()

    def register(self, proc: subprocess.Popen[Any]) -> None:
        with self._lock:
            self._procs.add(proc)

    def unregister(self, proc: subprocess.Popen[Any]) -> None:
        with self._lock:
            self._procs.discard(proc)

    def terminate_all(self) -> None:
        with self._lock:
            procs = list(self._procs)
        for proc in procs:
            _terminate_process_group(proc)


def _run_managed_subprocess(
    cmd: list[str],
    *,
    cwd: Path,
    log_file: Path,
    timeout: int,
    tracker: ProcessTracker | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[bool, bool, int | None, str]:
    """Run cmd in its own process group; returns (succeeded, timed_out, returncode, note)."""
    log_file.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + max(1, timeout)
    with log_file.open("a", encoding="utf-8") as log_fh:
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(cwd),
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,
            )
        except OSError as exc:
            return False, False, None, f"spawn failed: {exc}"
        if tracker is not None:
            tracker.register(proc)
        try:
            while True:
                rc = proc.poll()
                if rc is not None:
                    return rc == 0, False, rc, f"exit {rc}"
                if (cancel_event is not None and cancel_event.is_set()) or (
                    time.monotonic() >= deadline
                ):
                    _terminate_process_group(proc)
                    return False, True, proc.returncode, f"timed out after {timeout}s"
                time.sleep(0.1)
        finally:
            if tracker is not None:
                tracker.unregister(proc)


def resolve_repo_source(
    repo: str,
    product: dict[str, Any],
    *,
    registry_path: Path | None = None,
) -> str:
    if product.get("repo_url"):
        return str(product["repo_url"])
    reg_path = registry_path or (REPO_ROOT / DEFAULT_REGISTRY)
    if reg_path.is_file():
        with suppress(OSError, ValueError, KeyError):
            reg = load_json(reg_path)
            ws_root = (reg_path.parent / str(reg.get("workspace_root") or "..")).resolve()
            for entry in reg.get("repos") or []:
                if str(entry.get("repo") or "") == repo and entry.get("local_path"):
                    local_dir = (ws_root / str(entry["local_path"])).resolve()
                    if (local_dir / ".git").exists():
                        probe = subprocess.run(
                            ["git", "-C", str(local_dir), "remote", "get-url", "origin"],
                            capture_output=True,
                            text=True,
                            check=False,
                            timeout=15,
                        )
                        if probe.returncode == 0 and probe.stdout.strip():
                            return probe.stdout.strip()
    return f"https://github.com/{repo}.git"


def fetch_default_branch_mirror(
    source_url: str,
    mirror_dir: Path,
    log_file: Path,
    *,
    timeout: int = DEFAULT_GIT_TIMEOUT_SECONDS,
    tracker: ProcessTracker | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[str | None, str | None]:
    """Fetch the default branch HEAD once into a bare repo and return (commit, error_reason)."""
    mirror_dir.mkdir(parents=True, exist_ok=True)
    ok, timed_out, _rc, note = _run_managed_subprocess(
        ["git", "init", "--bare", str(mirror_dir)],
        cwd=mirror_dir.parent,
        log_file=log_file,
        timeout=min(timeout, 60),
        tracker=tracker,
        cancel_event=cancel_event,
    )
    if not ok:
        return None, "timeout" if timed_out else f"environment: git init failed ({note})"
    ok, timed_out, _rc, note = _run_managed_subprocess(
        ["git", "-C", str(mirror_dir), "fetch", "--depth=1", source_url, "HEAD"],
        cwd=mirror_dir.parent,
        log_file=log_file,
        timeout=timeout,
        tracker=tracker,
        cancel_event=cancel_event,
    )
    if not ok:
        return None, "timeout" if timed_out else f"environment: git fetch failed ({note})"
    rev = subprocess.run(
        ["git", "-C", str(mirror_dir), "rev-parse", "FETCH_HEAD"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    if rev.returncode != 0 or not rev.stdout.strip():
        return None, "environment: could not resolve fetched HEAD commit"
    commit = rev.stdout.strip()
    subprocess.run(
        ["git", "-C", str(mirror_dir), "update-ref", "refs/heads/default", commit],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    subprocess.run(
        ["git", "-C", str(mirror_dir), "symbolic-ref", "HEAD", "refs/heads/default"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    return commit, None


def clone_at_commit(
    mirror_dir: Path,
    commit: str,
    dest: Path,
    log_file: Path,
    *,
    timeout: int = DEFAULT_GIT_TIMEOUT_SECONDS,
    tracker: ProcessTracker | None = None,
    cancel_event: threading.Event | None = None,
) -> str | None:
    """Create a fresh working clone checked out at ``commit``; returns error reason or None."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    ok, timed_out, _rc, note = _run_managed_subprocess(
        ["git", "clone", "--no-checkout", str(mirror_dir), str(dest)],
        cwd=dest.parent,
        log_file=log_file,
        timeout=timeout,
        tracker=tracker,
        cancel_event=cancel_event,
    )
    if not ok:
        return "timeout" if timed_out else f"environment: git clone failed ({note})"
    ok, timed_out, _rc, note = _run_managed_subprocess(
        ["git", "-C", str(dest), "checkout", "--detach", commit],
        cwd=dest,
        log_file=log_file,
        timeout=timeout,
        tracker=tracker,
        cancel_event=cancel_event,
    )
    if not ok:
        return "timeout" if timed_out else f"environment: git checkout failed ({note})"
    return None


def install_product(
    clone_dir: Path,
    log_file: Path,
    *,
    timeout: int = DEFAULT_INSTALL_TIMEOUT_SECONDS,
    tracker: ProcessTracker | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[bool, str | None]:
    """Install dependencies detected in ``clone_dir``.

    Returns ``(ok, failure_reason)`` where a failed install reports ``"environment"``
    and a timed-out install terminates its process group and reports ``"timeout"``.
    """
    commands: list[list[str]] = []
    has_pyproject = (clone_dir / "pyproject.toml").is_file() or (clone_dir / "setup.py").is_file()
    has_requirements = (clone_dir / "requirements.txt").is_file()
    if has_pyproject or has_requirements:
        venv_dir = clone_dir / ".venv"
        venv_python = venv_dir / "bin" / "python"
        commands.append([sys.executable, "-m", "venv", str(venv_dir)])
        if has_pyproject:
            commands.append([str(venv_python), "-m", "pip", "install", "-e", "."])
        else:
            commands.append([str(venv_python), "-m", "pip", "install", "-r", "requirements.txt"])
    if (clone_dir / "package.json").is_file():
        npm_cmd = (
            ["npm", "ci"] if (clone_dir / "package-lock.json").is_file() else ["npm", "install"]
        )
        commands.append(npm_cmd)

    deadline = time.monotonic() + max(1, timeout)
    for cmd in commands:
        remaining = int(deadline - time.monotonic())
        if remaining <= 0 or (cancel_event is not None and cancel_event.is_set()):
            return False, "timeout"
        ok, timed_out, _rc, _note = _run_managed_subprocess(
            cmd,
            cwd=clone_dir,
            log_file=log_file,
            timeout=remaining,
            tracker=tracker,
            cancel_event=cancel_event,
        )
        if not ok:
            return False, "timeout" if timed_out else "environment"
    return True, None


def render_prompt(template_path: Path, substitutions: dict[str, str]) -> str:
    text = template_path.read_text(encoding="utf-8")
    for key, value in substitutions.items():
        text = text.replace(key, value)
    # Fill in the absolute path for scripts/product_user_session.py because the agent works in the clone.
    text = text.replace("scripts/product_user_session.py", str(SCRIPT_PATH))
    return text


def _is_capacity_failure(info: str, log_file: Path) -> bool:
    if round2_runner.claude_log_indicates_capacity(log_file):
        return True
    lowered = info.lower()
    if any(marker in lowered for marker in _CAPACITY_TEXT_MARKERS):
        return True
    with suppress(OSError):
        tail = log_file.read_text(encoding="utf-8", errors="replace")[-16_000:].lower()
        if any(marker in tail for marker in _CAPACITY_TEXT_MARKERS):
            return True
    return False


def _classify_agent_failure(info: str, log_file: Path) -> str:
    if _is_capacity_failure(info, log_file):
        return "capacity"
    lowered = info.lower()
    if "cancelled" in lowered:
        return "interrupted"
    if "timed out" in lowered or "stuck" in lowered:
        return "timeout"
    return "agent"


def _run_one_product(
    *,
    product: dict[str, Any],
    today: dt.date,
    output_dir: Path,
    store: SessionStateStore,
    user_agent: str,
    second_agent: str,
    agent_timeout: int,
    install_timeout: int,
    issues_override: Any,
    gh_prefix: list[str],
    registry_path: Path | None,
    tracker: ProcessTracker,
    cancel_event: threading.Event,
) -> dict[str, Any]:
    repo = str(product["repo"])
    safe = repo.replace("/", "__")
    now = dt.datetime.now(dt.UTC)
    stamp = now.strftime("%Y%m%dT%H%M%S.%fZ")
    attempt_id = f"{stamp}-{safe}"
    session_dir = output_dir / "product-sessions" / f"{today.isoformat()}-{stamp}" / safe
    session_dir.mkdir(parents=True, exist_ok=True)
    git_log = session_dir / "git.log"
    mirror_dir = session_dir / "mirror.git"
    source_url = resolve_repo_source(repo, product, registry_path=registry_path)

    commit, fetch_err = fetch_default_branch_mirror(
        source_url,
        mirror_dir,
        git_log,
        tracker=tracker,
        cancel_event=cancel_event,
    )
    start_record: dict[str, Any] = {
        "id": attempt_id,
        "repo": repo,
        "date": today.isoformat(),
        "started_at": now.isoformat(),
        "ended_at": None,
        "commit": commit,
        "result": "running",
        "reason": None,
        "queue_file": None,
    }
    store.record_start(start_record)

    def finish(
        *,
        result: str,
        reason: str | None = None,
        detail: str | None = None,
        queue_file: Path | None = None,
        counts: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        updates: dict[str, Any] = {
            "ended_at": dt.datetime.now(dt.UTC).isoformat(),
            "commit": commit,
            "result": result,
            "reason": reason,
            "queue_file": str(queue_file) if queue_file is not None else None,
        }
        if detail:
            updates["detail"] = detail
        if counts is not None:
            updates["counts"] = counts
        store.record_update(attempt_id, **updates)
        return {**start_record, **updates}

    if fetch_err or commit is None:
        reason = "timeout" if fetch_err == "timeout" else "environment"
        return finish(result="failed", reason=reason, detail=fetch_err)

    user_clone = session_dir / "user-clone"
    clone_err = clone_at_commit(
        mirror_dir,
        commit,
        user_clone,
        git_log,
        tracker=tracker,
        cancel_event=cancel_event,
    )
    if clone_err:
        reason = "timeout" if clone_err == "timeout" else "environment"
        return finish(result="failed", reason=reason, detail=clone_err)

    install_ok, install_reason = install_product(
        user_clone,
        session_dir / "install-user.log",
        timeout=install_timeout,
        tracker=tracker,
        cancel_event=cancel_event,
    )
    if not install_ok:
        return finish(
            result="failed",
            reason=install_reason or "environment",
            detail=f"user clone install failed ({install_reason})",
        )

    user_session_path = session_dir / "user-session.json"
    user_progress_path = session_dir / "user-progress.log"
    user_progress_path.touch()
    user_log_path = session_dir / "user-agent.log"
    user_prompt = render_prompt(
        USER_PROMPT_FILE,
        {
            "<REPO>": repo,
            "<COMMIT>": commit,
            "<SCRATCH_PATH>": str(user_clone.resolve()),
            "<SESSION_OUT_PATH>": str(user_session_path.resolve()),
            "<PROGRESS_PATH>": str(user_progress_path.resolve()),
            "<DATE>": today.isoformat(),
        },
    )

    ok, info = invoke_agent(
        user_agent,
        user_prompt,
        cwd=user_clone,
        additional_dirs=[session_dir.resolve(), REPO_ROOT],
        log_file=user_log_path,
        timeout=agent_timeout,
        progress_files=(user_progress_path, user_session_path),
        wait_for_capacity=False,
        cancel_event=cancel_event,
    )
    if not ok:
        reason = _classify_agent_failure(info, user_log_path)
        return finish(result="failed", reason=reason, detail=info)

    if not user_session_path.is_file():
        return finish(result="failed", reason="check", detail="user agent wrote no session file")
    try:
        user_session = load_json(user_session_path)
    except (OSError, ValueError) as exc:
        return finish(result="failed", reason="check", detail=f"invalid session JSON: {exc}")

    user_errors = check_results(user_session, None, require_scenarios_run=True)
    if user_errors:
        return finish(result="failed", reason="check", detail="; ".join(user_errors))

    session_commit = str(user_session.get("commit") or "").strip()
    if session_commit != commit:
        return finish(
            result="failed",
            reason="check",
            detail=(
                f"session commit {session_commit!r} does not match "
                f"checked-out commit {commit!r}"
            ),
        )

    stripped_session = {
        "repo": user_session["repo"],
        "commit": user_session["commit"],
        "date": user_session["date"],
        "claims": user_session["claims"],
    }
    stripped_session_path = session_dir / "second-session-input.json"
    stripped_session_path.write_text(
        json.dumps(stripped_session, indent=2) + "\n", encoding="utf-8"
    )
    second_tester_path = session_dir / "second-tester.json"

    if stripped_session["claims"]:
        second_clone = session_dir / "second-clone"
        clone2_err = clone_at_commit(
            mirror_dir,
            commit,
            second_clone,
            git_log,
            tracker=tracker,
            cancel_event=cancel_event,
        )
        if clone2_err:
            reason = "timeout" if clone2_err == "timeout" else "environment"
            return finish(result="failed", reason=reason, detail=clone2_err)

        install2_ok, install2_reason = install_product(
            second_clone,
            session_dir / "install-second.log",
            timeout=install_timeout,
            tracker=tracker,
            cancel_event=cancel_event,
        )
        if not install2_ok:
            return finish(
                result="failed",
                reason=install2_reason or "environment",
                detail=f"second clone install failed ({install2_reason})",
            )

        second_progress_path = session_dir / "second-progress.log"
        second_progress_path.touch()
        second_log_path = session_dir / "second-agent.log"
        second_prompt = render_prompt(
            SECOND_TESTER_PROMPT_FILE,
            {
                "<REPO>": repo,
                "<COMMIT>": commit,
                "<SCRATCH_PATH>": str(second_clone.resolve()),
                "<SESSION_PATH>": str(stripped_session_path.resolve()),
                "<SECOND_TESTER_OUT_PATH>": str(second_tester_path.resolve()),
                "<PROGRESS_PATH>": str(second_progress_path.resolve()),
            },
        )
        ok2, info2 = invoke_agent(
            second_agent,
            second_prompt,
            cwd=second_clone,
            additional_dirs=[session_dir.resolve(), REPO_ROOT],
            log_file=second_log_path,
            timeout=agent_timeout,
            progress_files=(second_progress_path, second_tester_path),
            wait_for_capacity=False,
            cancel_event=cancel_event,
        )
        if not ok2:
            reason = _classify_agent_failure(info2, second_log_path)
            return finish(result="failed", reason=reason, detail=info2)
        if not second_tester_path.is_file():
            return finish(
                result="failed",
                reason="check",
                detail="second tester wrote no result file",
            )
        try:
            second_data = load_json(second_tester_path)
        except (OSError, ValueError) as exc:
            return finish(
                result="failed", reason="check", detail=f"invalid second tester JSON: {exc}"
            )
    else:
        second_data = {
            "schema": SECOND_TESTER_SCHEMA,
            "repo": stripped_session["repo"],
            "commit": stripped_session["commit"],
            "claims": [],
        }
        second_tester_path.write_text(json.dumps(second_data, indent=2) + "\n", encoding="utf-8")

    pair_errors = check_results(stripped_session, second_data)
    if pair_errors:
        return finish(result="failed", reason="check", detail="; ".join(pair_errors))

    try:
        if issues_override is not None:
            existing = (
                issues_override.get(repo, [])
                if isinstance(issues_override, dict)
                else list(issues_override)
            )
        else:
            existing = uploader.fetch_open_issues(repo, gh_prefix)
        queue = build_queue(stripped_session, second_data, existing)
    except Exception as exc:  # noqa: BLE001
        return finish(result="failed", reason="queue", detail=str(exc))

    queue_path = session_dir / "queue.json"
    queue_path.write_text(json.dumps(queue, indent=2) + "\n", encoding="utf-8")
    return finish(result="finished", queue_file=queue_path, counts=queue["counts"])


def run_sessions(
    *,
    config_path: Path,
    output_dir: Path,
    state_path: Path | None = None,
    today: dt.date | None = None,
    agents: tuple[str, str] = DEFAULT_AGENTS,
    agent_timeout: int = DEFAULT_AGENT_TIMEOUT_SECONDS,
    install_timeout: int = DEFAULT_INSTALL_TIMEOUT_SECONDS,
    issues_path: Path | None = None,
    gh_prefix: list[str] | None = None,
    registry_path: Path | None = None,
) -> tuple[int, list[dict[str, Any]]]:
    """Run all due product user sessions in parallel under the state file lock."""
    user_agent, second_agent = agents
    if agent_family(user_agent) == agent_family(second_agent):
        raise ValueError(
            f"user agent ({user_agent!r}) and second tester ({second_agent!r}) "
            "must be from different agent families"
        )

    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    effective_state_path = (state_path or (output_dir / "product-sessions.json")).resolve()
    store = SessionStateStore(effective_state_path)
    try:
        current_state = store.acquire()
    except StateLockError as exc:
        print(f"product-user-session run skipped: {exc}", file=sys.stderr)
        return 1, []

    tracker = ProcessTracker()
    cancel_event = threading.Event()
    results: list[dict[str, Any]] = []
    previous_sigterm = None
    in_main_thread = threading.current_thread() is threading.main_thread()

    def _handle_sigterm(_signum: int, _frame: Any) -> None:
        cancel_event.set()
        tracker.terminate_all()

    try:
        current_state = store.mark_running_interrupted()
        if in_main_thread:
            previous_sigterm = signal.getsignal(signal.SIGTERM)
            signal.signal(signal.SIGTERM, _handle_sigterm)

        config = load_json(config_path)
        run_date = today or dt.date.today()
        due = due_products(config, run_date, current_state)
        if not due:
            print(format_next(config, run_date, current_state))
            return 0, []

        issues_override = load_issue_file(issues_path) if issues_path else None
        effective_gh_prefix = gh_prefix if gh_prefix is not None else ["gh"]

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(due)) as executor:
            futures = [
                executor.submit(
                    _run_one_product,
                    product=product,
                    today=run_date,
                    output_dir=output_dir,
                    store=store,
                    user_agent=user_agent,
                    second_agent=second_agent,
                    agent_timeout=agent_timeout,
                    install_timeout=install_timeout,
                    issues_override=issues_override,
                    gh_prefix=effective_gh_prefix,
                    registry_path=registry_path,
                    tracker=tracker,
                    cancel_event=cancel_event,
                )
                for product in due
            ]
            for future in concurrent.futures.as_completed(futures):
                results.append(future.result())
    finally:
        tracker.terminate_all()
        if in_main_thread and previous_sigterm is not None:
            signal.signal(signal.SIGTERM, previous_sigterm)
        store.release()

    for res in results:
        status = res["result"]
        if status == "finished":
            print(f"{res['repo']}: finished ({res['queue_file']})")
        else:
            print(f"{res['repo']}: failed ({res.get('reason')})", file=sys.stderr)
    return (0 if all(res["result"] == "finished" for res in results) else 1), results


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


def queues_from_state(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Load queue payloads referenced by finished attempts in ``state``."""
    queues: list[dict[str, Any]] = []
    for attempt in state.get("attempts") or []:
        if not isinstance(attempt, dict) or attempt.get("result") != "finished":
            continue
        queue_file = attempt.get("queue_file")
        if queue_file:
            path = Path(str(queue_file))
            if path.is_file():
                queues.append(load_json(path))
                continue
        counts = attempt.get("counts") or {}
        queues.append(
            {
                "repo": str(attempt["repo"]),
                "commit": attempt.get("commit"),
                "session_date": attempt.get("date"),
                "counts": {
                    "claims": int(counts.get("claims", 0)),
                    "confirmed": int(counts.get("confirmed", 0)),
                    "already_known": int(counts.get("already_known", 0)),
                    "new": int(counts.get("new", 0)),
                },
                "issues": [],
            }
        )
    return queues


def build_report(
    config: dict[str, Any],
    queues: list[dict[str, Any]],
    issues_by_repo: dict[str, list[dict[str, Any]]],
    merged: Callable[[str, dict[str, Any]], bool] = recorded_ref_merger,
    state: dict[str, Any] | None = None,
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

    stop_eval = evaluate_stop_rule(config, state=state, queues=queues)
    return {
        "products_used": len(per_product),
        "totals": totals,
        "per_product": per_product,
        "stop_rule": {
            "products_used": stop_eval["products_used"],
            "products_named": stop_eval["products_named"],
            "new": stop_eval["new"],
            "pass_number": stop_eval["pass_number"],
            "verdict": stop_eval["verdict"],
            "not_measured": stop_eval["not_measured"],
            "waiting_for_capacity": stop_eval["waiting_for_capacity"],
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
    not_measured = rule.get("not_measured") or {}
    waiting = rule.get("waiting_for_capacity") or {}
    for repo, reason in sorted(not_measured.items()):
        lines.append(f"{repo}: not measured ({reason})")
    for repo, since in sorted(waiting.items()):
        lines.append(f"{repo}: waiting for capacity since {since}")

    extras: list[str] = []
    if not_measured:
        nm_text = ", ".join(f"{repo} ({reason})" for repo, reason in sorted(not_measured.items()))
        extras.append(f"not measured: {nm_text}")
    if waiting:
        cap_text = ", ".join(
            f"{repo} waiting for capacity since {since}" for repo, since in sorted(waiting.items())
        )
        extras.append(cap_text)
    extra_suffix = f"; {'; '.join(extras)}" if extras else ""
    lines.append(
        f"stop rule: {rule['new']} new confirmed faults from {rule['products_used']} of "
        f"{rule['products_named']} named products (pass number {rule['pass_number']}): "
        f"{rule['verdict']}{extra_suffix}"
    )
    return "\n".join(lines)


# --- CLI --------------------------------------------------------------------


def load_issue_file(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def cmd_next(args: argparse.Namespace) -> int:
    today = parse_date(args.today, where="--today") if args.today else dt.date.today()
    state = load_state(args.state)
    print(format_next(load_json(args.config), today, state))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    today = parse_date(args.today, where="--today") if args.today else dt.date.today()
    agent_list = [part.strip() for part in str(args.agents).split(",") if part.strip()]
    if len(agent_list) != 2:
        raise ValueError("--agents must name exactly two comma-separated agents")
    rc, _results = run_sessions(
        config_path=args.config,
        output_dir=args.output_dir,
        state_path=args.state,
        today=today,
        agents=(agent_list[0], agent_list[1]),
        agent_timeout=args.agent_timeout,
        install_timeout=args.install_timeout,
        issues_path=args.issues,
        gh_prefix=shlex.split(args.gh_prefix),
        registry_path=args.registry,
    )
    return rc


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
    state: dict[str, Any] | None = None
    if args.queue:
        queues = [load_json(path) for path in args.queue]
        if args.state_explicit:
            state = load_state(args.state)
    else:
        state = load_state(args.state)
        queues = queues_from_state(state)

    prefix = shlex.split(args.gh_prefix)
    if args.issues:
        issues_by_repo = load_issue_file(args.issues)
        merged = recorded_ref_merger
    else:
        repos = sorted({str(queue["repo"]) for queue in queues})
        issues_by_repo = {repo: fetch_report_issues(repo, prefix) for repo in repos}
        merged = gh_ref_merger(prefix)
    report = build_report(config, queues, issues_by_repo, merged, state=state)
    print(json.dumps(report, indent=2) if args.json else format_report(report))
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    run_parser = sub.add_parser("run", help="Run product user sessions for due products.")
    run_parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    run_parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    run_parser.add_argument(
        "--state",
        type=Path,
        default=None,
        help="Session state file (default: <output-dir>/product-sessions.json).",
    )
    run_parser.add_argument("--registry", type=Path, default=None)
    run_parser.add_argument("--today", help="Override today's date (YYYY-MM-DD).")
    run_parser.add_argument(
        "--agents",
        default=",".join(DEFAULT_AGENTS),
        help="Two comma-separated agent labels from different families (default: codex,claude).",
    )
    run_parser.add_argument(
        "--agent-timeout",
        type=int,
        default=DEFAULT_AGENT_TIMEOUT_SECONDS,
        help="Timeout per agent invocation in seconds (default: 1800).",
    )
    run_parser.add_argument(
        "--install-timeout",
        type=int,
        default=DEFAULT_INSTALL_TIMEOUT_SECONDS,
        help="Timeout for product install in seconds (default: 600).",
    )
    run_parser.add_argument(
        "--issues",
        type=Path,
        help="Existing issues as JSON (a list, or {repo: list}) instead of asking GitHub.",
    )
    run_parser.add_argument("--gh-prefix", default="gh")
    run_parser.set_defaults(func=cmd_run)

    next_parser = sub.add_parser("next", help="Print the products due for a session.")
    next_parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    next_parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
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
    report_parser.add_argument("--state", type=Path, default=None)
    report_parser.add_argument(
        "--queue", type=Path, action="append", default=[], help="Queue file from `queue`."
    )
    report_parser.add_argument(
        "--issues", type=Path, help="Issues as JSON {repo: list} instead of asking GitHub."
    )
    report_parser.add_argument("--gh-prefix", default="gh")
    report_parser.add_argument("--json", action="store_true")
    report_parser.set_defaults(func=cmd_report)
    args = parser.parse_args(argv)
    if args.command == "report":
        args.state_explicit = args.state is not None
        if args.state is None:
            args.state = DEFAULT_STATE
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        return int(args.func(args))
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
