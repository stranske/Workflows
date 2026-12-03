from __future__ import annotations

import json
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

READERS = ["stranske/Manager-Mosaic", "stranske/Deliverable-Render"]


def _write_readers_config(tmp_path: Path, readers: list[str]) -> Path:
    path = tmp_path / "interop_readers.json"
    path.write_text(
        json.dumps({"schema_version": "interop-readers/v1", "readers": readers}),
        encoding="utf-8",
    )
    return path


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
        return True

    def fake_main_state(repo: str) -> tuple[str, str]:
        return states.get(repo, "SUCCESS"), "abc123deadbeef"

    monkeypatch.setattr(is_, "read_joins", fake_read_joins)
    monkeypatch.setattr(is_, "path_exists", fake_path_exists)
    monkeypatch.setattr(is_, "main_state", fake_main_state)


def test_counts_reference_run_joins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _write_readers_config(tmp_path, READERS)
    _patch_happy_path(monkeypatch)

    rc = is_.main(["--text", "--readers-config", str(config)])
    out = capsys.readouterr().out
    first_line = out.splitlines()[0]

    assert first_line == "joins passing on real documents 0 / 0; on reference runs 3 / 3"
    assert rc == 0


def test_red_main_counts_declared_not_passing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _write_readers_config(tmp_path, READERS)
    _patch_happy_path(
        monkeypatch,
        states={"stranske/Manager-Mosaic": "SUCCESS", "stranske/Deliverable-Render": "FAILURE"},
    )

    rc = is_.main(["--text", "--readers-config", str(config)])
    out = capsys.readouterr().out
    first_line = out.splitlines()[0]

    assert "on reference runs 2 / 3" in first_line
    assert rc == 0


def test_missing_test_file_is_not_passing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _write_readers_config(tmp_path, READERS)
    _patch_happy_path(monkeypatch)

    def fake_path_exists(repo: str, path: str, *, ref: str | None = None) -> bool:
        return path != "tests/store/test_join_mosaic_output.py"

    monkeypatch.setattr(is_, "path_exists", fake_path_exists)

    rc = is_.main(["--text", "--readers-config", str(config)])
    out = capsys.readouterr().out
    first_line = out.splitlines()[0]

    assert "on reference runs 2 / 3" in first_line
    assert rc == 0


def test_unreadable_reader_is_not_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _write_readers_config(tmp_path, READERS)
    _patch_happy_path(monkeypatch)

    def fake_read_joins(repo: str) -> dict[str, Any] | None:
        if repo == "stranske/Deliverable-Render":
            raise is_.ReaderUnreadable(repo, "forced failure")
        return MOSAIC_JOINS

    monkeypatch.setattr(is_, "read_joins", fake_read_joins)

    rc = is_.main(["--text", "--readers-config", str(config)])
    out = capsys.readouterr().out
    first_line = out.splitlines()[0]

    assert first_line.endswith("; unreadable 1 (stranske/Deliverable-Render)")
    assert any("UNREADABLE" in line for line in out.splitlines())

    capsys.readouterr()
    rc_json = is_.main(["--json", "--readers-config", str(config)])
    report = json.loads(capsys.readouterr().out)
    assert any(u["repo"] == "stranske/Deliverable-Render" for u in report["unreadable"])
    assert rc == 2
    assert rc_json == 2


def _graphql_main_success_body() -> str:
    return json.dumps(
        {
            "data": {
                "repository": {
                    "defaultBranchRef": {
                        "target": {
                            "oid": "abc123deadbeef",
                            "statusCheckRollup": {"state": "SUCCESS"},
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
    config = _write_readers_config(tmp_path, readers)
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
            file_meta = json.dumps({"type": "file", "name": "test.py", "path": "test.py"})
            return _FakeResponse(200, file_meta)
        if method == "POST" and url.endswith("/graphql"):
            return _FakeResponse(200, _graphql_main_success_body())
        raise AssertionError(f"unexpected GitHub request: {method} {url}")

    monkeypatch.setattr(is_.api_client, "_request_response", fake_request_response)

    rc = is_.main(["--text", "--readers-config", str(config)])
    out = capsys.readouterr().out

    assert any(line == "stranske/Workflows  declares no joins" for line in out.splitlines())
    assert rc == 0

    rc_json = is_.main(["--json", "--readers-config", str(config)])
    report = json.loads(capsys.readouterr().out)
    assert report["unreadable"] == []
    assert rc_json == 0


def test_joins_file_http_403_is_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _write_readers_config(tmp_path, ["stranske/Secret-Reader"])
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

    rc = is_.main(["--text", "--readers-config", str(config)])
    out = capsys.readouterr().out

    assert "UNREADABLE" in out
    assert "declares no joins" not in out
    assert rc == 2


def test_malformed_join_stage_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _write_readers_config(tmp_path, ["stranske/Bad-Joins"])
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

    rc = is_.main(["--text", "--readers-config", str(config)])
    out = capsys.readouterr().out

    assert "UNREADABLE" in out
    assert "stage must be a string" in out
    assert rc == 2


def test_graphql_malformed_data_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _write_readers_config(tmp_path, ["stranske/Manager-Mosaic"])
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

    rc = is_.main(["--text", "--readers-config", str(config)])
    out = capsys.readouterr().out

    assert "UNREADABLE" in out
    assert "GraphQL response is not a JSON object" in out
    assert rc == 2


def test_path_directory_listing_is_not_passing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _write_readers_config(tmp_path, ["stranske/Manager-Mosaic"])
    _patch_happy_path(monkeypatch, states={"stranske/Manager-Mosaic": "SUCCESS"})

    def fake_path_exists(repo: str, path: str, *, ref: str | None = None) -> bool:
        return path != "tests/"

    monkeypatch.setattr(is_, "path_exists", fake_path_exists)

    extra = {
        "joins": [
            {
                "id": "Jbad",
                "stage": "fixtures",
                "upstream": "stranske/Doc-Lineage",
                "test": "tests/::bogus",
            }
        ]
    }

    def fake_read_joins(repo: str) -> dict[str, Any] | None:
        return extra

    monkeypatch.setattr(is_, "read_joins", fake_read_joins)

    rc = is_.main(["--text", "--readers-config", str(config)])
    out = capsys.readouterr().out
    first_line = out.splitlines()[0]

    assert "on reference runs 0 / 1" in first_line
    assert rc == 0


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        pytest.param({"type": "file"}, True, id="file"),
        pytest.param({"type": "dir"}, False, id="directory-metadata"),
        pytest.param([{"type": "file"}], False, id="directory-listing"),
    ],
)
def test_path_exists_requires_file_metadata(
    monkeypatch: pytest.MonkeyPatch,
    payload: dict[str, str] | list[dict[str, str]],
    expected: bool,
) -> None:
    def fake_github_response(method: str, path: str) -> tuple[int, str]:
        assert method == "GET"
        assert path == "/repos/stranske/Manager-Mosaic/contents/tests/target?ref=abc123"
        return 200, json.dumps(payload)

    monkeypatch.setattr(is_, "_github_response", fake_github_response)

    assert is_.path_exists("stranske/Manager-Mosaic", "tests/target", ref="abc123") is expected


def test_unreadable_reader_does_not_retain_partial_totals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _write_readers_config(tmp_path, ["stranske/Manager-Mosaic"])
    _patch_happy_path(monkeypatch, states={"stranske/Manager-Mosaic": "SUCCESS"})

    calls = {"n": 0}

    def fake_path_exists(repo: str, path: str, *, ref: str | None = None) -> bool:
        calls["n"] += 1
        if calls["n"] == 1:
            return True
        raise is_.ReaderUnreadable(repo, "second path check failed")

    monkeypatch.setattr(is_, "path_exists", fake_path_exists)

    rc = is_.main(["--text", "--readers-config", str(config)])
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
    config = _write_readers_config(tmp_path, ["stranske/Manager-Mosaic"])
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

    rc = is_.main(["--text", "--readers-config", str(config)])
    out = capsys.readouterr().out
    first_line = out.splitlines()[0]

    assert first_line.startswith("joins passing on real documents 1 / 1")
    assert rc == 0
