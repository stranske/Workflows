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
    assert report["stop_rule"]["verdict"] == pus.STOP_RULE_FAIL_VERDICT
    ready["counts"]["new"] = 2
    assert pus.build_report(cfg, [queue, ready], issues)["stop_rule"]["verdict"].startswith("pass")


def test_shipped_config_lists_the_fifteen_products_and_due_order() -> None:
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
    assert len(cfg["products"]) == 15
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


# --- helpers for end-to-end run & coordinator tests -------------------------


def _git(cwd: Path, *args: str) -> str:
    import subprocess

    result = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def _init_local_repo(path: Path) -> str:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "config", "user.name", "Test Owner")
    (path / "README.md").write_text("# Demo Product\n\nPrints 42.\n", encoding="utf-8")
    (path / "app.py").write_text("print(0)\n", encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-m", "initial commit")
    return _git(path, "rev-parse", "HEAD")


def _install_standin_binaries(
    bin_dir: Path,
    agent_log: Path,
    *,
    fail_user: bool = False,
) -> tuple[Path, Path]:
    import os
    import sys

    bin_dir.mkdir(parents=True, exist_ok=True)
    python_exe = sys.executable

    codex_script = bin_dir / "codex"
    codex_script.write_text(
        f"""#!{python_exe}
import json, os, re, subprocess, sys
from pathlib import Path

args = sys.argv[1:]
if "--version" in args:
    print("codex-cli 0.177.1")
    raise SystemExit(0)
if "exec" in args and "--help" in args:
    print("usage: codex exec --full-auto")
    raise SystemExit(0)

prompt = sys.stdin.read()
with open({str(agent_log)!r}, "a", encoding="utf-8") as fh:
    fh.write("codex\\n")

if {fail_user!r}:
    print("simulated user agent failure", file=sys.stderr)
    raise SystemExit(1)

repo = re.search(r"owner of `([^`]+)`", prompt)
if repo is None:
    repo = re.search(r"You are the owner of ([^\\s]+) using", prompt)
repo_name = repo.group(1)
commit = re.search(r"at `([0-9a-f]{{7,40}})`", prompt).group(1)
date_val = re.search(r'"date": "(\\d{{4}}-\\d{{2}}-\\d{{2}})"', prompt).group(1)
out_path = Path(re.search(r"Write `([^`]+)`:", prompt).group(1))
progress_match = re.search(r'>> ([^\\s`")]+)', prompt)
if progress_match:
    Path(progress_match.group(1)).write_text("scenario 1: done\\n", encoding="utf-8")

# Prompt must fill in the absolute path to product_user_session.py.
check_match = re.search(r"python (/\\S+product_user_session\\.py) check --session (\\S+)", prompt)
assert check_match is not None, f"absolute script path missing in prompt: {{prompt[-300:]}}"

payload = {{
    "schema": "product-user-session/v1",
    "repo": repo_name,
    "commit": commit,
    "date": date_val,
    "scenarios_run": 3,
    "extra_notes": "must be stripped before second tester",
    "claims": [
        {{
            "id": "C1",
            "title": "Demo app prints 0 instead of 42",
            "scenario": "Run app.py with default input",
            "expected": "42",
            "command": "python app.py",
            "raw_output": "0",
            "location": "app.py:1",
            "documented_at": "README.md:3",
            "verdict": "wrong",
            "priority": "high",
        }}
    ],
}}
out_path.write_text(json.dumps(payload, indent=2) + "\\n", encoding="utf-8")
rc = subprocess.run(
    [sys.executable, check_match.group(1), "check", "--session", str(out_path)],
    check=False,
).returncode
raise SystemExit(rc)
""",
        encoding="utf-8",
    )
    os.chmod(codex_script, 0o755)

    claude_script = bin_dir / "claude"
    claude_script.write_text(
        f"""#!{python_exe}
import json, re, subprocess, sys
from pathlib import Path

prompt = sys.stdin.read()
with open({str(agent_log)!r}, "a", encoding="utf-8") as fh:
    fh.write("claude\\n")

session_path = Path(re.search(r"From `([^`]+)`, read only", prompt).group(1))
out_path = Path(re.search(r"Write `([^`]+)`:", prompt).group(1))
session_data = json.loads(session_path.read_text(encoding="utf-8"))
# Stripped session file must hold only repo, commit, date, and claims.
assert set(session_data.keys()) == {{"repo", "commit", "date", "claims"}}, set(session_data.keys())

progress_match = re.search(r'>> ([^\\s`")]+)', prompt)
if progress_match:
    Path(progress_match.group(1)).write_text("C1: confirmed\\n", encoding="utf-8")

check_match = re.search(
    r"python (/\\S+product_user_session\\.py) check --session (\\S+) --second-tester (\\S+)",
    prompt,
)
assert check_match is not None, "absolute script path missing in second tester prompt"

payload = {{
    "schema": "product-second-tester/v1",
    "repo": session_data["repo"],
    "commit": session_data["commit"],
    "claims": [
        {{
            "id": claim["id"],
            "verdict": "confirmed",
            "command": "python app.py --alt",
            "raw_output": "0",
            "location": "app.py:1",
            "intended_by": None,
        }}
        for claim in session_data["claims"]
    ],
}}
out_path.write_text(json.dumps(payload, indent=2) + "\\n", encoding="utf-8")
rc = subprocess.run(
    [
        sys.executable,
        check_match.group(1),
        "check",
        "--session",
        str(session_path),
        "--second-tester",
        str(out_path),
    ],
    check=False,
).returncode
raise SystemExit(rc)
""",
        encoding="utf-8",
    )
    os.chmod(claude_script, 0o755)

    gh_script = bin_dir / "gh"
    gh_script.write_text(
        f"""#!{python_exe}
print("[]")
""",
        encoding="utf-8",
    )
    os.chmod(gh_script, 0o755)
    return codex_script, claude_script


def _setup_steward_fixture(
    tmp_path: Path,
    repo: str,
    local_repo: Path,
    *,
    pinned_commit: str = "000000000000000000000000000000000000dead",
) -> tuple[Path, Path, Path]:
    steward = tmp_path / "steward"
    cfg_dir = steward / "config"
    cfg_dir.mkdir(parents=True)
    registry_path = cfg_dir / "repo_review_registry.json"
    registry_path.write_text(
        json.dumps(
            {
                "workspace_root": "..",
                "repos": [
                    {
                        "repo": repo,
                        "local_path": str(local_repo),
                        "status": "active",
                        "cadence": "weekly",
                        "decision_anchor": "demo",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    sessions_cfg_path = cfg_dir / "product_user_sessions.json"
    sessions_cfg_path.write_text(
        json.dumps(
            {
                "schema": "product-user-sessions/v1",
                "enabled": True,
                "interval_days": 28,
                "max_products_per_run": 3,
                "stop_rule": {
                    "decided": "2026-12-24",
                    "products": [repo],
                    "min_new_confirmed_faults": 4,
                },
                "products": [
                    {
                        "repo": repo,
                        "last_session": None,
                        "pinned_commit": pinned_commit,
                        "repo_url": str(local_repo),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    output_dir = tmp_path / "output"
    return steward, registry_path, output_dir


# --- acceptance tests -------------------------------------------------------


def test_coordinator_runs_a_due_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    import os

    from scripts import repo_review_coordinator as coordinator

    repo = "stranske/Demo-Product"
    local_repo = tmp_path / "upstream-demo"
    head_commit = _init_local_repo(local_repo)
    _steward, registry_path, output_dir = _setup_steward_fixture(tmp_path, repo, local_repo)

    agent_log = tmp_path / "agents-ran.log"
    bin_dir = tmp_path / "bin"
    _codex, claude = _install_standin_binaries(bin_dir, agent_log)

    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ.get('PATH', '')}")
    monkeypatch.setenv("CLAUDE_CODE_EXECPATH", str(claude))
    monkeypatch.setenv("REPO_REVIEW_HEARTBEAT_INTERVAL", "1")
    monkeypatch.setattr(coordinator, "run", lambda _args: 0)
    monkeypatch.setattr(
        "sys.argv",
        [
            "repo_review_coordinator.py",
            "--output-dir",
            str(output_dir),
            "--registry",
            str(registry_path),
        ],
    )

    rc = coordinator.main()

    assert rc == 0
    assert agent_log.read_text(encoding="utf-8").splitlines() == ["codex", "claude"]
    state_path = output_dir / "product-sessions.json"
    assert state_path.is_file()
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert len(state["attempts"]) == 1
    attempt = state["attempts"][0]
    assert attempt["repo"] == repo
    assert attempt["result"] == "finished"
    assert attempt["commit"] == head_commit
    assert attempt["date"]
    assert attempt["started_at"] and attempt["ended_at"]
    queue_path = Path(attempt["queue_file"])
    assert queue_path.is_file()
    queue = json.loads(queue_path.read_text(encoding="utf-8"))
    assert queue["counts"]["new"] == 1
    assert queue["commit"] == head_commit

    # With --repos, no agent starts and the skip is reported.
    subset_out = tmp_path / "subset-output"
    agent_log.unlink()
    monkeypatch.setattr(
        "sys.argv",
        [
            "repo_review_coordinator.py",
            "--output-dir",
            str(subset_out),
            "--registry",
            str(registry_path),
            "--repos",
            repo,
        ],
    )
    assert coordinator.main() == 0
    assert not agent_log.exists()
    assert not (subset_out / "product-sessions.json").exists()
    assert "skipped" in capsys.readouterr().err.lower()


def test_failed_session_leaves_review_green_and_product_due(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import datetime as dt
    import os

    from scripts import repo_review_coordinator as coordinator

    repo = "stranske/Demo-Product"
    local_repo = tmp_path / "upstream-demo"
    _init_local_repo(local_repo)
    steward, registry_path, output_dir = _setup_steward_fixture(tmp_path, repo, local_repo)

    agent_log = tmp_path / "agents-ran.log"
    bin_dir = tmp_path / "bin"
    _codex, claude = _install_standin_binaries(bin_dir, agent_log, fail_user=True)

    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ.get('PATH', '')}")
    monkeypatch.setenv("CLAUDE_CODE_EXECPATH", str(claude))
    monkeypatch.setenv("REPO_REVIEW_HEARTBEAT_INTERVAL", "1")
    monkeypatch.setattr(coordinator, "run", lambda _args: 0)
    monkeypatch.setattr(
        "sys.argv",
        [
            "repo_review_coordinator.py",
            "--output-dir",
            str(output_dir),
            "--registry",
            str(registry_path),
        ],
    )

    rc = coordinator.main()

    # The review exit code stays green even though the session failed.
    assert rc == 0
    state_path = output_dir / "product-sessions.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert len(state["attempts"]) == 1
    attempt = state["attempts"][0]
    assert attempt["result"] == "failed"
    assert attempt["queue_file"] is None

    # The product remains due for the next run.
    cfg = pus.load_json(steward / "config" / "product_user_sessions.json")
    due = pus.due_products(cfg, dt.date.today(), state)
    assert [row["repo"] for row in due] == [repo]


def test_named_products_come_first_and_stop_rule_ends(tmp_path: Path, capsys) -> None:
    import datetime as dt

    root = Path(__file__).resolve().parents[2]
    cfg = json.loads((root / "config/product_user_sessions.json").read_text(encoding="utf-8"))
    named = list(cfg["stop_rule"]["products"])
    assert len(named) == 6
    today = dt.date(2026, 12, 28)

    state = pus.empty_state()

    # Run 1 covers the first 3 named products (all 6 named come before Manager-Diagnostics).
    due1 = pus.due_products(cfg, today, state)
    repos1 = [row["repo"] for row in due1]
    assert len(repos1) == 3
    assert set(repos1) <= set(named)
    for idx, repo in enumerate(repos1):
        qpath = write(
            tmp_path / f"q1-{idx}.json",
            {
                "repo": repo,
                "session_date": today.isoformat(),
                "counts": {
                    "claims": 1,
                    "confirmed": 1,
                    "already_known": 0,
                    "new": 1 if idx == 0 else 0,
                },
                "issues": [],
            },
        )
        state["attempts"].append(
            {
                "id": f"r1-{idx}",
                "repo": repo,
                "date": today.isoformat(),
                "started_at": f"{today.isoformat()}T01:00:00+00:00",
                "ended_at": f"{today.isoformat()}T01:10:00+00:00",
                "commit": "abc",
                "result": "finished",
                "reason": None,
                "queue_file": str(qpath),
            }
        )

    # Run 2 covers the remaining 3 named products.
    due2 = pus.due_products(cfg, today, state)
    repos2 = [row["repo"] for row in due2]
    assert len(repos2) == 3
    assert set(repos1) | set(repos2) == set(named)
    for idx, repo in enumerate(repos2):
        qpath = write(
            tmp_path / f"q2-{idx}.json",
            {
                "repo": repo,
                "session_date": today.isoformat(),
                "counts": {
                    "claims": 1,
                    "confirmed": 1,
                    "already_known": 0,
                    "new": 1 if idx == 0 else 0,
                },
                "issues": [],
            },
        )
        state["attempts"].append(
            {
                "id": f"r2-{idx}",
                "repo": repo,
                "date": today.isoformat(),
                "started_at": f"{today.isoformat()}T02:00:00+00:00",
                "ended_at": f"{today.isoformat()}T02:10:00+00:00",
                "commit": "def",
                "result": "finished",
                "reason": None,
                "queue_file": str(qpath),
            }
        )

    # Total new faults = 2 (< 4): stop rule fails, nothing is due any more.
    cfg_path = write(tmp_path / "cfg.json", cfg)
    state_path = write(tmp_path / "product-sessions.json", state)
    issues_path = write(tmp_path / "issues.json", {})

    assert pus.due_products(cfg, today + dt.timedelta(days=40), state) == []
    assert (
        pus.main(
            ["next", "--config", str(cfg_path), "--state", str(state_path), "--today", "2027-02-01"]
        )
        == 0
    )
    next_out = capsys.readouterr().out.strip()
    assert next_out.startswith("0 products due")
    assert pus.STOP_RULE_FAIL_VERDICT in next_out

    assert (
        pus.main(
            [
                "report",
                "--config",
                str(cfg_path),
                "--state",
                str(state_path),
                "--issues",
                str(issues_path),
            ]
        )
        == 0
    )
    report_out = capsys.readouterr().out
    assert pus.STOP_RULE_FAIL_VERDICT in report_out

    # A later stop_rule.decided date makes the six named products due again (even within 28 days).
    cfg["stop_rule"]["decided"] = "2026-12-30"
    due_again = pus.due_products(cfg, dt.date(2026, 12, 30), state)
    assert len(due_again) == 3
    assert {row["repo"] for row in due_again} <= set(named)


def test_failing_product_does_not_block_the_verdict(tmp_path: Path, capsys) -> None:
    import datetime as dt

    root = Path(__file__).resolve().parents[2]
    cfg = json.loads((root / "config/product_user_sessions.json").read_text(encoding="utf-8"))
    named = list(cfg["stop_rule"]["products"])
    broken = named[0]
    others = named[1:]

    state = pus.empty_state()
    for attempt_no in range(1, 4):
        state["attempts"].append(
            {
                "id": f"fail-{attempt_no}",
                "repo": broken,
                "date": f"2026-12-2{4 + attempt_no}",
                "started_at": f"2026-12-2{4 + attempt_no}T01:00:00+00:00",
                "ended_at": f"2026-12-2{4 + attempt_no}T01:05:00+00:00",
                "commit": "abc",
                "result": "failed",
                "reason": "environment",
                "queue_file": None,
            }
        )
    for idx, repo in enumerate(others):
        qpath = write(
            tmp_path / f"ok-{idx}.json",
            {
                "repo": repo,
                "session_date": "2026-12-28",
                "counts": {"claims": 1, "confirmed": 1, "already_known": 0, "new": 0},
                "issues": [],
            },
        )
        state["attempts"].append(
            {
                "id": f"ok-{idx}",
                "repo": repo,
                "date": "2026-12-28",
                "started_at": "2026-12-28T01:00:00+00:00",
                "ended_at": "2026-12-28T01:10:00+00:00",
                "commit": "def",
                "result": "finished",
                "reason": None,
                "queue_file": str(qpath),
            }
        )

    cfg_path = write(tmp_path / "cfg.json", cfg)
    state_path = write(tmp_path / "product-sessions.json", state)
    issues_path = write(tmp_path / "issues.json", {})

    assert (
        pus.main(
            [
                "report",
                "--config",
                str(cfg_path),
                "--state",
                str(state_path),
                "--issues",
                str(issues_path),
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert f"{broken}: not measured (environment)" in out
    assert pus.STOP_RULE_FAIL_VERDICT in out
    assert f"not measured: {broken} (environment)" in out.splitlines()[-1]
    assert pus.due_products(cfg, dt.date(2026, 12, 29), state) == []


def test_session_without_a_run_scenario_is_a_failed_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import datetime as dt

    repo = "stranske/Demo-Product"
    local_repo = tmp_path / "upstream-demo"
    _init_local_repo(local_repo)
    steward, registry_path, output_dir = _setup_steward_fixture(tmp_path, repo, local_repo)
    cfg_path = steward / "config" / "product_user_sessions.json"

    def fake_invoke(agent_label, prompt, **kwargs):
        import re

        out_path = Path(re.search(r"Write `([^`]+)`:", prompt).group(1))
        commit = re.search(r"at `([0-9a-f]{7,40})`", prompt).group(1)
        out_path.write_text(
            json.dumps(
                {
                    "schema": pus.SESSION_SCHEMA,
                    "repo": repo,
                    "commit": commit,
                    "date": "2026-12-28",
                    "scenarios_run": 0,
                    "claims": [],
                }
            ),
            encoding="utf-8",
        )
        return True, str(kwargs["log_file"])

    monkeypatch.setattr(pus, "invoke_agent", fake_invoke)

    rc, results = pus.run_sessions(
        config_path=cfg_path,
        output_dir=output_dir,
        today=dt.date(2026, 12, 28),
        registry_path=registry_path,
        issues_path=write(tmp_path / "issues.json", []),
    )

    assert rc == 1
    assert len(results) == 1
    assert results[0]["result"] == "failed"
    assert results[0]["reason"] == "check"
    assert results[0]["queue_file"] is None

    state = pus.load_state(output_dir / "product-sessions.json")
    cfg = pus.load_json(cfg_path)
    report = pus.build_report(cfg, pus.queues_from_state(state), {}, state=state)
    assert report["products_used"] == 0
    assert report["stop_rule"]["products_used"] == 0
    assert report["stop_rule"]["verdict"] == pus.STOP_RULE_PENDING_VERDICT
    # Product is still due rather than treated as a finished 0-fault session.
    assert [row["repo"] for row in pus.due_products(cfg, dt.date(2026, 12, 28), state)] == [repo]


# --- additional unit tests for capacity, locks, environment, and notify -----


def test_capacity_failure_does_not_count_toward_not_measured_and_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import datetime as dt

    from scripts import repo_review_round2_runner as r2
    from scripts.repo_review_heartbeat import HeartbeatResult

    # invoke_claude with wait_for_capacity=False must not sleep/defer.
    log_file = tmp_path / "claude.log"
    monkeypatch.setattr(r2, "_resolve_claude_binary", lambda: "/usr/bin/fake-claude")
    monkeypatch.setattr(
        r2,
        "defer_for_claude_capacity",
        lambda *_a, **_k: pytest.fail("must not wait for capacity when wait_for_capacity=False"),
    )

    def fake_heartbeat(_cmd, **kwargs):
        kwargs["log_file"].write_text(
            "You've hit your session limit. Resets at 5:00 PM (UTC).\n", encoding="utf-8"
        )
        return HeartbeatResult(
            succeeded=False,
            returncode=1,
            elapsed_seconds=1.0,
            stuck=False,
            timed_out=False,
            last_log_mtime=None,
            note="exit 1",
            sentinel_path=kwargs["log_file"].with_suffix(".heartbeat.json"),
        )

    monkeypatch.setattr(r2, "run_with_heartbeat", fake_heartbeat)
    ok, msg = r2.invoke_agent(
        "claude",
        "prompt",
        cwd=tmp_path,
        additional_dirs=[],
        log_file=log_file,
        timeout=30,
        wait_for_capacity=False,
    )
    assert not ok
    assert "capacity" in msg.lower()

    # Four capacity attempts do NOT make a product "not measured"; report names waiting date.
    repo = "stranske/Ready"
    cfg = {
        "enabled": True,
        "interval_days": 28,
        "max_products_per_run": 3,
        "stop_rule": {"decided": "2026-12-24", "products": [repo], "min_new_confirmed_faults": 4},
        "products": [{"repo": repo, "last_session": None, "pinned_commit": None}],
    }
    state = {
        "schema": pus.STATE_SCHEMA,
        "attempts": [
            {
                "id": f"cap-{day}",
                "repo": repo,
                "date": f"2026-12-{day}",
                "started_at": f"2026-12-{day}T01:00:00+00:00",
                "ended_at": f"2026-12-{day}T01:01:00+00:00",
                "commit": "abc",
                "result": "failed",
                "reason": "capacity",
                "queue_file": None,
            }
            for day in (25, 26, 27, 28)
        ],
    }
    report = pus.build_report(cfg, [], {}, state=state)
    formatted = pus.format_report(report)
    assert report["stop_rule"]["not_measured"] == {}
    assert report["stop_rule"]["waiting_for_capacity"] == {repo: "2026-12-25"}
    assert f"{repo}: waiting for capacity since 2026-12-25" in formatted
    assert "waiting for capacity since 2026-12-25" in formatted.splitlines()[-1]
    assert [row["repo"] for row in pus.due_products(cfg, dt.date(2026, 12, 29), state)] == [repo]


def test_lock_contention_and_install_environment_and_timeout_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    import datetime as dt

    repo = "stranske/Demo-Product"
    local_repo = tmp_path / "upstream-demo"
    _init_local_repo(local_repo)
    steward, registry_path, output_dir = _setup_steward_fixture(tmp_path, repo, local_repo)
    cfg_path = steward / "config" / "product_user_sessions.json"

    # Second run while lock is held exits non-zero with lock reason.
    store = pus.SessionStateStore(output_dir / "product-sessions.json")
    store.acquire()
    try:
        rc, results = pus.run_sessions(
            config_path=cfg_path,
            output_dir=output_dir,
            today=dt.date(2026, 12, 28),
        )
        assert rc == 1
        assert results == []
        assert "lock" in capsys.readouterr().err.lower()
    finally:
        store.release()

    # Failed install ends with reason "environment".
    monkeypatch.setattr(pus, "install_product", lambda *_a, **_k: (False, "environment"))
    rc, results = pus.run_sessions(
        config_path=cfg_path,
        output_dir=output_dir,
        today=dt.date(2026, 12, 28),
        registry_path=registry_path,
    )
    assert rc == 1
    assert results[0]["reason"] == "environment"

    # Timed-out managed subprocess terminates child before returning.
    import sys

    pid_file = tmp_path / "child.pid"
    ok, timed_out, _rc, _note = pus._run_managed_subprocess(
        [
            sys.executable,
            "-c",
            f"import os, time; open({str(pid_file)!r}, 'w').write(str(os.getpid())); time.sleep(60)",
        ],
        cwd=tmp_path,
        log_file=tmp_path / "sub.log",
        timeout=1,
    )
    assert not ok
    assert timed_out
    if pid_file.is_file():
        import os

        pid = int(pid_file.read_text(encoding="utf-8"))
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)


def test_notify_prints_last_report_line_or_not_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import repo_review_notify as notify

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    out_dir = tmp_path / "out"
    (out_dir / "round2" / "stranske__Demo").mkdir(parents=True)
    (out_dir / "round2" / "stranske__Demo" / "converged.json").write_text(
        json.dumps({"repo": "stranske/Demo", "converged_candidates": []}), encoding="utf-8"
    )
    queue_path = write(out_dir / "approved-issue-queue.json", {"issues": [], "skipped": []})
    steward = tmp_path / "steward"
    (steward / "config").mkdir(parents=True)
    cfg = {
        "enabled": True,
        "stop_rule": {
            "decided": "2026-12-24",
            "products": ["stranske/Demo"],
            "min_new_confirmed_faults": 4,
        },
        "products": [{"repo": "stranske/Demo", "last_session": None, "pinned_commit": None}],
    }
    write(steward / "config" / "product_user_sessions.json", cfg)

    # Before any session is recorded.
    target = notify.write_desktop_reminder(
        queue_summary={"total": 0, "by_repo": {}, "skipped_count": 0, "issue_titles": []},
        backlog={},
        docs_drift={},
        scorecard={},
        packet_path=out_dir / "human-decision-packet.md",
        queue_path=queue_path,
        output_dir=out_dir,
        workflows_steward_root=steward,
    )
    assert "product sessions: not recorded" in target.read_text(encoding="utf-8")

    # After a session from the previous week is recorded.
    qfile = write(
        out_dir / "session-q.json",
        {
            "repo": "stranske/Demo",
            "session_date": "2026-12-28",
            "counts": {"claims": 2, "confirmed": 2, "already_known": 0, "new": 2},
            "issues": [],
        },
    )
    write(
        out_dir / "product-sessions.json",
        {
            "schema": pus.STATE_SCHEMA,
            "attempts": [
                {
                    "id": "a1",
                    "repo": "stranske/Demo",
                    "date": "2026-12-28",
                    "started_at": "2026-12-28T01:00:00+00:00",
                    "ended_at": "2026-12-28T01:10:00+00:00",
                    "commit": "abc",
                    "result": "finished",
                    "reason": None,
                    "queue_file": str(qfile),
                }
            ],
        },
    )
    target = notify.write_desktop_reminder(
        queue_summary={"total": 0, "by_repo": {}, "skipped_count": 0, "issue_titles": []},
        backlog={},
        docs_drift={},
        scorecard={},
        packet_path=out_dir / "human-decision-packet.md",
        queue_path=queue_path,
        output_dir=out_dir,
        workflows_steward_root=steward,
    )
    expected_last_line = pus.format_report(
        pus.build_report(
            cfg,
            pus.queues_from_state(pus.load_state(out_dir / "product-sessions.json")),
            {},
            state=pus.load_state(out_dir / "product-sessions.json"),
        )
    ).splitlines()[-1]
    assert expected_last_line in target.read_text(encoding="utf-8")


def test_due_order_fewest_attempts_pre_decided_ignored_and_first_session_counts(
    tmp_path: Path,
) -> None:
    import datetime as dt

    cfg = {
        "enabled": True,
        "interval_days": 28,
        "max_products_per_run": 3,
        "stop_rule": {
            "decided": "2026-12-24",
            "products": ["stranske/Alpha", "stranske/Beta", "stranske/Gamma"],
            "min_new_confirmed_faults": 4,
        },
        "products": [
            {"repo": "stranske/Alpha", "last_session": None, "pinned_commit": None},
            {"repo": "stranske/Beta", "last_session": None, "pinned_commit": None},
            {"repo": "stranske/Gamma", "last_session": None, "pinned_commit": None},
        ],
    }
    q_first = write(
        tmp_path / "gamma-1.json",
        {
            "repo": "stranske/Gamma",
            "session_date": "2026-12-25",
            "counts": {"claims": 1, "confirmed": 1, "already_known": 0, "new": 1},
            "issues": [],
        },
    )
    q_second = write(
        tmp_path / "gamma-2.json",
        {
            "repo": "stranske/Gamma",
            "session_date": "2027-02-01",
            "counts": {"claims": 5, "confirmed": 5, "already_known": 0, "new": 5},
            "issues": [],
        },
    )
    state = {
        "schema": pus.STATE_SCHEMA,
        "attempts": [
            # Pre-decided failures for Beta must not count toward attempts or "not measured".
            {
                "id": "pre-1",
                "repo": "stranske/Beta",
                "date": "2026-12-20",
                "started_at": "2026-12-20T01:00:00+00:00",
                "ended_at": "2026-12-20T01:05:00+00:00",
                "commit": "old",
                "result": "failed",
                "reason": "environment",
                "queue_file": None,
            },
            {
                "id": "pre-2",
                "repo": "stranske/Beta",
                "date": "2026-12-21",
                "started_at": "2026-12-21T01:00:00+00:00",
                "ended_at": "2026-12-21T01:05:00+00:00",
                "commit": "old",
                "result": "failed",
                "reason": "environment",
                "queue_file": None,
            },
            {
                "id": "pre-3",
                "repo": "stranske/Beta",
                "date": "2026-12-22",
                "started_at": "2026-12-22T01:00:00+00:00",
                "ended_at": "2026-12-22T01:05:00+00:00",
                "commit": "old",
                "result": "failed",
                "reason": "environment",
                "queue_file": None,
            },
            # One post-decided failure for Alpha puts Beta (0 post-decided attempts) ahead of Alpha.
            {
                "id": "a-fail",
                "repo": "stranske/Alpha",
                "date": "2026-12-25",
                "started_at": "2026-12-25T01:00:00+00:00",
                "ended_at": "2026-12-25T01:05:00+00:00",
                "commit": "a1",
                "result": "failed",
                "reason": "agent",
                "queue_file": None,
            },
            # Two finished sessions for Gamma after decided: stop rule counts only the first (1 new).
            {
                "id": "g-1",
                "repo": "stranske/Gamma",
                "date": "2026-12-25",
                "started_at": "2026-12-25T01:00:00+00:00",
                "ended_at": "2026-12-25T01:10:00+00:00",
                "commit": "g1",
                "result": "finished",
                "reason": None,
                "queue_file": str(q_first),
            },
            {
                "id": "g-2",
                "repo": "stranske/Gamma",
                "date": "2027-02-01",
                "started_at": "2027-02-01T01:00:00+00:00",
                "ended_at": "2027-02-01T01:10:00+00:00",
                "commit": "g2",
                "result": "finished",
                "reason": None,
                "queue_file": str(q_second),
            },
        ],
    }

    due = pus.due_products(cfg, dt.date(2026, 12, 28), state)
    assert [row["repo"] for row in due] == ["stranske/Beta", "stranske/Alpha"]

    report = pus.build_report(cfg, pus.queues_from_state(state), {}, state=state)
    assert report["stop_rule"]["new"] == 1
    assert report["stop_rule"]["not_measured"] == {}


def test_parallel_run_records_start_and_end_and_rejects_same_agent_family(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import datetime as dt
    import re

    repo_a = tmp_path / "upstream-a"
    repo_b = tmp_path / "upstream-b"
    commit_a = _init_local_repo(repo_a)
    commit_b = _init_local_repo(repo_b)

    cfg_path = write(
        tmp_path / "cfg.json",
        {
            "schema": "product-user-sessions/v1",
            "enabled": True,
            "interval_days": 28,
            "max_products_per_run": 3,
            "stop_rule": {
                "decided": "2026-12-24",
                "products": ["stranske/ProdA", "stranske/ProdB"],
                "min_new_confirmed_faults": 4,
            },
            "products": [
                {
                    "repo": "stranske/ProdA",
                    "last_session": None,
                    "pinned_commit": None,
                    "repo_url": str(repo_a),
                },
                {
                    "repo": "stranske/ProdB",
                    "last_session": None,
                    "pinned_commit": None,
                    "repo_url": str(repo_b),
                },
            ],
        },
    )
    output_dir = tmp_path / "out"

    with pytest.raises(ValueError, match="different agent families"):
        pus.run_sessions(
            config_path=cfg_path,
            output_dir=output_dir,
            agents=("codex", "pilot-codex"),
        )

    saw_running_on_disk = False

    def fake_invoke(agent_label, prompt, **kwargs):
        nonlocal saw_running_on_disk
        # Verify start record is already persisted before the agent finishes.
        current = pus.load_state(output_dir / "product-sessions.json")
        if any(a["result"] == "running" for a in current["attempts"]):
            saw_running_on_disk = True
        assert kwargs.get("wait_for_capacity") is False
        assert kwargs.get("progress_files")
        out_path = Path(re.search(r"Write `([^`]+)`:", prompt).group(1))
        commit = re.search(r"at `([0-9a-f]{7,40})`", prompt).group(1)
        repo_name = re.search(r"owner of ([^\s]+) using", prompt).group(1)
        out_path.write_text(
            json.dumps(
                {
                    "schema": pus.SESSION_SCHEMA,
                    "repo": repo_name,
                    "commit": commit,
                    "date": "2026-12-28",
                    "scenarios_run": 2,
                    "claims": [],
                }
            ),
            encoding="utf-8",
        )
        return True, str(kwargs["log_file"])

    monkeypatch.setattr(pus, "invoke_agent", fake_invoke)
    rc, results = pus.run_sessions(
        config_path=cfg_path,
        output_dir=output_dir,
        today=dt.date(2026, 12, 28),
        issues_path=write(tmp_path / "issues.json", []),
    )

    assert rc == 0
    assert saw_running_on_disk
    assert len(results) == 2
    state = pus.load_state(output_dir / "product-sessions.json")
    assert len(state["attempts"]) == 2
    by_repo = {a["repo"]: a for a in state["attempts"]}
    assert by_repo["stranske/ProdA"]["commit"] == commit_a
    assert by_repo["stranske/ProdB"]["commit"] == commit_b
    assert all(
        a["result"] == "finished" and Path(a["queue_file"]).is_file() for a in by_repo.values()
    )


def test_coordinator_runs_sessions_even_when_review_fails_and_preserves_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import repo_review_coordinator as coordinator

    called: list[str] = []
    monkeypatch.setattr(coordinator, "run", lambda _args: 1)
    monkeypatch.setattr(
        coordinator,
        "run_product_user_sessions",
        lambda _args: called.append("ran") or None,
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "repo_review_coordinator.py",
            "--output-dir",
            str(tmp_path / "out"),
            "--registry",
            str(tmp_path / "reg.json"),
        ],
    )
    assert coordinator.main() == 1
    assert called == ["ran"]


def test_stop_rule_pending_while_attempts_stuck_running() -> None:
    repo = "stranske/Demo-Product"
    cfg = {
        "stop_rule": {
            "decided": "2026-12-24",
            "products": [repo],
            "min_new_confirmed_faults": 4,
        },
    }
    state = {
        "attempts": [
            {
                "repo": repo,
                "date": f"2026-12-2{4 + idx}",
                "started_at": f"2026-12-2{4 + idx}T01:00:00+00:00",
                "result": "running",
            }
            for idx in range(1, 4)
        ],
    }
    stop_eval = pus.evaluate_stop_rule(cfg, state)
    assert stop_eval["verdict"] == pus.STOP_RULE_PENDING_VERDICT
    assert repo not in stop_eval["not_measured"]


def test_stop_rule_counts_interrupted_failures_as_not_measured() -> None:
    repo = "stranske/Demo-Product"
    cfg = {
        "stop_rule": {
            "decided": "2026-12-24",
            "products": [repo],
            "min_new_confirmed_faults": 4,
        },
    }
    state = {
        "attempts": [
            {
                "repo": repo,
                "date": f"2026-12-2{4 + idx}",
                "started_at": f"2026-12-2{4 + idx}T01:00:00+00:00",
                "ended_at": f"2026-12-2{4 + idx}T02:00:00+00:00",
                "result": "failed",
                "reason": "interrupted",
            }
            for idx in range(1, 4)
        ],
    }
    stop_eval = pus.evaluate_stop_rule(cfg, state)
    assert stop_eval["verdict"] == pus.STOP_RULE_FAIL_VERDICT
    assert stop_eval["not_measured"] == {repo: "interrupted"}


def test_interrupted_attempt_counts_as_failed_at_next_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    import datetime as dt

    repo = "stranske/Demo-Product"
    cfg = {
        "schema": "product-user-sessions/v1",
        "enabled": True,
        "interval_days": 28,
        "max_products_per_run": 3,
        "stop_rule": {
            "decided": "2026-12-24",
            "products": [repo],
            "min_new_confirmed_faults": 4,
        },
        "products": [
            {
                "repo": repo,
                "last_session": None,
                "pinned_commit": None,
            }
        ],
    }
    output_dir = tmp_path / "output"
    output_dir.mkdir(parents=True)
    cfg_path = write(tmp_path / "cfg.json", cfg)
    issues_path = write(tmp_path / "issues.json", {})
    state_path = write(
        output_dir / "product-sessions.json",
        {
            "schema": pus.STATE_SCHEMA,
            "attempts": [
                {
                    "id": f"leftover-{idx}",
                    "repo": repo,
                    "date": f"2026-12-2{4 + idx}",
                    "started_at": f"2026-12-2{4 + idx}T01:00:00+00:00",
                    "ended_at": None,
                    "commit": "abc123",
                    "result": "running",
                    "reason": None,
                    "queue_file": None,
                }
                for idx in range(1, 4)
            ],
        },
    )

    monkeypatch.setattr(
        pus,
        "invoke_agent",
        lambda *_args, **_kwargs: pytest.fail(
            "product with three interrupted attempts must not be chosen to run again"
        ),
    )

    rc = pus.main(
        [
            "run",
            "--config",
            str(cfg_path),
            "--output-dir",
            str(output_dir),
            "--today",
            "2026-12-28",
        ]
    )
    capsys.readouterr()

    assert rc == 0
    state = pus.load_state(state_path)
    assert len(state["attempts"]) == 3
    for attempt in state["attempts"]:
        assert attempt["result"] == "failed"
        assert attempt["reason"] == "interrupted"
        assert attempt["ended_at"]
    assert pus.due_products(cfg, dt.date(2026, 12, 28), state) == []

    rc_report = pus.main(
        [
            "report",
            "--config",
            str(cfg_path),
            "--state",
            str(state_path),
            "--issues",
            str(issues_path),
        ]
    )
    report_out = capsys.readouterr().out
    assert rc_report == 0
    assert f"{repo}: not measured (interrupted)" in report_out
    assert f"not measured: {repo} (interrupted)" in report_out.splitlines()[-1]


def test_deliberate_break_skipping_mark_running_interrupted_fails_regression(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Acceptance for #6536: leaving ``running`` attempts must fail the interrupted regression."""

    def noop_mark_running_interrupted(self: pus.SessionStateStore) -> dict[str, object]:
        return self.state

    with monkeypatch.context() as patched:
        patched.setattr(
            pus.SessionStateStore,
            "mark_running_interrupted",
            noop_mark_running_interrupted,
        )
        with pytest.raises(AssertionError):
            test_interrupted_attempt_counts_as_failed_at_next_run(tmp_path, patched, capsys)


def test_coordinator_time_limit_ends_the_agents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import contextlib
    import os
    import signal
    import sys
    import time

    from scripts import repo_review_coordinator as coordinator

    repo = "stranske/Demo-Product"
    local_repo = tmp_path / "upstream-demo"
    _init_local_repo(local_repo)
    _steward, registry_path, output_dir = _setup_steward_fixture(tmp_path, repo, local_repo)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    pid_file = tmp_path / "sleeping-agent.pids"
    python_exe = sys.executable

    # Stand-in codex binary started through the real invoke_agent -> invoke_codex ->
    # run_with_heartbeat path. Spawns a child in the same process group and sleeps
    # longer than the coordinator time limit + grace period.
    codex_script = bin_dir / "codex"
    codex_script.write_text(
        f"""#!{python_exe}
import os, subprocess, sys, time

args = sys.argv[1:]
if "--version" in args:
    print("codex-cli 0.177.1")
    raise SystemExit(0)
if "exec" in args and "--help" in args:
    print("usage: codex exec --full-auto")
    raise SystemExit(0)

_prompt = sys.stdin.read()
child = subprocess.Popen([{python_exe!r}, "-c", "import time; time.sleep(60)"])
with open({str(pid_file)!r}, "w", encoding="utf-8") as fh:
    fh.write(f"{{os.getpid()}}\\n{{child.pid}}\\n")
    fh.flush()
time.sleep(60)
""",
        encoding="utf-8",
    )
    os.chmod(codex_script, 0o755)

    claude_script = bin_dir / "claude"
    claude_script.write_text(f"#!{python_exe}\nraise SystemExit(0)\n", encoding="utf-8")
    os.chmod(claude_script, 0o755)

    gh_script = bin_dir / "gh"
    gh_script.write_text(f'#!{python_exe}\nprint("[]")\n', encoding="utf-8")
    os.chmod(gh_script, 0o755)

    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ.get('PATH', '')}")
    monkeypatch.setenv("CLAUDE_CODE_EXECPATH", str(claude_script))
    monkeypatch.setattr(coordinator, "run", lambda _args: 0)
    monkeypatch.setattr(coordinator, "PRODUCT_USER_SESSIONS_TIMEOUT_SECONDS", 4)
    monkeypatch.setattr(coordinator, "PRODUCT_USER_SESSIONS_TERM_GRACE_SECONDS", 5)
    monkeypatch.setattr(
        "sys.argv",
        [
            "repo_review_coordinator.py",
            "--output-dir",
            str(output_dir),
            "--registry",
            str(registry_path),
        ],
    )

    def _pid_alive(pid: int) -> bool:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False

    try:
        rc = coordinator.main()
        assert rc == 0
        assert pid_file.is_file(), "stand-in agent did not start before time limit"
        pids = [int(line) for line in pid_file.read_text(encoding="utf-8").splitlines() if line]
        assert len(pids) == 2

        # Allow a tiny moment for kernel reaping of the child process group member.
        deadline = time.monotonic() + 0.5
        while any(_pid_alive(pid) for pid in pids) and time.monotonic() < deadline:
            time.sleep(0.05)
        for pid in pids:
            assert not _pid_alive(pid), f"stand-in agent process {pid} is still alive"

        state_path = output_dir / "product-sessions.json"
        assert state_path.is_file()
        state = json.loads(state_path.read_text(encoding="utf-8"))
        assert len(state["attempts"]) == 1
        attempt = state["attempts"][0]
        assert attempt["repo"] == repo
        assert attempt["result"] == "failed"
        assert attempt["ended_at"]
        assert attempt["queue_file"] is None
    finally:
        if pid_file.is_file():
            for line in pid_file.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                with contextlib.suppress(ProcessLookupError):
                    os.kill(int(line), signal.SIGKILL)


def test_wrong_commit_from_the_agent_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import datetime as dt
    import re

    repo = "stranske/Demo-Product"
    local_repo = tmp_path / "upstream-demo"
    head_commit = _init_local_repo(local_repo)
    wrong_commit = "deadbeef" * 5
    assert wrong_commit != head_commit
    steward, registry_path, output_dir = _setup_steward_fixture(tmp_path, repo, local_repo)
    cfg_path = steward / "config" / "product_user_sessions.json"

    calls: list[str] = []

    def fake_invoke(agent_label, prompt, **kwargs):
        calls.append(agent_label)
        out_path = Path(re.search(r"Write `([^`]+)`:", prompt).group(1))
        out_path.write_text(
            json.dumps(
                {
                    "schema": pus.SESSION_SCHEMA,
                    "repo": repo,
                    "commit": wrong_commit,
                    "date": "2026-12-28",
                    "scenarios_run": 3,
                    "claims": [
                        {
                            "id": "C1",
                            "title": "Demo app prints 0 instead of 42",
                            "scenario": "Run app.py",
                            "expected": "42",
                            "command": "python app.py",
                            "raw_output": "0",
                            "location": "app.py:1",
                            "documented_at": "README.md:3",
                            "verdict": "wrong",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        return True, str(kwargs["log_file"])

    monkeypatch.setattr(pus, "invoke_agent", fake_invoke)

    rc, results = pus.run_sessions(
        config_path=cfg_path,
        output_dir=output_dir,
        today=dt.date(2026, 12, 28),
        registry_path=registry_path,
        issues_path=write(tmp_path / "issues.json", []),
    )

    assert rc == 1
    assert calls == ["codex"]
    assert len(results) == 1
    assert results[0]["result"] == "failed"
    assert results[0]["reason"] == "check"
    assert wrong_commit in results[0]["detail"]
    assert head_commit in results[0]["detail"]
    assert results[0]["queue_file"] is None
    assert list(output_dir.rglob("queue.json")) == []

    state = pus.load_state(output_dir / "product-sessions.json")
    assert len(state["attempts"]) == 1
    attempt = state["attempts"][0]
    assert attempt["result"] == "failed"
    assert attempt["reason"] == "check"
    assert wrong_commit in attempt["detail"]
    assert head_commit in attempt["detail"]
    assert attempt["queue_file"] is None


@pytest.mark.parametrize(
    ("kind", "cli_args", "include_repo_after_foreign"),
    [
        ("namespace", ["--help"], False),
        ("namespace", ["next", "--today", "2026-12-24"], False),
        ("package", ["next", "--today", "2026-12-24"], False),
        ("package", ["next", "--today", "2026-12-24"], True),
    ],
)
def test_direct_cli_ignores_foreign_scripts_package_on_pythonpath(
    tmp_path: Path,
    kind: str,
    cli_args: list[str],
    include_repo_after_foreign: bool,
) -> None:
    """#6633: a ``scripts/`` dir on PYTHONPATH must not shadow this repo's scripts."""
    import os
    import subprocess
    import sys

    foreign = tmp_path / "foreign"
    (foreign / "scripts").mkdir(parents=True)
    if kind == "package":
        (foreign / "scripts" / "__init__.py").write_text("", encoding="utf-8")

    repo_root = Path(__file__).resolve().parents[2]
    script = repo_root / "scripts" / "product_user_session.py"
    pythonpath = f"{foreign}{os.pathsep}{repo_root}" if include_repo_after_foreign else str(foreign)
    env = {**os.environ, "PYTHONPATH": pythonpath}
    cwd = tmp_path if cli_args == ["--help"] else repo_root
    result = subprocess.run(
        [sys.executable, str(script), *cli_args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert "ImportError" not in result.stderr
    assert result.returncode == 0, result.stderr
    if cli_args[0] == "next":
        assert "products due" in result.stdout
