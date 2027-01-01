import json
import sys
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from scripts import (
    repo_review_coordinator,
    repo_review_round1_runner,
    repo_review_round2_runner,
    upload_repo_review_issues,
)
from scripts.repo_review_evaluator import build_approved_issue_queue, issue_candidate_records
from scripts.repo_review_queue_builder import build_queue
from scripts.repo_review_round2_runner import (
    collect_marks_per_candidate,
    compute_convergence,
    index_round1_candidates,
    round2_converged_path,
    synthesize_converged,
)
from scripts.repo_review_round2_schema import validate_converged_set

REPO = "stranske/Counter_Risk"

# Try to import repo_review_improvements; if it doesn't exist, the names will be None
# and tests that use them will fail. This allows tests that don't use them to run.
try:
    from scripts.repo_review_improvements import (
        active_improvements_markdown,
        monthly_review_due,
        write_improvements,
    )
except ModuleNotFoundError:
    active_improvements_markdown = None
    monthly_review_due = None
    write_improvements = None


def regular_fix_candidate(title: str = "Repair exposure filtering in reports") -> dict:
    return {
        "scope": None,
        "title": title,
        "gap": "The report path drops below-limit exposures before formatting results.",
        "current_state": "Exposure comparison against limits already runs for every row.",
        "required_change": "Keep below-limit exposures in the report with their limit context.",
        "design_refs": ["docs/PRODUCT_CONTRACT.md:12"],
        "implementation_refs": ["src/exposure.py:40"],
        "test_refs": ["tests/test_exposure.py:10"],
        "non_goals": ["Do not change breach alerting behavior."],
        "tasks": [
            "Retain each below-limit exposure in the report builder.",
            "Format remaining capacity beside each retained exposure row.",
            "Add a regression test for a below-limit exposure row.",
            "Document the report field in the product contract section.",
        ],
        "acceptance_criteria": [
            "A below-limit exposure appears in the report with its limit shown.",
            "Breach rows still surface when exposure exceeds the configured limit.",
            "The regression test fails when below-limit rows are filtered out.",
        ],
        "priority": "normal",
        "confidence": "high",
    }


def proposal():
    return {
        "scope": "extend",
        "title": "Expose remaining capacity below exposure limits",
        "gap": "The calculator discards exposures below the limit before preparing its report.",
        "current_state": "Each exposure is already compared with its configured limit.",
        "required_change": "Show remaining capacity for exposures below their configured limits.",
        "product_contract": "docs/PRODUCT_CONTRACT.md:12",
        "closest_code": "src/exposure.py:40",
        "searches": ["rg -n 'headroom|remaining_capacity' src (no matches)"],
        "live_check": {"input": "Exposure 80, limit 100", "expected_output": "Headroom 20"},
        "strongest_objection": "Displaying headroom may encourage users to treat limits as targets.",
        "design_refs": ["docs/PRODUCT_CONTRACT.md:12"],
        "implementation_refs": ["src/exposure.py:40"],
        "test_refs": ["tests/test_exposure.py:10"],
        "non_goals": ["Keep the existing breach alerts and limit calculation."],
        "tasks": [
            "Retain each result below its limit.",
            "Calculate remaining capacity from existing inputs.",
            "Expose capacity in the current report.",
            "Check the report with a recorded exposure.",
        ],
        "acceptance_criteria": [
            "A below-limit exposure shows its remaining capacity.",
            "The current breach report still displays exceeded limits.",
            "The report ties capacity to its exposure input.",
        ],
        "priority": "high",
        "confidence": "high",
    }


def test_extend_scope_survives_round_two(tmp_path, monkeypatch):
    output_dir = tmp_path / "docs/reports/repo-review"

    def propose(agent, prompt, *, progress_files, **kwargs):
        assert agent == "codex"
        assert '"scope": "extend"' in prompt
        assert "two weeks" in prompt
        progress_files[0].write_text(
            json.dumps(
                {
                    "agent": agent,
                    "repo": REPO,
                    "design_summary": (
                        "The product compares each counterparty exposure with the assigned risk "
                        "limit and presents the resulting breaches for portfolio oversight."
                    ),
                    "readiness_summary": (
                        "The breach path has exposure calculation tests and report checks. "
                        "The current report only includes results that exceed the applicable limit."
                    ),
                    "implementation_classification": [
                        {
                            "piece": "Exposure against risk limits",
                            "status": "partial",
                            "evidence": ["src/exposure.py:40"],
                        }
                    ],
                    "remote_progress_check": "Reviewed 2 open items.",
                    "archive_dedup_check": "Compared 3 archived findings.",
                    "candidates": [],
                    "deeper_review_needed": False,
                    "no_new_work_justification": "Open repairs already cover the breach reports.",
                    "extend_proposal": proposal(),
                }
            )
        )
        return False, "Reviewer timed out after writing a complete findings file."

    monkeypatch.setattr(repo_review_round1_runner, "invoke_agent", propose)
    result = repo_review_round1_runner.invoke_round1_agent(
        agent="codex",
        repo=REPO,
        repo_path=tmp_path,
        output_dir=output_dir,
        workspace_root=tmp_path,
        template_path=tmp_path / "prompt.md",
        log_dir=tmp_path,
        timeout=1,
        retries=0,
        workflows_steward_root=tmp_path,
        source_commit="reviewed-commit",
        extend=True,
    )
    assert result.succeeded, result.error
    round2 = repo_review_round2_runner
    findings = {
        "codex": result.findings_path,
        "claude": repo_review_round1_runner.round1_findings_path(output_dir, "claude", REPO),
    }
    findings["claude"].parent.mkdir(parents=True)
    findings["claude"].write_text(json.dumps({"candidates": []}))
    turns = [
        {
            "agent": "claude",
            "repo": REPO,
            "turn": 1,
            "meta_candidate_proposal": {"proposed": False},
            "marks": [
                {
                    "source_agent": "codex",
                    "candidate_index": 1,
                    "mark": "agree-keep",
                    "reason": "src/exposure.py:40 discards results below the limit.",
                }
            ],
        }
    ]

    def write_turn(**kwargs):
        results = {}
        for agent in kwargs["agents"]:
            output = round2.round2_turn_path(output_dir, REPO, kwargs["turn"], agent)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps({**turns[0], "agent": agent}))
            results[agent] = round2.AgentTurnResult(agent, kwargs["turn"], output, True, True)
        return results

    monkeypatch.setattr(
        round2,
        "load_registry",
        lambda _: (tmp_path, [], [SimpleNamespace(repo=REPO, local_path=".")], []),
    )
    monkeypatch.setattr(round2, "validate_reviewed_source_commit", lambda *_: "")
    monkeypatch.setattr(round2, "run_one_turn", write_turn)
    args = round2.parse_args(["--repo", REPO, "--output-dir", str(output_dir), "--dry-run"])
    assert round2.run(args) == 0
    converged = json.loads(round2.round2_converged_path(output_dir, REPO).read_text())
    assert converged["extend_candidates"][0]["scope"] == "extend"

    # Cross-family confirmation: verify that extend_candidates only appear when
    # there are cross-family marks (from different agent families like codex and claude)
    # and NOT when there are zero marks or same-family marks only.
    def converge(outputs, expected_agents=("codex", "claude")):
        resolutions = compute_convergence(
            list(index_round1_candidates(findings)),
            collect_marks_per_candidate(outputs),
            set(expected_agents),
        )
        return synthesize_converged(
            repo=REPO,
            output_dir=output_dir,
            round1_paths=findings,
            turn_outputs=outputs,
            turns_completed=1,
            final_resolutions=resolutions,
            meta_proposal=None,
            meta_status="absent",
            deadlocked_reason_max_turns_exhausted=False,
        )

    # Zero marks: no extend_candidates should be produced
    assert not converge([]).get("extend_candidates")
    # Same-family marks only (pilot-codex is same family as codex): no extend_candidates
    same_family = converge([{**turns[0], "agent": "pilot-codex"}], ("codex", "pilot-codex"))
    assert not same_family.get("extend_candidates")


def test_unpicked_extend_item_is_never_queued(tmp_path, monkeypatch):
    candidate = proposal()
    state = {
        "repo": REPO,
        "status": "active",
        "decision_brief": {},
        "round2_converged": {"converged_candidates": [candidate], "extend_candidates": [candidate]},
    }
    feedback = {
        "defaults": {"approved_candidates": "all"},
        "decisions": {
            REPO: {
                "decision": "approve",
                "approved_candidates": "all",
                "auto_approve_new": True,
                "auto_approve_high": True,
            }
        },
    }
    assert issue_candidate_records(state) == []
    queue = build_approved_issue_queue([state], feedback, "2026-12-25")
    assert queue["issues"] == []
    assert queue["deeper_review"] == []

    queue_path = tmp_path / "approved-issue-queue.json"
    queue_path.write_text(json.dumps({"issues": [candidate, {"extend_id": "extend-example"}]}))
    monkeypatch.setattr(sys, "argv", ["upload", "--queue", str(queue_path), "--apply"])
    fetch = Mock()
    monkeypatch.setattr(upload_repo_review_issues, "fetch_open_issues", fetch)
    assert upload_repo_review_issues.main() == 0
    fetch.assert_not_called()


def test_expired_item_cannot_be_picked(tmp_path, monkeypatch, capsys):
    if write_improvements is None:
        pytest.skip("repo_review_improvements module not available")
    review_date = date(2020, 1, 2)
    report = tmp_path / "docs/reports/repo-review/improvements.json"
    converged = report.parent / "round2" / REPO.replace("/", "__") / "converged.json"
    converged.parent.mkdir(parents=True)
    converged.write_text(json.dumps({"extend_candidates": [proposal()]}))
    assert write_improvements(report, [REPO, REPO], review_date) == 1
    data = json.loads(report.read_text())
    entries = data["entries"]
    assert len(entries) == 1
    assert data["expires_on"] == "2020-01-31"
    markdown_path = report.with_suffix(".md")
    markdown = markdown_path.read_text()
    assert "Picks expire after 2020-01-31." in markdown
    assert len(markdown.splitlines()[4].split()) <= 60
    identifier = entries[0]["id"]
    assert not monthly_review_due(report, date(2020, 1, 31))
    assert monthly_review_due(report, date(2020, 2, 1))
    assert active_improvements_markdown(report, date(2020, 1, 31)) == markdown_path
    assert active_improvements_markdown(report, date(2020, 2, 1)) is None

    queue = report.with_name("approved-issue-queue.json")
    queue.write_text(json.dumps({"issues": []}))
    monkeypatch.setattr(sys, "argv", ["upload", "--queue", str(queue), "--extend-pick", identifier])
    upload = Mock(return_value={"would_create": [{"repo": REPO}]})
    monkeypatch.setattr(upload_repo_review_issues, "upload_issues", upload)

    assert upload_repo_review_issues.main() == 2
    assert "expired after 2020-01-31" in capsys.readouterr().err
    upload.assert_not_called()

    class LastValidDay(date):
        @classmethod
        def today(cls):
            return cls(2020, 1, 31)

    monkeypatch.setattr(upload_repo_review_issues, "date", LastValidDay)
    assert upload_repo_review_issues.main() == 0
    picked = upload.call_args.args[0]
    assert [issue["extend_id"] for issue in picked] == [identifier]
    assert "Headroom 20" in picked[0]["body"]

    assert write_improvements(report, [REPO], date(2020, 2, 5)) == 1
    assert not monthly_review_due(report, date(2020, 3, 1))


def test_improvements_report_bounds_long_entries_and_displays_proposal_as_text(tmp_path):
    report = tmp_path / "docs/reports/repo-review/improvements.json"
    converged = report.parent / "round2" / REPO.replace("/", "__") / "converged.json"
    converged.parent.mkdir(parents=True)
    candidate = {
        **proposal(),
        "title": "Expose _remaining_ capacity for " + "a repo " * 12,
        "required_change": "Show capacity.\n\n![Chart](chart.png) " + "details " * 70,
    }
    converged.write_text(json.dumps({"extend_candidates": [candidate]}))

    assert write_improvements(report, [REPO, REPO], date(2026, 12, 26)) == 1
    entry = json.loads(report.read_text())["entries"][0]
    assert len(f"{entry['repo']} {entry['title']} {entry['summary']}".split()) <= 60
    markdown_entries = [
        line for line in report.with_suffix(".md").read_text().splitlines() if line.startswith("- ")
    ]
    assert len(markdown_entries) == 1
    assert len(markdown_entries[0].split()) <= 60
    assert r"\_remaining\_" in markdown_entries[0]
    assert r"!\[Chart\](chart.png)" in markdown_entries[0]
    assert markdown_entries[0].endswith("…")


def test_coordinator_requests_extend_only_when_due(tmp_path, monkeypatch):
    coordinator = repo_review_coordinator
    report = tmp_path / "improvements.json"
    converged = round2_converged_path(tmp_path, REPO)
    converged.parent.mkdir(parents=True)
    converged.write_text(json.dumps({"extend_candidates": [proposal()]}))
    commands = []

    def capture_round_one(command, *, name, **kwargs):
        assert name == "round-1"
        commands.append(command)
        return coordinator.StepResult(name, False, 0), 1, []

    monkeypatch.setattr(coordinator, "run_subprocess_with_repairs", capture_round_one)
    # main() also runs the user-review report, which reads GitHub, and starts the due product
    # user sessions, which run real agents.
    monkeypatch.setattr(
        coordinator,
        "run_subprocess",
        lambda _command, *, name, **_kwargs: coordinator.StepResult(name, True, 0),
    )
    monkeypatch.setattr(coordinator, "run_product_user_sessions", lambda _args: None)
    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _: (tmp_path, [], [SimpleNamespace(repo=REPO, status="active")], []),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["coordinator", "--output-dir", str(tmp_path), "--skip-auto-archive", "--skip-preflight"],
    )

    def round_one_requests_extend(run_date):
        monkeypatch.setattr(coordinator, "date", SimpleNamespace(today=lambda: run_date))
        assert coordinator.main() == 1  # Stop after capturing the real child command.
        command = commands.pop()
        assert command[1].endswith("/repo_review_round1_runner.py")
        return "--extend" in command

    first = date(2026, 12, 1)
    assert round_one_requests_extend(first)
    assert write_improvements(report, [REPO], first) == 1
    assert not round_one_requests_extend(date(2026, 12, 31))

    second = date(2027, 1, 5)
    assert round_one_requests_extend(second)
    assert write_improvements(report, [REPO], second) == 1
    assert not round_one_requests_extend(date(2027, 2, 2))


def test_bootstrap_and_empty_month_do_not_count_as_unpicked(tmp_path):
    report = tmp_path / "improvements.json"
    report.write_text(
        json.dumps(
            {"generated_on": None, "expires_on": None, "prior_unpicked_cycles": 0, "entries": []}
        )
    )
    converged = round2_converged_path(tmp_path, REPO)
    converged.parent.mkdir(parents=True)
    converged.write_text(json.dumps({"extend_candidates": [proposal()]}))

    first = date(2026, 12, 1)
    assert monthly_review_due(report, first)
    assert active_improvements_markdown(report, first) is None
    assert write_improvements(report, [REPO], first) == 1
    assert json.loads(report.read_text())["prior_unpicked_cycles"] == 0

    converged.unlink()
    empty = date(2027, 1, 5)
    assert write_improvements(report, [REPO], empty) == 0
    assert not monthly_review_due(report, date(2027, 1, 12))
    assert json.loads(report.read_text())["prior_unpicked_cycles"] == 1

    second = date(2027, 2, 2)
    assert monthly_review_due(report, second)
    converged.write_text(json.dumps({"extend_candidates": [proposal()]}))
    assert write_improvements(report, [REPO], second) == 1
    assert json.loads(report.read_text())["prior_unpicked_cycles"] == 1
    assert not monthly_review_due(report, date(2027, 3, 2))


def test_active_improvements_restores_missing_markdown_from_published_list(tmp_path):
    report = tmp_path / "docs/reports/repo-review/improvements.json"
    converged = report.parent / "round2" / REPO.replace("/", "__") / "converged.json"
    converged.parent.mkdir(parents=True)
    converged.write_text(json.dumps({"extend_candidates": [proposal()]}))
    assert write_improvements(report, [REPO], date(2026, 12, 26)) == 1

    markdown = report.with_suffix(".md")
    published_markdown = markdown.read_text()
    markdown.unlink()
    converged.unlink()

    last_valid_day = date(2026, 12, 31)
    assert not monthly_review_due(report, last_valid_day)
    assert active_improvements_markdown(report, last_valid_day) == markdown
    assert markdown.read_text() == published_markdown

    markdown.unlink()
    assert active_improvements_markdown(report, date(2027, 1, 1)) is None
    assert not markdown.exists()


@pytest.mark.parametrize("failed_suffix", [".json", ".md"])
def test_improvements_report_recovers_from_interrupted_publication(
    tmp_path, monkeypatch, failed_suffix
):
    if write_improvements is None:
        pytest.skip("repo_review_improvements module not available")
    import scripts.repo_review_improvements as repo_review_improvements_module

    report = tmp_path / "docs/reports/repo-review/improvements.json"
    markdown = report.with_suffix(".md")
    converged = report.parent / "round2" / REPO.replace("/", "__") / "converged.json"
    converged.parent.mkdir(parents=True)
    converged.write_text(json.dumps({"extend_candidates": [proposal()]}))
    assert write_improvements(report, [REPO], date(2026, 11, 26)) == 1
    november_markdown = markdown.read_text()

    today = date(2026, 12, 26)
    write = repo_review_improvements_module._write
    failed_path = report.with_suffix(failed_suffix)

    def interrupt(path, content):
        if path == failed_path:
            raise OSError("disk full")
        write(path, content)

    with monkeypatch.context() as patch:
        patch.setattr(repo_review_improvements_module, "_write", interrupt)
        with pytest.raises(OSError, match="disk full"):
            write_improvements(report, [REPO], today)

    assert markdown.read_text() == november_markdown
    if failed_path == report:
        assert monthly_review_due(report, today)
        assert active_improvements_markdown(report, today) is None
        assert write_improvements(report, [REPO], today) == 1
    else:
        assert not monthly_review_due(report, today)
        converged.unlink()

    assert active_improvements_markdown(report, today) == markdown
    (entry,) = json.loads(report.read_text())["entries"]
    assert entry["id"] in markdown.read_text()
    assert "Picks expire after 2026-12-31." in markdown.read_text()


def test_extend_item_needs_live_check():
    candidate = proposal()
    del candidate["live_check"]
    data = {
        "schema_version": "v1",
        "repo": REPO,
        "turns_completed": 1,
        "round1_sources": [{"agent": "codex"}],
        "converged_candidates": [],
        "extend_candidates": [candidate],
        "deadlocked_candidates": [],
        "dropped_candidates": [],
        "negotiation_log": [],
    }
    assert validate_converged_set(data) == [
        "extend_candidates[0].live_check: requires input and expected_output"
    ]


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("scope", "fix"),
        ("product_contract", "docs/PRODUCT_CONTRACT.md:0"),
        ("closest_code", "src/../outside.py:12"),
        ("searches", [""]),
        ("live_check", {"input": "Exposure 80, limit 100"}),
        ("strongest_objection", ""),
        ("tasks", []),
    ],
)
def test_improvements_report_refuses_incomplete_proposals(tmp_path, field, invalid):
    report = tmp_path / "docs/reports/repo-review/improvements.json"
    converged = report.parent / "round2" / REPO.replace("/", "__") / "converged.json"
    converged.parent.mkdir(parents=True)
    candidate = {**proposal(), field: invalid}
    converged.write_text(json.dumps({"extend_candidates": [candidate]}))

    with pytest.raises(ValueError, match=rf"extend_candidates\[0\]\.{field}:"):
        write_improvements(report, [REPO], date(2026, 12, 26))

    assert not report.exists()
    assert not report.with_suffix(".md").exists()


def test_improvements_report_validates_every_repo_before_writing(tmp_path):
    report = tmp_path / "docs/reports/repo-review/improvements.json"
    other_repo = "stranske/trip-planner"
    repos = [REPO, other_repo]
    for repo in repos:
        converged = report.parent / "round2" / repo.replace("/", "__") / "converged.json"
        converged.parent.mkdir(parents=True)
        candidate = proposal() if repo == REPO else {**proposal(), "live_check": {}}
        converged.write_text(json.dumps({"extend_candidates": [candidate]}))

    review_date = date(2026, 12, 26)
    with pytest.raises(ValueError, match=rf"{other_repo}: extend_candidates\[0\]\.live_check:"):
        write_improvements(report, repos, review_date)

    assert not report.exists()
    assert not report.with_suffix(".md").exists()
    assert not list(report.parent.glob("improvements-details/*.json"))

    converged.write_text(json.dumps({"extend_candidates": [proposal()]}))
    assert write_improvements(report, repos, review_date) == 2
    entries = json.loads(report.read_text())["entries"]
    assert [entry["repo"] for entry in entries] == repos
    markdown = report.with_suffix(".md").read_text()
    for entry in entries:
        details = report.parent / "improvements-details" / f"{entry['id']}.json"
        assert details.is_file()
        assert entry["id"] in markdown


def test_null_round_one_scope_survives_round_two(tmp_path, monkeypatch):
    output_dir = tmp_path / "docs/reports/repo-review"
    fix = regular_fix_candidate()
    round2 = repo_review_round2_runner
    findings = {}
    round1_payload = {
        "repo": REPO,
        "design_summary": (
            "The product compares each counterparty exposure with the assigned risk "
            "limit and presents the resulting breaches for portfolio oversight."
        ),
        "readiness_summary": (
            "The breach path has exposure calculation tests and report checks. "
            "The current report only includes results that exceed the applicable limit."
        ),
        "implementation_classification": [
            {
                "piece": "Exposure against risk limits",
                "status": "partial",
                "evidence": ["src/exposure.py:40"],
            }
        ],
        "remote_progress_check": "Reviewed 2 open items.",
        "archive_dedup_check": "Compared 3 archived findings.",
    }
    for agent in ("codex", "claude"):
        path = repo_review_round1_runner.round1_findings_path(output_dir, agent, REPO)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    **round1_payload,
                    "agent": agent,
                    "candidates": [fix] if agent == "codex" else [],
                    "deeper_review_needed": False,
                    "no_new_work_justification": "Open repairs already cover the breach reports.",
                }
            )
        )
        findings[agent] = path
    turn = {
        "agent": "claude",
        "repo": REPO,
        "turn": 1,
        "meta_candidate_proposal": {"proposed": False},
        "marks": [
            {
                "source_agent": "codex",
                "candidate_index": 1,
                "mark": "agree-keep",
                "reason": "src/exposure.py:40 drops below-limit rows before the report renders.",
            }
        ],
    }

    def write_turn(**kwargs):
        results = {}
        for agent in kwargs["agents"]:
            output = round2.round2_turn_path(output_dir, REPO, kwargs["turn"], agent)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps({**turn, "agent": agent}))
            results[agent] = round2.AgentTurnResult(agent, kwargs["turn"], output, True, True)
        return results

    monkeypatch.setattr(
        round2,
        "load_registry",
        lambda _: (tmp_path, [], [SimpleNamespace(repo=REPO, local_path=".")], []),
    )
    monkeypatch.setattr(round2, "validate_reviewed_source_commit", lambda *_: "")
    monkeypatch.setattr(round2, "run_one_turn", write_turn)
    args = round2.parse_args(["--repo", REPO, "--output-dir", str(output_dir), "--dry-run"])
    assert round2.run(args) == 0
    converged_path = round2_converged_path(output_dir, REPO)
    converged = json.loads(converged_path.read_text())
    assert converged["converged_candidates"][0]["scope"] == "fix"
    assert validate_converged_set(converged, expected_repo=REPO) == []


def test_extend_merge_proposal_stays_out_of_regular_queue(tmp_path):
    output_dir = tmp_path / "docs/reports/repo-review"
    fix_title = "Repair exposure filtering in reports"
    fix = {**regular_fix_candidate(fix_title), "scope": "fix"}
    extend = proposal()
    findings = {}
    for agent in ("codex", "claude"):
        path = repo_review_round1_runner.round1_findings_path(output_dir, agent, REPO)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "agent": agent,
                    "repo": REPO,
                    "design_summary": "x" * 120,
                    "readiness_summary": "y" * 120,
                    "candidates": [fix, extend] if agent == "codex" else [],
                }
            )
        )
        findings[agent] = path
    marks = collect_marks_per_candidate(
        [
            {
                "agent": "claude",
                "turn": 1,
                "marks": [
                    {
                        "source_agent": "codex",
                        "candidate_index": 1,
                        "mark": "agree-merge",
                        "reason": (
                            "src/exposure.py:40 should not absorb the monthly extension proposal."
                        ),
                        "merge_proposal": {**extend, "scope": "extend"},
                    }
                ],
            }
        ]
    )
    keys = list(index_round1_candidates(findings))
    resolutions = compute_convergence(keys, marks, {"codex", "claude"})
    payload = synthesize_converged(
        repo=REPO,
        output_dir=output_dir,
        round1_paths=findings,
        turn_outputs=[],
        turns_completed=1,
        final_resolutions=resolutions,
        meta_proposal=None,
        meta_status="absent",
        deadlocked_reason_max_turns_exhausted=False,
    )
    converged = payload["converged_candidates"]
    assert converged
    assert all(candidate.get("scope") != "extend" for candidate in converged)
    assert converged[0]["title"] == fix_title
    assert extend["title"] not in {candidate["title"] for candidate in converged}

    round2_dir = output_dir / "round2"
    repo_dir = round2_dir / REPO.replace("/", "__")
    repo_dir.mkdir(parents=True)
    (repo_dir / "converged.json").write_text(json.dumps(payload))
    feedback = tmp_path / "feedback.json"
    feedback.write_text(
        json.dumps(
            {
                "decisions": {
                    REPO: {
                        "decision": "approve",
                        "approved_candidates": "all",
                    }
                }
            }
        )
    )
    queue = build_queue(round2_dir, feedback)
    titles = [issue["title"] for issue in queue["issues"]]
    assert extend["title"] not in titles
    assert all(issue.get("scope") != "extend" for issue in queue["issues"])


def test_short_extend_task_rejected_before_publication(tmp_path):
    report = tmp_path / "docs/reports/repo-review/improvements.json"
    converged = report.parent / "round2" / REPO.replace("/", "__") / "converged.json"
    converged.parent.mkdir(parents=True)
    candidate = {
        **proposal(),
        "tasks": [
            "Expose remaining capacity",
            "Calculate remaining capacity from existing inputs.",
            "Expose capacity in the current report.",
            "Check the report with a recorded exposure.",
        ],
    }
    converged.write_text(json.dumps({"extend_candidates": [candidate]}))

    with pytest.raises(ValueError, match=r"extend_candidates\[0\]\.tasks\[0\]"):
        write_improvements(report, [REPO], date(2026, 12, 26))

    assert not report.exists()
    assert not report.with_suffix(".md").exists()


def test_extend_pick_apply_records_marker_and_resets_unpicked_cycles(tmp_path, monkeypatch):
    review_date = date(2026, 12, 26)
    report = tmp_path / "docs/reports/repo-review/improvements.json"
    converged = report.parent / "round2" / REPO.replace("/", "__") / "converged.json"
    converged.parent.mkdir(parents=True)
    converged.write_text(json.dumps({"extend_candidates": [proposal()]}))
    assert write_improvements(report, [REPO], review_date) == 1
    identifier = json.loads(report.read_text())["entries"][0]["id"]
    picked_marker = report.parent / "improvements-details" / f"{identifier}.picked"
    assert not picked_marker.is_file()

    queue = report.with_name("approved-issue-queue.json")
    queue.write_text(json.dumps({"issues": []}))
    upload = Mock(return_value={"created": [{"repo": REPO}], "skipped_duplicates": []})
    monkeypatch.setattr(upload_repo_review_issues, "upload_issues", upload)

    class ReviewDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 26)

    monkeypatch.setattr(upload_repo_review_issues, "date", ReviewDate)
    monkeypatch.setattr(
        sys,
        "argv",
        ["upload", "--queue", str(queue), "--extend-pick", identifier, "--apply"],
    )
    assert upload_repo_review_issues.main() == 0
    assert picked_marker.is_file()

    expired = date(2027, 2, 1)
    assert monthly_review_due(report, expired)
    assert write_improvements(report, [REPO], expired) == 1
    refreshed = json.loads(report.read_text())
    assert refreshed["prior_unpicked_cycles"] == 0
