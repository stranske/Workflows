from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from scripts.repo_review_notify import (
    UNREADABLE_CONVERGED_STATUS,
    format_auto_labeled_section,
    format_docs_drift_section,
    format_needs_human_section,
    format_scorecard_section,
    load_backlog_scan,
    load_docs_drift_scan,
    load_queue,
    summarize_queue,
    summarize_scorecard,
    summarize_undecided_candidates,
    write_desktop_reminder,
)


def test_load_queue_returns_empty_queue_for_missing_file(tmp_path: Path) -> None:
    assert load_queue(tmp_path / "missing-queue.json") == {"issues": [], "skipped": []}


def test_load_queue_returns_empty_queue_for_malformed_json(tmp_path: Path) -> None:
    queue = tmp_path / "approved-issue-queue.json"
    queue.write_text("{not valid json", encoding="utf-8")

    assert load_queue(queue) == {"issues": [], "skipped": []}


def test_load_queue_reads_valid_queue_file(tmp_path: Path) -> None:
    queue = tmp_path / "approved-issue-queue.json"
    payload = {
        "issues": [{"repo": "stranske/Workflows", "title": "Add notification formatter tests"}],
        "skipped": [{"repo": "stranske/Template", "reason": "defer"}],
    }
    queue.write_text(json.dumps(payload), encoding="utf-8")

    assert load_queue(queue) == payload


def test_summarize_queue_counts_repos_titles_and_skipped_items() -> None:
    summary = summarize_queue(
        {
            "issues": [
                {"repo": "stranske/Workflows", "title": "First"},
                {"repo": "stranske/Workflows", "title": "Second"},
                {"repo": "stranske/Template", "title": "Third"},
            ],
            "skipped": [
                {"repo": "stranske/Ready", "reason": "no-new-work"},
                {"repo": "stranske/Fine-Art-Archive", "reason": "defer"},
            ],
        }
    )

    assert summary["total"] == 3
    assert summary["by_repo"] == {
        "stranske/Template": 1,
        "stranske/Workflows": 2,
    }
    assert summary["skipped_count"] == 2
    assert summary["issue_titles"] == ["First", "Second", "Third"]


def test_format_auto_labeled_section_uses_applied_wording() -> None:
    rendered = format_auto_labeled_section(
        {
            "apply_mode": True,
            "auto_labeled": [
                {
                    "repo": "stranske/Workflows",
                    "number": 2615,
                    "title": "Add repo-review notification formatter tests",
                    "age_days": 11,
                    "applied_priority": "priority:normal",
                    "applied": True,
                }
            ],
        }
    )

    assert "Auto-labeled this week (1 item)" in rendered
    assert "These were auto-labeled by the cron" in rendered
    assert "stranske/Workflows#2615" in rendered
    assert "**normal**" in rendered
    assert "dry-run; not yet applied" not in rendered
    assert "WOULD be auto-labeled" not in rendered


def test_format_auto_labeled_section_uses_dry_run_wording() -> None:
    rendered = format_auto_labeled_section(
        {
            "apply_mode": False,
            "auto_labeled": [
                {
                    "repo": "stranske/Workflows",
                    "number": 2615,
                    "title": "Add repo-review notification formatter tests",
                    "age_days": 11,
                    "applied_priority": "priority:low",
                    "applied": False,
                }
            ],
        }
    )

    assert "These WOULD be auto-labeled if the cron ran with --apply" in rendered
    assert "the labels are NOT on the issues yet" in rendered
    assert "stranske/Workflows#2615" in rendered
    assert "**low** _(dry-run; not yet applied)_" in rendered


def test_format_needs_human_section_renders_exact_decision_commands() -> None:
    rendered = format_needs_human_section(
        {
            "stale_days_threshold": 14,
            "needs_human": [
                {
                    "repo": "stranske/Workflows",
                    "number": 2615,
                    "title": "Add repo-review notification formatter tests",
                    "age_days": 22,
                    "url": "https://github.com/stranske/Workflows/issues/2615",
                    "surface_reason": "umbrella-shaped issue",
                    "labels": ["enhancement", "blocked", "agents"],
                }
            ],
        }
    )

    assert "Backlog needing your decision (1 item)" in rendered
    assert "### stranske/Workflows#2615: Add repo-review notification formatter tests" in rendered
    assert (
        "Promote: `gh issue edit 2615 --repo stranske/Workflows " "--add-label priority:normal`"
    ) in rendered
    assert (
        "Deprioritize: `gh issue edit 2615 --repo stranske/Workflows " "--add-label priority:low`"
    ) in rendered
    assert (
        "Close: `gh issue close 2615 --repo stranske/Workflows --comment "
        '"Out of scope; closing per backlog scan."`'
    ) in rendered


def test_format_docs_drift_section_bundles_one_remediation_per_drifting_repo() -> None:
    rendered = format_docs_drift_section(
        {
            "by_repo": [
                {
                    "repo": "stranske/Workflows",
                    "drift_instances": [
                        {
                            "doc_path": "README.md",
                            "claim": "Consumers use a retired pin.",
                            "authoritative_source": "docs/INTEGRATION_GUIDE.md",
                            "classification": "stale",
                        },
                        {
                            "doc_path": "docs/ci/WORKFLOWS.md",
                            "claim": "The active workflow roster omits a gate.",
                            "authoritative_source": ".github/workflows/pr-00-gate.yml",
                            "classification": "contradictory",
                        },
                    ],
                    "errors": [],
                },
                {
                    "repo": "stranske/Template",
                    "drift_instances": [
                        {
                            "doc_path": "docs/SETUP_CHECKLIST.md",
                            "claim": "A setup step names the wrong workflow.",
                            "authoritative_source": "templates/consumer-repo/.github/workflows",
                            "classification": "stale",
                        }
                    ],
                    "errors": [],
                },
            ]
        }
    )

    assert "Doc drift detected (2 repos)" in rendered
    assert rendered.count("gh issue create --repo stranske/Workflows") == 1
    assert rendered.count("gh issue create --repo stranske/Template") == 1
    assert "README.md" in rendered
    assert "docs/ci/WORKFLOWS.md" in rendered
    assert "- [ ] README.md" in rendered
    assert "- [ ] docs/ci/WORKFLOWS.md" in rendered


def test_format_docs_drift_section_surfaces_error_only_buckets_without_issue_command() -> None:
    rendered = format_docs_drift_section(
        {
            "by_repo": [
                {
                    "repo": "stranske/Workflows",
                    "drift_instances": [],
                    "errors": [
                        {"doc_path": "docs/ops/LOCAL_LANES.md", "error": "claude unavailable"},
                        {"doc_path": "docs/ops/GITNEXUS.md", "error": "timeout"},
                    ],
                }
            ]
        }
    )

    assert "Doc-drift scan errors (1 repo)" in rendered
    assert "**stranske/Workflows**: 2 doc(s) errored" in rendered
    assert "gh issue create --repo stranske/Workflows" not in rendered


@pytest.mark.parametrize("held,conflicts", [(1, 0), (0, 1)])
def test_held_approval_state_requires_review_on_both_surfaces(
    tmp_path, monkeypatch, held, conflicts
):
    from scripts import repo_review_notify as notify

    monkeypatch.setenv("HOME", str(tmp_path))
    queue = tmp_path / "queue.json"
    queue.write_text(
        json.dumps(
            {
                "issues": [],
                "held_approved_issues": [{}] * held,
                "approval_scope_conflicts": [{}] * conflicts,
                "upload_allowed": False,
            }
        )
    )
    _write_converged(tmp_path, "stranske/Workflows", [{"title": "Review proposal"}])
    packet_path = tmp_path / "human-decision-packet.md"
    notifications = []
    monkeypatch.setattr(notify, "display_notification", lambda **kw: notifications.append(kw))
    monkeypatch.setattr(
        "sys.argv", ["notify", "--output-dir", str(tmp_path), "--queue", str(queue)]
    )
    assert notify.main() == 0
    assert notifications[0]["title"] == "Repo-review: approvals remain held"
    assert (
        "1 agreed candidate awaiting decision · stranske/Workflows (1)"
        in notifications[0]["subtitle"]
    )
    assert str(packet_path.resolve()) in notifications[0]["message"]
    assert "Decide on 1 agreed candidate" in notifications[0]["message"]
    assert "before releasing intake" in notifications[0]["message"]
    assert "do not upload" in notifications[0]["message"].lower()
    desktop = (tmp_path / "Desktop" / notify.DESKTOP_FILENAME).read_text()
    assert (
        f"## Review approvals remain held: {held} approval(s), "
        f"{conflicts} unresolved scope conflict(s) · 1 agreed candidate awaiting decision\n"
    ) in desktop
    assert "**stranske/Workflows**: 1" in desktop
    assert str(packet_path.resolve()) in desktop.split("## When you're done", 1)[0]
    assert "Clean week" not in desktop
    assert "--apply" not in desktop


def test_write_desktop_reminder_covers_clean_and_uploadable_states(
    tmp_path: Path, monkeypatch
) -> None:

    monkeypatch.setenv("HOME", str(tmp_path))
    out_dir = tmp_path / "out"
    converged = out_dir / "round2" / "stranske__Workflows" / "converged.json"
    converged.parent.mkdir(parents=True)
    converged.write_text(
        json.dumps({"repo": "stranske/Workflows", "converged_candidates": []}),
        encoding="utf-8",
    )
    clean = write_desktop_reminder(
        queue_summary={"total": 0, "by_repo": {}, "skipped_count": 0, "issue_titles": []},
        backlog={},
        docs_drift={},
        scorecard={},
        packet_path=tmp_path / "packet.md",
        queue_path=tmp_path / "queue.json",
        output_dir=out_dir,
        workflows_steward_root=tmp_path,
    )
    assert "Clean week" in clean.read_text(encoding="utf-8")

    uploadable = write_desktop_reminder(
        queue_summary={
            "total": 1,
            "by_repo": {"stranske/Workflows": 1},
            "skipped_count": 1,
            "issue_titles": ["Fix coverage"],
        },
        backlog={"needs_human": [{"repo": "x", "number": 1, "title": "Decide", "age_days": 8}]},
        docs_drift={},
        scorecard={},
        packet_path=tmp_path / "packet.md",
        queue_path=tmp_path / "queue.json",
        output_dir=tmp_path / "out",
        workflows_steward_root=tmp_path,
    )
    text = uploadable.read_text(encoding="utf-8")
    assert "1 issue ready to upload" in text
    assert "Next action — upload the queued issues" in text
    assert "1 repo decision(s) skipped" in text


def test_scorecard_summary_uses_bucket_fallback_and_empty_sections() -> None:
    assert summarize_scorecard({"by_repo": [{"findings": [{}, {}], "errors": [{}]}]}) == (2, 1)
    assert format_auto_labeled_section({}) == ""
    assert format_needs_human_section({}) == ""
    assert format_docs_drift_section({"by_repo": []}) == ""


def test_notification_and_scan_loaders_handle_best_effort_failures(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    from scripts import repo_review_notify as notify

    missing = tmp_path / "missing.json"
    assert load_backlog_scan(None) == {"items": []}
    assert load_backlog_scan(missing) == {"items": []}
    assert load_docs_drift_scan(None) == {"by_repo": []}
    assert load_docs_drift_scan(missing) == {"by_repo": []}
    missing.write_text("{bad", encoding="utf-8")
    assert load_backlog_scan(missing) == {"items": []}
    assert load_docs_drift_scan(missing) == {"by_repo": []}

    monkeypatch.setattr(notify.shutil, "which", lambda _: None)
    notify.display_notification("title", "subtitle", "message")
    assert "not on PATH" in capsys.readouterr().err

    calls = []
    monkeypatch.setattr(notify.shutil, "which", lambda _: "/usr/bin/osascript")
    monkeypatch.setattr(
        notify.subprocess, "run", lambda args, **kwargs: calls.append((args, kwargs))
    )
    notify.display_notification('a"b', "sub", r"slash\\quote\"")
    assert calls[0][0][:2] == ["osascript", "-e"]
    assert '\\"' in calls[0][0][2]


def test_notification_ignores_os_error_and_reminder_falls_back_to_output_dir(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    from scripts import repo_review_notify as notify

    monkeypatch.setattr(notify.shutil, "which", lambda _: "/usr/bin/osascript")
    monkeypatch.setattr(
        notify.subprocess, "run", lambda *_, **__: (_ for _ in ()).throw(OSError("no"))
    )
    notify.display_notification("title", "subtitle", "message")
    assert "osascript failed" in capsys.readouterr().err

    monkeypatch.setenv("HOME", str(tmp_path))
    original_mkdir = Path.mkdir

    def fail_desktop_mkdir(path: Path, **kwargs) -> None:
        if path.name == "Desktop":
            raise OSError("no desktop")
        original_mkdir(path, **kwargs)

    monkeypatch.setattr(Path, "mkdir", fail_desktop_mkdir)
    target = notify.write_desktop_reminder(
        queue_summary={"total": 0, "by_repo": {}, "skipped_count": 0, "issue_titles": []},
        backlog={},
        docs_drift={},
        scorecard={},
        packet_path=tmp_path / "packet",
        queue_path=tmp_path / "queue",
        output_dir=tmp_path / "out",
        workflows_steward_root=tmp_path,
    )
    assert target == tmp_path / "out" / notify.DESKTOP_FILENAME


def test_scorecard_and_reminder_cover_error_and_decision_headlines(
    tmp_path: Path, monkeypatch
) -> None:
    rendered = format_scorecard_section(
        {
            "by_repo": [
                {"repo": "a/b", "errors": [{"error": "nope"}]},
                {
                    "repo": "c/d",
                    "findings": [
                        "bad",
                        {
                            "finding_id": "x",
                            "check": "Binary",
                            "score": 1,
                            "reason": "low",
                            "documentation_url": "https://docs",
                        },
                    ],
                },
            ]
        }
    )
    assert "Scan errors: 1" in rendered
    assert "**x**" in rendered and "https://docs" in rendered

    monkeypatch.setenv("HOME", str(tmp_path))
    common = {
        "packet_path": tmp_path / "packet",
        "queue_path": tmp_path / "queue",
        "output_dir": tmp_path / "out",
        "workflows_steward_root": tmp_path,
    }
    path = write_desktop_reminder(
        queue_summary={"total": 0, "by_repo": {}, "skipped_count": 0, "issue_titles": []},
        backlog={"needs_human": [{"repo": "a", "number": 1, "title": "x", "age_days": 8}]},
        docs_drift={
            "by_repo": [
                {
                    "repo": "a",
                    "drift_instances": [
                        {
                            "doc_path": "README.md",
                            "classification": "stale",
                            "claim": "old",
                            "authoritative_source": "docs/guide.md",
                        }
                    ],
                }
            ]
        },
        scorecard={},
        **common,
    )
    assert "backlog item and 1 doc-drift item need your decision" in path.read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize("partial", [False, True], ids=["complete", "partial"])
def test_desktop_note_lists_upload_and_undecided_agreed_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, partial: bool
) -> None:
    from scripts import repo_review_notify as notify

    monkeypatch.setenv("HOME", str(tmp_path))
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    packet_path = output_dir / "human-decision-packet.md"
    queue_path = output_dir / "approved-issue-queue.json"
    approved_title = "Upload the approved proposal"
    queue_path.write_text(
        json.dumps({"issues": [{"repo": "stranske/Beta", "title": approved_title}]}),
        encoding="utf-8",
    )
    _write_converged(output_dir, "stranske/Alpha", [{"title": "Review A"}, {"title": "Review B"}])
    long_title = f"{approved_title}. " + "Additional context for the repository owner. " * 5
    _write_converged(output_dir, "stranske/Beta", [{"title": long_title}])
    if partial:
        (output_dir / "round2" / "stranske__Missing").mkdir()
    notifications: list[dict[str, str]] = []
    monkeypatch.setattr(notify, "display_notification", lambda **kw: notifications.append(kw))
    monkeypatch.setattr(
        "sys.argv", ["notify", "--output-dir", str(output_dir), "--queue", str(queue_path)]
    )

    assert notify.main() == 0

    note = (tmp_path / "Desktop" / notify.DESKTOP_FILENAME).read_text(encoding="utf-8")
    headline, upload_titles = note.split("### Titles", 1)
    waiting_text = ("at least " if partial else "") + "2 agreed candidates awaiting decision"
    assert f"## {waiting_text.capitalize()} · 1 issue ready to upload\n" in headline
    assert f"- Decision packet: `{packet_path.resolve()}`" in note.splitlines()[:5]
    assert "### Agreed candidates awaiting decision by repository" in headline
    assert "**stranske/Alpha**: 2" in headline
    assert headline.index("**stranske/Alpha**: 2") < headline.index("**stranske/Beta**: 1")
    assert approved_title in upload_titles
    assert "## Next action — decide on the agreed candidates" in note
    assert "## Next action — upload the queued issues" in note
    assert "1 issue to upload" in notifications[0]["title"]
    assert notifications[0]["title"].startswith(f"Repo-review: {waiting_text} (+1 issue to upload")
    assert (
        notifications[0]["subtitle"]
        == "stranske/Alpha (2) awaiting decision · Beta (1) ready to upload"
    )
    assert str(packet_path.resolve()) in notifications[0]["message"]
    candidate_label = waiting_text.removesuffix(" awaiting decision")
    assert f"Decide on {candidate_label}" in notifications[0]["message"]
    assert "desktop reminder for uploads" in notifications[0]["message"]
    if partial:
        assert "could not read 1 converged file" in headline
        missing_file = output_dir / "round2" / "stranske__Missing" / "converged.json"
        assert f"- `{missing_file}`: converged.json missing" in headline
        assert "1 unreadable" in notifications[0]["title"]
        assert "Some convergence results could not be read" in notifications[0]["message"]


def _write_converged(output_dir: Path, repo: str, candidates: list[dict[str, object]]) -> Path:
    path = output_dir / "round2" / repo.replace("/", "__") / "converged.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"schema_version": "v1", "repo": repo, "converged_candidates": candidates}),
        encoding="utf-8",
    )
    return path


def test_undecided_agreed_candidates_change_the_headline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import repo_review_notify as notify

    out_waiting = tmp_path / "out_waiting"
    out_waiting.mkdir()
    queue_waiting = out_waiting / "approved-issue-queue.json"
    queue_waiting.write_text(json.dumps({"issues": [], "skipped": []}), encoding="utf-8")
    _write_converged(
        out_waiting,
        "stranske/Alpha",
        [{"title": "Add intake guard"}],
    )
    _write_converged(
        out_waiting,
        "another-owner/Alpha",
        [{"title": "Fix sync retry"}],
    )

    out_clean = tmp_path / "out_clean"
    out_clean.mkdir()
    queue_clean = out_clean / "approved-issue-queue.json"
    queue_clean.write_text(json.dumps({"issues": [], "skipped": []}), encoding="utf-8")
    _write_converged(out_clean, "stranske/Alpha", [])

    home_waiting = tmp_path / "home_waiting"
    home_clean = tmp_path / "home_clean"
    notifications_waiting: list[dict[str, str]] = []
    notifications_clean: list[dict[str, str]] = []

    monkeypatch.setenv("HOME", str(home_waiting))
    monkeypatch.setattr(
        notify, "display_notification", lambda **kw: notifications_waiting.append(kw)
    )
    monkeypatch.setattr(
        "sys.argv",
        ["notify", "--output-dir", str(out_waiting), "--queue", str(queue_waiting)],
    )
    assert notify.main() == 0
    waiting_note = (home_waiting / "Desktop" / notify.DESKTOP_FILENAME).read_text(encoding="utf-8")

    monkeypatch.setenv("HOME", str(home_clean))
    monkeypatch.setattr(notify, "display_notification", lambda **kw: notifications_clean.append(kw))
    monkeypatch.setattr(
        "sys.argv",
        ["notify", "--output-dir", str(out_clean), "--queue", str(queue_clean)],
    )
    assert notify.main() == 0
    clean_note = (home_clean / "Desktop" / notify.DESKTOP_FILENAME).read_text(encoding="utf-8")

    packet_waiting = str((out_waiting / "human-decision-packet.md").resolve())
    headline_section = waiting_note.split("## When you're done", 1)[0]
    assert "2 agreed candidates waiting for your decision" in headline_section
    assert f"- Decision packet: `{packet_waiting}`" in waiting_note.splitlines()[:5]
    assert "**stranske/Alpha**: 1" in headline_section
    assert "**another-owner/Alpha**: 1" in headline_section
    assert "## Next action — decide on the agreed candidates" in headline_section
    assert "config/repo_review_feedback.json" in headline_section
    assert "## Next action — upload the queued issues" not in waiting_note
    assert "Clean week" not in waiting_note
    assert "No fresh design-vs-implementation gaps" not in waiting_note
    assert "2 agreed candidates awaiting decision" in notifications_waiting[0]["title"]
    assert notifications_waiting[0]["subtitle"] == "another-owner/Alpha (1), stranske/Alpha (1)"
    assert packet_waiting in notifications_waiting[0]["message"]
    assert "Decide on 2 agreed candidates" in notifications_waiting[0]["message"]
    assert "clean week" not in notifications_waiting[0]["title"].lower()

    assert "## ✓ Clean week — no action required" in clean_note
    assert "## Next action — decide on the agreed candidates" not in clean_note
    assert notifications_clean[0]["title"] == "Repo-review: clean week"


@pytest.mark.parametrize(
    "contents", [b"{not valid json", bytes([255])], ids=["invalid-json", "invalid-utf8"]
)
def test_unreadable_converged_file_is_not_reported_as_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, contents: bytes
) -> None:
    from scripts import repo_review_notify as notify

    # 1. Missing round2 directory entirely.
    missing_dir = tmp_path / "missing_round2"
    missing_dir.mkdir()
    missing_queue = missing_dir / "approved-issue-queue.json"
    missing_queue.write_text(json.dumps({"issues": [], "skipped": []}), encoding="utf-8")

    missing_summary = summarize_undecided_candidates(missing_dir, {"issues": []})
    assert missing_summary["status"] == UNREADABLE_CONVERGED_STATUS
    assert missing_summary["readable"] is False
    assert missing_summary["total"] is None
    assert missing_summary["total"] != 0

    # 2. Malformed converged.json file.
    malformed_dir = tmp_path / "malformed_round2"
    bad_file = malformed_dir / "round2" / "stranske__Broken" / "converged.json"
    bad_file.parent.mkdir(parents=True)
    bad_file.write_bytes(contents)
    malformed_queue = malformed_dir / "approved-issue-queue.json"
    malformed_queue.write_text(json.dumps({"issues": [], "skipped": []}), encoding="utf-8")

    malformed_summary = summarize_undecided_candidates(malformed_dir, {"issues": []})
    assert malformed_summary["status"] == UNREADABLE_CONVERGED_STATUS
    assert malformed_summary["readable"] is False
    assert malformed_summary["total"] is None
    assert malformed_summary["total"] != 0
    assert any(entry["path"] == str(bad_file) for entry in malformed_summary["unreadable"])

    # 3. Missing converged.json inside an existing repo directory under round2/.
    missing_file_dir = tmp_path / "missing_file_round2"
    (missing_file_dir / "round2" / "stranske__EmptyDir").mkdir(parents=True)
    missing_file_summary = summarize_undecided_candidates(missing_file_dir, {"issues": []})
    assert missing_file_summary["status"] == UNREADABLE_CONVERGED_STATUS
    assert missing_file_summary["readable"] is False
    assert missing_file_summary["total"] is None

    # 4. End-to-end main() on malformed output must not report Clean week or No action required.
    notifications: list[dict[str, str]] = []
    monkeypatch.setenv("HOME", str(tmp_path / "home_malformed"))
    monkeypatch.setattr(notify, "display_notification", lambda **kw: notifications.append(kw))
    monkeypatch.setattr(
        "sys.argv",
        ["notify", "--output-dir", str(malformed_dir), "--queue", str(malformed_queue)],
    )
    assert notify.main() == 0
    note = (tmp_path / "home_malformed" / "Desktop" / notify.DESKTOP_FILENAME).read_text(
        encoding="utf-8"
    )
    assert "Could not read agreed candidates" in note
    assert "Clean week" not in note
    assert "No fresh design-vs-implementation gaps" not in note
    assert "clean week" not in notifications[0]["title"].lower()
    assert "No action required" not in notifications[0]["message"]


def test_summarize_undecided_candidates_subtracts_approved_queue_items(tmp_path: Path) -> None:
    _write_converged(
        tmp_path,
        "stranske/Alpha",
        [
            {"title": "Fix `foo`."},
            {"title": "Add bar test"},
        ],
    )
    _write_converged(
        tmp_path,
        "stranske/Beta",
        [{"title": "Held candidate"}],
    )
    queue = {
        "issues": [{"repo": "stranske/Alpha", "title": "Fix foo"}],
        "held_approved_issues": [{"repo": "stranske/Beta", "title": "Held candidate"}],
    }
    summary = summarize_undecided_candidates(tmp_path, queue)
    assert summary["status"] == "ok"
    assert summary["readable"] is True
    assert summary["total"] == 1
    assert summary["by_repo"] == {"stranske/Alpha": 1}


def test_notify_main_forwards_improvements_link(tmp_path: Path, monkeypatch) -> None:
    from scripts import repo_review_notify as notify

    output_dir = tmp_path / "docs/reports/repo-review"
    output_dir.mkdir(parents=True)
    queue_path = output_dir / "approved-issue-queue.json"
    queue_path.write_text(
        json.dumps({"issues": [], "skipped": []}),
        encoding="utf-8",
    )
    improvements = output_dir / "improvements.md"
    improvements.write_text("# Monthly product improvements\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(notify, "display_notification", lambda *_, **__: None)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "notify",
            "--output-dir",
            str(output_dir),
            "--queue",
            str(queue_path),
            "--improvements",
            str(improvements),
            "--skip-notification",
            "--workflows-steward-root",
            str(tmp_path),
        ],
    )

    assert notify.main() == 0
    desktop = tmp_path / "Desktop" / notify.DESKTOP_FILENAME
    body = desktop.read_text(encoding="utf-8")
    assert f"Monthly product improvements: `{improvements}`" in body
