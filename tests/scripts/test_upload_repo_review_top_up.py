"""Top-up filing mode for weekly repo-review agreed items."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from scripts import product_user_session as sessions
from scripts import upload_repo_review_issues as uploader
from scripts.repo_review_publication import approval_ledger as ledger

REPO = "stranske/demo-product"
TOP_UP = {"target": 2, "repositories": [REPO]}

PRODUCTION_BODY = """## Why

The repo needs a deterministic local smoke so agents can prove the reviewed workflow instead of relying on manual inspection.

## Scope

- Add one focused smoke around the documented local path.
- Keep fixtures deterministic and offline.

## Non-Goals

- Do not add live external services.
- Do not refactor unrelated modules.

## Tasks

- [ ] Implement the smoke in `src/app/workflow.py` using existing public APIs.
- [ ] Add fixture data under `tests/fixtures/local_smoke/` that exercises the reviewed path.
- [ ] Assert `tests/test_local_smoke.py` fails when the primary output object is missing.
- [ ] Document the smoke command in `docs/local-testing.md`.

## Acceptance Criteria

- [ ] `python -m pytest tests/test_local_smoke.py --no-cov` exits zero with local fixtures.
- [ ] The smoke fails with a clear assertion if the primary output object is not created.
- [ ] Documentation names the command and the fixture data used by the smoke.

## Implementation Notes

Relevant files: `src/app/workflow.py`, `tests/fixtures/local_smoke/`, `docs/local-testing.md`.
"""

VALID_TRACE = {
    "candidate_title_patterns": [".*"],
    "gap": "Missing workflow smoke.",
    "current_state": "No smoke covers the path.",
    "required_change": "Add a fixture-backed smoke.",
    "design_refs": ["README.md"],
    "implementation_refs": ["src/app/workflow.py"],
    "test_refs": ["tests/test_local_smoke.py"],
}


def queue_issue(
    title: str,
    *,
    priority: str = "normal",
    body: str = PRODUCTION_BODY,
    candidate_scope: str = "fix",
    round1_candidate: dict | None = None,
    candidate_index: int = 1,
) -> dict:
    if round1_candidate is None:
        round1_candidate = {"title": title, "priority": priority, "scope": candidate_scope}
    return {
        "repo": REPO,
        "title": title,
        "body": body,
        "priority": priority,
        "priority_rank": {"high": 0, "normal": 1, "low": 2}[priority],
        "candidate_index": candidate_index,
        "candidate_scope": candidate_scope,
        "round1_candidate": round1_candidate,
        "labels": ["repo-review-approved", f"priority:{priority}"],
        "review_evidence_trace": dict(VALID_TRACE, issue_title_pattern=title),
    }


def top_up_patches(monkeypatch, tmp_path: Path, *, open_issues: list | None = None):
    from tests.scripts.repo_review.test_upload_repo_review_issues import authoring_tools

    authoring_tools(tmp_path, monkeypatch)
    stored = list(open_issues or [])

    def fetch(repo: str, prefix: list[str]):
        assert repo == REPO
        return list(stored)

    monkeypatch.setattr(uploader, "fetch_top_up_issues", fetch)
    monkeypatch.setattr(uploader, "ensure_labels", lambda *args: None)
    return stored


def test_open_marker_count_excludes_closed_issues() -> None:
    open_issue = {
        "state": "OPEN",
        "body": uploader.body_with_item_marker(REPO, "Open item", PRODUCTION_BODY),
    }
    closed_marked = {
        "state": "CLOSED",
        "body": uploader.body_with_item_marker(REPO, "Closed item", PRODUCTION_BODY),
    }
    assert uploader.count_open_repo_review_markers([open_issue, closed_marked]) == 1


def test_top_up_stops_at_target(tmp_path: Path, monkeypatch, capsys) -> None:
    open_issue = {
        "number": 1,
        "title": "Already open",
        "state": "OPEN",
        "body": uploader.body_with_item_marker(REPO, "Already open", PRODUCTION_BODY),
        "labels": [{"name": "repo-review-approved"}],
        "html_url": f"https://github.test/{REPO}/issues/1",
    }
    closed_marked = {
        "number": 2,
        "title": "Closed earlier cycle",
        "state": "CLOSED",
        "body": uploader.body_with_item_marker(REPO, "Closed earlier cycle", PRODUCTION_BODY),
        "labels": [{"name": "repo-review-approved"}],
    }
    from tests.scripts.repo_review.test_upload_repo_review_issues import authoring_tools

    authoring_tools(tmp_path, monkeypatch)
    ensured_labels: list[str] = []
    monkeypatch.setattr(
        uploader, "ensure_labels", lambda repo, labels, prefix: ensured_labels.extend(labels)
    )

    def list_issues(args, *, label):
        if args[1:3] == ["issue", "list"]:
            # The existing review issue predates the bounded recent-issue lookup.
            result = [closed_marked]
        else:
            assert args[1:] == [
                "api",
                f"repos/{REPO}/issues?state=open&per_page=100",
                "--paginate",
                "--slurp",
            ]
            pull_request = dict(open_issue, number=3, pull_request={})
            result = [[pull_request], [dict(open_issue, state="open")]]
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps(result))

    monkeypatch.setattr(uploader, "run_command_with_retry", list_issues)
    issues = [
        queue_issue("Normal priority", candidate_index=1),
        queue_issue(
            "High priority first",
            round1_candidate={"priority": "high", "scope": "fix"},
            candidate_index=2,
        ),
        queue_issue("Another normal", priority="normal", candidate_index=3),
        queue_issue("Third normal", priority="normal", candidate_index=4),
        queue_issue("Fourth normal", priority="normal", candidate_index=5),
    ]
    created: list[tuple[str, list[str]]] = []

    def create(item, prefix):
        created.append((item["title"], item["labels"]))
        return f"https://github.test/{REPO}/issues/{10 + len(created)}"

    monkeypatch.setattr(uploader, "create_issue", create)
    summary = uploader.upload_top_up_issues(
        issues, prefix=["gh"], apply=True, top_up=TOP_UP, authoring_dir=tmp_path / "evidence"
    )
    assert created == [("High priority first", ["repo-review-approved", "priority:high"])]
    assert "priority:high" in ensured_labels
    assert len(summary["created"]) == 1
    output = capsys.readouterr().out
    assert "open=1" in output
    assert "filed_now=1" in output
    assert "agreed_left=4" in output


def test_top_up_leaves_out_ineligible_items(tmp_path: Path, monkeypatch) -> None:
    top_up_patches(monkeypatch, tmp_path)
    docs_only_body = (
        PRODUCTION_BODY.replace(
            "Implement the smoke in `src/app/workflow.py` using existing public APIs.",
            "Document the smoke in `docs/local-testing.md` using the existing template.",
        )
        .replace(
            "Add fixture data under `tests/fixtures/local_smoke/` that exercises the reviewed path.",
            "Add notes in `tests/README.md` describing the reviewed path.",
        )
        .replace(
            "Assert `tests/test_local_smoke.py` fails when the primary output object is missing.",
            "Assert `tests/test_docs_only.py` fails when `docs/local-testing.md` is missing.",
        )
        .replace(
            "Document the smoke command in `docs/local-testing.md`.",
            "Extend `docs/local-testing.md` with the smoke command section.",
        )
    )
    issues = [
        queue_issue("Low priority", priority="low"),
        queue_issue("Audit scope", candidate_scope="audit"),
        queue_issue(
            "Deadlock derived",
            round1_candidate={
                "title": "Deadlock derived",
                "from_deadlock": True,
                "priority": "high",
            },
        ),
        queue_issue("Docs only", body=docs_only_body),
        queue_issue("Eligible production fix", priority="high"),
    ]
    created: list[str] = []
    monkeypatch.setattr(
        uploader,
        "create_issue",
        lambda item, prefix: created.append(item["title"])
        or f"https://github.test/{REPO}/issues/42",
    )
    summary = uploader.upload_top_up_issues(
        issues, prefix=["gh"], apply=True, top_up=TOP_UP, authoring_dir=tmp_path / "evidence"
    )
    assert created == ["Eligible production fix"]
    assert summary["created"][0]["title"] == "Eligible production fix"


def test_similar_wording_is_reported_not_skipped(tmp_path: Path, monkeypatch, capsys) -> None:
    top_up_patches(monkeypatch, tmp_path)
    trace = dict(
        VALID_TRACE,
        gap="Missing workflow smoke for the reviewed path in production usage.",
        current_state="No smoke covers the reviewed workflow path yet.",
        required_change="Add a fixture-backed smoke for the reviewed workflow path.",
    )
    issues = [
        queue_issue("First new title", priority="high"),
        queue_issue("Second new title", priority="normal", candidate_index=2),
    ]
    issues[0]["review_evidence_trace"] = trace
    issues[1]["review_evidence_trace"] = dict(trace)
    created: list[str] = []
    monkeypatch.setattr(
        uploader,
        "create_issue",
        lambda item, prefix: created.append(item["title"])
        or f"https://github.test/{REPO}/issues/{len(created)}",
    )
    summary = uploader.upload_top_up_issues(
        issues, prefix=["gh"], apply=True, top_up=TOP_UP, authoring_dir=tmp_path / "evidence"
    )
    assert created == ["First new title", "Second new title"]
    assert len(summary["created"]) == 2
    output = capsys.readouterr().out
    assert "semantic-duplicate: candidate='Second new title' existing='First new title'" in output


def test_second_run_files_nothing(tmp_path: Path, monkeypatch, capsys) -> None:
    stored = top_up_patches(monkeypatch, tmp_path)
    issues = [queue_issue("Only eligible item", priority="high")]
    queue = tmp_path / "approved-issue-queue.json"
    queue.write_text(json.dumps({"issues": issues}), encoding="utf-8")
    feedback = tmp_path / "feedback.json"
    feedback.write_text(json.dumps({"top_up": TOP_UP}), encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "upload_repo_review_issues.py",
            "--top-up",
            "--apply",
            "--queue",
            str(queue),
            "--feedback",
            str(feedback),
            "--authoring-dir",
            str(tmp_path / "evidence"),
        ],
    )

    def create(item, prefix):
        stored.append(
            {
                "number": 9,
                "title": item["title"],
                "state": "OPEN",
                "body": uploader.body_with_item_marker(REPO, item["title"], item["body"]),
                "labels": [{"name": "repo-review-approved"}],
                "url": "https://github.test/issues/9",
            }
        )
        return "https://github.test/issues/9"

    monkeypatch.setattr(uploader, "create_issue", create)
    assert uploader.main() == 0
    assert len(stored) == 1
    capsys.readouterr()
    assert uploader.main() == 0
    assert len(stored) == 1
    assert (
        f"{REPO}: open=1 target=2 filed_now=0; 0 agreed items left to file"
        in capsys.readouterr().out
    )

    queue.write_text(json.dumps({"issues": []}), encoding="utf-8")
    regenerated = ledger.merge_approval_ledger(
        {"issues": issues},
        queue.with_name("approval-ledger.json"),
        allowed_repos={REPO},
        top_up_repos={REPO},
    )
    assert regenerated["issues"] == []
    assert regenerated["approval_ledger"]["counts"]["filed"] == 1


def test_top_up_refuses_missing_source_before_filing_batch(tmp_path: Path, monkeypatch) -> None:
    approved = queue_issue("Approved item", priority="high")
    approved_queue = tmp_path / "approved-queue.json"
    approved_queue.write_text(json.dumps({"issues": [approved]}), encoding="utf-8")
    missing_source = tmp_path / "missing-session-queue.json"
    session_item = dict(
        _confirmed_fault(
            "C1",
            "CSV export truncates Unicode surnames",
            "contacts export --format csv",
            "contacts/export.py:94",
            expected="Lián",
            observed="Li",
        ),
        priority_rank=1,
        top_up_origin=uploader.TOP_UP_ORIGIN_SESSION,
        top_up_source_path=missing_source,
    )
    ledger_path = tmp_path / "approval-ledger.json"
    top_up_patches(monkeypatch, tmp_path)
    created: list[str] = []
    monkeypatch.setattr(
        uploader,
        "create_issue",
        lambda item, prefix: created.append(item["title"]) or "https://github.test/issues/1",
    )

    with pytest.raises(FileNotFoundError, match=missing_source.name):
        uploader.upload_top_up_issues(
            [approved, session_item],
            prefix=["gh"],
            apply=True,
            top_up=TOP_UP,
            ledger_path=ledger_path,
            queue_path=approved_queue,
            authoring_dir=tmp_path / "evidence",
        )

    assert created == []
    assert not ledger_path.exists()


def test_top_up_records_source_snapshot_if_queue_disappears_during_create(
    tmp_path: Path, monkeypatch
) -> None:
    item = queue_issue("Approved item", priority="high")
    queue = tmp_path / "approved-queue.json"
    source = json.dumps({"issues": [item]}).encode()
    queue.write_bytes(source)
    ledger_path = tmp_path / "approval-ledger.json"
    top_up_patches(monkeypatch, tmp_path)
    issue_url = "https://github.test/issues/7"

    def create(issue, prefix):
        queue.unlink()
        return issue_url

    monkeypatch.setattr(uploader, "create_issue", create)
    summary = uploader.upload_top_up_issues(
        [item],
        prefix=["gh"],
        apply=True,
        top_up=TOP_UP,
        ledger_path=ledger_path,
        queue_path=queue,
        authoring_dir=tmp_path / "evidence",
    )

    assert summary["ledger_updated"] is True
    identity = ledger.finding_id(REPO, item["title"])
    filing = json.loads(ledger_path.read_text(encoding="utf-8"))["top_up_filings"][identity]
    assert filing["approved_item_sha256"] == ledger.item_digest(item)
    assert filing["source_queue_sha256"] == hashlib.sha256(source).hexdigest()
    assert filing["issue_urls"] == [issue_url]


def test_changed_unfiled_item_does_not_block(tmp_path: Path, monkeypatch) -> None:
    original = queue_issue("Shared title", priority="high", candidate_index=1)
    changed = dict(original, body=original["body"] + "\nExpanded scope paragraph.\n")
    source = tmp_path / "original-queue.json"
    source.write_text(json.dumps({"issues": [original]}), encoding="utf-8")
    ledger_path = tmp_path / "approval-ledger.json"
    ledger_path.write_text(
        json.dumps(
            {
                "schema": ledger.SCHEMA,
                "source_queue_path": str(source),
                "source_queue_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                "source_cycle": "earlier",
                "authority": "owner",
                "intake_hold": {"active": False},
                "entries": [
                    {
                        "repo": REPO,
                        "title": original["title"],
                        "finding_id": ledger.finding_id(REPO, original["title"]),
                        "approved_item_sha256": ledger.item_digest(original),
                        "filing": {"status": "unfiled", "issues": []},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    merged = ledger.merge_approval_ledger(
        {"issues": [changed]},
        ledger_path,
        allowed_repos={REPO},
        top_up_repos={REPO},
    )
    assert merged["issues"]
    assert not merged.get("approval_scope_conflicts")
    queue = tmp_path / "approved-issue-queue.json"
    queue.write_text(json.dumps(merged), encoding="utf-8")
    top_up_patches(monkeypatch, tmp_path)
    created: list[str] = []
    monkeypatch.setattr(
        uploader,
        "create_issue",
        lambda item, prefix: created.append(item["title"]) or "https://github.test/issues/77",
    )
    summary = uploader.upload_top_up_issues(
        merged["issues"],
        prefix=["gh"],
        apply=True,
        top_up=TOP_UP,
        ledger_path=ledger_path,
        queue_path=queue,
        authoring_dir=tmp_path / "evidence",
    )
    assert created == ["Shared title"]
    assert summary["created"]
    queue.write_text(json.dumps({"issues": []}), encoding="utf-8")
    regenerated = ledger.merge_approval_ledger(
        {"issues": [changed]}, ledger_path, allowed_repos={REPO}, top_up_repos={REPO}
    )
    assert regenerated["issues"] == []
    assert not regenerated.get("approval_scope_conflicts")
    assert regenerated["approval_ledger"]["counts"] == {"unfiled": 0, "filed": 1, "unknown": 0}


def test_changed_approval_of_filed_top_up_item_is_a_scope_conflict(tmp_path: Path) -> None:
    filed = queue_issue("Filed title", priority="high")
    queue = tmp_path / "approved-issue-queue.json"
    queue.write_text(json.dumps({"issues": [filed]}), encoding="utf-8")
    ledger_path = tmp_path / "approval-ledger.json"
    identity = ledger.finding_id(REPO, filed["title"])
    ledger.record_top_up_filing(
        ledger_path,
        identity=identity,
        issue_url="https://github.test/issues/5",
        source_queue_path=queue,
        source_cycle="top-up",
        authority="owner",
    )
    unchanged = ledger.merge_approval_ledger(
        {"issues": [filed]}, ledger_path, allowed_repos={REPO}, top_up_repos={REPO}
    )
    assert unchanged["issues"] == []
    assert not unchanged.get("approval_scope_conflicts")

    changed = dict(filed, body=filed["body"] + "\nNew scope paragraph.\n")
    for _ in range(2):  # the persisted conflict must re-validate on the next merge
        merged = ledger.merge_approval_ledger(
            {"issues": [changed]}, ledger_path, allowed_repos={REPO}, top_up_repos={REPO}
        )
        assert merged["issues"] == []
        conflicts = merged["approval_scope_conflicts"]
        assert [c["finding_id"] for c in conflicts] == [identity]
        assert conflicts[0]["original_filing_status"] == "filed"
        assert conflicts[0]["current_approved_issue"]["body"] == changed["body"]
        assert merged["upload_allowed"] is False


def test_duplicate_top_up_repositories_are_counted_once(tmp_path: Path) -> None:
    feedback = tmp_path / "feedback.json"
    feedback.write_text(
        json.dumps({"top_up": {"target": 2, "repositories": [REPO, "o/other", REPO]}}),
        encoding="utf-8",
    )
    assert uploader.load_top_up_config(feedback)["repositories"] == [REPO, "o/other"]


def test_empty_repository_reports_zero_left(tmp_path: Path, monkeypatch, capsys) -> None:
    top_up_patches(monkeypatch, tmp_path)
    summary = uploader.upload_top_up_issues([], prefix=["gh"], apply=False, top_up=TOP_UP)
    output = capsys.readouterr().out
    assert "0 agreed items left to file" in output
    assert summary["repo_lines"][0].endswith("0 agreed items left to file")


@pytest.mark.parametrize(
    ("target", "would_create"),
    [(1, []), (2, [{"repo": REPO, "title": "Waiting item"}])],
)
def test_top_up_reports_only_unfiled_agreements(
    tmp_path: Path, monkeypatch, target, would_create
) -> None:
    top_up_patches(
        monkeypatch,
        tmp_path,
        open_issues=[
            {
                "title": "Renamed after filing",
                "state": "OPEN",
                "body": uploader.body_with_item_marker(REPO, "Original title", PRODUCTION_BODY),
            },
            {"title": "Already handled", "state": "CLOSED", "body": PRODUCTION_BODY},
        ],
    )
    issues = [
        queue_issue("Original title", candidate_index=1),
        queue_issue("Already handled", candidate_index=2),
        queue_issue("Waiting item", candidate_index=3),
    ]

    summary = uploader.upload_top_up_issues(
        issues, prefix=["gh"], apply=False, top_up={**TOP_UP, "target": target}
    )

    assert summary["would_create"] == would_create
    assert summary["repo_lines"] == [f"{REPO}: open=1 target={target} filed_now=0 agreed_left=1"]


def test_deliberate_break_count_closed_as_open_zeroes_top_up_slots() -> None:
    """Acceptance deliberate-break: test_top_up_stops_at_target fails if closed markers count as open."""
    marked_issues = [
        {
            "state": "OPEN",
            "body": uploader.body_with_item_marker(REPO, "Open item", PRODUCTION_BODY),
        },
        {
            "state": "CLOSED",
            "body": uploader.body_with_item_marker(REPO, "Closed item", PRODUCTION_BODY),
        },
    ]
    target = TOP_UP["target"]

    def count_markers_ignoring_state(issues: list[dict]) -> int:
        return sum(
            1 for issue in issues if uploader.ITEM_MARKER_RE.search(str(issue.get("body") or ""))
        )

    open_count = uploader.count_open_repo_review_markers(marked_issues)
    broken_open_count = count_markers_ignoring_state(marked_issues)
    assert open_count == 1
    assert broken_open_count == 2
    assert max(0, target - open_count) == 1
    assert max(0, target - broken_open_count) == 0


def _top_up_main_argv(tmp_path: Path, queue: Path) -> list[str]:
    feedback = tmp_path / "feedback.json"
    feedback.write_text(json.dumps({"top_up": TOP_UP}), encoding="utf-8")
    return [
        "upload_repo_review_issues.py",
        "--top-up",
        "--apply",
        "--queue",
        str(queue),
        "--feedback",
        str(feedback),
        "--authoring-dir",
        str(tmp_path / "evidence"),
    ]


def test_top_up_apply_refuses_intake_hold_before_github(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    queue = tmp_path / "queue.json"
    queue.write_text(
        json.dumps({"issues": [], "intake_hold": {"active": True}, "upload_allowed": True})
    )
    monkeypatch.setattr(sys, "argv", _top_up_main_argv(tmp_path, queue))
    monkeypatch.setattr(
        uploader,
        "upload_top_up_issues",
        lambda *a, **k: pytest.fail("must not upload"),
    )
    assert uploader.main() == 2
    assert "hold active" in capsys.readouterr().err


def test_top_up_apply_refuses_approval_scope_conflicts_before_github(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    queue = tmp_path / "queue.json"
    queue.write_text(
        json.dumps(
            {
                "issues": [],
                "intake_hold": {"active": False},
                "upload_allowed": True,
                "approval_scope_conflicts": [{"disposition": "reconciliation_required"}],
            }
        )
    )
    monkeypatch.setattr(sys, "argv", _top_up_main_argv(tmp_path, queue))
    monkeypatch.setattr(
        uploader,
        "upload_top_up_issues",
        lambda *a, **k: pytest.fail("must not upload"),
    )
    assert uploader.main() == 2
    assert "scope conflicts" in capsys.readouterr().err


def test_task_paths_from_body_ignores_flags_and_collects_bare_paths() -> None:
    body = (
        "## Tasks\n"
        "- [ ] Wire src/app/workflow.py to the existing runner.\n"
        "- [ ] Update docs/ops/REPO_REVIEW_PROCESS.md for operators.\n"
        "- [ ] Add support for `--top-up` in the uploader.\n"
    )
    assert uploader._task_paths_from_body(body) == [
        "src/app/workflow.py",
        "docs/ops/REPO_REVIEW_PROCESS.md",
    ]

    mixed_body = PRODUCTION_BODY.replace(
        "Implement the smoke in `src/app/workflow.py` using existing public APIs.",
        "Implement the smoke in src/app/workflow.py using existing public APIs.",
    )
    assert "src/app/workflow.py" in uploader._task_paths_from_body(mixed_body)
    assert uploader.top_up_item_eligible(queue_issue("Production path", body=mixed_body), "high")
    assert not uploader.top_up_item_eligible(
        queue_issue(
            "Docs only paths",
            body=(
                "## Tasks\n"
                "- [ ] Update docs/ops/REPO_REVIEW_PROCESS.md\n"
                "- [ ] Extend docs/local-testing.md\n"
            ),
        ),
        "high",
    )
    flag_body = (
        "## Tasks\n"
        "- [ ] Enable `--top-up` on the weekly uploader.\n"
        "- [ ] Ship src/app/workflow.py changes.\n"
    )
    assert uploader.top_up_item_eligible(queue_issue("Flag task", body=flag_body), "high")


def test_top_up_unfiled_ledger_with_issues_raises(tmp_path: Path) -> None:
    item = queue_issue("Ledger conflict item")
    source = tmp_path / "source-queue.json"
    source.write_text(json.dumps({"issues": [item]}), encoding="utf-8")
    ledger_path = tmp_path / "approval-ledger.json"
    ledger_path.write_text(
        json.dumps(
            {
                "schema": ledger.SCHEMA,
                "source_queue_path": str(source),
                "source_queue_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                "source_cycle": "earlier",
                "authority": "owner",
                "intake_hold": {"active": False},
                "entries": [
                    {
                        "repo": REPO,
                        "title": item["title"],
                        "finding_id": ledger.finding_id(REPO, item["title"]),
                        "approved_item_sha256": ledger.item_digest(item),
                        "filing": {
                            "status": "unfiled",
                            "issues": ["https://github.test/issues/1"],
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="conflicting filing evidence"):
        ledger.merge_approval_ledger(
            {"issues": [item]},
            ledger_path,
            allowed_repos={REPO},
            top_up_repos={REPO},
        )


def test_every_top_up_repository_has_a_review_profile() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    feedback_path = repo_root / "config" / "repo_review_feedback.json"
    profiles_path = repo_root / "config" / "repo_review_profiles.json"

    top_up = uploader.load_top_up_config(feedback_path)
    profiles = json.loads(profiles_path.read_text(encoding="utf-8"))

    missing_profiles = [
        repo for repo in top_up["repositories"] if not isinstance(profiles.get(repo), dict)
    ]
    assert not missing_profiles, f"top_up repositories missing review profiles: {missing_profiles}"

    missing_fields: dict[str, list[str]] = {}
    for repo in top_up["repositories"]:
        profile = profiles[repo]
        repo_missing: list[str] = []
        for summary_key in ("progress_summary", "readiness_summary"):
            value = profile.get(summary_key)
            if not isinstance(value, str) or not value.strip():
                repo_missing.append(summary_key)
        for list_key in ("review_focus", "concerns"):
            entries = profile.get(list_key)
            if not isinstance(entries, list) or not any(
                isinstance(item, str) and item.strip() for item in entries
            ):
                repo_missing.append(list_key)
        if repo_missing:
            missing_fields[repo] = repo_missing

    assert (
        not missing_fields
    ), f"top_up repositories with incomplete review profiles: {missing_fields}"


def _session_state(queue_path: Path, *, session_date: str) -> dict:
    return {
        "schema": "product-user-sessions/v1",
        "attempts": [
            {
                "id": "sess-1",
                "repo": REPO,
                "date": session_date,
                "started_at": f"{session_date}T01:00:00+00:00",
                "ended_at": f"{session_date}T01:05:00+00:00",
                "commit": "abc123",
                "result": "finished",
                "reason": None,
                "queue_file": str(queue_path),
            }
        ],
    }


def _confirmed_fault(
    claim_id: str, title: str, command: str, location: str, *, expected: str, observed: str
) -> dict:
    session = {"repo": REPO, "commit": "abc123", "date": "2026-12-24"}
    claim = {
        "id": claim_id,
        "title": title,
        "command": command,
        "location": location,
        "expected": expected,
        "raw_output": observed,
        "verdict": "wrong",
    }
    doubt = {
        "verdict": "confirmed",
        "command": f"{command} --sample second",
        "raw_output": observed,
        "location": location,
    }
    return sessions.build_item(session, claim, doubt, None)


@pytest.mark.parametrize("invoice_already_filed", [False, True])
def test_top_up_selects_unrelated_confirmed_faults(
    tmp_path: Path, monkeypatch, invoice_already_filed: bool
) -> None:
    invoice = _confirmed_fault(
        "C1",
        "Invoice rounding overcharges fractional cents",
        "billing invoice --amount 7.355",
        "billing/invoice.py:71",
        expected="$7.35",
        observed="$7.36",
    )
    csv = _confirmed_fault(
        "C2",
        "CSV export truncates Unicode surnames",
        "contacts export --format csv",
        "contacts/export.py:94",
        expected="Lián",
        observed="Li",
    )
    candidates = [invoice, csv]
    existing = []
    if invoice_already_filed:
        candidates = [csv]
        existing.append(
            {
                "number": 1,
                "state": "OPEN",
                "title": invoice["title"],
                "body": uploader.body_with_item_marker(REPO, invoice["title"], invoice["body"]),
                "labels": [{"name": label} for label in invoice["labels"]],
            }
        )
    top_up_patches(monkeypatch, tmp_path, open_issues=existing)
    summary = _plan_session_top_up(tmp_path, candidates)

    assert summary["would_create"] == [
        {"repo": REPO, "title": item["title"]} for item in candidates
    ]


def _plan_session_top_up(tmp_path: Path, candidates: list[dict]) -> dict:
    session_date = "2026-12-24"
    queue = tmp_path / "session-queue.json"
    queue.write_text(json.dumps({"issues": candidates}), encoding="utf-8")
    state = tmp_path / "product-sessions.json"
    state.write_text(json.dumps(_session_state(queue, session_date=session_date)), encoding="utf-8")
    items, _ = uploader.load_product_session_top_up_items(
        state, today=date.fromisoformat(session_date), allowed_repos={REPO}
    )
    return uploader.upload_top_up_issues(items, prefix=["gh"], apply=False, top_up=TOP_UP)


def test_top_up_skips_confirmed_fault_matching_a_retitle(tmp_path: Path, monkeypatch) -> None:
    original = _confirmed_fault(
        "C1",
        "CSV export truncates Unicode surnames",
        "contacts export --format csv",
        "contacts/export.py:94",
        expected="Lián",
        observed="Li",
    )
    rediscovered = _confirmed_fault(
        "C2",
        "Unicode surnames are cut short in CSV exports",
        "contacts export --format csv",
        "contacts/export.py:94",
        expected="García",
        observed="Gar",
    )
    existing = {
        "number": 1,
        "state": "OPEN",
        "title": "Old import backlog",
        "body": uploader.body_with_item_marker(REPO, original["title"], original["body"]),
        "labels": [{"name": label} for label in original["labels"]],
    }
    top_up_patches(monkeypatch, tmp_path, open_issues=[existing])

    assert _plan_session_top_up(tmp_path, [rediscovered])["would_create"] == []


def test_top_up_reads_session_items(tmp_path: Path, monkeypatch, capsys) -> None:
    import datetime as dt

    today = dt.date.today()
    approved = queue_issue(
        "Approved peer",
        priority="normal",
        candidate_index=2,
        body=PRODUCTION_BODY.replace("local smoke", "approved-queue smoke"),
    )
    approved["review_evidence_trace"] = dict(
        VALID_TRACE, gap="Missing approved-queue smoke.", issue_title_pattern="Approved peer"
    )
    session_item = queue_issue(
        "Session wins",
        priority="normal",
        candidate_index=1,
        body=PRODUCTION_BODY.replace("local smoke", "product-session smoke"),
    )
    session_item["review_evidence_trace"] = dict(
        VALID_TRACE, gap="Missing product-session smoke.", issue_title_pattern="Session wins"
    )
    approved_queue = tmp_path / "approved-issue-queue.json"
    approved_queue.write_text(json.dumps({"issues": [approved]}), encoding="utf-8")
    session_queue = tmp_path / "session-queue.json"
    session_queue.write_text(
        json.dumps(
            {
                "schema": "product-user-session-queue/v1",
                "repo": REPO,
                "session_date": today.isoformat(),
                "issues": [session_item],
            }
        ),
        encoding="utf-8",
    )
    state_path = tmp_path / "product-sessions.json"
    state_path.write_text(
        json.dumps(_session_state(session_queue, session_date=today.isoformat())),
        encoding="utf-8",
    )
    ledger_path = tmp_path / "approval-ledger.json"
    ledger_path.write_text(
        json.dumps(
            {
                "schema": ledger.SCHEMA,
                "intake_hold": {"active": False},
                "entries": [],
            }
        ),
        encoding="utf-8",
    )
    open_issue = {
        "number": 1,
        "title": "Already open",
        "state": "OPEN",
        "body": uploader.body_with_item_marker(
            REPO, "Already open", "## Why\n\nPre-existing billing reconciliation gap.\n"
        ),
        "labels": [{"name": "repo-review-approved"}],
        "review_evidence_trace": {
            "gap": "Billing export drops penny amounts.",
            "current_state": "Exports round down.",
            "required_change": "Keep exact cents in CSV export.",
            "design_refs": ["docs/billing.md"],
            "implementation_refs": ["src/billing/export.py"],
            "test_refs": ["tests/test_billing_export.py"],
        },
    }
    top_up_patches(monkeypatch, tmp_path, open_issues=[open_issue])
    feedback = tmp_path / "feedback.json"
    feedback.write_text(json.dumps({"top_up": TOP_UP}), encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "upload_repo_review_issues.py",
            "--top-up",
            "--apply",
            "--queue",
            str(approved_queue),
            "--feedback",
            str(feedback),
            "--ledger",
            str(ledger_path),
            "--product-sessions",
            str(state_path),
            "--authoring-dir",
            str(tmp_path / "evidence"),
        ],
    )
    created: list[str] = []
    monkeypatch.setattr(
        uploader,
        "create_issue",
        lambda item, prefix: created.append(item["title"])
        or f"https://github.test/{REPO}/issues/42",
    )
    assert uploader.main() == 0
    assert created == ["Session wins"]
    output = capsys.readouterr().out
    assert "session_filed=1" in output
    assert "agreed_left=1" in output
    recorded = json.loads(ledger_path.read_text(encoding="utf-8"))
    identity = ledger.finding_id(REPO, "Session wins")
    filing = recorded["top_up_filings"][identity]
    assert filing["source_queue_path"] == str(session_queue.resolve())
    assert filing.get("source_origin") == uploader.TOP_UP_ORIGIN_SESSION


def test_top_up_without_session_file_is_unchanged(tmp_path: Path, monkeypatch) -> None:
    issues = [queue_issue("Only approved item", priority="high")]
    queue = tmp_path / "approved-issue-queue.json"
    queue.write_text(json.dumps({"issues": issues}), encoding="utf-8")
    top_up_patches(monkeypatch, tmp_path)
    created: list[str] = []
    monkeypatch.setattr(
        uploader,
        "create_issue",
        lambda item, prefix: created.append(item["title"])
        or f"https://github.test/{REPO}/issues/9",
    )
    summary = uploader.upload_top_up_issues(
        issues,
        prefix=["gh"],
        apply=True,
        top_up=TOP_UP,
        queue_path=queue,
        authoring_dir=tmp_path / "evidence",
    )
    assert created == ["Only approved item"]
    assert summary["created"][0]["title"] == "Only approved item"


def test_hold_and_age_stop_session_items(tmp_path: Path, monkeypatch, capsys) -> None:
    import datetime as dt

    today = dt.date.today()
    stale = today - dt.timedelta(days=29)
    approved_queue = tmp_path / "approved-issue-queue.json"
    approved_queue.write_text(json.dumps({"issues": []}), encoding="utf-8")
    session_queue = tmp_path / "session-queue.json"
    session_queue.write_text(
        json.dumps(
            {
                "schema": "product-user-session-queue/v1",
                "repo": REPO,
                "session_date": stale.isoformat(),
                "issues": [queue_issue("Stale session item")],
            }
        ),
        encoding="utf-8",
    )
    state_path = tmp_path / "product-sessions.json"
    state_path.write_text(
        json.dumps(_session_state(session_queue, session_date=stale.isoformat())),
        encoding="utf-8",
    )
    feedback = tmp_path / "feedback.json"
    feedback.write_text(json.dumps({"top_up": TOP_UP}), encoding="utf-8")

    # Hold blocks even empty approved queues before GitHub.
    approved_queue.write_text(
        json.dumps({"issues": [], "intake_hold": {"active": True}, "upload_allowed": True})
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "upload_repo_review_issues.py",
            "--top-up",
            "--apply",
            "--queue",
            str(approved_queue),
            "--feedback",
            str(feedback),
            "--product-sessions",
            str(state_path),
        ],
    )
    monkeypatch.setattr(
        uploader,
        "create_issue",
        lambda *a, **k: pytest.fail("must not create issues under hold"),
    )
    assert uploader.main() == 2

    approved_queue.write_text(
        json.dumps({"issues": [], "intake_hold": {"active": False}, "upload_allowed": True}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "upload_repo_review_issues.py",
            "--top-up",
            "--apply",
            "--queue",
            str(approved_queue),
            "--feedback",
            str(feedback),
            "--product-sessions",
            str(state_path),
            "--authoring-dir",
            str(tmp_path / "evidence"),
        ],
    )
    top_up_patches(monkeypatch, tmp_path)
    created: list[str] = []
    monkeypatch.setattr(
        uploader,
        "create_issue",
        lambda item, prefix: created.append(item["title"])
        or f"https://github.test/{REPO}/issues/1",
    )
    assert uploader.main() == 0
    assert created == []
    assert "too old" in capsys.readouterr().out


def test_deliberate_break_session_source_skipped(tmp_path: Path, monkeypatch) -> None:
    """Acceptance deliberate-break: test_top_up_reads_session_items fails without session load."""

    def broken_loader(*args, **kwargs):
        return [], []

    approved = queue_issue(
        "Approved peer",
        priority="normal",
        candidate_index=2,
        body=PRODUCTION_BODY.replace("local smoke", "approved-queue smoke"),
    )
    approved["review_evidence_trace"] = dict(
        VALID_TRACE, gap="Missing approved-queue smoke.", issue_title_pattern="Approved peer"
    )
    session_item = queue_issue(
        "Session wins",
        priority="normal",
        candidate_index=1,
        body=PRODUCTION_BODY.replace("local smoke", "product-session smoke"),
    )
    session_item["review_evidence_trace"] = dict(
        VALID_TRACE, gap="Missing product-session smoke.", issue_title_pattern="Session wins"
    )
    approved_queue = tmp_path / "approved-issue-queue.json"
    approved_queue.write_text(json.dumps({"issues": [approved]}), encoding="utf-8")
    session_queue = tmp_path / "session-queue.json"
    import datetime as dt

    today = dt.date.today()
    session_queue.write_text(
        json.dumps({"repo": REPO, "session_date": today.isoformat(), "issues": [session_item]}),
        encoding="utf-8",
    )
    state_path = tmp_path / "product-sessions.json"
    state_path.write_text(
        json.dumps(_session_state(session_queue, session_date=today.isoformat())),
        encoding="utf-8",
    )
    open_issue = {
        "title": "Already open",
        "state": "OPEN",
        "body": uploader.body_with_item_marker(
            REPO, "Already open", "## Why\n\nPre-existing billing reconciliation gap.\n"
        ),
        "labels": [{"name": "repo-review-approved"}],
        "review_evidence_trace": {
            "gap": "Billing export drops penny amounts.",
            "current_state": "Exports round down.",
            "required_change": "Keep exact cents in CSV export.",
            "design_refs": ["docs/billing.md"],
            "implementation_refs": ["src/billing/export.py"],
            "test_refs": ["tests/test_billing_export.py"],
        },
    }
    top_up_patches(monkeypatch, tmp_path, open_issues=[open_issue])
    feedback = tmp_path / "feedback.json"
    feedback.write_text(json.dumps({"top_up": TOP_UP}), encoding="utf-8")
    ledger_path = tmp_path / "approval-ledger.json"
    ledger_path.write_text(
        json.dumps({"schema": ledger.SCHEMA, "intake_hold": {"active": False}, "entries": []}),
        encoding="utf-8",
    )
    created: list[str] = []
    monkeypatch.setattr(
        uploader,
        "create_issue",
        lambda item, prefix: created.append(item["title"])
        or f"https://github.test/{REPO}/issues/1",
    )
    session_items, _ = uploader.load_product_session_top_up_items(
        state_path,
        today=today,
        allowed_repos={REPO},
    )
    combined = uploader.merge_top_up_issue_sources(
        [approved], session_items, approved_queue_path=approved_queue
    )
    uploader.upload_top_up_issues(
        combined,
        prefix=["gh"],
        apply=True,
        top_up=TOP_UP,
        ledger_path=ledger_path,
        queue_path=approved_queue,
        authoring_dir=tmp_path / "evidence",
    )
    assert created == ["Session wins"]

    monkeypatch.setattr(uploader, "load_product_session_top_up_items", broken_loader)
    created.clear()
    uploader.upload_top_up_issues(
        uploader.merge_top_up_issue_sources(
            [approved],
            [],
            approved_queue_path=approved_queue,
        ),
        prefix=["gh"],
        apply=True,
        top_up=TOP_UP,
        ledger_path=ledger_path,
        queue_path=approved_queue,
        authoring_dir=tmp_path / "evidence",
    )
    assert created == ["Approved peer"]
