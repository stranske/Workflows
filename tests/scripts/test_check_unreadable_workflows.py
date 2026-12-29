"""Tests for scripts/check_unreadable_workflows.py (issue #6448).

Saved answers use the real runs read from the #6214 head
907356018928396abdb4c13b7f40741824e9fff4 and the #6284 head
8b0cc195874d846b59f6f4ae508da3672fb8d566 on 2026-12-28.
"""

from __future__ import annotations

from scripts import check_unreadable_workflows as chk

CODE_RUN = ".github/workflows/reusable-codex-run.yml"
KEEP_RUN = ".github/workflows/agents-keepalive-loop.yml"
FILES_6214 = [CODE_RUN, ".github/workflows/reusable-claude-run.yml"]
RUNS_6214 = [
    {
        "name": CODE_RUN,
        "path": CODE_RUN,
        "conclusion": "failure",
        "created_at": "2026-12-26T05:00:35Z",
        "html_url": "https://github.com/stranske/Workflows/actions/runs/51900083323",
    },
    {
        "name": "Gate",
        "path": ".github/workflows/pr-00-gate.yml",
        "conclusion": "success",
        "created_at": "2026-12-26T05:00:39Z",
        "html_url": "https://github.com/stranske/Workflows/actions/runs/51900093033",
    },
]
RUNS_6284 = [
    {
        "name": "Reusable Codex Run",
        "path": CODE_RUN,
        "conclusion": "success",
        "created_at": "2026-12-26T18:46:29Z",
        "html_url": "https://github.com/stranske/Workflows/actions/runs/51992090951",
    },
    {
        "name": KEEP_RUN,
        "path": KEEP_RUN,
        "conclusion": "failure",
        "created_at": "2026-12-26T19:00:05Z",
        "html_url": "https://github.com/stranske/Workflows/actions/runs/51993693624",
    },
]


def _fetch(files, runs):
    calls: list[str] = []

    def fake(path):
        calls.append(path)
        return files if "/pulls/" in path else {"workflow_runs": runs}

    return fake, calls


def test_head_6214_fails_and_names_file() -> None:
    fake, _ = _fetch([{"filename": f} for f in FILES_6214], RUNS_6214)
    code, failures, _ = chk.check(
        repo="stranske/Workflows", pr_number=6214, head_sha="907356018928", get_json=fake
    )
    assert code == 1
    assert CODE_RUN in failures[0]
    assert "51900083323" in failures[0]


def test_marked_run_for_unchanged_file_passes() -> None:
    fake, _ = _fetch([{"filename": ".github/workflows/reusable-claude-run.yml"}], RUNS_6214)
    code, failures, _ = chk.check(
        repo="stranske/Workflows", pr_number=6214, head_sha="907356018928", get_json=fake
    )
    assert (code, failures) == (0, [])


def test_head_6284_passes() -> None:
    fake, _ = _fetch([{"filename": CODE_RUN}], RUNS_6284)
    code, failures, _ = chk.check(
        repo="stranske/Workflows", pr_number=6284, head_sha="8b0cc19587", get_json=fake
    )
    assert (code, failures) == (0, [])


def test_ordinary_failed_run_passes() -> None:
    runs = [
        {
            "name": "Reusable Codex Run",
            "path": CODE_RUN,
            "conclusion": "failure",
            "created_at": "2026-12-26T18:46:29Z",
            "html_url": "https://github.com/stranske/Workflows/actions/runs/1",
        }
    ]
    fake, _ = _fetch([{"filename": CODE_RUN}], runs)
    code, _, _ = chk.check(repo="stranske/Workflows", pr_number=1, head_sha="abc", get_json=fake)
    assert code == 0


def test_newer_passing_run_clears_old_marker() -> None:
    old, new = dict(RUNS_6214[0]), dict(RUNS_6214[0])
    new.update(name="Reusable Codex Run", conclusion="success", created_at="2026-12-26T06:00:00Z")
    fake, _ = _fetch([{"filename": CODE_RUN}], [old, new])
    code, _, _ = chk.check(
        repo="stranske/Workflows", pr_number=6214, head_sha="907356018928", get_json=fake
    )
    assert code == 0


def test_unreadable_answer_warns_not_fails() -> None:
    def boom(path):
        raise RuntimeError("bad answer")

    code, failures, warnings = chk.check(
        repo="stranske/Workflows", pr_number=1, head_sha="abc", get_json=boom
    )
    assert code == 0 and failures == [] and warnings


def test_no_changed_workflow_makes_no_runs_call() -> None:
    fake, calls = _fetch([{"filename": "scripts/x.py"}], RUNS_6214)
    code, _, _ = chk.check(repo="stranske/Workflows", pr_number=1, head_sha="abc", get_json=fake)
    assert code == 0
    assert calls == ["repos/stranske/Workflows/pulls/1/files?per_page=100"]


def test_non_list_files_payload_warns() -> None:
    def fake(path: str):
        if "/pulls/" in path:
            return {"not": "a list"}
        return {"workflow_runs": RUNS_6214}

    code, failures, warnings = chk.check(
        repo="stranske/Workflows", pr_number=42, head_sha="abc", get_json=fake
    )
    assert code == 0 and failures == []
    assert warnings == ["warning: unreadable PR files answer for PR #42"]


def test_runs_fetch_exception_warns() -> None:
    def fake(path: str):
        if "/pulls/" in path:
            return [{"filename": CODE_RUN}]
        raise RuntimeError("runs down")

    code, failures, warnings = chk.check(
        repo="stranske/Workflows", pr_number=1, head_sha="deadbeef", get_json=fake
    )
    assert code == 0 and failures == []
    assert len(warnings) == 1 and "could not read runs" in warnings[0]


def test_malformed_runs_payload_warns() -> None:
    def fake(path: str):
        if "/pulls/" in path:
            return [{"filename": CODE_RUN}]
        return {"total_count": 1}

    code, failures, warnings = chk.check(
        repo="stranske/Workflows", pr_number=1, head_sha="abc", get_json=fake
    )
    assert code == 0 and failures == []
    assert warnings == ["warning: unreadable runs answer for head abc"]


def test_truncated_runs_warns_and_still_evaluates() -> None:
    fake, _ = _fetch([{"filename": f} for f in FILES_6214], RUNS_6214)

    def fake_trunc(path: str):
        payload = fake(path)
        if isinstance(payload, dict) and "workflow_runs" in payload:
            return {**payload, "total_count": 99}
        return payload

    code, failures, warnings = chk.check(
        repo="stranske/Workflows",
        pr_number=6214,
        head_sha="907356018928",
        get_json=fake_trunc,
    )
    assert code == 1 and failures and CODE_RUN in failures[0]
    assert any("truncated (2 of 99)" in w for w in warnings)
