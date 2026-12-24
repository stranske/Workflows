import json
from pathlib import Path

import pytest
from scripts import product_user_session as pus
from scripts import upload_repo_review_issues as uploader

REPO = "stranske/Pension-Data"


def session_claim(cid: str, title: str, location: str = "src/pension/parse.py:120") -> dict:
    return {
        "id": cid,
        "title": title,
        "scenario": "Ingest a filing page headed 'in thousands'.",
        "expected": "total_assets=1234000 (1,234 thousand)",
        "command": "python -m pension ingest scratch/filing.pdf",
        "raw_output": "total_assets=1234000000",
        "location": location,
        "documented_at": "README.md:42",
        "verdict": "wrong",
    }


def doubt(cid: str, verdict: str, **extra: object) -> dict:
    return {
        "id": cid,
        "command": "python -m pension ingest scratch/own-filing.pdf",
        "raw_output": "total_assets=5000000",
        "location": "src/pension/parse.py:121",
        "verdict": verdict,
        "intended_by": None,
        **extra,
    }


def session(*claims: dict) -> dict:
    return {
        "schema": pus.SESSION_SCHEMA,
        "repo": REPO,
        "commit": "83c53d34918748401c7f9db876cd94d7e414cd6f",
        "date": "2026-12-24",
        "claims": list(claims),
    }


def second_tester(*claims: dict) -> dict:
    return {"schema": pus.SECOND_TESTER_SCHEMA, "repo": REPO, "claims": list(claims)}


def write(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_unconfirmed_claims_are_not_queued(tmp_path: Path) -> None:
    user = session(
        session_claim("C1", "Page headed in thousands is stored 1000 times too large"),
        session_claim(
            "C2",
            "Fund totals drop negative rows and the CSV export loses the currency column",
            location="src/pension/totals.py:88",
        ),
        session_claim("C3", "Date column parses day and month swapped", "src/pension/dates.py:9"),
        session_claim("C4", "Empty filing exits 0 with no rows", "src/pension/ingest.py:30"),
    )
    doubter = second_tester(
        doubt("C1", "confirmed"),
        doubt(
            "C2",
            "partly_confirmed",
            confirmed_part="Fund totals drop negative rows",
        ),
        doubt("C3", "refuted"),
        doubt("C4", "confirmed", intended_by="docs/usage.md:17"),
    )
    assert pus.check_results(user, doubter) == []

    queue = pus.build_queue(user, doubter, existing_issues=[])

    titles = [item["title"] for item in queue["issues"]]
    assert titles == [
        "Page headed in thousands is stored 1000 times too large",
        "Fund totals drop negative rows",
    ]
    partial = queue["issues"][1]
    assert "currency column" not in partial["body"]
    assert "Fund totals drop negative rows" in partial["body"]
    reasons = {row["claim_id"]: row["reason"] for row in queue["left_out"]}
    assert set(reasons) == {"C3", "C4"}
    assert "not confirmed" in reasons["C3"]
    assert "docs/usage.md:17" in reasons["C4"]
    assert queue["counts"] == {
        "claims": 4,
        "confirmed": 2,
        "already_known": 0,
        "new": 2,
        "reproduced_after_close": 0,
    }

    # The queue is in the uploader's format and passes its quality gate.
    path = write(tmp_path / "queue.json", queue)
    loaded = uploader.load_queue(path)
    assert [item["repo"] for item in loaded] == [REPO, REPO]
    assert all(uploader.role_body_errors(item["body"]) == [] for item in loaded)


def test_claim_without_raw_output_is_refused(tmp_path: Path, capsys) -> None:
    claim = session_claim("C1", "Page headed in thousands is stored 1000 times too large")
    del claim["raw_output"]
    bad_doubt = doubt("C1", "confirmed", location="parse.py")
    user = write(tmp_path / "session.json", session(claim))
    doubter = write(tmp_path / "second.json", second_tester(bad_doubt))

    rc = pus.main(["check", "--session", str(user), "--second-tester", str(doubter)])

    err = capsys.readouterr().err
    assert rc == 1
    assert "session claim C1: missing raw_output" in err
    assert "second tester claim C1: location 'parse.py' is not path:line" in err

    # queue refuses the same files before writing anything.
    output = tmp_path / "queue.json"
    rc = pus.main(
        [
            "queue",
            "--session",
            str(user),
            "--second-tester",
            str(doubter),
            "--issues",
            str(write(tmp_path / "issues.json", [])),
            "--output",
            str(output),
        ]
    )
    assert rc == 1
    assert not output.exists()


def test_check_requires_every_field_and_a_verdict_for_each_claim() -> None:
    claim = session_claim("C1", "Page headed in thousands is stored 1000 times too large")
    claim["verdict"] = "looks odd"
    user = session(claim, session_claim("C2", "Another wrong total in the summary"))
    stray = doubt("C9", "maybe")
    del stray["intended_by"]
    del stray["command"]
    partial = doubt("C1", "partly_confirmed")

    errors = pus.check_results(user, second_tester(partial, stray))

    assert "session claim C1: verdict 'looks odd' is not one of wrong, missing, crash" in errors
    assert "second tester claim C1: missing confirmed_part" in errors
    assert "second tester claim C9: missing command" in errors
    assert any(e.startswith("second tester claim C9: verdict 'maybe'") for e in errors)
    assert any(e.startswith("second tester claim C9: missing intended_by") for e in errors)
    assert "second tester claim C9: not a claim in the session" in errors
    assert "second tester: no verdict for session claim C2" in errors


def config(*products: dict, enabled: bool = True) -> dict:
    return {
        "enabled": enabled,
        "interval_days": 28,
        "max_products_per_run": 3,
        "products": list(products),
    }


def test_next_prefers_never_used_products_and_prints_zero(tmp_path: Path, capsys) -> None:
    today = "2026-12-24"
    cfg = config(
        {"repo": "stranske/Recent", "last_session": "2026-12-01", "pinned_commit": "abc"},
        {"repo": "stranske/Old", "last_session": "2026-10-01", "pinned_commit": "def"},
        {"repo": "stranske/Older", "last_session": "2026-09-01", "pinned_commit": None},
        {"repo": "stranske/Never", "last_session": None, "pinned_commit": "123"},
        {"repo": "stranske/Edge", "last_session": "2026-11-26", "pinned_commit": None},
    )
    path = write(tmp_path / "sessions.json", cfg)

    assert pus.main(["next", "--config", str(path), "--today", today]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "3 products due"
    assert [line.split("\t")[0] for line in lines[1:]] == [
        "stranske/Never",
        "stranske/Older",
        "stranske/Old",
    ]
    assert "last session: never" in lines[1]
    # Exactly 28 days ago is not over 28 days ago; the recent one is not due.
    assert all("Edge" not in line and "Recent" not in line for line in lines)

    recent = config(
        {"repo": "stranske/Recent", "last_session": "2026-12-01", "pinned_commit": "abc"},
        {"repo": "stranske/Edge", "last_session": "2026-11-26", "pinned_commit": None},
    )
    write(path, recent)
    assert pus.main(["next", "--config", str(path), "--today", today]) == 0
    assert capsys.readouterr().out.strip() == "0 products due"

    cfg["enabled"] = False
    write(path, cfg)
    assert pus.main(["next", "--config", str(path), "--today", today]) == 0
    assert capsys.readouterr().out.startswith("0 products due")


def test_closed_issue_does_not_hide_a_reproduced_fault() -> None:
    title = "Page headed in thousands is stored 1000 times too large"
    user = session(session_claim("C1", title))
    doubter = second_tester(doubt("C1", "confirmed"))
    closed = {
        "number": 1152,
        "title": title,
        "state": "CLOSED",
        "url": f"https://github.com/{REPO}/issues/1152",
        "body": "Scale fix in `src/pension/parse.py`.",
    }

    queue = pus.build_queue(user, doubter, existing_issues=[closed])

    [item] = queue["issues"]
    assert item["title"] == f"{title} (reproduced again after #1152)"
    assert item["reproduced_after_closed_issue"].startswith("#1152")
    assert "reproduced again after #1152" in item["body"]
    assert queue["counts"]["reproduced_after_close"] == 1
    assert queue["counts"]["already_known"] == 0
    # The uploader's marker and exact-title checks, which also see closed issues, let it through.
    assert uploader.find_marker_duplicate(item, [closed]) is None
    assert item["title"] != closed["title"]

    # The same fault tracked by an open issue is already known and left out.
    still_open = {**closed, "number": 1200, "state": "OPEN"}
    queue = pus.build_queue(user, doubter, existing_issues=[closed, still_open])
    assert queue["issues"] == []
    assert queue["counts"]["already_known"] == 1
    assert "#1200" in queue["left_out"][0]["reason"]


def test_open_issue_match_needs_the_same_file() -> None:
    title = "Page headed in thousands is stored 1000 times too large"
    user = session(session_claim("C1", title))
    doubter = second_tester(doubt("C1", "confirmed"))
    other_file = {
        "number": 7,
        "title": "Thousands heading stored too large on another page",
        "state": "OPEN",
        "body": "Seen in `src/pension/other.py`: page headed thousands stored large.",
    }
    same_file = {
        **other_file,
        "number": 8,
        "body": "In src/pension/parse.py the page headed " "thousands is stored too large.",
    }

    assert len(pus.build_queue(user, doubter, [other_file])["issues"]) == 1
    assert pus.build_queue(user, doubter, [same_file])["issues"] == []


def test_report_counts_filed_and_merged_and_applies_stop_rule(tmp_path: Path, capsys) -> None:
    named = ["stranske/Pension-Data", "stranske/Ready"]
    cfg = {"enabled": True, "stop_rule": {"products": named, "min_new_confirmed_faults": 4}}
    user = session(
        session_claim("C1", "Page headed in thousands is stored 1000 times too large"),
        session_claim("C2", "Fund totals drop negative rows", "src/pension/totals.py:88"),
        session_claim("C3", "Date column parses day and month swapped", "src/pension/dates.py:9"),
    )
    doubter = second_tester(
        doubt("C1", "confirmed"), doubt("C2", "confirmed"), doubt("C3", "refuted")
    )
    queue = pus.build_queue(user, doubter, [])
    first, second = queue["issues"]
    issues = {
        REPO: [
            {
                "number": 1,
                "state": "CLOSED",
                "stateReason": "COMPLETED",
                "body": uploader.body_with_item_marker(REPO, first["title"], first["body"]),
                "closedByPullRequestsReferences": [{"number": 5, "mergedAt": "2026-12-30"}],
            },
            {
                "number": 2,
                "state": "OPEN",
                "body": uploader.body_with_item_marker(REPO, second["title"], second["body"]),
            },
        ]
    }
    queue_path = write(tmp_path / "queue.json", queue)
    rc = pus.main(
        [
            "report",
            "--config",
            str(write(tmp_path / "cfg.json", cfg)),
            "--queue",
            str(queue_path),
            "--issues",
            str(write(tmp_path / "issues.json", issues)),
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0
    for line in (
        "products used: 1",
        "claims: 3",
        "confirmed: 2",
        "already known: 0",
        "new: 2",
        "filed: 2",
        "closed with a merged pull request: 1",
    ):
        assert line in out.splitlines()
    assert "pending: not all named products used yet" in out

    ready = {**queue, "repo": "stranske/Ready", "counts": {**queue["counts"], "new": 1}}
    report = pus.build_report(cfg, [queue, ready], issues)
    assert report["stop_rule"]["new"] == 3
    assert report["stop_rule"]["verdict"] == "below the pass number: set enabled to false"
    ready["counts"]["new"] = 2
    assert pus.build_report(cfg, [queue, ready], issues)["stop_rule"]["verdict"].startswith("pass")


def test_shipped_config_lists_the_fourteen_products_and_due_order() -> None:
    root = Path(__file__).resolve().parents[2]
    cfg = json.loads((root / "config/product_user_sessions.json").read_text(encoding="utf-8"))
    registry = json.loads((root / "config/repo_review_registry.json").read_text(encoding="utf-8"))
    active = {
        row["repo"]
        for row in registry["repos"]
        if row["status"] == "active"
        and row["repo"] not in {"stranske/Workflows", "stranske/Orchestrator"}
    }
    assert {row["repo"] for row in cfg["products"]} == active
    assert len(cfg["products"]) == 14
    assert all({"repo", "last_session", "pinned_commit"} <= set(row) for row in cfg["products"])
    assert isinstance(cfg["enabled"], bool)

    import datetime as dt

    due = pus.due_products(cfg, dt.date(2026, 12, 24))
    assert {row["repo"] for row in due} <= set(cfg["stop_rule"]["products"])
    assert len(due) == 3


@pytest.mark.parametrize("value", ["2026-13-01", "soon"])
def test_bad_session_date_is_an_error(tmp_path: Path, value: str, capsys) -> None:
    path = write(
        tmp_path / "cfg.json",
        config({"repo": "stranske/X", "last_session": value, "pinned_commit": None}),
    )
    assert pus.main(["next", "--config", str(path), "--today", "2026-12-24"]) == 2
    assert "is not a YYYY-MM-DD date" in capsys.readouterr().err


def test_check_without_second_tester_validates_the_session_only(tmp_path: Path, capsys) -> None:
    claim = session_claim("C1", "Page headed in thousands is stored 1000 times too large")
    good = write(tmp_path / "good.json", session(claim))
    assert pus.main(["check", "--session", str(good)]) == 0

    del claim["command"]
    bad = write(tmp_path / "bad.json", session(claim))
    assert pus.main(["check", "--session", str(bad)]) == 1
    assert capsys.readouterr().err.strip() == "session claim C1: missing command"
