"""Round-2 extend scope: convergence and upload guards (issue #6075)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts import repo_review_evaluator as evaluator
from scripts import repo_review_round2_runner as runner
from scripts.repo_review_publication.extend_pick import (
    extend_pick_validation_errors,
    resolve_extend_pick_issues,
)
from scripts.repo_review_publication.improvements_catalog import write_improvements_catalog


def _extend_round1_candidate() -> dict[str, object]:
    return {
        "title": "Surface over-limit exposures as an actionable feed",
        "gap": "Limit checks compute over-limit state but discard it before operators see it.",
        "current_state": "The service evaluates every exposure against its limit.",
        "required_change": "Retain and expose actionable over-limit rows in the primary workflow.",
        "design_refs": ["docs/PRODUCT_CONTRACT.md"],
        "implementation_refs": ["src/risk/limits.py"],
        "test_refs": ["tests/risk/test_limits.py"],
        "acceptance_criteria": [
            "Live check shows non-empty actionable rows for an over-limit portfolio."
        ],
        "non_goals": ["Do not change limit definitions."],
        "tasks": ["Plumb retained rows to the API.", "Cover with a focused test."],
        "priority": "normal",
        "confidence": "medium",
        "scope": "extend",
        "product_contract_line": "docs/PRODUCT_CONTRACT.md:18",
        "closest_existing_code": "src/risk/limits.py:84",
        "missing_searches": ["rg 'under limit' src/risk/"],
        "live_check": {
            "input": "limit_check(portfolio_id='demo', exposure_usd=1_200_000)",
            "expected_output": "returns actionable over-limit rows, not an empty list",
        },
        "reason_not_to_build": (
            "Operators may already export raw limit tables; another feed duplicates reporting."
        ),
    }


def _write_round1_findings(path: Path, *, agent: str, repo: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "agent": agent,
                "repo": repo,
                "design_summary": "Example product repo.",
                "implementation_classification": [],
                "readiness_summary": "Ready for extend trial.",
                "remote_progress_check": "No overlap.",
                "archive_dedup_check": "No overlap.",
                "candidates": [_extend_round1_candidate()],
                "no_new_work_justification": "",
                "deeper_review_needed": False,
                "deeper_review_reason": "",
            }
        )
        + "\n",
        encoding="utf-8",
    )


def test_extend_scope_survives_round_two(tmp_path: Path) -> None:
    repo = "stranske/Counter_Risk"
    output_dir = tmp_path / "review"
    codex_path = output_dir / "round1" / "codex" / "stranske__Counter_Risk" / "findings.json"
    claude_path = output_dir / "round1" / "claude" / "stranske__Counter_Risk" / "findings.json"
    _write_round1_findings(codex_path, agent="codex", repo=repo)
    _write_round1_findings(claude_path, agent="claude", repo=repo)

    key = runner.CandidateKey("codex", 1)
    round1_index = runner.index_round1_candidates({"codex": codex_path, "claude": claude_path})
    marks_by_candidate = {
        key: [
            {
                "from_agent": "claude",
                "turn": 1,
                "mark": "agree-keep",
                "reason": (
                    "Missing_searches and live_check show the capability is absent; "
                    "closest_existing_code stops short of operator-facing output."
                ),
                "merge_proposal": None,
                "revision_proposal": None,
            }
        ]
    }
    resolutions = runner.compute_convergence(
        [key],
        marks_by_candidate,
        expected_marker_agents={"codex", "claude"},
        round1_index=round1_index,
    )
    assert resolutions[key].status == "converged-keep"

    payload = runner.synthesize_converged(
        repo=repo,
        output_dir=output_dir,
        round1_paths={"codex": codex_path, "claude": claude_path},
        turn_outputs=[],
        turns_completed=1,
        final_resolutions=resolutions,
        meta_proposal=None,
        meta_status="absent",
        deadlocked_reason_max_turns_exhausted=False,
    )

    assert len(payload["converged_candidates"]) == 1
    assert payload["converged_candidates"][0]["scope"] == "extend"


def test_extend_scope_survives_round_two_merge(tmp_path: Path) -> None:
    repo = "stranske/Counter_Risk"
    output_dir = tmp_path / "review"
    codex_path = output_dir / "round1" / "codex" / "stranske__Counter_Risk" / "findings.json"
    claude_path = output_dir / "round1" / "claude" / "stranske__Counter_Risk" / "findings.json"
    _write_round1_findings(codex_path, agent="codex", repo=repo)
    _write_round1_findings(claude_path, agent="claude", repo=repo)

    key = runner.CandidateKey("codex", 1)
    round1_index = runner.index_round1_candidates({"codex": codex_path, "claude": claude_path})
    marks_by_candidate = {
        key: [
            {
                "from_agent": "claude",
                "turn": 1,
                "mark": "agree-merge",
                "reason": (
                    "Missing_searches and live_check show the capability is absent; "
                    "closest_existing_code stops short of operator-facing output."
                ),
                "merge_proposal": {
                    "title": "Surface over-limit exposures as an actionable feed",
                    "scope": "fix",
                },
                "revision_proposal": None,
            }
        ]
    }
    resolutions = runner.compute_convergence(
        [key],
        marks_by_candidate,
        expected_marker_agents={"codex", "claude"},
        round1_index=round1_index,
    )
    assert resolutions[key].status == "converged-merge"

    payload = runner.synthesize_converged(
        repo=repo,
        output_dir=output_dir,
        round1_paths={"codex": codex_path, "claude": claude_path},
        turn_outputs=[],
        turns_completed=1,
        final_resolutions=resolutions,
        meta_proposal=None,
        meta_status="absent",
        deadlocked_reason_max_turns_exhausted=False,
    )

    assert len(payload["converged_candidates"]) == 1
    assert payload["converged_candidates"][0]["scope"] == "extend"


def test_extend_dropped_when_counterpart_rejects_gap() -> None:
    key = runner.CandidateKey("codex", 1)
    round1_index = {key: _extend_round1_candidate()}
    marks_by_candidate = {
        key: [
            {
                "from_agent": "claude",
                "turn": 1,
                "mark": "disagree-drop",
                "reason": "Merged PR #404 already ships operator-facing over-limit rows in app/views.py.",
                "merge_proposal": None,
                "revision_proposal": None,
            }
        ]
    }
    resolutions = runner.compute_convergence(
        [key],
        marks_by_candidate,
        expected_marker_agents={"codex", "claude"},
        round1_index=round1_index,
    )
    assert resolutions[key].status == "converged-drop"


def test_write_improvements_catalog_one_page(tmp_path: Path) -> None:
    from scripts.repo_review_publication.approval_ledger import finding_id
    from scripts.repo_review_publication.improvements_catalog import (
        MAX_SUMMARY_WORDS,
        build_improvements_catalog,
        word_count,
    )

    repo = "stranske/Counter_Risk"
    candidate = _extend_round1_candidate()
    state = {
        "repo": repo,
        "round2_converged": {
            "synthesized_at": "2026-12-24T00:00:00Z",
            "converged_candidates": [candidate],
        },
    }
    generated_on = "2026-12-24"
    catalog = write_improvements_catalog(tmp_path, [state], generated_on)

    assert len(catalog["entries"]) == 1
    entry = catalog["entries"][0]
    assert entry["repo"] == repo
    assert entry["id"] == finding_id(repo, str(candidate["title"]))
    assert entry["expires_after"] == "2027-01-24"
    assert word_count(entry["summary"]) <= MAX_SUMMARY_WORDS

    json_path = tmp_path / "improvements.json"
    md_path = tmp_path / "improvements.md"
    assert json_path.is_file()
    assert md_path.is_file()
    md_text = md_path.read_text(encoding="utf-8")
    assert entry["expires_after"] in md_text
    assert entry["id"] in md_text
    assert "# Monthly capability proposals" in md_text

    empty = build_improvements_catalog([{"repo": repo, "round2_converged": {}}], generated_on)
    assert empty["entries"] == []


def test_build_improvements_catalog_one_extend_entry_per_repo() -> None:
    from scripts.repo_review_publication.improvements_catalog import build_improvements_catalog

    repo = "stranske/Counter_Risk"
    first = _extend_round1_candidate()
    second = {**_extend_round1_candidate(), "title": "Second extend proposal should not appear"}

    def _state(candidate: dict[str, object]) -> dict[str, object]:
        return {
            "repo": repo,
            "round2_converged": {"converged_candidates": [candidate]},
        }

    catalog = build_improvements_catalog([_state(first), _state(second)], "2026-12-24")

    assert len(catalog["entries"]) == 1
    assert catalog["entries"][0]["title"] == first["title"]
    assert any("keeping the first only" in warning for warning in catalog["warnings"])


AGENT_READY_ISSUE_BODY = """## Why

Counter Risk needs operator-facing over-limit rows so limit checks are actionable.

## Scope

- Retain computed over-limit exposures instead of discarding them under the limit.
- Expose retained rows through the primary operator workflow entrypoint.

## Non-Goals

- Do not redefine portfolio limits or limit policies in this change.
- Do not add unrelated risk analytics surfaces outside the monthly extend pick.

## Tasks

- [ ] Inspect `src/risk/limits.py` and the operator workflow that consumes limit checks.
- [ ] Retain over-limit rows in the limit evaluation path and surface them to the API layer.
- [ ] Add or update focused tests under `tests/risk/test_limits.py` for the retained rows.
- [ ] Document the operator command that shows actionable over-limit rows for a demo portfolio.

## Acceptance Criteria

- [ ] Running the documented live check returns actionable over-limit rows for an over-limit portfolio.
- [ ] The retained-row path fails with a clear assertion when the operator feed would be empty incorrectly.
- [ ] Documentation names the command and expected output for the monthly extend live check.

## Implementation Notes

Relevant files: `docs/PRODUCT_CONTRACT.md`, `src/risk/limits.py`, `tests/risk/test_limits.py`.
"""


def _extend_converged_candidate(**overrides: object) -> dict[str, object]:
    candidate = _extend_round1_candidate()
    candidate = {
        **candidate,
        "body": AGENT_READY_ISSUE_BODY,
        "origin": {"source_agent": "codex", "round1_index": 2, "merged_from": None},
    }
    candidate.update(overrides)
    return candidate


def _fix_converged_candidate() -> dict[str, object]:
    return {
        "title": "Add deterministic limit evaluation smoke",
        "scope": "fix",
        "priority": "normal",
        "gap": "Limit evaluation lacks a deterministic smoke for the reviewed operator path.",
        "current_state": "Limit checks run in production code but lack a focused smoke fixture.",
        "required_change": "Add a deterministic smoke that exercises the limit evaluation path.",
        "design_refs": ["docs/PRODUCT_CONTRACT.md"],
        "implementation_refs": ["src/risk/limits.py"],
        "test_refs": ["tests/risk/test_limits.py"],
        "acceptance_criteria": ["Smoke fails before fix and passes after."],
        "non_goals": ["Do not bundle unrelated cleanup."],
        "tasks": ["Add smoke", "Document command"],
        "body": AGENT_READY_ISSUE_BODY,
        "origin": {"source_agent": "codex", "round1_index": 1, "merged_from": None},
    }


def _counter_risk_state(tmp_path: Path) -> dict[str, object]:
    repo = "stranske/Counter_Risk"
    repo_dir = tmp_path / "Counter_Risk"
    repo_dir.mkdir(parents=True)
    (repo_dir / "README.md").write_text("# Counter Risk\n", encoding="utf-8")
    config = evaluator.RepoConfig(
        repo=repo,
        local_path="Counter_Risk",
        status="active",
        cadence="weekly",
        decision_anchor="counter risk limits",
    )
    converged = {
        "schema_version": "v1",
        "repo": repo,
        "synthesized_at": "2026-12-24T00:00:00Z",
        "converged_candidates": [_fix_converged_candidate(), _extend_converged_candidate()],
        "deadlocked_candidates": [],
    }
    return evaluator.collect_repo_state(
        tmp_path,
        config,
        review_profile={
            "progress_summary": "Counter Risk evaluates limits but discards under-limit rows before operators act.",
            "readiness_summary": "Operators need actionable over-limit rows in the primary workflow.",
            "review_focus": ["Confirm limit evaluation surfaces actionable operator output."],
            "concerns": ["Do not treat discarded limit rows as sufficient operator coverage."],
        },
        round2_converged=converged,
        remote_progress={},
    )


def test_write_approved_issue_queue_writes_improvements_catalog(tmp_path: Path) -> None:
    state = _counter_risk_state(tmp_path)
    generated_on = "2026-12-24"
    feedback = {
        "generated_on": generated_on,
        "defaults": {"approved_candidates": "all"},
        "decisions": {
            "stranske/Counter_Risk": {
                "decision": "approve",
                "priority": "normal",
                "approved_candidates": "all",
                "approved_converged_synthesized_at": state["round2_converged"]["synthesized_at"],
            }
        },
    }

    evaluator.write_approved_issue_queue(tmp_path, [state], feedback, generated_on)

    json_path = tmp_path / "improvements.json"
    md_path = tmp_path / "improvements.md"
    assert json_path.is_file()
    assert md_path.is_file()
    catalog = json.loads(json_path.read_text(encoding="utf-8"))
    assert catalog["schema"] == "repo-review-improvements/v1"
    assert len(catalog["entries"]) == 1
    assert catalog["entries"][0]["scope"] == "extend"
    assert catalog["entries"][0]["expires_after"] == "2027-01-24"
    assert "Monthly capability proposals" in md_path.read_text(encoding="utf-8")


def test_unpicked_extend_item_is_never_queued(tmp_path: Path) -> None:
    state = _counter_risk_state(tmp_path)
    feedback = {
        "generated_on": "2026-12-24",
        "defaults": {"approved_candidates": "all"},
        "decisions": {
            "stranske/Counter_Risk": {
                "decision": "approve",
                "priority": "normal",
                "auto_approve_new": True,
                "auto_approve_high": True,
                "approved_candidates": "all",
                "approved_converged_synthesized_at": state["round2_converged"]["synthesized_at"],
            }
        },
    }

    queue = evaluator.build_approved_issue_queue([state], feedback, "2026-12-24")

    scopes = {
        item.get("scope")
        for item in queue["issues"]
        if str(item.get("title", "")).startswith("Surface over-limit")
    }
    assert scopes == set()
    assert all("extend" not in str(item.get("title", "")).lower() for item in queue["issues"])
    dropped_extend = [
        item
        for item in queue["dropped_candidates"]
        if "Surface over-limit" in str(item.get("title", ""))
    ]
    assert len(dropped_extend) == 1
    assert "--extend-pick" in dropped_extend[0]["reason"]


def test_expired_item_cannot_be_picked(tmp_path: Path) -> None:
    state = _counter_risk_state(tmp_path)
    generated_on = "2026-12-24"
    catalog = write_improvements_catalog(tmp_path, [state], generated_on)
    entry = catalog["entries"][0]
    summary_path = tmp_path / "repo-review-summary.json"
    summary_path.write_text(
        json.dumps({"generated_on": generated_on, "repos": [state]}) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError) as exc_info:
        resolve_extend_pick_issues(
            [entry["id"]],
            improvements_path=tmp_path / "improvements.json",
            review_summary_path=summary_path,
            as_of="2027-01-25",
        )

    assert entry["expires_after"] in str(exc_info.value)


def test_extend_item_needs_live_check() -> None:
    candidate = _extend_converged_candidate(live_check=None)
    entry = {
        "id": "stranske/Counter_Risk#example",
        "repo": "stranske/Counter_Risk",
        "candidate_index": 2,
        "expires_after": "2027-01-24",
    }

    errors = extend_pick_validation_errors(entry, candidate)

    assert any("live_check" in error for error in errors)


def test_deliberate_break_forcing_fix_scope_fails_round_two_extend(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Acceptance deliberate-break: `cand['scope'] = 'fix'` must break extend survival."""
    repo = "stranske/Counter_Risk"
    output_dir = tmp_path / "review"
    codex_path = output_dir / "round1" / "codex" / "stranske__Counter_Risk" / "findings.json"
    claude_path = output_dir / "round1" / "claude" / "stranske__Counter_Risk" / "findings.json"
    _write_round1_findings(codex_path, agent="codex", repo=repo)
    _write_round1_findings(claude_path, agent="claude", repo=repo)

    key = runner.CandidateKey("codex", 1)
    round1_index = runner.index_round1_candidates({"codex": codex_path, "claude": claude_path})
    marks_by_candidate = {
        key: [
            {
                "from_agent": "claude",
                "turn": 1,
                "mark": "agree-keep",
                "reason": (
                    "Missing_searches and live_check show the capability is absent; "
                    "closest_existing_code stops short of operator-facing output."
                ),
                "merge_proposal": None,
                "revision_proposal": None,
            }
        ]
    }
    resolutions = runner.compute_convergence(
        [key],
        marks_by_candidate,
        expected_marker_agents={"codex", "claude"},
        round1_index=round1_index,
    )

    def synthesize_scope() -> str:
        payload = runner.synthesize_converged(
            repo=repo,
            output_dir=output_dir,
            round1_paths={"codex": codex_path, "claude": claude_path},
            turn_outputs=[],
            turns_completed=1,
            final_resolutions=resolutions,
            meta_proposal=None,
            meta_status="absent",
            deadlocked_reason_max_turns_exhausted=False,
        )
        return str(payload["converged_candidates"][0]["scope"])

    real_candidate_for_resolution = runner.candidate_for_resolution

    def broken_candidate_for_resolution(*args: object, **kwargs: object) -> dict[str, object]:
        cand = real_candidate_for_resolution(*args, **kwargs)  # type: ignore[arg-type]
        cand["scope"] = "fix"
        return cand

    with monkeypatch.context() as broken:
        broken.setattr(runner, "candidate_for_resolution", broken_candidate_for_resolution)
        assert synthesize_scope() == "fix"

    assert synthesize_scope() == "extend"
    test_extend_scope_survives_round_two(tmp_path)


def test_shipped_improvements_catalog_is_valid() -> None:
    from scripts.repo_review_publication.improvements_catalog import (
        MAX_SUMMARY_WORDS,
        validate_improvements_catalog,
        word_count,
    )

    report_dir = Path(__file__).resolve().parents[2] / "docs" / "reports" / "repo-review"
    catalog = json.loads((report_dir / "improvements.json").read_text(encoding="utf-8"))
    markdown = (report_dir / "improvements.md").read_text(encoding="utf-8")

    assert validate_improvements_catalog(catalog) == []
    assert "# Monthly capability proposals" in markdown
    seen_repos: set[str] = set()
    for entry in catalog["entries"]:
        assert entry["repo"] not in seen_repos
        seen_repos.add(entry["repo"])
        assert entry["scope"] == "extend"
        assert word_count(entry["summary"]) <= MAX_SUMMARY_WORDS
        assert entry["expires_after"] in markdown
        assert entry["id"] in markdown
