"""Tests for scripts/verify_lock_refresh_pilot_release_age.py (#6258 tasks 2–3)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from scripts import sync_dev_dependencies as sdd
from scripts.verify_lock_refresh_pilot_release_age import (
    WORKFLOWS_6212_MERGED_AT,
    GitHubApiError,
    LockRefreshPull,
    LockRefreshTerminalCounts,
    acceptance_a1_report,
    acceptance_a3_report,
    acceptance_a3_satisfied,
    build_acceptance_payload,
    count_scheduled_lock_maintenance_runs,
    evaluate_acceptance_a2,
    first_post_sync_lock_pull,
    fleet_lock_refresh_pilot_scope,
    format_acceptance_follow_up,
    lock_pull_from_pull_api,
    lock_pull_from_search_issue,
    pilot_sync_ready,
    run_release_age_on_pr_head,
    search_lock_refresh_pulls,
    summarize_inventories,
    task3_report,
    terminal_counts,
    verify_release_age,
)
from scripts.verify_lock_refresh_pilot_uv_settings import verify_pilots

BUILT = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
SINCE = datetime(2026, 12, 26, 2, 51, 36, tzinfo=UTC)


def _pull(number: int, created: datetime, **kwargs: object) -> LockRefreshPull:
    return LockRefreshPull(
        number=number,
        state=str(kwargs.get("state", "open")),
        created_at=created,
        merged_at=kwargs.get("merged_at"),  # type: ignore[arg-type]
        closed_at=kwargs.get("closed_at"),  # type: ignore[arg-type]
        author=str(kwargs.get("author", "app/renovate")),
    )


def test_fleet_lock_refresh_pilot_scope_matches_doc_lineage_and_mosaic() -> None:
    scope_ok, repos = fleet_lock_refresh_pilot_scope()
    assert scope_ok is True
    assert set(repos) == {"stranske/Doc-Lineage", "stranske/Manager-Mosaic"}


def test_acceptance_a1_report_not_satisfied_when_breaks() -> None:
    pilots = [
        {
            "repo": "stranske/Doc-Lineage",
            "sync_ready": False,
            "first_break": "blocked",
        },
    ]
    report = acceptance_a1_report(
        ["FIRST"],
        [],
        pilots,
        expected_pilot_count=2,
    )
    assert report["acceptance_a1"]["satisfied"] is False
    assert report["first_break"] == "FIRST"


def test_format_acceptance_follow_up_includes_release_age_output() -> None:
    payload = {
        "check_command": "python scripts/check_lock_release_age.py …",
        "all_acceptance_satisfied": False,
        "acceptance_a1": {"satisfied": False, "message": "blocked"},
        "pilots": [
            {
                "repo": "stranske/Manager-Mosaic",
                "release_age_exit_code": 0,
                "pull_number": 42,
                "release_age_output": "all releases within window",
            },
            {
                "repo": "stranske/Doc-Lineage",
                "first_break": "sync pending",
                "break_stage": "sync_pr_pending_merge",
            },
        ],
        "acceptance_a2": {"satisfied": False, "message": "waiting"},
        "acceptance_a3": {
            "satisfied": False,
            "message": "waiting for runs",
            "post_sync_renovate_runs_elapsed": 0,
            "renovate_runs_before_break_rule": 4,
            "scope_ok": True,
            "first_break": "sync pending",
        },
        "pending_maint52_sync_prs": {"stranske/Doc-Lineage": 300},
        "task3": {
            "combined": {
                "pre_sync": {"merged": 2, "lane_closed": 4},
                "post_sync": {"merged": 0, "lane_closed": 0, "open": 0},
            }
        },
    }
    text = format_acceptance_follow_up(payload, heading="## Test")
    assert "all releases within window" in text
    assert "sync_pr_pending_merge" in text
    assert "PR **#300**" in text
    assert "Post-#6212" in text


def test_main_follow_up_markdown(monkeypatch, capsys) -> None:
    from scripts.verify_lock_refresh_pilot_release_age import main

    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.lock_refresh_pilot_repositories",
        lambda: ("stranske/Doc-Lineage",),
    )
    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.build_acceptance_payload",
        lambda repos, token, **kwargs: {  # noqa: ARG005
            "check_command": "cmd",
            "all_acceptance_satisfied": False,
            "acceptance_a1": {"satisfied": False, "message": "blocked"},
            "pilots": [],
            "acceptance_a2": {"satisfied": False, "message": "wait"},
            "acceptance_a3": {
                "satisfied": False,
                "message": "wait",
                "post_sync_renovate_runs_elapsed": 0,
                "renovate_runs_before_break_rule": 4,
                "scope_ok": True,
            },
        },
    )
    exit_code = main(["--follow-up-markdown"])
    out = capsys.readouterr().out
    assert exit_code == 1
    assert "## Lock-refresh acceptance follow-up" in out
    assert "Acceptance A1" in out


def test_acceptance_a1_report_satisfied_when_both_checks_pass() -> None:
    pilots = [
        {
            "repo": "stranske/Doc-Lineage",
            "release_age_exit_code": 0,
            "release_age_output": "ok",
        },
        {
            "repo": "stranske/Manager-Mosaic",
            "release_age_exit_code": 0,
            "release_age_output": "ok",
        },
    ]
    report = acceptance_a1_report(
        [],
        ["a", "b"],
        pilots,
        expected_pilot_count=2,
    )
    assert report["acceptance_a1"]["satisfied"] is True


def test_count_scheduled_lock_maintenance_runs_before_first_monday() -> None:
    # #6212 merged Friday 2026-12-26; first Monday run is 2026-12-29 Chicago — still Sunday UTC window
    now = datetime(2026, 12, 27, 3, 32, tzinfo=UTC)
    assert count_scheduled_lock_maintenance_runs(WORKFLOWS_6212_MERGED_AT, now=now) == 0


def test_count_scheduled_lock_maintenance_runs_after_four_mondays() -> None:
    now = datetime(2027, 1, 26, 12, 0, tzinfo=UTC)
    assert count_scheduled_lock_maintenance_runs(WORKFLOWS_6212_MERGED_AT, now=now) >= 4


def test_acceptance_a3_satisfied_when_terminal_pr_exists() -> None:
    ok, msg = acceptance_a3_satisfied(
        scope_ok=True,
        post_sync_terminal=1,
        first_break=None,
        runs_elapsed=0,
    )
    assert ok is True
    assert "merged or closed" in msg


def test_acceptance_a3_not_satisfied_while_waiting_on_runs() -> None:
    ok, msg = acceptance_a3_satisfied(
        scope_ok=True,
        post_sync_terminal=0,
        first_break="sync not landed",
        runs_elapsed=1,
    )
    assert ok is False
    assert "1/4" in msg


def test_acceptance_a3_report_records_scope_and_first_break_after_four_runs() -> None:
    report = acceptance_a3_report(
        scope_ok=True,
        pilot_repos=("stranske/Doc-Lineage", "stranske/Manager-Mosaic"),
        first_break="sync not landed",
        post_sync_terminal=0,
        runs_elapsed=4,
    )
    assert report["verdict"]["scope_limited_to_pilots"] is True
    assert report["verdict"]["record_first_break_when_no_terminal_after_runs"] is True
    assert report["satisfied"] is True


def test_evaluate_acceptance_a2_no_post_sync_terminal_yet() -> None:
    verdict = evaluate_acceptance_a2(LockRefreshTerminalCounts(merged=0, lane_closed=0, open=0))
    assert verdict.satisfied is False
    assert "no post-#6212" in verdict.message


def test_evaluate_acceptance_a2_met_when_three_merged() -> None:
    verdict = evaluate_acceptance_a2(
        LockRefreshTerminalCounts(merged=3, lane_closed=2, open=0),
        terminal_window=6,
    )
    assert verdict.satisfied is True
    assert verdict.terminal == 5


def test_evaluate_acceptance_a2_not_met_with_too_few_merges() -> None:
    verdict = evaluate_acceptance_a2(
        LockRefreshTerminalCounts(merged=2, lane_closed=4, open=0),
        terminal_window=6,
    )
    assert verdict.satisfied is False


def test_search_lock_refresh_pulls_labels_merged_via_is_merged_query(monkeypatch) -> None:
    created = datetime(2026, 12, 3, tzinfo=UTC)
    merged = datetime(2026, 12, 3, 19, 18, 28, tzinfo=UTC)
    merged_item = {
        "number": 226,
        "state": "closed",
        "created_at": created.isoformat().replace("+00:00", "Z"),
        "closed_at": merged.isoformat().replace("+00:00", "Z"),
        "user": {"login": "app/renovate"},
    }
    lane_item = {
        "number": 239,
        "state": "closed",
        "created_at": "2026-12-19T15:00:00Z",
        "closed_at": "2026-12-19T15:47:43Z",
        "user": {"login": "app/renovate"},
    }

    def fake_search(repo: str, token: str, extra: str):  # noqa: ARG001
        if "is:merged" in extra:
            return [merged_item]
        if "is:unmerged" in extra:
            return [lane_item]
        return []

    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age._search_issues",
        fake_search,
    )
    pulls = search_lock_refresh_pulls("stranske/Doc-Lineage", "")
    counts = terminal_counts(pulls)
    assert counts.merged == 1
    assert counts.lane_closed == 1


def test_search_lock_refresh_pulls_uses_rest_when_search_rate_limited(monkeypatch) -> None:
    def search_boom(repo: str, token: str):  # noqa: ARG001
        raise GitHubApiError(f"{repo}: GitHub API rate limit exceeded during lock-refresh search")

    called: dict[str, int] = {"n": 0}

    def fake_rest(repo: str, token: str):  # noqa: ARG001
        called["n"] += 1
        return [_pull(88, datetime(2026, 12, 28, tzinfo=UTC))]

    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age._search_lock_refresh_pulls",
        search_boom,
    )
    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.list_lock_refresh_pulls_rest",
        fake_rest,
    )
    pulls = search_lock_refresh_pulls("stranske/Doc-Lineage", "tok")
    assert called["n"] == 1
    assert [pull.number for pull in pulls] == [88]


def test_lock_pull_from_pull_api_matches_lockfile_maintenance_in_body() -> None:
    item = {
        "number": 301,
        "state": "open",
        "title": "chore(deps): refresh locks",
        "body": "This PR performs lockFileMaintenance on pip-compile outputs.",
        "created_at": "2026-12-28T10:00:00Z",
        "merged_at": None,
        "closed_at": None,
        "user": {"login": "renovate[bot]"},
    }
    pull = lock_pull_from_pull_api(item)
    assert pull is not None
    assert pull.number == 301
    assert pull.author == "renovate[bot]"
    assert lock_pull_from_pull_api({**item, "body": "unrelated"}) is None


def test_lock_pull_from_search_issue_reads_merged_at() -> None:
    item = {
        "number": 226,
        "state": "closed",
        "created_at": "2026-12-03T18:00:00Z",
        "closed_at": "2026-12-03T19:18:28Z",
        "merged_at": "2026-12-03T19:18:28Z",
        "user": {"login": "app/renovate"},
    }
    pull = lock_pull_from_search_issue(item)
    assert pull is not None
    assert pull.number == 226
    assert pull.merged_at is not None
    assert pull.author == "app/renovate"
    assert terminal_counts([pull]).merged == 1


def test_build_acceptance_payload_fetches_inventories_once(monkeypatch) -> None:
    repo = "stranske/Doc-Lineage"
    calls = {"n": 0}

    def counting_fetch(repos_arg, token):  # noqa: ARG001
        calls["n"] += 1
        return {repo: []}

    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.fetch_inventories",
        counting_fetch,
    )
    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.verify_release_age",
        lambda repos, token, **kwargs: ([], [], [], 0),  # noqa: ARG005
    )
    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.lock_refresh_pilot_repositories",
        lambda: (repo,),
    )
    build_acceptance_payload((repo,), "")
    assert calls["n"] == 1


def test_terminal_counts_merged_vs_lane_closed() -> None:
    pulls = [
        _pull(1, datetime(2026, 12, 1, tzinfo=UTC), merged_at=datetime(2026, 12, 2, tzinfo=UTC)),
        _pull(
            2,
            datetime(2026, 12, 3, tzinfo=UTC),
            state="closed",
            closed_at=datetime(2026, 12, 4, tzinfo=UTC),
        ),
        _pull(3, datetime(2026, 12, 5, tzinfo=UTC), state="open"),
    ]
    counts = terminal_counts(pulls)
    assert counts.merged == 1
    assert counts.lane_closed == 1
    assert counts.open == 1
    assert counts.terminal == 2


def test_task3_report_marks_complete_with_per_pilot_counts() -> None:
    repo = "stranske/Doc-Lineage"
    summary = summarize_inventories(
        (repo,),
        {
            repo: [
                _pull(
                    1,
                    datetime(2026, 12, 20, tzinfo=UTC),
                    merged_at=datetime(2026, 12, 21, tzinfo=UTC),
                ),
            ],
        },
        since=SINCE,
    )
    report = task3_report(summary, since=SINCE)
    assert report["task3_complete"] is True
    assert report["combined"]["pre_sync"]["merged"] == 1
    assert repo in report["per_pilot"]
    assert report["gh_pr_list_fields"]


def test_main_inventory_summary_json_uses_task3_report(monkeypatch, capsys) -> None:
    from scripts.verify_lock_refresh_pilot_release_age import main

    repo = "stranske/Doc-Lineage"
    pulls = [
        _pull(
            226,
            datetime(2026, 12, 3, tzinfo=UTC),
            merged_at=datetime(2026, 12, 3, tzinfo=UTC),
        ),
    ]

    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.fetch_inventories",
        lambda repos, token: {repo: pulls},  # noqa: ARG005
    )
    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.lock_refresh_pilot_repositories",
        lambda: (repo,),
    )
    exit_code = main(["--inventory-summary", "--json"])
    out = capsys.readouterr().out
    payload = __import__("json").loads(out)
    assert exit_code == 0
    assert payload["task3_complete"] is True
    assert payload["per_pilot"][repo]["all_time"]["merged"] == 1


def test_summarize_inventories_splits_pre_and_post_sync() -> None:
    repo = "stranske/Doc-Lineage"
    inventories = {
        repo: [
            _pull(
                1, datetime(2026, 12, 20, tzinfo=UTC), merged_at=datetime(2026, 12, 21, tzinfo=UTC)
            ),
            _pull(
                2,
                datetime(2026, 12, 27, tzinfo=UTC),
                state="closed",
                closed_at=datetime(2026, 12, 28, tzinfo=UTC),
            ),
        ],
    }
    summary = summarize_inventories((repo,), inventories, since=SINCE)
    assert summary[repo]["pre_sync"]["merged"] == 1
    assert summary[repo]["post_sync"]["lane_closed"] == 1
    assert summary["combined"]["pre_sync"]["merged"] == 1
    a2 = summary["combined"]["acceptance_a2"]
    assert a2["satisfied"] is False
    assert a2["merged"] == 0


def test_first_post_sync_lock_pull_picks_earliest_after_cutoff() -> None:
    pulls = [
        _pull(10, datetime(2026, 12, 20, tzinfo=UTC)),
        _pull(11, datetime(2026, 12, 27, tzinfo=UTC)),
        _pull(12, datetime(2026, 12, 28, tzinfo=UTC)),
    ]
    chosen = first_post_sync_lock_pull(pulls, sync_ready=True, since=SINCE)
    assert chosen is not None
    assert chosen.number == 11


def test_first_post_sync_lock_pull_none_when_sync_not_ready() -> None:
    pulls = [_pull(11, datetime(2026, 12, 27, tzinfo=UTC))]
    assert first_post_sync_lock_pull(pulls, sync_ready=False, since=SINCE) is None


def test_pilot_sync_ready_detects_repo_specific_break() -> None:
    breaks = [
        "stranske/Doc-Lineage@main: [tool.uv] age limit not applied",
        "other: unrelated",
    ]
    assert pilot_sync_ready("stranske/Doc-Lineage", breaks) is False
    assert pilot_sync_ready("stranske/Manager-Mosaic", breaks) is True


def test_run_release_age_on_pr_head_uses_downloaded_files(tmp_path: Path, monkeypatch) -> None:
    repo = "stranske/Example"
    pull = _pull(42, datetime(2026, 12, 27, tzinfo=UTC))
    lock_text = "young-pkg==2.0.0\n"
    pyproject_text = '[project]\nname = "ex"\nversion = "0"\n\n' + sdd.uv_age_limit_block()

    def fake_fetch_pull(repo: str, number: int, token=None):  # noqa: ARG001
        assert number == 42
        return {"head": {"sha": "deadbeef"}}

    def fake_request_json_once(
        method: str, path: str, token: str | None = None, **kwargs
    ):  # noqa: ARG001
        if "commits?path=requirements.lock" in path:
            return [{"commit": {"author": {"date": BUILT.isoformat().replace("+00:00", "Z")}}}]
        raise AssertionError(path)

    def fake_fetch(repo: str, ref: str, path: str) -> bytes:  # noqa: ARG001
        if path == "requirements.lock":
            return lock_text.encode()
        if path == "pyproject.toml":
            return pyproject_text.encode()
        raise AssertionError((repo, ref, path))

    def lookup(name: str, version: str) -> datetime | None:  # noqa: ARG001
        return BUILT

    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.api_client.fetch_pull_request",
        fake_fetch_pull,
    )
    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.api_client.request_json_once",
        fake_request_json_once,
    )
    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.fetch_raw_ref",
        fake_fetch,
    )
    exit_code, output = run_release_age_on_pr_head(repo, pull, "", lookup=lookup)
    assert "young-pkg" in output or exit_code == 1
    assert exit_code == 1  # young pin is not exempt


def test_verify_release_age_reports_uv_missing_on_main(monkeypatch) -> None:
    repos = ("stranske/Doc-Lineage",)

    def fake_verify(repos_arg, **kwargs):  # noqa: ARG001
        return ["stranske/Doc-Lineage@main: missing exclude-newer"], []

    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.verify_pilots",
        fake_verify,
    )
    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.search_lock_refresh_pulls",
        lambda repo, token: [],  # noqa: ARG005
    )
    breaks, ok, pilots, _terminal = verify_release_age(
        repos, "", lookup=lambda n, v: BUILT
    )  # noqa: ARG005
    assert ok == []
    assert len(breaks) == 1
    assert "uv age limit not on main" in breaks[0]
    assert pilots[0]["sync_ready"] is False


def test_verify_pilots_local_fixture_passes_uv_gate(tmp_path: Path) -> None:
    root = tmp_path / "doc"
    root.mkdir()
    (root / "pyproject.toml").write_text(
        '[project]\nname = "doc"\nversion = "0"\n\n' + sdd.uv_age_limit_block(),
        encoding="utf-8",
    )
    breaks, ok = verify_pilots(
        ("stranske/Doc-Lineage",), local_repos={"stranske/Doc-Lineage": root}
    )
    assert breaks == []
    assert ok


def test_build_acceptance_payload_marks_all_unsatisfied_when_blocked(monkeypatch) -> None:
    repo = "stranske/Doc-Lineage"

    def fake_verify(repos_arg, token, **kwargs):  # noqa: ARG001
        return (
            [f"{repo}: blocked"],
            [],
            [{"repo": repo, "sync_ready": False}],
            0,
        )

    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.verify_release_age",
        fake_verify,
    )
    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.fetch_inventories",
        lambda repos, token: {repo: []},  # noqa: ARG005
    )
    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.lock_refresh_pilot_repositories",
        lambda: (repo,),
    )
    payload = build_acceptance_payload(
        (repo,),
        "",
        now=datetime(2026, 12, 27, 3, 32, tzinfo=UTC),
    )
    assert payload["all_acceptance_satisfied"] is False
    assert payload["acceptance_a1"]["satisfied"] is False
    assert payload["acceptance_a2"]["satisfied"] is False
    assert payload["acceptance_a3"]["post_sync_renovate_runs_elapsed"] == 0


def test_main_acceptance_json_exits_nonzero_when_blocked(monkeypatch, capsys) -> None:
    from scripts.verify_lock_refresh_pilot_release_age import main

    repo = "stranske/Doc-Lineage"
    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.lock_refresh_pilot_repositories",
        lambda: (repo,),
    )
    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.build_acceptance_payload",
        lambda repos, token, **kwargs: {  # noqa: ARG005
            "all_acceptance_satisfied": False,
            "acceptance_a1": {"satisfied": False},
        },
    )
    exit_code = main(["--acceptance"])
    assert exit_code == 1
    assert "all_acceptance_satisfied" in capsys.readouterr().out


def test_main_json_emits_acceptance_a1_when_blocked(monkeypatch, capsys) -> None:
    from scripts.verify_lock_refresh_pilot_release_age import main

    repo = "stranske/Doc-Lineage"
    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.lock_refresh_pilot_repositories",
        lambda: (repo,),
    )

    def fake_verify(repos_arg, token, **kwargs):  # noqa: ARG001
        return (
            [f"{repo}: post-sync lock refresh blocked"],
            [],
            [{"repo": repo, "sync_ready": False, "first_break": "blocked"}],
            0,
        )

    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.verify_release_age",
        fake_verify,
    )
    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_release_age.fleet_lock_refresh_pilot_scope",
        lambda: (True, ("stranske/Doc-Lineage", "stranske/Manager-Mosaic")),
    )
    exit_code = main(["--json"])
    payload = __import__("json").loads(capsys.readouterr().out)
    assert exit_code == 1
    assert payload["acceptance_a1"]["satisfied"] is False
    assert payload["acceptance_a3"]["scope_ok"] is True
    assert payload["acceptance_a3"]["verdict"]["scope_limited_to_pilots"] is True


def test_main_live_pilots_blocked_on_uv_sync() -> None:
    import os

    import pytest

    if not os.environ.get("GH_TOKEN") and not os.environ.get("GITHUB_TOKEN"):
        pytest.skip("GH_TOKEN/GITHUB_TOKEN not set; skipping live GitHub test")
    from scripts.verify_lock_refresh_pilot_release_age import main

    exit_code = main([])
    if exit_code == 0:
        pytest.fail("pilots ready for release-age; update test to assert exit 0 only")
    assert exit_code == 1
