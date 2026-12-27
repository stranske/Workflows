"""Tests for scripts/verify_lock_refresh_pilot_uv_settings.py (#6258 task 1)."""

from pathlib import Path

import pytest
from scripts import sync_dev_dependencies as sdd
from scripts.verify_lock_refresh_pilot_uv_settings import (
    lock_refresh_pilot_repositories,
    open_maint52_sync_pull_number,
    sync_break_stage,
    sync_dev_dependencies_check,
    task1_report,
    verify_pilots,
)


def test_task1_report_marks_complete_when_breaks_recorded() -> None:
    breaks = ["stranske/Doc-Lineage@main: missing exclude-newer"]
    report = task1_report(breaks, [], ref="main")
    assert report["first_break"] == breaks[0]
    assert report["task1_complete"] is True
    assert report["pilots_with_breaks"] == 1


def test_sync_break_stage_pending_pr() -> None:
    assert (
        sync_break_stage(
            "stranske/Doc-Lineage",
            uv_ok=False,
            pending_maint52={"stranske/Doc-Lineage": 300},
        )
        == "sync_pr_pending_merge"
    )
    assert (
        sync_break_stage("stranske/Doc-Lineage", uv_ok=False, pending_maint52={})
        == "sync_not_landed"
    )
    assert sync_break_stage("stranske/Manager-Mosaic", uv_ok=True, pending_maint52={}) is None


def test_open_maint52_sync_pull_number_filters_title(monkeypatch) -> None:
    def fake_request(method: str, path: str, token: str | None) -> object:
        assert method == "GET"
        return [
            {"number": 297, "title": "chore: sync workflow templates"},
            {"number": 300, "title": "deps: sync dev tool versions"},
        ]

    monkeypatch.setattr(
        "scripts.verify_lock_refresh_pilot_uv_settings.api_client.request_json_once",
        fake_request,
    )
    assert open_maint52_sync_pull_number("stranske/Doc-Lineage") == 300


def test_main_json_includes_first_break_on_live_pilots(capsys) -> None:
    from scripts.verify_lock_refresh_pilot_uv_settings import main

    exit_code = main(["--json", "--with-sync-check"])
    payload = __import__("json").loads(capsys.readouterr().out)
    assert exit_code in (0, 1)
    if exit_code == 1:
        assert payload["first_break"]
        assert payload["task1_complete"] is True
    else:
        assert payload["first_break"] is None
        assert payload["pilots_ok"] == 2


def test_lock_refresh_pilot_repositories_match_fleet_preset() -> None:
    repos = lock_refresh_pilot_repositories()
    assert set(repos) == {"stranske/Doc-Lineage", "stranske/Manager-Mosaic"}


def test_verify_pilots_passes_when_uv_limit_present(tmp_path: Path) -> None:
    root = tmp_path / "doc"
    root.mkdir()
    (root / "pyproject.toml").write_text(
        '[project]\nname = "doc"\nversion = "0"\n\n' + sdd.uv_age_limit_block(),
        encoding="utf-8",
    )
    breaks, ok = verify_pilots(
        ("stranske/Doc-Lineage",),
        local_repos={"stranske/Doc-Lineage": root},
    )
    assert breaks == []
    assert len(ok) == 1


def test_sync_dev_dependencies_check_flags_missing_uv_limit(tmp_path: Path) -> None:
    template = Path("templates/integration-repo/pyproject.toml").read_text(encoding="utf-8")
    without_uv = template.split("[tool.uv]")[0].rstrip() + "\n"
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(without_uv, encoding="utf-8")
    exit_code, output = sync_dev_dependencies_check(pyproject)
    assert exit_code == 1
    assert "exclude-newer" in output


def test_verify_pilots_reports_missing_uv_table(tmp_path: Path) -> None:
    root = tmp_path / "doc"
    root.mkdir()
    (root / "pyproject.toml").write_text(
        '[project]\nname = "doc"\nversion = "0"\n', encoding="utf-8"
    )
    breaks, ok = verify_pilots(
        ("stranske/Doc-Lineage",),
        local_repos={"stranske/Doc-Lineage": root},
    )
    assert ok == []
    assert len(breaks) == 1
    assert "exclude-newer" in breaks[0]


def test_verify_pilots_with_sync_check_flags_missing_uv_table(tmp_path: Path) -> None:
    template = Path("templates/integration-repo/pyproject.toml").read_text(encoding="utf-8")
    without_uv = template.split("[tool.uv]")[0].rstrip() + "\n"
    root = tmp_path / "doc"
    root.mkdir()
    (root / "pyproject.toml").write_text(without_uv, encoding="utf-8")
    breaks, ok = verify_pilots(
        ("stranske/Doc-Lineage",),
        local_repos={"stranske/Doc-Lineage": root},
        with_sync_check=True,
    )
    assert ok == []
    assert any("exclude-newer" in message for message in breaks)
    assert not any("exited 2" in message for message in breaks)


def test_verify_pilots_with_sync_check_passes_when_uv_limit_present(tmp_path: Path) -> None:
    template = Path("templates/integration-repo/pyproject.toml").read_text(encoding="utf-8")
    root = tmp_path / "doc"
    root.mkdir()
    (root / "pyproject.toml").write_text(template, encoding="utf-8")
    breaks, ok = verify_pilots(
        ("stranske/Doc-Lineage",),
        local_repos={"stranske/Doc-Lineage": root},
        with_sync_check=True,
    )
    assert breaks == []
    assert len(ok) == 1


def test_main_live_pilots_currently_missing_limit() -> None:
    """Document current fleet state: main lacks [tool.uv] until Maint 52 lands post-#6212."""
    from scripts.verify_lock_refresh_pilot_uv_settings import main

    exit_code = main([])
    if exit_code == 0:
        pytest.fail("pilots now have exclude-newer on main; update test to assert exit 0 only")
    assert exit_code == 1
