"""Monthly improvements catalog: generation, rendering and shipped-file validity (issue #6075)."""

from __future__ import annotations

import json
from pathlib import Path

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
