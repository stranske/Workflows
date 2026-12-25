from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from scripts import interop_status as is_

ROOT = Path(__file__).resolve().parents[2]

MOSAIC_JOINS = {
    "joins": [
        {
            "id": "J1",
            "stage": "fixtures",
            "upstream": "stranske/Doc-Lineage",
            "test": (
                "tests/test_join_reference_runs.py::"
                "test_reference_runs_give_one_group_and_one_discrepancy"
            ),
        },
        {
            "id": "J2",
            "stage": "fixtures",
            "upstream": "stranske/Inv-Man-Intake",
            "test": (
                "tests/test_join_reference_runs.py::"
                "test_reference_runs_give_one_group_and_one_discrepancy"
            ),
        },
    ]
}

RENDER_JOINS = {
    "joins": [
        {
            "id": "J3",
            "stage": "fixtures",
            "upstream": "stranske/Manager-Mosaic",
            "test": (
                "tests/store/test_join_mosaic_output.py::"
                "test_committed_store_renders_a_link_to_each_source_page"
            ),
        }
    ]
}

PORTABLE_ALPHA_JOINS = {
    "joins": [
        {
            "id": "PR1R",
            "stage": "real_documents",
            "upstream": "stranske/Inv-Man-Intake",
            "test": (
                "tests/test_join_inv_man_intake_real_documents.py::"
                "test_real_documents_give_published_c_fund_index_returns"
            ),
        }
    ]
}

READERS = ["stranske/Manager-Mosaic", "stranske/Deliverable-Render"]
PORTABLE_ALPHA_READER = "stranske/Portable-Alpha-Extension-Model"
STATUS_OID = "abc123deadbeef"


def _join_only_args(tmp_path: Path, readers: list[str]) -> list[str]:
    path = tmp_path / "interop_readers.json"
    path.write_text(
        json.dumps({"schema_version": "interop-readers/v1", "readers": readers}),
        encoding="utf-8",
    )
    program = tmp_path / "interop_program.json"
    program.write_text(
        json.dumps(
            {
                "schema_version": "interop-program/v1",
                "producers": [],
                "stage2_joins": [],
                "stage3_real_document_joins": 3,
            }
        ),
        encoding="utf-8",
    )
    return ["--readers-config", str(path), "--program-config", str(program)]


def _patch_happy_path(
    monkeypatch: pytest.MonkeyPatch, states: dict[str, str] | None = None
) -> None:
    states = states or {
        "stranske/Manager-Mosaic": "SUCCESS",
        "stranske/Deliverable-Render": "SUCCESS",
    }

    def fake_read_joins(repo: str) -> dict[str, Any] | None:
        if repo == "stranske/Manager-Mosaic":
            return MOSAIC_JOINS
        if repo == "stranske/Deliverable-Render":
            return RENDER_JOINS
        return None

    def fake_path_exists(repo: str, path: str, *, ref: str | None = None) -> bool:
        assert ref == STATUS_OID
        return True

    def fake_main_state(repo: str) -> tuple[str, str]:
        return states.get(repo, "SUCCESS"), STATUS_OID

    monkeypatch.setattr(is_, "read_joins", fake_read_joins)
    monkeypatch.setattr(is_, "path_exists", fake_path_exists)
    monkeypatch.setattr(is_, "main_state", fake_main_state)


def test_counts_reference_run_joins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _join_only_args(tmp_path, READERS)
    _patch_happy_path(monkeypatch)

    rc = is_.main(["--text", *args])
    out = capsys.readouterr().out
    first_line = out.splitlines()[0]

    assert first_line == "joins passing on real documents 0 / 0; on reference runs 3 / 3"
    assert rc == 0


def test_red_main_counts_declared_not_passing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _join_only_args(tmp_path, READERS)
    _patch_happy_path(
        monkeypatch,
        states={"stranske/Manager-Mosaic": "SUCCESS", "stranske/Deliverable-Render": "FAILURE"},
    )

    rc = is_.main(["--text", *args])
    out = capsys.readouterr().out
    first_line = out.splitlines()[0]

    assert "on reference runs 2 / 3" in first_line
    assert rc == 0


def test_missing_test_file_is_not_passing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _join_only_args(tmp_path, READERS)
    _patch_happy_path(monkeypatch)

    def fake_path_exists(repo: str, path: str, *, ref: str | None = None) -> bool:
        return path != "tests/store/test_join_mosaic_output.py"

    monkeypatch.setattr(is_, "path_exists", fake_path_exists)

    rc = is_.main(["--text", *args])
    out = capsys.readouterr().out
    first_line = out.splitlines()[0]

    assert "on reference runs 2 / 3" in first_line
    assert rc == 0


def test_unreadable_reader_is_not_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _join_only_args(tmp_path, READERS)
    _patch_happy_path(monkeypatch)

    def fake_read_joins(repo: str) -> dict[str, Any] | None:
        if repo == "stranske/Deliverable-Render":
            raise is_.ReaderUnreadable(repo, "forced failure")
        return MOSAIC_JOINS

    monkeypatch.setattr(is_, "read_joins", fake_read_joins)

    rc = is_.main(["--text", *args])
    out = capsys.readouterr().out
    first_line = out.splitlines()[0]

    assert first_line.endswith("; unreadable 1 (stranske/Deliverable-Render)")
    assert any("UNREADABLE" in line for line in out.splitlines())

    capsys.readouterr()
    rc_json = is_.main(["--json", *args])
    report = json.loads(capsys.readouterr().out)
    assert any(u["repo"] == "stranske/Deliverable-Render" for u in report["unreadable"])
    assert rc == 2
    assert rc_json == 2


def _graphql_main_body(rollup: Any) -> str:
    return json.dumps(
        {
            "data": {
                "repository": {
                    "defaultBranchRef": {
                        "target": {
                            "oid": STATUS_OID,
                            "statusCheckRollup": rollup,
                        }
                    }
                }
            }
        }
    )


class _FakeResponse:
    def __init__(self, status_code: int, text: str = "") -> None:
        self.status_code = status_code
        self.text = text


def test_absent_joins_file_declares_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    readers = ["stranske/Workflows", "stranske/Manager-Mosaic", "stranske/Deliverable-Render"]
    args = _join_only_args(tmp_path, readers)
    monkeypatch.setenv("GH_TOKEN", "test-token")

    mosaic_raw = json.dumps(MOSAIC_JOINS)
    render_raw = json.dumps(RENDER_JOINS)

    def fake_request_response(
        method: str,
        url: str,
        token: str,
        payload: dict[str, Any] | None,
        *,
        accept: str = "application/vnd.github+json",
        max_attempts: int = 3,
        backoff: float = 1.0,
    ) -> _FakeResponse:
        if method == "GET" and "/contents/interop/joins.json" in url:
            if "/repos/stranske/Workflows/" in url:
                raise RuntimeError("GitHub API error 404: Not Found")
            if "/repos/stranske/Manager-Mosaic/" in url:
                return _FakeResponse(200, mosaic_raw)
            if "/repos/stranske/Deliverable-Render/" in url:
                return _FakeResponse(200, render_raw)
        if method == "GET" and "/contents/" in url:
            assert url.endswith(f"?ref={STATUS_OID}")
            file_meta = json.dumps({"type": "file", "name": "test.py", "path": "test.py"})
            return _FakeResponse(200, file_meta)
        if method == "POST" and url.endswith("/graphql"):
            return _FakeResponse(200, _graphql_main_body({"state": "SUCCESS"}))
        raise AssertionError(f"unexpected GitHub request: {method} {url}")

    monkeypatch.setattr(is_.api_client, "_request_response", fake_request_response)

    rc = is_.main(["--text", *args])
    out = capsys.readouterr().out

    assert any(line == "stranske/Workflows  declares no joins" for line in out.splitlines())
    assert rc == 0

    rc_json = is_.main(["--json", *args])
    report = json.loads(capsys.readouterr().out)
    assert report["unreadable"] == []
    assert rc_json == 0


def test_joins_file_http_403_is_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _join_only_args(tmp_path, ["stranske/Secret-Reader"])
    monkeypatch.setenv("GH_TOKEN", "test-token")

    def fake_request_response(
        method: str,
        url: str,
        token: str,
        payload: dict[str, Any] | None,
        *,
        accept: str = "application/vnd.github+json",
        max_attempts: int = 3,
        backoff: float = 1.0,
    ) -> _FakeResponse:
        if method == "GET" and "/contents/interop/joins.json" in url:
            raise RuntimeError("GitHub API error 403: Forbidden")
        raise AssertionError(f"unexpected GitHub request: {method} {url}")

    monkeypatch.setattr(is_.api_client, "_request_response", fake_request_response)

    rc = is_.main(["--text", *args])
    out = capsys.readouterr().out

    assert "UNREADABLE" in out
    assert "declares no joins" not in out
    assert rc == 2


def test_malformed_join_stage_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _join_only_args(tmp_path, ["stranske/Bad-Joins"])
    monkeypatch.setenv("GH_TOKEN", "test-token")
    bad_joins = json.dumps({"joins": [{"stage": [], "test": "tests/test_join.py"}]})

    def fake_request_response(
        method: str,
        url: str,
        token: str,
        payload: dict[str, Any] | None,
        *,
        accept: str = "application/vnd.github+json",
        max_attempts: int = 3,
        backoff: float = 1.0,
    ) -> _FakeResponse:
        if method == "GET" and "/contents/interop/joins.json" in url:
            return _FakeResponse(200, bad_joins)
        raise AssertionError(f"unexpected GitHub request: {method} {url}")

    monkeypatch.setattr(is_.api_client, "_request_response", fake_request_response)

    rc = is_.main(["--text", *args])
    out = capsys.readouterr().out

    assert "UNREADABLE" in out
    assert "stage must be a string" in out
    assert rc == 2


def test_graphql_malformed_data_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _join_only_args(tmp_path, ["stranske/Manager-Mosaic"])
    monkeypatch.setenv("GH_TOKEN", "test-token")

    mosaic_raw = json.dumps(MOSAIC_JOINS)

    def fake_request_response(
        method: str,
        url: str,
        token: str,
        payload: dict[str, Any] | None,
        *,
        accept: str = "application/vnd.github+json",
        max_attempts: int = 3,
        backoff: float = 1.0,
    ) -> _FakeResponse:
        if method == "GET" and "/contents/interop/joins.json" in url:
            return _FakeResponse(200, mosaic_raw)
        if method == "POST" and url.endswith("/graphql"):
            return _FakeResponse(200, "[]")
        raise AssertionError(f"unexpected GitHub request: {method} {url}")

    monkeypatch.setattr(is_.api_client, "_request_response", fake_request_response)

    rc = is_.main(["--text", *args])
    out = capsys.readouterr().out

    assert "UNREADABLE" in out
    assert "GraphQL response is not a JSON object" in out
    assert rc == 2


def test_null_rollup_counts_declared_without_passing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _join_only_args(tmp_path, [READERS[1]])
    monkeypatch.setattr(is_, "read_joins", lambda repo: RENDER_JOINS)

    def fake_github_response(method: str, path: str, **kwargs: Any) -> tuple[int, str]:
        assert (method, path) == ("POST", "/graphql")
        return 200, _graphql_main_body(None)

    monkeypatch.setattr(is_, "_github_response", fake_github_response)

    rc = is_.main(["--json", *args])
    report = json.loads(capsys.readouterr().out)

    assert rc == 0
    assert report["fixtures"] == {"declared": 1, "passing": 0}
    assert report["readers"][0]["main"] == "NO_STATUS"
    assert report["unreadable"] == []


def test_direct_script_without_pythonpath(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    args = _join_only_args(tmp_path, [])
    monkeypatch.delenv("PYTHONPATH", raising=False)

    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/interop_status.py"),
            "--text",
            *args,
        ],
        cwd=tmp_path,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )

    assert result.stdout.splitlines()[:2] == [
        "joins passing on real documents 0 / 0; on reference runs 0 / 0",
        "recipes: not configured",
    ]


def test_recipes_are_null_in_json_without_config(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert is_.main(["--json", *_join_only_args(tmp_path, [])]) == 0
    assert json.loads(capsys.readouterr().out)["recipes"] is None


RECIPES_CONFIG = {
    "repo": "stranske/Workflows",
    "dir": "recipes",
    "workflow": "maint-95-interop-recipes.yml",
    "job_prefix": "recipe ",
    "unattended_events": ["schedule", "push"],
    "branch": "main",
}
RECIPES_PATH = "/repos/stranske/Workflows/contents/recipes"
RECIPE_RUNS_BASE = (
    "/repos/stranske/Workflows/actions/workflows/maint-95-interop-recipes.yml"
    "/runs?branch=main&status=completed"
)


def _recipe_runs_path(event: str) -> str:
    return f"{RECIPE_RUNS_BASE}&event={event}&per_page=1"


def _recipe_jobs_path(run_id: int, *, page: int = 1) -> str:
    return f"/repos/stranske/Workflows/actions/runs/{run_id}/jobs?per_page=100&page={page}"


RECIPE_RUNS_PATH = _recipe_runs_path("schedule")


def _recipe_run(run_id: int, event: str, conclusion: str = "success") -> dict[str, str | int]:
    return {
        "id": run_id,
        "event": event,
        "created_at": "2026-12-10T10:00:00Z",
        "conclusion": conclusion,
        "html_url": f"https://github.com/stranske/Workflows/actions/runs/{run_id}",
    }


def _stub_recipes_api(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    stages: dict[str, str],
    runs: list[dict[str, str | int]] | None = None,
    jobs: dict[int, dict[str, str]] | None = None,
    directory_status: int = 200,
    overrides: dict[str, tuple[int, str]] | None = None,
) -> list[str]:
    args = _join_only_args(tmp_path, [])
    Path(args[1]).write_text(
        json.dumps(
            {"schema_version": "interop-readers/v1", "readers": [], "recipes": RECIPES_CONFIG}
        ),
        encoding="utf-8",
    )
    responses: dict[str, tuple[int, str]] = {
        RECIPES_PATH: (
            directory_status,
            json.dumps([{"name": f"{recipe_id}.json", "type": "file"} for recipe_id in stages]),
        ),
    }
    run_rows = runs if runs is not None else []
    for event in RECIPES_CONFIG["unattended_events"]:
        matching = [row for row in run_rows if row.get("event") == event]
        matching.sort(key=lambda row: str(row.get("created_at", "")), reverse=True)
        body = json.dumps({"workflow_runs": matching[:1]})
        if runs is None:
            responses[_recipe_runs_path(event)] = (404, "Not Found")
        else:
            responses[_recipe_runs_path(event)] = (200, body)
    for recipe_id, stage in stages.items():
        responses[f"{RECIPES_PATH}/{recipe_id}.json"] = (200, json.dumps({"stage": stage}))
    for run_id, conclusions in (jobs or {}).items():
        rows = [
            {"name": name, "conclusion": conclusion} for name, conclusion in conclusions.items()
        ]
        responses[_recipe_jobs_path(run_id)] = (200, json.dumps({"jobs": rows}))
    responses.update(overrides or {})

    def fake_github_response(method: str, path: str, **kwargs: Any) -> tuple[int, str]:
        assert method == "GET"
        if path.startswith(f"{RECIPES_PATH}/"):
            assert kwargs["accept"] == "application/vnd.github.raw"
        if path not in responses and path.startswith(RECIPE_RUNS_BASE):
            parsed = path.removeprefix(RECIPE_RUNS_BASE + "&")
            if not path.startswith(RECIPE_RUNS_BASE + "&event="):
                raise AssertionError(f"runs request missing event filter: {path}")
            event = parsed.removeprefix("event=").split("&", 1)[0]
            return responses.get(_recipe_runs_path(event), (200, json.dumps({"workflow_runs": []})))
        return responses[path]

    monkeypatch.setattr(is_, "_github_response", fake_github_response)
    return args


def test_recipes_passing_counts_success_jobs_of_last_unattended_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    scheduled = _recipe_run(7, "schedule")
    conclusions = {"list": "success", "recipe fee-path": "success", "recipe demo": "failure"}
    args = _stub_recipes_api(
        tmp_path,
        monkeypatch,
        stages={"fee-path": "real_documents", "demo": "fixtures"},
        runs=[_recipe_run(9, "workflow_dispatch"), scheduled],
        # Identical job results make this test distinguish the runs by their metadata.
        jobs={7: conclusions, 9: conclusions},
    )

    assert is_.main(["--text", *args]) == 0
    assert capsys.readouterr().out.splitlines()[1] == (
        "recipes passing: 1 / 1; last unattended run 2026-12-10 schedule success"
    )

    assert is_.main(["--json", *args]) == 0
    assert json.loads(capsys.readouterr().out)["recipes"] == {
        "declared": 1,
        "passing": 1,
        "fixtures": {"declared": 1, "passing": 0},
        "run": scheduled,
        "recipes": [
            {"id": "fee-path", "stage": "real_documents", "conclusion": "success"},
            {"id": "demo", "stage": "fixtures", "conclusion": "failure"},
        ],
    }


@pytest.mark.parametrize(
    ("schedule_created_at", "push_created_at", "expected_event", "expected_passing"),
    [
        pytest.param(
            "2026-12-10T11:00:00Z", "2026-12-10T10:00:00Z", "schedule", 1, id="schedule-newer"
        ),
        pytest.param("2026-12-10T10:00:00Z", "2026-12-10T11:00:00Z", "push", 0, id="push-newer"),
    ],
)
def test_recipes_select_newest_unattended_run_across_events(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    schedule_created_at: str,
    push_created_at: str,
    expected_event: str,
    expected_passing: int,
) -> None:
    scheduled = {**_recipe_run(7, "schedule"), "created_at": schedule_created_at}
    pushed = {**_recipe_run(8, "push", "failure"), "created_at": push_created_at}
    args = _stub_recipes_api(
        tmp_path,
        monkeypatch,
        stages={"fee-path": "real_documents"},
        runs=[scheduled, pushed],
        jobs={7: {"recipe fee-path": "success"}, 8: {"recipe fee-path": "failure"}},
    )

    assert is_.main(["--json", *args]) == 0
    recipes = json.loads(capsys.readouterr().out)["recipes"]
    assert (recipes["run"], recipes["passing"]) == (
        {"schedule": scheduled, "push": pushed}[expected_event],
        expected_passing,
    )


def test_unattended_run_behind_newer_manual_runs_is_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    scheduled = _recipe_run(5, "schedule")
    manual_dispatch = {
        **_recipe_run(9, "workflow_dispatch"),
        "created_at": "2026-12-11T12:00:00Z",
    }
    seen_runs_requests: list[str] = []
    args = _join_only_args(tmp_path, [])
    Path(args[1]).write_text(
        json.dumps(
            {"schema_version": "interop-readers/v1", "readers": [], "recipes": RECIPES_CONFIG}
        ),
        encoding="utf-8",
    )
    stages = {"fee-path": "real_documents"}
    responses = {
        RECIPES_PATH: (
            200,
            json.dumps([{"name": f"{recipe_id}.json", "type": "file"} for recipe_id in stages]),
        ),
        f"{RECIPES_PATH}/fee-path.json": (200, json.dumps({"stage": "real_documents"})),
        _recipe_jobs_path(5): (
            200,
            json.dumps({"jobs": [{"name": "recipe fee-path", "conclusion": "success"}]}),
        ),
        _recipe_runs_path("workflow_dispatch"): (
            200,
            json.dumps({"workflow_runs": [manual_dispatch]}),
        ),
    }

    def fake_github_response(method: str, path: str, **kwargs: Any) -> tuple[int, str]:
        assert method == "GET"
        if path.startswith(RECIPE_RUNS_BASE):
            if not path.startswith(f"{RECIPE_RUNS_BASE}&event="):
                raise AssertionError(f"runs request missing event filter: {path}")
            seen_runs_requests.append(path)
            if path == _recipe_runs_path("workflow_dispatch"):
                raise AssertionError("workflow_dispatch runs must not be queried")
            if path == _recipe_runs_path("schedule"):
                return 200, json.dumps({"workflow_runs": [scheduled]})
            return 200, json.dumps({"workflow_runs": []})
        if path.startswith(f"{RECIPES_PATH}/"):
            assert kwargs["accept"] == "application/vnd.github.raw"
        return responses[path]

    monkeypatch.setattr(is_, "_github_response", fake_github_response)

    assert is_.main(["--text", *args]) == 0
    assert capsys.readouterr().out.splitlines()[1] == (
        "recipes passing: 1 / 1; last unattended run 2026-12-10 schedule success"
    )
    assert seen_runs_requests == [
        _recipe_runs_path("schedule"),
        _recipe_runs_path("push"),
    ]


def test_recipe_job_on_a_later_jobs_page_is_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run = _recipe_run(7, "schedule")
    args = _stub_recipes_api(
        tmp_path,
        monkeypatch,
        stages={"fee-path": "real_documents"},
        runs=[run],
        overrides={
            _recipe_jobs_path(7, page=1): (
                200,
                json.dumps(
                    {
                        "total_count": 101,
                        "jobs": [
                            {"name": f"other {index}", "conclusion": "success"}
                            for index in range(100)
                        ],
                    }
                ),
            ),
            _recipe_jobs_path(7, page=2): (
                200,
                json.dumps(
                    {
                        "total_count": 101,
                        "jobs": [{"name": "recipe fee-path", "conclusion": "success"}],
                    }
                ),
            ),
        },
    )

    assert is_.main(["--text", *args]) == 0
    assert capsys.readouterr().out.splitlines()[1] == (
        "recipes passing: 1 / 1; last unattended run 2026-12-10 schedule success"
    )


def test_recipe_whose_job_failed_is_declared_not_passing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run = _recipe_run(7, "push", "failure")
    args = _stub_recipes_api(
        tmp_path,
        monkeypatch,
        stages={"fee-path": "real_documents"},
        runs=[run],
        jobs={7: {"list": "success", "recipe fee-path": "failure"}},
    )

    assert is_.main(["--text", *args]) == 0
    assert capsys.readouterr().out.splitlines()[1] == (
        "recipes passing: 0 / 1; last unattended run 2026-12-10 push failure"
    )

    assert is_.main(["--json", *args]) == 0
    assert json.loads(capsys.readouterr().out)["recipes"] == {
        "declared": 1,
        "passing": 0,
        "fixtures": {"declared": 0, "passing": 0},
        "run": run,
        "recipes": [{"id": "fee-path", "stage": "real_documents", "conclusion": "failure"}],
    }


def test_successful_fixture_job_counts_only_toward_fixtures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _stub_recipes_api(
        tmp_path,
        monkeypatch,
        stages={"fee-path": "real_documents", "demo": "fixtures"},
        runs=[_recipe_run(7, "schedule")],
        jobs={7: {"recipe demo": "success", "recipe fee-path-preview": "success"}},
    )

    assert is_.main(["--json", *args]) == 0
    report = json.loads(capsys.readouterr().out)["recipes"]
    assert (report["declared"], report["passing"]) == (1, 0)
    assert report["fixtures"] == {"declared": 1, "passing": 1}
    assert report["recipes"] == [
        {"id": "fee-path", "stage": "real_documents", "conclusion": None},
        {"id": "demo", "stage": "fixtures", "conclusion": "success"},
    ]


def test_recipe_without_a_job_in_latest_unattended_run_is_declared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    latest = _recipe_run(7, "push")
    args = _stub_recipes_api(
        tmp_path,
        monkeypatch,
        stages={"fee-path": "real_documents"},
        runs=[latest, _recipe_run(6, "schedule")],
        jobs={7: {"list": "success"}, 6: {"recipe fee-path": "success"}},
    )

    assert is_.main(["--json", *args]) == 0
    report = json.loads(capsys.readouterr().out)["recipes"]
    assert report["run"] == latest
    assert (report["declared"], report["passing"]) == (1, 0)
    assert report["recipes"] == [{"id": "fee-path", "stage": "real_documents", "conclusion": None}]


def test_recipes_without_unattended_run_print_no_run_yet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _stub_recipes_api(tmp_path, monkeypatch, stages={"fee-path": "real_documents"})

    assert is_.main(["--text", *args]) == 0
    assert (
        capsys.readouterr().out.splitlines()[1] == "recipes passing: 0 / 1; no unattended run yet"
    )


@pytest.mark.parametrize("event", ["workflow_dispatch", "pull_request"])
def test_recipes_with_only_manually_dispatched_runs_report_no_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    event: str,
) -> None:
    args = _stub_recipes_api(
        tmp_path,
        monkeypatch,
        stages={"fee-path": "real_documents"},
        runs=[_recipe_run(9, event)],
    )

    assert is_.main(["--json", *args]) == 0
    assert json.loads(capsys.readouterr().out)["recipes"] == {
        "declared": 1,
        "passing": 0,
        "fixtures": {"declared": 0, "passing": 0},
        "run": None,
        "recipes": [{"id": "fee-path", "stage": "real_documents", "conclusion": None}],
    }


def test_no_recipes_folder_prints_zero_of_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _stub_recipes_api(tmp_path, monkeypatch, stages={}, directory_status=404)

    assert is_.main(["--text", *args]) == 0
    assert (
        capsys.readouterr().out.splitlines()[1] == "recipes passing: 0 / 0; no unattended run yet"
    )


def test_recipe_listing_ignores_directories_and_non_json_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    entries = [
        {"name": "README.md", "type": "file"},
        {"name": "examples.json", "type": "dir"},
        {"name": "fee-path.json", "type": "file"},
    ]
    args = _stub_recipes_api(
        tmp_path,
        monkeypatch,
        stages={"fee-path": "real_documents"},
        overrides={RECIPES_PATH: (200, json.dumps(entries))},
    )

    assert is_.main(["--json", *args]) == 0
    report = json.loads(capsys.readouterr().out)["recipes"]
    assert report["declared"] == 1
    assert report["recipes"] == [{"id": "fee-path", "stage": "real_documents", "conclusion": None}]


def test_recipes_unreadable_is_not_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _stub_recipes_api(tmp_path, monkeypatch, stages={}, directory_status=500)

    assert is_.main(["--text", *args]) == 2
    first, second, *_ = capsys.readouterr().out.splitlines()
    assert first.endswith("unreadable 1 (stranske/Workflows)")
    assert second.startswith("recipes: UNREADABLE:")

    assert is_.main(["--json", *args]) == 2
    report = json.loads(capsys.readouterr().out)
    assert report["unreadable"] == [
        {"repo": "stranske/Workflows", "reason": report["recipes"]["unreadable"]}
    ]


def test_recipe_transport_failure_is_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _stub_recipes_api(tmp_path, monkeypatch, stages={"fee-path": "real_documents"})

    def fake_github_response(method: str, path: str, **kwargs: Any) -> tuple[int, str]:
        if path == RECIPES_PATH:
            raise RuntimeError("boom")
        assert method == "GET"
        if path.startswith(f"{RECIPES_PATH}/"):
            assert kwargs["accept"] == "application/vnd.github.raw"
        raise AssertionError(f"unexpected GitHub request: {method} {path}")

    monkeypatch.setattr(is_, "_github_response", fake_github_response)

    assert is_.main(["--text", *args]) == 2
    assert capsys.readouterr().out.splitlines()[1].startswith("recipes: UNREADABLE:")

    assert is_.main(["--json", *args]) == 2
    report = json.loads(capsys.readouterr().out)
    assert "boom" in report["recipes"]["unreadable"]


def test_production_config_declares_the_recipes_measure() -> None:
    config = json.loads(is_.DEFAULT_READERS_CONFIG.read_text(encoding="utf-8"))
    assert config["recipes"] == RECIPES_CONFIG
    assert config["schema_version"] == "interop-readers/v1"
    assert config["readers"] == [
        "stranske/Manager-Mosaic",
        "stranske/Deliverable-Render",
        "stranske/Pension-Data",
        "stranske/Trend_Model_Project",
        "stranske/Portable-Alpha-Extension-Model",
    ]


def test_portable_alpha_pr1r_real_documents_join_passes_on_green_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _join_only_args(tmp_path, [PORTABLE_ALPHA_READER])

    def fake_read_joins(repo: str) -> dict[str, Any] | None:
        if repo == PORTABLE_ALPHA_READER:
            return PORTABLE_ALPHA_JOINS
        return None

    def fake_main_state(repo: str) -> tuple[str, str]:
        assert repo == PORTABLE_ALPHA_READER
        return "SUCCESS", STATUS_OID

    def fake_path_exists(repo: str, path: str, *, ref: str | None = None) -> bool:
        assert repo == PORTABLE_ALPHA_READER
        assert ref == STATUS_OID
        assert path == ("tests/test_join_inv_man_intake_real_documents.py")
        return True

    monkeypatch.setattr(is_, "read_joins", fake_read_joins)
    monkeypatch.setattr(is_, "main_state", fake_main_state)
    monkeypatch.setattr(is_, "path_exists", fake_path_exists)

    assert is_.main(["--json", *args]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["real_documents"] == {"declared": 1, "passing": 1}
    assert report["readers"] == [
        {
            "repo": PORTABLE_ALPHA_READER,
            "kind": "ok",
            "declared": 1,
            "passing": 1,
            "main": "SUCCESS",
        }
    ]


@pytest.mark.parametrize(
    "prepare",
    [
        lambda tmp: tmp / "missing-readers.json",
        lambda tmp: (
            (tmp / "bad-readers.json").write_text("{not json", encoding="utf-8"),
            tmp / "bad-readers.json",
        )[1],
    ],
    ids=["missing", "malformed-json"],
)
def test_readers_config_missing_or_malformed_file_is_invalid(tmp_path: Path, prepare: Any) -> None:
    path = prepare(tmp_path)
    with pytest.raises(SystemExit) as exc_info:
        is_._load_readers_config(path)
    message = str(exc_info.value)
    assert message.startswith("invalid readers config:")
    assert str(path) in message


@pytest.mark.parametrize("key", RECIPES_CONFIG)
def test_readers_config_rejects_missing_or_mistyped_recipe_settings(
    tmp_path: Path, key: str
) -> None:
    config = tmp_path / "interop_readers.json"
    for recipes in (
        {name: value for name, value in RECIPES_CONFIG.items() if name != key},
        {**RECIPES_CONFIG, key: [42] if key == "unattended_events" else False},
    ):
        config.write_text(json.dumps({"readers": [], "recipes": recipes}), encoding="utf-8")
        with pytest.raises(SystemExit, match="invalid readers config: .*interop_readers.json"):
            is_._load_readers_config(config)


@pytest.mark.parametrize(
    ("path", "status", "body", "reason"),
    [
        (RECIPES_PATH, 200, "[", "not valid JSON"),
        (
            f"{RECIPES_PATH}/fee-path.json",
            200,
            '{"stage": "real_documents", "amount": NaN}',
            "not valid JSON",
        ),
        (f"{RECIPES_PATH}/fee-path.json", 200, "{}", "missing a stage string"),
        (f"{RECIPES_PATH}/fee-path.json", 404, "", "HTTP 404"),
        (RECIPE_RUNS_PATH, 500, "", "HTTP 500"),
        (RECIPE_RUNS_PATH, 200, '{"workflow_runs": [{}]}', "missing an event"),
        (
            RECIPE_RUNS_PATH,
            200,
            '{"workflow_runs": [{"event": "schedule"}]}',
            "missing required metadata",
        ),
        (_recipe_jobs_path(7), 404, "", "HTTP 404"),
        (
            _recipe_jobs_path(7),
            200,
            '{"jobs": [{"name": "recipe fee-path"}]}',
            "missing a name or conclusion",
        ),
    ],
)
def test_malformed_recipe_responses_are_unreadable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    path: str,
    status: int,
    body: str,
    reason: str,
) -> None:
    args = _stub_recipes_api(
        tmp_path,
        monkeypatch,
        stages={"fee-path": "real_documents"},
        runs=[_recipe_run(7, "schedule")],
        jobs={7: {"recipe fee-path": "success"}},
        overrides={path: (status, body)},
    )

    assert is_.main(["--json", *args]) == 2
    report = json.loads(capsys.readouterr().out)
    assert reason in report["recipes"]["unreadable"]


def test_path_exists_encodes_ref(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_github_response(method: str, path: str) -> tuple[int, str]:
        assert (method, path) == (
            "GET",
            "/repos/stranske/Manager-Mosaic/contents/tests/test_join.py?ref=feature%2Finterop",
        )
        return 200, '{"type": "file"}'

    monkeypatch.setattr(is_, "_github_response", fake_github_response)

    assert is_.path_exists(READERS[0], "tests/test_join.py", ref="feature/interop")


@pytest.mark.parametrize("body", [[{"type": "file", "name": "test_join.py"}], {"type": "dir"}])
def test_path_directory_listing_is_not_passing(
    monkeypatch: pytest.MonkeyPatch, body: list[dict[str, str]] | dict[str, str]
) -> None:
    monkeypatch.setattr(is_, "_github_response", lambda *args: (200, json.dumps(body)))

    assert not is_.path_exists("stranske/Manager-Mosaic", "tests/", ref="abc123")


def test_path_metadata_missing_type_is_unreadable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(is_, "_github_response", lambda *args: (200, '{"name": "test_join.py"}'))

    with pytest.raises(is_.ReaderUnreadable, match="not a file metadata object"):
        is_.path_exists("stranske/Manager-Mosaic", "tests/test_join.py", ref="abc123")


def test_unreadable_reader_does_not_retain_partial_totals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _join_only_args(tmp_path, ["stranske/Manager-Mosaic"])
    _patch_happy_path(monkeypatch, states={"stranske/Manager-Mosaic": "SUCCESS"})

    calls = {"n": 0}

    def fake_path_exists(repo: str, path: str, *, ref: str | None = None) -> bool:
        calls["n"] += 1
        if calls["n"] == 1:
            return True
        raise is_.ReaderUnreadable(repo, "second path check failed")

    monkeypatch.setattr(is_, "path_exists", fake_path_exists)

    rc = is_.main(["--text", *args])
    out = capsys.readouterr().out
    first_line = out.splitlines()[0]

    assert first_line == (
        "joins passing on real documents 0 / 0; "
        "on reference runs 0 / 0; unreadable 1 (stranske/Manager-Mosaic)"
    )
    assert rc == 2


def test_real_documents_stage_counted_separately(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _join_only_args(tmp_path, ["stranske/Manager-Mosaic"])
    _patch_happy_path(monkeypatch, states={"stranske/Manager-Mosaic": "SUCCESS"})

    extra = {
        "joins": MOSAIC_JOINS["joins"]
        + [
            {
                "id": "J9",
                "stage": "real_documents",
                "upstream": "stranske/Doc-Lineage",
                "test": "tests/test_real_doc_join.py::test_one",
            }
        ]
    }

    def fake_read_joins(repo: str) -> dict[str, Any] | None:
        return extra

    monkeypatch.setattr(is_, "read_joins", fake_read_joins)

    rc = is_.main(["--text", *args])
    out = capsys.readouterr().out
    first_line = out.splitlines()[0]

    assert first_line.startswith("joins passing on real documents 1 / 1")
    assert rc == 0


RETURNS_READER = "stranske/Trend_Model_Project"
IDENTITY_READER = "stranske/Pension-Data"
RETURNS_UPSTREAM = "stranske/Inv-Man-Intake"
IDENTITY_UPSTREAM = "stranske/Manager-Database"
PRODUCER = "stranske/Doc-Lineage"
CHECKED_AT = "2026-12-05T17:00:00Z"


def _status(
    description: str = "interop-self-check/v1 level=2 next=none",
    *,
    context: str = "interop/self-check",
) -> dict[str, str]:
    return {"context": context, "description": description, "updated_at": CHECKED_AT}


def _stub_program_api(
    monkeypatch: pytest.MonkeyPatch,
    *,
    statuses: list[dict[str, str]] | None = None,
    status_code: int = 200,
    stage2_sources: dict[str, str | int] | None = None,
    real_joins: int = 0,
) -> None:
    stage2_sources = stage2_sources or {}
    readers, _ = is_._load_readers_config(is_.DEFAULT_READERS_CONFIG)
    default_readers = set(readers)

    def fake_github_response(method: str, path: str, **kwargs: Any) -> tuple[int, str]:
        if (method, path) == ("POST", "/graphql"):
            payload = kwargs["payload"]
            repo = f"{payload['variables']['owner']}/{payload['variables']['name']}"
            if repo not in default_readers:
                assert 'qualifiedName: "refs/heads/main"' in payload["query"]
            return 200, _graphql_main_body({"state": "SUCCESS"})
        if method == "GET" and path.startswith("/repos/"):
            _, _, owner, name, suffix = path.split("/", 4)
            repo = f"{owner}/{name}"
            if path == RECIPES_PATH or path.startswith(RECIPE_RUNS_BASE):
                return 404, "Not Found"
            if suffix.startswith("commits/"):
                assert suffix == f"commits/{STATUS_OID}/status?per_page=100"
                return status_code, json.dumps({"statuses": statuses or []})
            if suffix == "contents/interop/joins.json":
                source = stage2_sources.get(repo)
                if isinstance(source, int):
                    return source, "forced failure"
                if isinstance(source, str):
                    return 200, json.dumps({"joins": [{"upstream": source}]})
                if repo == READERS[0] and real_joins > 0:
                    joins = [
                        {"stage": "real_documents", "test": f"tests/test_join_{i}.py"}
                        for i in range(real_joins)
                    ]
                    return 200, json.dumps({"joins": joins})
                return 404, "Not Found"
            if suffix.startswith("contents/tests/test_join_"):
                assert suffix.endswith(f"?ref={STATUS_OID}")
                return 200, '{"type": "file"}'
        raise AssertionError(f"unexpected GitHub request: {method} {path}")

    monkeypatch.setattr(is_, "_github_response", fake_github_response)


def test_producer_with_self_check_status_on_main_head_is_graded_with_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_program_api(
        monkeypatch,
        statuses=[
            _status("unrelated CI", context="ci"),
            _status("interop-self-check/v1 level=1 next=L2"),
        ],
    )
    assert is_.assess_producers([PRODUCER]) == {
        "graded": 1,
        "total": 1,
        "by_level": {"2": 0, "1": 1, "0": 0, "none": 0, "unmeasured": 0},
        "rows": [
            {
                "repo": PRODUCER,
                "kind": "graded",
                "level": "1",
                "next": "L2",
                "sha": STATUS_OID,
                "updated_at": CHECKED_AT,
            }
        ],
    }


@pytest.mark.parametrize("status_code", [200, 404])
def test_producer_without_self_check_status_prints_not_graded_and_exit_is_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], status_code: int
) -> None:
    _stub_program_api(monkeypatch, status_code=status_code)

    assert is_.main(["--text"]) == 0
    expected = f"{PRODUCER}  not graded: no interop/self-check status on main {STATUS_OID[:7]}"
    assert expected in capsys.readouterr().out.splitlines()


@pytest.mark.parametrize("description", ["invalid", "interop-self-check/v1 level=8 next=none"])
def test_status_with_unparseable_description_is_unreadable_and_exit_is_two(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], description: str
) -> None:
    _stub_program_api(monkeypatch, statuses=[_status(description)])

    assert is_.main(["--text"]) == 2
    output = capsys.readouterr().out
    assert f"{PRODUCER}  UNREADABLE: invalid interop/self-check description" in output
    assert is_.main(["--json"]) == 2
    report = json.loads(capsys.readouterr().out)
    assert report["producers"]["graded"] == 0
    assert PRODUCER in {row["repo"] for row in report["unreadable"]}


def test_status_for_another_context_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_program_api(monkeypatch, statuses=[_status(context="ci")])
    assert is_.read_self_check(PRODUCER)["kind"] == "not_graded"


def test_zero_graded_prints_graded_0_of_7_not_unmeasured(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _stub_program_api(monkeypatch)

    assert is_.main(["--text"]) == 0
    output = capsys.readouterr().out
    assert "producers graded 0 of 7" in output
    assert "unmeasured" not in output
    assert output.count("  not graded:") == 7


def test_all_producers_at_level_2_prints_at_level_2_7_of_7(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _stub_program_api(monkeypatch, statuses=[_status()])

    assert is_.main(["--text"]) == 0
    output = capsys.readouterr().out
    assert "producers graded 7 of 7; at Level 2: 7" in output
    assert "not graded: 0" in output
    assert output.count("  level 2  next none  checked 2026-12-05") == 7


def test_only_stage_1_when_no_stage2_join_is_declared_and_fewer_than_three_real_joins_pass(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _stub_program_api(monkeypatch, real_joins=2)

    assert is_.main(["--json"]) == 0
    stage = json.loads(capsys.readouterr().out)["stage"]
    assert stage == {
        "in_force": [1],
        "stage2": False,
        "stage3": False,
        "reason": "not yet: returns, identity not declared",
        "stage2_declared": {"returns": False, "identity": False},
    }


def test_stage_2_not_in_force_when_only_the_returns_join_is_declared(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _stub_program_api(
        monkeypatch,
        stage2_sources={RETURNS_READER: RETURNS_UPSTREAM, IDENTITY_READER: RETURNS_UPSTREAM},
    )

    assert is_.main(["--json"]) == 0
    stage = json.loads(capsys.readouterr().out)["stage"]
    assert stage["stage2"] is False
    assert stage["in_force"] == [1]
    assert stage["stage2_declared"] == {"returns": True, "identity": False}
    assert stage["reason"] == "not yet: identity not declared"


def test_stage_2_in_force_when_returns_and_identity_joins_are_declared(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _stub_program_api(
        monkeypatch,
        stage2_sources={RETURNS_READER: RETURNS_UPSTREAM, IDENTITY_READER: IDENTITY_UPSTREAM},
    )

    assert is_.main(["--json"]) == 0
    stage = json.loads(capsys.readouterr().out)["stage"]
    assert stage == {
        "in_force": [1, 2],
        "stage2": True,
        "stage3": False,
        "reason": "in force",
        "stage2_declared": {"returns": True, "identity": True},
    }


def test_stages_1_and_3_when_three_real_joins_pass_and_stage2_joins_are_not_declared(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _stub_program_api(monkeypatch, real_joins=3)

    assert is_.main(["--text"]) == 0
    output = capsys.readouterr().out
    assert "joins passing on real documents 3 / 3" in output
    assert "standards stages in force: 1 and 3; stage 2: not yet:" in output


def test_stage_2_is_unreadable_not_false_when_a_stage2_reader_is_unreadable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _stub_program_api(
        monkeypatch, stage2_sources={RETURNS_READER: RETURNS_UPSTREAM, IDENTITY_READER: 403}
    )

    assert is_.main(["--json"]) == 2
    report = json.loads(capsys.readouterr().out)
    stage = report["stage"]
    assert stage["stage2"] is None
    assert stage["in_force"] == [1]
    assert stage["stage2_declared"] == {"returns": True, "identity": None}
    assert stage["reason"] == f"unreadable: {IDENTITY_READER}"
    assert [row["repo"] for row in report["unreadable"]] == [IDENTITY_READER]


def test_json_keeps_existing_keys_and_adds_producers_and_stage(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _stub_program_api(monkeypatch)

    assert is_.main(["--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert set(report) == {
        "real_documents",
        "fixtures",
        "readers",
        "unreadable",
        "producers",
        "stage",
        "recipes",
    }
    assert report["real_documents"] == report["fixtures"] == {"declared": 0, "passing": 0}
    expected_readers, _ = is_._load_readers_config(is_.DEFAULT_READERS_CONFIG)
    assert report["readers"] == [{"repo": reader, "kind": "none"} for reader in expected_readers]
    assert report["unreadable"] == []
    assert report["producers"]["graded"] == 0
    assert report["producers"]["total"] == 7
    assert report["producers"]["by_level"] == {"2": 0, "1": 0, "0": 0, "none": 0, "unmeasured": 0}
    assert report["stage"]["in_force"] == [1]


def test_program_config_lists_seven_producers_and_two_stage2_pairs() -> None:
    assert is_._load_program_config(is_.DEFAULT_PROGRAM_CONFIG) == {
        "schema_version": "interop-program/v1",
        "producers": [
            IDENTITY_READER,
            RETURNS_UPSTREAM,
            IDENTITY_UPSTREAM,
            PRODUCER,
            RETURNS_READER,
            "stranske/Portable-Alpha-Extension-Model",
            "stranske/Counter_Risk",
        ],
        "stage2_joins": [
            {"name": "returns", "reader": RETURNS_READER, "upstream": RETURNS_UPSTREAM},
            {"name": "identity", "reader": IDENTITY_READER, "upstream": IDENTITY_UPSTREAM},
        ],
        "stage3_real_document_joins": 3,
    }


@pytest.mark.parametrize("body", [None, "{", "[]", '{"schema_version": "interop-program/v1"}'])
def test_program_config_rejects_missing_and_malformed_files(
    tmp_path: Path, body: str | None
) -> None:
    config = tmp_path / "interop_program.json"
    if body is not None:
        config.write_text(body, encoding="utf-8")
    with pytest.raises(SystemExit, match="invalid program config"):
        is_._load_program_config(config)
