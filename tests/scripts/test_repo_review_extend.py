"""Round-2 extend scope: convergence and upload guards (issue #6075)."""

from __future__ import annotations

import json
from pathlib import Path

from scripts import repo_review_round2_runner as runner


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
        write_improvements_catalog,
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
