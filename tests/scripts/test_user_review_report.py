"""Tests for scripts/user_review_report.py."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from scripts import repo_review_coordinator as coordinator
from scripts import repo_review_notify as notify
from scripts import user_review_report


def test_report_prints_zero_for_no_reviews(capsys: pytest.CaptureFixture[str]) -> None:
    """When no pull requests carry user-review threads, print the zero summary line."""
    empty_graphql = json.dumps(
        {
            "data": {
                "repository": {
                    "pullRequests": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": [],
                    }
                }
            }
        }
    )

    exit_code = user_review_report.main(
        ["--repo", "stranske/Workflows"],
        runner=lambda _args: empty_graphql,
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    first_line = captured.out.splitlines()[0]
    assert first_line == (
        "Reviewed PRs: 0/40 | points: 0 | answered with code change: 0 | "
        "answered as wrong: 0 | open on merged PRs: 0"
    )


def test_collect_review_stats_classifies_threads_and_caps_at_limit() -> None:
    """Counts code changes, wrong replies, open threads on merged PRs, and enforces the 40-PR cap."""
    marker = user_review_report.USER_REVIEW_MARKER
    pr_nodes = [
        {
            "number": 10,
            "state": "MERGED",
            "mergedAt": "2026-12-20T12:00:00Z",
            "comments": {"nodes": []},
            "commits": {
                "nodes": [
                    {"commit": {"committedDate": "2026-12-20T10:30:00Z"}},
                ]
            },
            "reviewThreads": {
                "nodes": [
                    # Outdated -> answered with code change
                    {
                        "id": "t1",
                        "isResolved": True,
                        "isOutdated": True,
                        "comments": {
                            "nodes": [
                                {"body": f"{marker}\nPoint 1", "createdAt": "2026-12-20T10:00:00Z"}
                            ]
                        },
                    },
                    # Resolved after follow-up commit -> answered with code change
                    {
                        "id": "t2",
                        "isResolved": True,
                        "isOutdated": False,
                        "comments": {
                            "nodes": [
                                {"body": f"{marker}\nPoint 2", "createdAt": "2026-12-20T10:00:00Z"},
                                {
                                    "body": "Fixed in next commit.",
                                    "createdAt": "2026-12-20T10:31:00Z",
                                },
                            ]
                        },
                    },
                    # Disputed as false positive without code change -> answered as wrong
                    {
                        "id": "t3",
                        "isResolved": True,
                        "isOutdated": False,
                        "comments": {
                            "nodes": [
                                {"body": f"{marker}\nPoint 3", "createdAt": "2026-12-20T10:00:00Z"},
                                {
                                    "body": "False positive: this is intended behavior.",
                                    "createdAt": "2026-12-20T10:15:00Z",
                                },
                            ]
                        },
                    },
                    # Unresolved on merged PR -> open on merged PRs
                    {
                        "id": "t4",
                        "isResolved": False,
                        "isOutdated": False,
                        "comments": {
                            "nodes": [
                                {"body": f"{marker}\nPoint 4", "createdAt": "2026-12-20T10:00:00Z"}
                            ]
                        },
                    },
                    # Non-user-review thread (e.g. CodeRabbit) -> ignored
                    {
                        "id": "t5",
                        "isResolved": False,
                        "isOutdated": False,
                        "comments": {
                            "nodes": [
                                {"body": "CodeRabbit comment", "createdAt": "2026-12-20T10:00:00Z"}
                            ]
                        },
                    },
                ]
            },
        },
        # Reviewed PR with "No problems found." comment counts toward reviewed_prs
        {
            "number": 11,
            "state": "MERGED",
            "mergedAt": "2026-12-21T12:00:00Z",
            "comments": {"nodes": [{"body": f"No problems found.\n\n{marker}"}]},
            "commits": {"nodes": []},
            "reviewThreads": {"nodes": []},
        },
        # Unreviewed PR is ignored
        {
            "number": 12,
            "state": "OPEN",
            "mergedAt": None,
            "comments": {"nodes": [{"body": "Regular comment"}]},
            "commits": {"nodes": []},
            "reviewThreads": {"nodes": []},
        },
    ]

    stats = user_review_report.collect_review_stats(pr_nodes, limit=40)
    assert stats.reviewed_prs == 2
    assert stats.points == 4
    assert stats.answered_with_code_change == 2
    assert stats.answered_as_wrong == 1
    assert stats.open_on_merged == 1
    assert stats.status == "IN_PROGRESS"

    # Respects explicit limit
    capped = user_review_report.collect_review_stats(pr_nodes, limit=1)
    assert capped.reviewed_prs == 1
    assert capped.points == 4


def test_classify_thread_preserves_false_positive_on_outdated_and_requires_fix_evidence() -> None:
    """Outdated locations do not erase explicit rejections or invent fixes."""
    marker = user_review_report.USER_REVIEW_MARKER
    merged_at = user_review_report._parse_iso("2026-12-20T12:00:00Z")
    commit_times = [dt for dt in [user_review_report._parse_iso("2026-12-20T10:30:00Z")] if dt]

    # Explicit false positive later outdated by another edit stays answered_as_wrong.
    outdated_false_positive = {
        "id": "t-fp-outdated",
        "isResolved": True,
        "isOutdated": True,
        "comments": {
            "nodes": [
                {"body": f"{marker}\nPoint A", "createdAt": "2026-12-20T10:00:00Z"},
                {
                    "body": "False positive: this is intended behavior.",
                    "createdAt": "2026-12-20T10:15:00Z",
                },
            ]
        },
    }
    assert user_review_report.classify_thread(
        outdated_false_positive,
        pr_state="MERGED",
        merged_at=merged_at,
        commit_times=commit_times,
    ) == (False, True, False)

    # Silent resolution on a non-outdated thread with an unrelated follow-up commit
    # is not counted as answered_with_code_change without affirmative fix evidence.
    silent_resolve = {
        "id": "t-silent",
        "isResolved": True,
        "isOutdated": False,
        "comments": {
            "nodes": [
                {"body": f"{marker}\nPoint B", "createdAt": "2026-12-20T10:00:00Z"},
            ]
        },
    }
    assert user_review_report.classify_thread(
        silent_resolve,
        pr_state="MERGED",
        merged_at=merged_at,
        commit_times=commit_times,
    ) == (False, False, False)

    # Outdated thread with no commit before merge does not count as code change before merge.
    outdated_no_commit = {
        "id": "t-no-commit",
        "isResolved": True,
        "isOutdated": True,
        "comments": {
            "nodes": [
                {"body": f"{marker}\nPoint C", "createdAt": "2026-12-20T10:00:00Z"},
            ]
        },
    }
    assert user_review_report.classify_thread(
        outdated_no_commit,
        pr_state="MERGED",
        merged_at=merged_at,
        commit_times=[],
    ) == (False, False, False)

    # Earlier pushback superseded by an explicit fix reply and follow-up commit counts as fixed.
    reversed_to_fix = {
        "id": "t-reversed",
        "isResolved": True,
        "isOutdated": False,
        "comments": {
            "nodes": [
                {"body": f"{marker}\nPoint D", "createdAt": "2026-12-20T10:00:00Z"},
                {"body": "False positive at first glance.", "createdAt": "2026-12-20T10:10:00Z"},
                {"body": "Actually fixed in commit abc1234.", "createdAt": "2026-12-20T10:35:00Z"},
            ]
        },
    }
    assert user_review_report.classify_thread(
        reversed_to_fix,
        pr_state="MERGED",
        merged_at=merged_at,
        commit_times=commit_times,
    ) == (True, False, False)


def test_report_fails_loudly_on_graphql_errors(capsys: pytest.CaptureFixture[str]) -> None:
    """GraphQL errors and non-object payloads must exit non-zero instead of reporting zero."""
    error_payload = json.dumps({"errors": [{"message": "API rate limit exceeded"}]})

    exit_code = user_review_report.main(
        ["--repo", "stranske/Workflows"],
        runner=lambda _args: error_payload,
    )
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "API rate limit exceeded" in captured.err
    assert captured.out == ""

    exit_code_non_object = user_review_report.main(
        ["--repo", "stranske/Workflows"],
        runner=lambda _args: "[]",
    )
    captured_non_object = capsys.readouterr()

    assert exit_code_non_object == 1
    assert "JSON object" in captured_non_object.err
    assert captured_non_object.out == ""


def test_user_review_stats_pass_hold_and_stop_rules() -> None:
    """Status reflects the 20-pass, <8-stop, and >1-in-5-wrong-stop rules over 40 PRs."""
    passing = user_review_report.UserReviewStats(
        reviewed_prs=40, limit=40, points=30, answered_with_code_change=20, answered_as_wrong=6
    )
    assert passing.status == "PASS"

    hold = user_review_report.UserReviewStats(
        reviewed_prs=40, limit=40, points=20, answered_with_code_change=12, answered_as_wrong=4
    )
    assert hold.status == "HOLD"

    stop_low_fixes = user_review_report.UserReviewStats(
        reviewed_prs=40, limit=40, points=10, answered_with_code_change=7, answered_as_wrong=0
    )
    assert stop_low_fixes.status == "STOP"

    stop_too_many_wrong = user_review_report.UserReviewStats(
        reviewed_prs=40, limit=40, points=25, answered_with_code_change=20, answered_as_wrong=6
    )
    assert stop_too_many_wrong.status == "STOP"


def test_user_review_report_output_option_writes_clean_json_to_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--output writes machine-readable JSON to PATH without mixing it into stdout/stderr."""
    empty_graphql = json.dumps(
        {
            "data": {
                "repository": {
                    "pullRequests": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": [],
                    }
                }
            }
        }
    )
    out_path = tmp_path / "nested" / "user-review-report.json"

    exit_code = user_review_report.main(
        ["--repo", "stranske/Workflows", "--json", "--output", str(out_path)],
        runner=lambda _args: empty_graphql,
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert captured.out == ""
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["reviewed_prs"] == 0
    assert payload["limit"] == 40
    assert payload["status"] == "IN_PROGRESS"


def _write_minimal_converged(output_dir: Path, repo: str) -> None:
    safe = repo.replace("/", "__")
    path = output_dir / "round2" / safe / "converged.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"schema_version": "v1", "repo": repo, "converged_candidates": []}),
        encoding="utf-8",
    )


def _write_minimal_docs_drift(cmd: list[str]) -> None:
    out = Path(cmd[cmd.index("--out") + 1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "generated_on": "2026-12-28T00:00:00Z",
                "total_docs_scanned": 0,
                "total_drift_instances": 0,
                "total_accurate_instances": 0,
                "total_errors": 0,
                "by_repo": [],
            }
        )
        + "\n",
        encoding="utf-8",
    )


def test_weekly_review_prints_the_user_review_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Coordinator runs user_review_report before preflight and notifier prints the line.

    When the report succeeds, the owner's weekly packet includes the status,
    verdict meaning, and counts. When the report fails, any stale prior file is
    removed first, the packet says ``not measured``, and the coordinator exit
    code is unchanged. With ``--repos`` the report does not run.
    """
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    monkeypatch.setenv("HOME", str(home_dir))
    monkeypatch.setattr(notify, "display_notification", lambda **_kwargs: None)

    steward_root = tmp_path / "steward"
    registry_path = steward_root / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text("{}\n", encoding="utf-8")
    (steward_root / "config" / "source_of_truth_docs.yml").write_text(
        "repos: {}\n", encoding="utf-8"
    )
    fleet_report_cli = steward_root / "scripts" / "user_review_report.py"
    fleet_report_cli.parent.mkdir(parents=True)
    fleet_report_cli.write_text(
        "import argparse\n"
        "parser = argparse.ArgumentParser()\n"
        "parser.add_argument('--fleet', action='store_true')\n"
        "parser.add_argument('--json', action='store_true')\n"
        "parser.add_argument('--output')\n"
        "parser.parse_args()\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            steward_root,
            [],
            [SimpleNamespace(repo="stranske/Example", status="active", local_path="Example")],
            [],
        ),
    )
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo_with_restarts",
        lambda **kwargs: (
            _write_minimal_converged(kwargs["output_dir"], kwargs["repo"])
            or {
                "repo": kwargs["repo"],
                "round1": {"succeeded": True, "duration_seconds": 0.01},
                "round2": {"succeeded": True, "duration_seconds": 0.01},
                "body_writer": {"succeeded": True, "duration_seconds": 0.01},
                "skip_gate_fired": False,
            }
        ),
    )

    def _run_case(
        case_name: str,
        *,
        report_payload: dict[str, object] | None,
        report_succeeds: bool,
        repos: list[str] | None = None,
        seed_stale_report: bool = True,
    ) -> tuple[int, str, list[str], dict[str, tuple[list[str], int]], list[bool]]:
        output_dir = tmp_path / case_name
        output_dir.mkdir(parents=True)
        stale_report = output_dir / "user-review-report.json"
        if seed_stale_report:
            stale_report.write_text(
                json.dumps(
                    {
                        "status": "STOP",
                        "total": {
                            "reviewed_prs": 40,
                            "limit": 40,
                            "answered_with_code_change": 1,
                            "answered_as_wrong": 9,
                            "open_prs": [],
                            "status": "STOP",
                        },
                    }
                ),
                encoding="utf-8",
            )

        events: list[str] = []
        recorded_cmds: dict[str, tuple[list[str], int]] = {}
        existed_before_report: list[bool] = []

        real_archive = coordinator.archive_prior_cycle

        def tracked_archive(out_dir: Path) -> dict[str, object]:
            events.append("archive_prior_cycle")
            return real_archive(out_dir)

        def tracked_provenance(**_kwargs: object) -> dict[str, object]:
            events.append("validate_fleet_provenance")
            return {"ok": True, "checked_at": "test", "repos": []}

        def fake_run_subprocess(
            cmd: list[str], *, cwd: Path, log_path: Path, name: str, timeout: int
        ) -> coordinator.StepResult:
            events.append(name)
            recorded_cmds[name] = (cmd, timeout)
            if name == "user-review-report":
                out_file = Path(cmd[cmd.index("--output") + 1])
                existed_before_report.append(out_file.exists())
                if report_payload is not None:
                    out_file.write_text(json.dumps(report_payload, indent=2), encoding="utf-8")
                return coordinator.StepResult(
                    name=name,
                    succeeded=report_succeeds,
                    duration_seconds=0.01,
                    notes="ok" if report_succeeds else "exit 1; gh api failed",
                )
            if name == "final-evaluator":
                (output_dir / "approved-issue-queue.json").write_text(
                    json.dumps({"issues": [], "skipped": []}), encoding="utf-8"
                )
                (output_dir / "human-decision-packet.md").write_text("# Packet\n", encoding="utf-8")
            elif name == "docs-drift-scan":
                _write_minimal_docs_drift(cmd)
            elif name == "notify":
                monkeypatch.setattr("sys.argv", ["repo_review_notify.py", *cmd[2:]])
                rc_notify = notify.main()
                return coordinator.StepResult(
                    name=name, succeeded=(rc_notify == 0), duration_seconds=0.01
                )
            return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

        monkeypatch.setattr(coordinator, "archive_prior_cycle", tracked_archive)
        monkeypatch.setattr(coordinator, "validate_fleet_provenance", tracked_provenance)
        monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)

        args = SimpleNamespace(
            output_dir=str(output_dir),
            registry=str(registry_path),
            repos=repos or [],
            agents=["codex", "claude"],
            skip_preflight=False,
            skip_gitnexus_preflight=True,
            round1_timeout=30,
            round2_timeout=30,
            max_turns=1,
            disable_skip_gate=True,
            skip_auto_archive=False,
            repair_attempts=0,
            docs_drift_timeout=None,
        )
        rc = coordinator.run(args)
        packet_text = (home_dir / "Desktop" / notify.DESKTOP_FILENAME).read_text(encoding="utf-8")
        return rc, packet_text, events, recorded_cmds, existed_before_report

    # 1. Successful fleet report -> line appears in packet with PASS verdict meaning.
    rc_ok, packet_ok, events_ok, cmds_ok, existed_ok = _run_case(
        "out-ok",
        report_payload={
            "status": "PASS",
            "total": {
                "reviewed_prs": 40,
                "limit": 40,
                "points": 32,
                "answered_with_code_change": 22,
                "answered_as_wrong": 2,
                "open_prs": [],
                "status": "PASS",
            },
            "unreadable": [],
        },
        report_succeeds=True,
    )
    assert rc_ok == 0
    assert existed_ok == [False], "old user-review-report.json must be removed before running"
    assert events_ok.index("archive_prior_cycle") < events_ok.index("user-review-report")
    assert events_ok.index("user-review-report") < events_ok.index("preflight")
    # Last validate_fleet_provenance remains directly before notify.
    last_prov = len(events_ok) - 1 - events_ok[::-1].index("validate_fleet_provenance")
    assert events_ok[last_prov + 1] == "notify"

    report_cmd, report_timeout = cmds_ok["user-review-report"]
    assert report_timeout == 600
    assert "--fleet" in report_cmd
    assert "--json" in report_cmd
    assert "--output" in report_cmd
    assert report_cmd[report_cmd.index("--output") + 1].endswith("user-review-report.json")

    ok_lines = [line for line in packet_ok.splitlines() if line.startswith("user review:")]
    assert len(ok_lines) == 1
    assert "not measured" not in ok_lines[0]
    assert "PASS" in ok_lines[0]
    assert "may be widened to all product changes" in ok_lines[0]
    assert "reviewed 40/40" in ok_lines[0]
    assert "settled 40/40" in ok_lines[0]
    assert "answered with a code change: 22" in ok_lines[0]
    assert "answered as wrong: 2" in ok_lines[0]

    # 2. Failing report -> stale file removed, packet says "not measured", exit code unchanged.
    rc_fail, packet_fail, _events_fail, _cmds_fail, existed_fail = _run_case(
        "out-fail",
        report_payload=None,
        report_succeeds=False,
    )
    assert rc_fail == 0
    assert existed_fail == [False]
    fail_lines = [line for line in packet_fail.splitlines() if line.startswith("user review:")]
    assert len(fail_lines) == 1
    assert fail_lines[0].startswith("user review: not measured (")
    assert "STOP" not in fail_lines[0]

    # 3. Focused --repos run -> report does not run and stale file is not printed as measured.
    rc_focused, packet_focused, events_focused, _cmds_focused, _existed_focused = _run_case(
        "out-focused",
        report_payload=None,
        report_succeeds=True,
        repos=["stranske/Example"],
    )
    assert rc_focused == 0
    assert "user-review-report" not in events_focused
    focused_lines = [
        line for line in packet_focused.splitlines() if line.startswith("user review:")
    ]
    assert len(focused_lines) == 1
    assert focused_lines[0].startswith("user review: not measured (")


def test_unreadable_products_are_named_in_the_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When products cannot be read, the packet line names every unreadable product."""
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    monkeypatch.setenv("HOME", str(home_dir))
    monkeypatch.setattr(notify, "display_notification", lambda **_kwargs: None)

    output_dir = tmp_path / "out"
    output_dir.mkdir()
    queue_path = output_dir / "approved-issue-queue.json"
    queue_path.write_text(json.dumps({"issues": [], "skipped": []}), encoding="utf-8")
    _write_minimal_converged(output_dir, "stranske/Example")

    report_path = output_dir / "user-review-report.json"
    report_path.write_text(
        json.dumps(
            {
                "status": "NOT READABLE",
                "total": {
                    "reviewed_prs": 25,
                    "limit": 40,
                    "points": 14,
                    "answered_with_code_change": 10,
                    "answered_as_wrong": 1,
                    "open_prs": ["stranske/App#7 Open PR", "stranske/App#8 Open PR"],
                    "unreadable_repos": [
                        ["stranske/Product-Alpha", "API rate limit exceeded"],
                    ],
                    "status": "NOT READABLE",
                },
                "unreadable": [
                    {"repo": "stranske/Product-Alpha", "error": "API rate limit exceeded"},
                    {"repo": "stranske/Product-Beta", "error": "comments list was cut off"},
                ],
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "sys.argv",
        [
            "repo_review_notify.py",
            "--output-dir",
            str(output_dir),
            "--queue",
            str(queue_path),
            "--user-review-report",
            str(report_path),
        ],
    )
    assert notify.main() == 0

    packet = (home_dir / "Desktop" / notify.DESKTOP_FILENAME).read_text(encoding="utf-8")
    lines = [line for line in packet.splitlines() if line.startswith("user review:")]
    assert len(lines) == 1
    line = lines[0]
    assert "NOT READABLE" in line
    assert "reviewed 25/40" in line
    assert "settled 23/40" in line
    assert "answered with a code change: 10" in line
    assert "answered as wrong: 1" in line
    assert "stranske/Product-Alpha" in line
    assert "stranske/Product-Beta" in line
    assert line.count("stranske/Product-Alpha") == 1


def test_notify_user_review_verdict_meanings_and_stale_report(tmp_path: Path) -> None:
    """Every #6171 verdict meaning is stated verbatim and stale/missing files print not measured."""
    for status, expected_phrase in (
        ("PASS", "may be widened to all product changes"),
        (
            "STOP",
            "the rule in #6171 says: switch off with USER_REVIEW_ENABLED=false; "
            "nothing does this by itself",
        ),
        ("HOLD", "stays as it is"),
    ):
        report_path = tmp_path / f"{status.lower()}.json"
        report_path.write_text(
            json.dumps(
                {
                    "status": status,
                    "total": {
                        "reviewed_prs": 40,
                        "limit": 40,
                        "answered_with_code_change": 15,
                        "answered_as_wrong": 2,
                        "open_prs": [],
                        "status": status,
                    },
                }
            ),
            encoding="utf-8",
        )
        summary = notify.load_user_review_report(report_path)
        line = notify.format_user_review_line(summary)
        assert line.startswith(f"user review: {status} ({expected_phrase})")
        assert "\n" not in line

    # Missing file -> not measured with reason
    missing_line = notify.format_user_review_line(
        notify.load_user_review_report(tmp_path / "does-not-exist.json")
    )
    assert missing_line.startswith("user review: not measured (")
    assert "missing" in missing_line

    # Stale file (older than max age) -> not measured with reason
    stale_path = tmp_path / "stale.json"
    stale_path.write_text(
        json.dumps(
            {
                "status": "PASS",
                "total": {
                    "reviewed_prs": 40,
                    "limit": 40,
                    "answered_with_code_change": 25,
                    "answered_as_wrong": 0,
                    "open_prs": [],
                    "status": "PASS",
                },
            }
        ),
        encoding="utf-8",
    )
    old_ts = (datetime.now(tz=UTC) - timedelta(days=5)).timestamp()
    os.utime(stale_path, (old_ts, old_ts))
    stale_line = notify.format_user_review_line(notify.load_user_review_report(stale_path))
    assert stale_line.startswith("user review: not measured (")
    assert "stale" in stale_line

    # Report predating archived prior cycle -> not measured with reason
    out_dir = tmp_path / "archived-check"
    archived_converged = (
        out_dir / "archive" / "2026-12-27" / "round2" / "stranske__A" / "converged.json"
    )
    archived_converged.parent.mkdir(parents=True)
    archived_converged.write_text("{}", encoding="utf-8")
    older_report = out_dir / "user-review-report.json"
    older_report.write_text(stale_path.read_text(encoding="utf-8"), encoding="utf-8")
    earlier_ts = (datetime.now(tz=UTC) - timedelta(hours=2)).timestamp()
    os.utime(older_report, (earlier_ts, earlier_ts))
    predated_line = notify.format_user_review_line(
        notify.load_user_review_report(older_report, output_dir=out_dir)
    )
    assert predated_line.startswith("user review: not measured (")
    assert "archived" in predated_line


def test_coordinator_invokes_real_user_review_report_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Coordinator invokes the real scripts/user_review_report.py CLI and produces a report."""
    repo_root = Path(__file__).resolve().parents[2]
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    monkeypatch.setenv("HOME", str(home_dir))
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    monkeypatch.setattr(notify, "display_notification", lambda **_kwargs: None)

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_gh = fake_bin / "gh"
    fake_gh.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        "args = sys.argv[1:]\n"
        "if args[:2] == ['repo', 'view']:\n"
        "    print('stranske/Workflows')\n"
        "elif args[:2] == ['api', 'graphql']:\n"
        "    print(json.dumps({\n"
        "        'data': {\n"
        "            'repository': {\n"
        "                'pullRequests': {\n"
        "                    'pageInfo': {'hasNextPage': False, 'endCursor': None},\n"
        "                    'nodes': [],\n"
        "                }\n"
        "            }\n"
        "        }\n"
        "    }))\n"
        "else:\n"
        "    sys.stderr.write(f'unexpected gh args: {args!r}\\n')\n"
        "    sys.exit(1)\n",
        encoding="utf-8",
    )
    fake_gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}")

    output_dir = tmp_path / "out-real-cli"
    output_dir.mkdir()
    stale_report = output_dir / "user-review-report.json"
    stale_report.write_text(
        json.dumps(
            {
                "status": "STOP",
                "reviewed_prs": 40,
                "limit": 40,
                "answered_with_code_change": 1,
                "answered_as_wrong": 9,
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            repo_root,
            [],
            [SimpleNamespace(repo="stranske/Example", status="active", local_path="Example")],
            [],
        ),
    )
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo_with_restarts",
        lambda **kwargs: (
            _write_minimal_converged(kwargs["output_dir"], kwargs["repo"])
            or {
                "repo": kwargs["repo"],
                "round1": {"succeeded": True, "duration_seconds": 0.01},
                "round2": {"succeeded": True, "duration_seconds": 0.01},
                "body_writer": {"succeeded": True, "duration_seconds": 0.01},
                "skip_gate_fired": False,
            }
        ),
    )
    monkeypatch.setattr(
        coordinator,
        "validate_fleet_provenance",
        lambda **_kwargs: {"ok": True, "checked_at": "test", "repos": []},
    )

    real_run_subprocess = coordinator.run_subprocess
    user_review_results: list[coordinator.StepResult] = []

    def hybrid_run_subprocess(
        cmd: list[str], *, cwd: Path, log_path: Path, name: str, timeout: int
    ) -> coordinator.StepResult:
        if name == "user-review-report":
            result = real_run_subprocess(
                cmd, cwd=cwd, log_path=log_path, name=name, timeout=timeout
            )
            user_review_results.append(result)
            return result
        if name == "final-evaluator":
            (output_dir / "approved-issue-queue.json").write_text(
                json.dumps({"issues": [], "skipped": []}), encoding="utf-8"
            )
            (output_dir / "human-decision-packet.md").write_text("# Packet\n", encoding="utf-8")
        elif name == "docs-drift-scan":
            _write_minimal_docs_drift(cmd)
        elif name == "notify":
            monkeypatch.setattr("sys.argv", ["repo_review_notify.py", *cmd[2:]])
            rc_notify = notify.main()
            return coordinator.StepResult(
                name=name, succeeded=(rc_notify == 0), duration_seconds=0.01
            )
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "run_subprocess", hybrid_run_subprocess)

    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(repo_root / "config" / "repo_review_registry.json"),
        repos=[],
        agents=["codex", "claude"],
        skip_preflight=False,
        skip_gitnexus_preflight=True,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=1,
        disable_skip_gate=True,
        skip_auto_archive=False,
        repair_attempts=0,
        docs_drift_timeout=None,
    )
    rc = coordinator.run(args)
    assert rc == 0
    assert len(user_review_results) == 1
    assert user_review_results[0].succeeded, (
        f"real user_review_report.py CLI failed: {user_review_results[0].notes}\n"
        f"{(output_dir / 'logs' / 'coordinator' / 'user-review-report.log').read_text(encoding='utf-8')}"
    )

    assert stale_report.is_file(), "real CLI must replace user-review-report.json"
    payload = json.loads(stale_report.read_text(encoding="utf-8"))
    stats = payload["total"] if isinstance(payload.get("total"), dict) else payload
    assert (payload.get("status") or stats.get("status")) == "IN_PROGRESS"
    assert stats["reviewed_prs"] == 0

    packet = (home_dir / "Desktop" / notify.DESKTOP_FILENAME).read_text(encoding="utf-8")
    lines = [line for line in packet.splitlines() if line.startswith("user review:")]
    assert len(lines) == 1
    assert "not measured" not in lines[0]
    assert "IN_PROGRESS" in lines[0]
    assert "reviewed 0/40" in lines[0]


def test_build_user_review_report_cmd_tracks_cli_fleet_support(tmp_path: Path) -> None:
    """Coordinator passes --fleet only when user_review_report.py advertises --fleet."""
    out_path = tmp_path / "user-review-report.json"

    missing_root = tmp_path / "missing-script"
    missing_root.mkdir()
    missing_cmd = coordinator.build_user_review_report_cmd(missing_root, out_path)
    assert "--fleet" not in missing_cmd
    assert missing_cmd[-3:] == ["--json", "--output", str(out_path)]

    single_repo_root = tmp_path / "single-repo"
    single_script = single_repo_root / "scripts" / "user_review_report.py"
    single_script.parent.mkdir(parents=True)
    single_script.write_text(
        "import argparse\n"
        "parser = argparse.ArgumentParser(formatter_class=argparse.RawTextHelpFormatter)\n"
        "parser.add_argument(\n"
        "    '--repo',\n"
        "    help='Single repository mode.\\n--fleet is not supported yet.',\n"
        ")\n"
        "parser.add_argument('--json', action='store_true')\n"
        "parser.add_argument('--output')\n"
        "parser.parse_args()\n",
        encoding="utf-8",
    )
    single_cmd = coordinator.build_user_review_report_cmd(single_repo_root, out_path)
    assert "--fleet" not in single_cmd
    assert single_cmd[-3:] == ["--json", "--output", str(out_path)]

    failing_help_root = tmp_path / "failing-help"
    failing_help_script = failing_help_root / "scripts" / "user_review_report.py"
    failing_help_script.parent.mkdir(parents=True)
    failing_help_script.write_text(
        "import sys\n" "print('  --fleet  ignored on nonzero exit')\n" "sys.exit(1)\n",
        encoding="utf-8",
    )
    failing_help_cmd = coordinator.build_user_review_report_cmd(failing_help_root, out_path)
    assert "--fleet" not in failing_help_cmd

    fleet_root = tmp_path / "fleet-repo"
    fleet_script = fleet_root / "scripts" / "user_review_report.py"
    fleet_script.parent.mkdir(parents=True)
    fleet_script.write_text(
        "import argparse\n"
        "from pathlib import Path\n"
        "parser = argparse.ArgumentParser()\n"
        f"if Path.cwd().resolve() == Path({str(fleet_root.resolve())!r}):\n"
        "    parser.add_argument('--fleet', action='store_true')\n"
        "parser.add_argument('--json', action='store_true')\n"
        "parser.add_argument('--output')\n"
        "parser.parse_args()\n",
        encoding="utf-8",
    )
    fleet_cmd = coordinator.build_user_review_report_cmd(fleet_root, out_path)
    assert "--fleet" in fleet_cmd
    assert fleet_cmd[-4:] == ["--fleet", "--json", "--output", str(out_path)]
