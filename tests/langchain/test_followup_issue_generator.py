#!/usr/bin/env python3
"""Tests for followup_issue_generator.py"""

import io
import json
import logging
import re
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from scripts.langchain import followup_issue_generator
from scripts.langchain.followup_issue_generator import (
    OriginalIssueData,
    VerificationData,
    _select_followup_acceptance_criteria,
    extract_original_issue_data,
    extract_verification_data,
    generate_disposition_comment,
    generate_followup_issue,
    generate_issue_disposition_link_comment,
)


@pytest.mark.parametrize(
    "raw",
    ["1e999", "1e999%", "1.e999", "1.e999%", "-1e999", "NaN", "Infinity"],
)
def test_nonfinite_followup_confidence_does_not_create_hold(raw):
    comment = f"""
## Provider Comparison Report
### Provider Summary
| Provider | Model | Verdict | Confidence | Summary |
| --- | --- | --- | --- | --- |
| a | m1 | PASS | 90% | Good |
| b | m2 | CONCERNS | {raw} | Follow up |
"""
    data = extract_verification_data(comment)
    assert data.provider_verdicts["b"]["confidence"] == 0
    policy = followup_issue_generator._resolve_verdict_policy(data)
    assert policy.verdict_kind == "concerns"
    assert not policy.needs_human
    assert policy.concerns_confidence == 0.0
    assert any("Confidence=0%" in row for row in data.non_pass_output)


@pytest.mark.parametrize("raw", ["1e999", "1e999%", "-1e999", "NaN", "Infinity"])
def test_single_verdict_nonfinite_confidence_is_zero(raw):
    data = extract_verification_data(f"Verdict: **CONCERNS** @{raw}")
    assert data.provider_verdicts["default"]["confidence"] == 0
    policy = followup_issue_generator._resolve_verdict_policy(data)
    assert policy.verdict_kind == "concerns"
    assert not policy.needs_human


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_stored_nonfinite_followup_confidence_is_zero(value):
    assert followup_issue_generator._coerce_confidence_percent(value) == 0


@pytest.mark.parametrize("raw", ["1e999", "1e999%", "NaN", "Infinity"])
def test_direct_policy_nonfinite_confidence_text_does_not_create_hold(raw):
    data = VerificationData(
        provider_verdicts={
            "a": {"model": "m1", "verdict": "PASS", "confidence": 90},
            "b": {"model": "m2", "verdict": "CONCERNS", "confidence": raw},
        }
    )

    policy = followup_issue_generator._resolve_verdict_policy(data)

    assert policy.verdict_kind == "concerns"
    assert not policy.needs_human
    assert policy.concerns_confidence == 0.0
    assert data.provider_verdicts["b"]["confidence"] == raw


def test_direct_policy_small_explicit_percent_does_not_create_hold():
    data = VerificationData(
        provider_verdicts={
            "a": {"model": "m1", "verdict": "PASS", "confidence": 90},
            "b": {"model": "m2", "verdict": "CONCERNS", "confidence": "0.9%"},
        }
    )

    policy = followup_issue_generator._resolve_verdict_policy(data)

    assert policy.concerns_confidence == pytest.approx(0.009)
    assert not policy.needs_human


def test_direct_policy_unmarked_value_above_one_hundred_matches_followup_clamp():
    direct = VerificationData(
        provider_verdicts={"a": {"model": "m1", "verdict": "CONCERNS", "confidence": "125"}}
    )
    parsed = extract_verification_data("Verdict: CONCERNS 125")

    assert followup_issue_generator._resolve_verdict_policy(
        direct
    ).selected_confidence == pytest.approx(1.0)
    assert followup_issue_generator._resolve_verdict_policy(
        parsed
    ).selected_confidence == pytest.approx(1.0)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("9e-1", 90),
        ("6.1e1%", 61),
        ("0.61 (61%)", 61),
        ("0.9%", 0.9),
        ("1.%", 1),
        ("0.61.", 61),
        ("90%.", 90),
        ("-10%", 0),
        ("-0.4", 0),
        ("125%", 100),
        ("1.2.3", 0),
    ],
)
def test_followup_confidence_preserves_complete_numeric_token(raw, expected):
    assert followup_issue_generator._parse_confidence_value(raw) == expected


@pytest.mark.parametrize(
    "raw,expected_confidence,expected_hold",
    [
        ("1e999", 0, False),
        ("1.e999", 0, False),
        ("1.e999%", 0, False),
        ("1.%", 1, False),
        ("84.9%", 84.9, False),
        ("85%", 85, True),
    ],
)
def test_followup_confidence_matches_shared_policy_thresholds(
    raw, expected_confidence, expected_hold
):
    comment = f"""
## Provider Comparison Report
### Provider Summary
| Provider | Model | Verdict | Confidence | Summary |
| --- | --- | --- | --- | --- |
| a | m1 | PASS | 90% | Good |
| b | m2 | CONCERNS | {raw} | Follow up |
"""

    data = extract_verification_data(comment)
    policy = followup_issue_generator._resolve_verdict_policy(data)

    assert data.provider_verdicts["b"]["confidence"] == pytest.approx(expected_confidence)
    assert policy.needs_human is expected_hold


@pytest.mark.parametrize("value", [-50, -0.5, "-75", "-0.8"])
def test_direct_policy_negative_confidence_is_clamped_to_zero(value):
    data = VerificationData(
        provider_verdicts={
            "a": {"model": "m1", "verdict": "PASS", "confidence": 90},
            "b": {"model": "m2", "verdict": "CONCERNS", "confidence": value},
        }
    )

    policy = followup_issue_generator._resolve_verdict_policy(data)

    assert policy.concerns_confidence == 0.0
    assert policy.providers[1].confidence == 0.0
    assert not policy.needs_human


def test_select_followup_acceptance_criteria_drops_workflow_sync_items() -> None:
    original_issue = OriginalIssueData(
        title="Database verifier follow-up",
        number=42,
        tasks=[],
        acceptance_criteria=[
            "Database migrations preserve existing records",
            "Workflow template sync PRs are merged across consumers",
            "Pension report rows remain queryable after import",
        ],
    )
    verification_data = VerificationData(concerns=["Database rows were not preserved"])

    selected = _select_followup_acceptance_criteria(original_issue, verification_data)

    assert selected == [
        "Database migrations preserve existing records",
        "Pension report rows remain queryable after import",
    ]


def test_budget_followup_tasks_reserves_prompt_overhead(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(followup_issue_generator, "EVAL_FOLLOW_UP_BUDGET_TOKENS", 10)
    monkeypatch.setattr(
        followup_issue_generator,
        "estimate_tokens",
        lambda value: 1 if "first" in value else 10,
    )

    selected = followup_issue_generator._budget_followup_tasks(["first task", "second task"])

    assert selected == ["first task"]


def test_budget_followup_tasks_truncates_single_oversized_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(followup_issue_generator, "EVAL_FOLLOW_UP_BUDGET_TOKENS", 40)
    monkeypatch.setattr(
        followup_issue_generator,
        "estimate_tokens",
        lambda value: max(1, len(value) // 4),
    )

    selected = followup_issue_generator._budget_followup_tasks(["x" * 500])

    assert len(selected) == 1
    assert selected[0].endswith("...")
    assert len(selected[0]) < 500


def test_budget_followup_tasks_never_returns_leading_space_suffix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(followup_issue_generator, "EVAL_FOLLOW_UP_BUDGET_TOKENS", 20)
    monkeypatch.setattr(
        followup_issue_generator,
        "estimate_tokens",
        lambda value: 1 if value == "- [ ] ..." else 100,
    )

    selected = followup_issue_generator._budget_followup_tasks(["x" * 500])

    assert selected == ["..."]


def test_budget_followup_tasks_omits_task_when_suffix_exceeds_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(followup_issue_generator, "EVAL_FOLLOW_UP_BUDGET_TOKENS", 4)
    monkeypatch.setattr(followup_issue_generator, "estimate_tokens", lambda value: 100)

    selected = followup_issue_generator._budget_followup_tasks(["x" * 500])

    assert selected == []


def test_parse_checklist_drops_placeholder_checkboxes() -> None:
    lines = [
        "- [ ] _Filed from the 2026-05-29 design-vs-implementation + blueprint review (upgraded issue set)._",
        "- [ ] _Not provided._",
        "- [ ] Add focused regression test",
        "- [ ] Filed from intake form preserves source metadata",
    ]

    assert followup_issue_generator._parse_checklist(lines) == [
        "Add focused regression test",
        "Filed from intake form preserves source metadata",
    ]


def test_generate_without_llm_adds_fallback_acceptance_when_placeholders_filter_out() -> None:
    original_issue = extract_original_issue_data("""
## Why
Verifier follow-up needed.

## Tasks
- [ ] Fix the reported issue

## Acceptance Criteria
- [ ] _Not provided._
""")
    verification_data = VerificationData(
        provider_verdicts={"openai": {"verdict": "CONCERNS", "confidence": 80}},
        concerns=["Missing regression coverage"],
    )

    followup = generate_followup_issue(
        verification_data=verification_data,
        original_issue=original_issue,
        pr_number=321,
        use_llm=False,
    )

    assert original_issue.acceptance_criteria == []
    assert "- [ ] _Not provided._" not in followup.body
    assert (
        "- [ ] Verification concerns from PR #321 are addressed and follow-up "
        "verification passes."
    ) in followup.body


def test_select_followup_acceptance_criteria_keeps_workflow_items_for_workflow_feedback() -> None:
    original_issue = OriginalIssueData(
        title="Mixed verifier follow-up",
        number=44,
        tasks=[],
        acceptance_criteria=[
            "Database migrations preserve existing records",
            "Workflow template sync PRs are merged across consumers",
        ],
    )
    verification_data = VerificationData(
        concerns=["Workflow template sync acceptance was not satisfied"]
    )

    selected = _select_followup_acceptance_criteria(original_issue, verification_data)

    assert selected == original_issue.acceptance_criteria


def test_select_followup_acceptance_criteria_keeps_workflow_items_for_sync_context_feedback() -> (
    None
):
    original_issue = OriginalIssueData(
        title="Mixed sync follow-up",
        number=52,
        tasks=[],
        acceptance_criteria=[
            "Workflow template sync PRs are merged across consumers",
            "Database migrations preserve existing records",
        ],
    )
    verification_data = VerificationData(
        concerns=["Consumer sync output is not synced in generated repos"]
    )

    selected = _select_followup_acceptance_criteria(original_issue, verification_data)

    assert selected == original_issue.acceptance_criteria


def test_select_followup_acceptance_criteria_accepts_plain_list() -> None:
    criteria = [
        "Workflows-owned scripts in Pension-Data stay synced",
        "Imported records keep their account IDs",
    ]
    verification_data = VerificationData(concerns=["Imported records lost account IDs"])

    selected = _select_followup_acceptance_criteria(criteria, verification_data)

    assert selected == ["Imported records keep their account IDs"]


def test_select_followup_acceptance_criteria_detects_workflow_file_markers() -> None:
    original_issue = OriginalIssueData(
        title="Workflow path rollout",
        number=46,
        tasks=[],
        acceptance_criteria=[
            "Update .github/workflows/agents-verifier.yml from the template",
            "The dashboard export renders for the selected account",
        ],
    )
    verification_data = VerificationData(concerns=["The dashboard export failed"])

    selected = _select_followup_acceptance_criteria(original_issue, verification_data)

    assert selected == ["The dashboard export renders for the selected account"]


def test_select_followup_acceptance_criteria_detects_workflow_dir_without_slash() -> None:
    original_issue = OriginalIssueData(
        title="Workflow path rollout",
        number=47,
        tasks=[],
        acceptance_criteria=[
            "Changes under .github/workflows are synced to consumers",
            "The dashboard export renders for the selected account",
        ],
    )
    verification_data = VerificationData(concerns=["The dashboard export failed"])

    selected = _select_followup_acceptance_criteria(original_issue, verification_data)

    assert selected == ["The dashboard export renders for the selected account"]


def test_select_followup_acceptance_criteria_detects_synced_scripts() -> None:
    original_issue = OriginalIssueData(
        title="Script rollout",
        number=48,
        tasks=[],
        acceptance_criteria=[
            "Synced .github/scripts helpers are updated across consumers",
            "The dashboard export renders for the selected account",
        ],
    )
    verification_data = VerificationData(concerns=["The dashboard export failed"])

    selected = _select_followup_acceptance_criteria(original_issue, verification_data)

    assert selected == ["The dashboard export renders for the selected account"]


def test_select_followup_acceptance_criteria_detects_synced_actions() -> None:
    original_issue = OriginalIssueData(
        title="Action rollout",
        number=49,
        tasks=[],
        acceptance_criteria=[
            "Synced .github/actions helpers are updated across consumers",
            "The dashboard export renders for the selected account",
        ],
    )
    verification_data = VerificationData(concerns=["The dashboard export failed"])

    selected = _select_followup_acceptance_criteria(original_issue, verification_data)

    assert selected == ["The dashboard export renders for the selected account"]


def test_select_followup_acceptance_criteria_keeps_repo_local_actions() -> None:
    original_issue = OriginalIssueData(
        title="Repo-local action",
        number=50,
        tasks=[],
        acceptance_criteria=[
            "The repo-local .github/actions/build-dashboard action handles missing config",
            "The dashboard export renders for the selected account",
        ],
    )
    verification_data = VerificationData(concerns=["The dashboard export failed"])

    selected = _select_followup_acceptance_criteria(original_issue, verification_data)

    assert selected == original_issue.acceptance_criteria


def test_select_followup_acceptance_criteria_keeps_repo_local_workflow_file_items() -> None:
    original_issue = OriginalIssueData(
        title="Repo-local workflow",
        number=52,
        tasks=[],
        acceptance_criteria=[
            "The workflow file in this repo handles nightly dashboard exports",
            "The dashboard export renders for the selected account",
        ],
    )
    verification_data = VerificationData(concerns=["The dashboard export failed"])

    selected = _select_followup_acceptance_criteria(original_issue, verification_data)

    assert selected == original_issue.acceptance_criteria


def test_select_followup_acceptance_criteria_keeps_explicit_sync_pr_items() -> None:
    original_issue = OriginalIssueData(
        title="Workflow sync rollout",
        number=53,
        tasks=[],
        acceptance_criteria=[
            "The sync PR is opened in this repo for workflow template sync",
            "The dashboard export renders for the selected account",
        ],
    )
    verification_data = VerificationData(concerns=["The dashboard export failed"])

    selected = _select_followup_acceptance_criteria(original_issue, verification_data)

    assert selected == ["The dashboard export renders for the selected account"]


def test_select_followup_acceptance_criteria_treats_workflow_paths_as_sync_by_default() -> None:
    original_issue = OriginalIssueData(
        title="Workflow path rollout",
        number=51,
        tasks=[],
        acceptance_criteria=[
            "Update .github/scripts/sync_tracker_state for tracker reuse",
            "The dashboard export renders for the selected account",
        ],
    )
    verification_data = VerificationData(concerns=["The dashboard export failed"])

    selected = _select_followup_acceptance_criteria(original_issue, verification_data)

    assert selected == ["The dashboard export renders for the selected account"]


def test_select_followup_acceptance_criteria_keeps_repo_local_agent_items() -> None:
    original_issue = OriginalIssueData(
        title="Repo-local agent UI",
        number=45,
        tasks=[],
        acceptance_criteria=[
            "The portal UI can reopen saved workflow state after refresh",
            "Update .github/agents/registry.yml with repo-local agent config",
        ],
    )
    verification_data = VerificationData(concerns=["The portal did not reopen saved state"])

    selected = _select_followup_acceptance_criteria(original_issue, verification_data)

    assert selected == original_issue.acceptance_criteria


def test_build_why_section_explains_mixed_surface_deemphasis() -> None:
    original_issue = OriginalIssueData(
        title="Mixed rollout",
        number=43,
        tasks=[],
        acceptance_criteria=[
            "Workflow template sync PRs are merged across consumers",
            "Database exports include the new field",
        ],
    )
    verification_data = VerificationData(
        provider_verdicts={"openai": {"verdict": "CONCERNS", "confidence": 70}},
        concerns=["Database export omitted the new field"],
    )

    why = followup_issue_generator._build_why_section(
        verification_data,
        original_issue,
        pr_number=99,
        verdict="CONCERNS",
    )

    assert "Workflow-sync acceptance criteria were de-emphasized" in why


def test_get_followup_client_distinguishes_missing_deps_from_missing_keys(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A None from build_client must report the actual cause.

    The shared build_client collapses an ``ImportError`` (langchain deps
    missing) and a credential miss to the same ``None``. _get_followup_client
    must still emit a distinct diagnostic for each, as the pre-refactor helper
    did.
    """
    monkeypatch.setattr(followup_issue_generator, "build_client", lambda **_: None)

    # Deps importable -> credential-miss message.
    monkeypatch.setitem(sys.modules, "tools.langchain_client", ModuleType("tools.langchain_client"))
    assert followup_issue_generator._get_followup_client() is None
    assert "No LLM API keys found" in capsys.readouterr().err

    # Deps not importable -> distinct import-failure message.
    monkeypatch.setitem(sys.modules, "tools.langchain_client", None)
    assert followup_issue_generator._get_followup_client() is None
    assert "langchain_client not available" in capsys.readouterr().err


class TestExtractVerificationData:
    """Tests for extract_verification_data function."""

    def test_extract_provider_verdicts_comparison_format(self):
        """Extract verdicts from comparison table format."""
        comment = """
## PR Verification Comparison

| Provider | Model | Verdict | Confidence |
|----------|-------|---------|------------|
| openai | gpt-4o | Not Ready | 45% |
| anthropic | claude-3.5-sonnet | Needs Work | 60% |
"""
        data = extract_verification_data(comment)

        assert "openai" in data.provider_verdicts
        assert data.provider_verdicts["openai"]["verdict"] == "Not Ready"
        assert data.provider_verdicts["openai"]["confidence"] == 45

        assert "anthropic" in data.provider_verdicts
        assert data.provider_verdicts["anthropic"]["verdict"] == "Needs Work"

    def test_extract_provider_verdicts_normalizes_provider_and_confidence(self):
        """Normalize provider labels and parse fractional confidence values."""
        comment = """
## Provider Comparison Report

### Provider Summary
| Provider | Model | Verdict | Confidence | Summary |
| --- | --- | --- | --- | --- |
| openai/gpt-5.2 | gpt-5.2 | CONCERNS | 0.72 | Needs follow-up. |
| anthropic/claude-sonnet-4-5 | claude-sonnet-4-5 | PASS | 92% | Looks good. |
"""
        data = extract_verification_data(comment)

        assert "openai" in data.provider_verdicts
        assert data.provider_verdicts["openai"]["verdict"] == "CONCERNS"
        assert data.provider_verdicts["openai"]["confidence"] == 72
        assert "anthropic" in data.provider_verdicts
        assert data.provider_verdicts["anthropic"]["confidence"] == 92
        assert data.non_pass_output == [
            "Provider=openai; Model=gpt-5.2; Verdict=CONCERNS; Confidence=72%"
        ]
        assert data.non_pass_findings == [
            "Provider=openai; Verdict=CONCERNS; Difference=Needs follow-up."
        ]

    def test_extract_provider_verdicts_prefers_percent_confidence(self):
        """Parse percent-bearing confidence when mixed numeric formats appear."""
        comment = """
## Provider Comparison Report

### Provider Summary
| Provider | Model | Verdict | Confidence | Summary |
| --- | --- | --- | --- | --- |
| openai | gpt-5 | FAIL | 0.61 (61%) | Regression |
"""

        data = extract_verification_data(comment)

        assert data.provider_verdicts["openai"]["confidence"] == 61
        assert data.non_pass_output == [
            "Provider=openai; Model=gpt-5; Verdict=FAIL; Confidence=61%"
        ]

    def test_generate_disposition_comment_includes_evidence_decision_and_rationale(self):
        comment = """
## Provider Comparison Report

### Provider Summary
| Provider | Model | Verdict | Confidence | Summary |
| --- | --- | --- | --- | --- |
| openai | gpt-5 | FAIL | 60% | Regression in parsing |
"""
        verification_data = extract_verification_data(comment)

        disposition = generate_disposition_comment(verification_data, pr_number=49)

        assert "## verify:compare Disposition" in disposition
        assert "Source: verify:compare non-PASS output from PR #49" in disposition
        assert "`Provider=openai; Model=gpt-5; Verdict=FAIL; Confidence=60%`" in disposition
        assert "non-PASS output requires code changes: **yes**" in disposition
        assert "technical rationale: Difference describes a functional defect" in disposition

    def test_generate_disposition_comment_includes_source_link_when_provided(self):
        comment = """
## Provider Comparison Report

### Provider Summary
| Provider | Model | Verdict | Confidence | Summary |
| --- | --- | --- | --- | --- |
| openai | gpt-5 | CONCERNS | 74% | Missing edge case |
"""
        verification_data = extract_verification_data(comment)

        disposition = generate_disposition_comment(
            verification_data,
            pr_number=49,
            source_url="https://github.com/stranske/Workflows/pull/49#issuecomment-123",
        )

        assert "Source: verify:compare non-PASS output from PR #49" in disposition
        assert (
            "Source link: https://github.com/stranske/Workflows/pull/49#issuecomment-123"
            in disposition
        )

    def test_generate_issue_disposition_link_comment_includes_url(self):
        body = generate_issue_disposition_link_comment(
            disposition_url="https://github.com/stranske/Workflows/pull/49#issuecomment-123"
        )

        assert "Disposition documentation for verify:compare is recorded here" in body
        assert "https://github.com/stranske/Workflows/pull/49#issuecomment-123" in body

    def test_non_pass_evidence_backfills_from_provider_detail_sections(self):
        comment = """
## Provider Comparison Report

#### openai
- **Verdict:** FAIL
- **Confidence:** 61%
"""

        data = extract_verification_data(comment)

        assert data.non_pass_output == ["Provider=openai; Model=; Verdict=FAIL; Confidence=61%"]

    def test_non_pass_evidence_handles_unknown_confidence(self):
        data = VerificationData(
            provider_verdicts={
                "openai": {"model": "gpt-5", "verdict": "FAIL", "confidence": "Unknown"}
            }
        )

        followup_issue_generator._refresh_non_pass_evidence(data)

        assert data.non_pass_output == ["Provider=openai; Model=gpt-5; Verdict=FAIL; Confidence=0%"]

    def test_non_pass_evidence_keeps_integer_confidence_percent(self):
        data = VerificationData(
            provider_verdicts={"openai": {"model": "gpt-5", "verdict": "FAIL", "confidence": 1}}
        )

        followup_issue_generator._refresh_non_pass_evidence(data)

        assert data.non_pass_output == ["Provider=openai; Model=gpt-5; Verdict=FAIL; Confidence=1%"]

    def test_generate_disposition_comment_caps_findings(self):
        verification_data = VerificationData(
            provider_verdicts={
                f"provider-{index}": {
                    "model": f"model-{index}",
                    "verdict": "FAIL",
                    "confidence": 50,
                    "summary": f"Regression {index}",
                }
                for index in range(12)
            }
        )
        followup_issue_generator._refresh_non_pass_evidence(verification_data)

        disposition = generate_disposition_comment(verification_data, pr_number=49)

        assert "Provider=provider-9; Verdict=FAIL; Difference=Regression 9" in disposition
        assert "Provider=provider-10; Verdict=FAIL; Difference=Regression 10" not in disposition
        assert "... plus 2 more findings" in disposition

    def test_generate_followup_issue_caps_non_pass_output_entries(self):
        verification_data = VerificationData(
            provider_verdicts={
                f"provider-{index}": {
                    "model": f"model-{index}",
                    "verdict": "FAIL",
                    "confidence": 50,
                    "summary": f"Regression {index}",
                }
                for index in range(12)
            },
            concerns=["Regression in parser behavior"],
        )
        followup_issue_generator._refresh_non_pass_evidence(verification_data)
        original_issue = OriginalIssueData(title="Issue title", number=92)

        followup = generate_followup_issue(
            verification_data,
            original_issue,
            pr_number=49,
            use_llm=False,
        )

        assert "Provider=provider-9; Model=model-9; Verdict=FAIL; Confidence=50%" in followup.body
        assert "Provider=provider-10; Model=model-10; Verdict=FAIL; Confidence=50%" not in (
            followup.body
        )
        assert "... plus 2 more evidence entries" in followup.body

    def test_extract_provider_verdicts_comparison_report_summary(self):
        """Extract verdicts from Provider Comparison Report format."""
        comment = """
## Provider Comparison Report

### Provider Summary
| Provider | Model | Verdict | Confidence | Summary |
| --- | --- | --- | --- | --- |
| github-models | gpt-4o | PASS | 80% | Looks good overall. |
| openai | gpt-4o-mini | Needs Work | N/A | Missing tests. |

<details>
<summary>Full Provider Details (click to expand)</summary>

#### github-models
- **Model:** gpt-4o
- **Verdict:** PASS
- **Confidence:** 80%

#### openai
- **Model:** gpt-4o-mini
- **Verdict:** Needs Work
- **Confidence:** 60%

</details>
"""
        data = extract_verification_data(comment)

        assert "github-models" in data.provider_verdicts
        assert data.provider_verdicts["github-models"]["verdict"] == "PASS"
        assert data.provider_verdicts["github-models"]["confidence"] == 80

        assert "openai" in data.provider_verdicts
        assert data.provider_verdicts["openai"]["verdict"] == "Needs Work"
        assert data.provider_verdicts["openai"]["confidence"] == 60

    def test_extract_provider_summary_adds_non_pass_summary_to_concerns(self):
        """Use non-PASS provider summaries as fallback concerns."""
        comment = """
## Provider Comparison Report

### Provider Summary
| Provider | Model | Verdict | Confidence | Summary |
| --- | --- | --- | --- | --- |
| openai | gpt-4o-mini | CONCERNS | 72% | Missing regression coverage. |
| anthropic | claude-sonnet | PASS | 91% | Looks good. |
"""
        data = extract_verification_data(comment)

        assert "Missing regression coverage." in data.concerns
        assert data.provider_verdicts["openai"]["summary"] == "Missing regression coverage."

    def test_extract_non_pass_without_summary_marks_missing_concerns(self):
        """Non-PASS provider verdicts without summaries still produce a deterministic task."""
        comment = """
## Provider Comparison Report

### Provider Summary
| Provider | Model | Verdict | Confidence |
| --- | --- | --- | --- |
| openai | gpt-4o-mini | CONCERNS | 72% |
| anthropic | claude-sonnet | PASS | 91% |
"""
        data = extract_verification_data(comment)

        assert data.missing_concerns is True
        assert data.concerns == [
            "Verification output did not include extractable concerns; "
            "re-run verification to capture verifier-context.md and verifier-diff-summary.md."
        ]

    def test_extract_single_verdict(self):
        """Extract verdict from single provider format."""
        comment = """
## PR Verification Report

Verdict: **Not Ready** @75%
"""
        data = extract_verification_data(comment)

        assert "default" in data.provider_verdicts
        assert data.provider_verdicts["default"]["verdict"] == "Not Ready"

    def test_extract_single_verdict_fractional_confidence(self):
        """Extract fractional confidence from single provider format."""
        comment = """
## PR Verification Report

Verdict: **CONCERNS** @0.72
"""
        data = extract_verification_data(comment)

        assert "default" in data.provider_verdicts
        assert data.provider_verdicts["default"]["confidence"] == 72

    @pytest.mark.parametrize("raw", ["0.90", "90%", "9e-1"])
    def test_extract_single_verdict_confidence_without_at_separator(self, raw):
        """Preserve confidence from the historical no-@ verifier format."""
        data = extract_verification_data(f"Verdict: CONCERNS {raw}")

        assert data.provider_verdicts["default"] == {
            "verdict": "CONCERNS",
            "confidence": 90,
        }

    def test_extract_single_verdict_small_explicit_percent(self):
        """Treat a percent-bearing decimal as percentage points, not a fraction."""
        data = extract_verification_data("Verdict: CONCERNS 0.9%")

        assert data.provider_verdicts["default"]["confidence"] == pytest.approx(0.9)
        policy = followup_issue_generator._resolve_verdict_policy(data)
        assert policy.providers[0].confidence == pytest.approx(0.009)
        assert not policy.needs_human

    def test_extract_concerns(self):
        """Extract concerns list."""
        comment = """
### Concerns

- Missing test coverage for edge cases
- Error handling not comprehensive
- Documentation needs update
"""
        data = extract_verification_data(comment)

        assert len(data.concerns) == 3
        assert "Missing test coverage for edge cases" in data.concerns
        assert "Error handling not comprehensive" in data.concerns

    def test_extract_concerns_heading_variants(self):
        """Extract concerns from alternate heading levels."""
        comment = """
## Concerns from Verification

- Missing unit tests for edge cases
- Error handling needs improvement
"""
        data = extract_verification_data(comment)

        assert len(data.concerns) == 2
        assert "Missing unit tests for edge cases" in data.concerns
        assert "Error handling needs improvement" in data.concerns

    def test_extract_concerns_label_format(self):
        """Extract concerns from plain label + bullets."""
        comment = """
Concerns:
- Coverage gap in workflow_health_check.py
- Missing tests for error classification
"""
        data = extract_verification_data(comment)

        assert len(data.concerns) == 2
        assert "Coverage gap in workflow_health_check.py" in data.concerns
        assert "Missing tests for error classification" in data.concerns

    def test_extract_missing_concerns_for_unknown_verdict(self):
        """Add a default concern when verdict is unknown and concerns are missing."""
        comment = """
## PR Verification Report

Verdict: **Unknown** @0%
"""
        data = extract_verification_data(comment)

        assert data.concerns == [
            "Verification output did not include extractable concerns; "
            "re-run verification to capture verifier-context.md and verifier-diff-summary.md."
        ]
        assert data.missing_concerns is True

    def test_extract_missing_concerns_for_error_verdict(self):
        """Add a default concern when verifier crashes report an error verdict."""
        comment = """
## PR Verification Report

Verdict: **Error** @0%
"""
        data = extract_verification_data(comment)

        assert data.concerns == [
            "Verification output did not include extractable concerns; "
            "re-run verification to capture verifier-context.md and verifier-diff-summary.md."
        ]
        assert data.missing_concerns is True

    def test_extract_low_scores(self):
        """Extract scores below 7/10."""
        comment = """
| Category | Score |
|----------|-------|
| Completeness: 8/10
| Quality: 5/10
| Testing: 4/10
| Performance: 9/10
"""
        data = extract_verification_data(comment)

        assert "Quality" in data.low_scores
        assert data.low_scores["Quality"] == 5
        assert "Testing" in data.low_scores
        assert data.low_scores["Testing"] == 4
        assert "Completeness" not in data.low_scores  # 8 >= 7

    def test_extract_iteration_count(self):
        """Extract agent iteration count."""
        comment = """
Agent ran 5 iterations before completion.
"""
        data = extract_verification_data(comment)
        assert data.iteration_count == 5


def test_main_guard_blocks_llm(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    injection_samples: list[dict[str, str]],
) -> None:
    raw = injection_samples[0]["text"]

    def _fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("LLM should not be invoked when guard blocks input.")

    monkeypatch.setattr(followup_issue_generator, "generate_followup_issue", _fail)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "followup_issue_generator.py",
            "--pr-number",
            "123",
            "--verification-comment",
            raw,
            "--original-issue",
            "Original issue body",
            "--json",
        ],
    )

    exit_code = followup_issue_generator.main()
    captured = capsys.readouterr()

    assert exit_code == 0
    payload = json.loads(captured.out.strip())
    assert payload["guard_blocked"] is True
    assert payload["guard_reason"]


def test_guard_blocked_followup_structure(
    injection_samples: list[dict[str, str]],
) -> None:
    """Verify the generated guard-blocked follow-up meets documented requirements."""
    from scripts.langchain.followup_issue_generator import _generate_guard_blocked_followup

    followup = _generate_guard_blocked_followup(
        pr_number=42,
        original_issue_number=100,
        original_issue_title="Test issue title",
        guard_reason="INSTRUCTION_OVERRIDE: test reason",
    )

    # Title format
    assert "PR #42" in followup.title
    assert "Human review" in followup.title

    # Body structure: must contain Why, Source, Tasks, Acceptance Criteria sections
    assert "## Why" in followup.body
    assert "## Source" in followup.body
    assert "## Tasks" in followup.body
    assert "## Acceptance Criteria" in followup.body
    assert "## Implementation Notes" in followup.body

    # Body references
    assert "#42" in followup.body  # PR number
    assert "#100" in followup.body  # original issue number
    assert "Test issue title" in followup.body

    # Guard reason mention
    assert "INSTRUCTION_OVERRIDE" in followup.body

    # Labels match workflow expected schema
    assert "needs-human" in followup.labels
    assert "agents:auto-pilot-pause" in followup.labels


def test_guard_blocked_followup_labels_match_workflow_schema() -> None:
    """Labels on guard-blocked followup must match what auto-pilot expects."""
    from scripts.langchain.followup_issue_generator import _generate_guard_blocked_followup

    followup = _generate_guard_blocked_followup(
        pr_number=1,
        original_issue_number=None,
        original_issue_title=None,
        guard_reason="test",
    )

    # These are the exact labels the auto-pilot workflow checks
    assert set(followup.labels) == {"needs-human", "agents:auto-pilot-pause"}

    # Unknown issue fields handled gracefully
    assert "unknown" in followup.body


def test_extract_task_completion():
    """Extract task completion stats."""
    comment = """
Remaining unchecked items: 3 of 10
"""
    data = extract_verification_data(comment)
    assert data.tasks_attempted == 10
    assert data.tasks_completed == 7


def test_extract_structural_issues():
    """Extract structural issues detected."""
    comment = """
### ⚠️ Issues Detected in Issue Structure

**Problem:** Tasks contain code snippets instead of actionable items

- Example: `def foo(): pass`
"""
    data = extract_verification_data(comment)

    assert len(data.structural_issues) >= 1
    assert any("code snippets" in issue.lower() for issue in data.structural_issues)


def test_get_followup_client_defaults_to_expected_models(monkeypatch: pytest.MonkeyPatch) -> None:
    """Standard and reasoning follow-up paths should use the documented defaults."""

    calls: list[tuple[str | None, str | None]] = []

    def fake_build_chat_client(
        *, model: str | None = None, provider: str | None = None, force_openai: bool = False
    ):
        calls.append((model, provider))
        return SimpleNamespace(
            client=object(), model=model or "fallback", provider=provider or "auto"
        )

    fake_module = ModuleType("tools.langchain_client")
    fake_module.build_chat_client = fake_build_chat_client

    monkeypatch.setitem(sys.modules, "tools.langchain_client", fake_module)
    monkeypatch.delenv("FOLLOWUP_MODEL", raising=False)
    monkeypatch.delenv("FOLLOWUP_REASONING_MODEL", raising=False)

    standard_client = followup_issue_generator._get_followup_client(reasoning=False)
    reasoning_client = followup_issue_generator._get_followup_client(reasoning=True)

    assert standard_client is not None
    assert reasoning_client is not None
    assert standard_client[1] == "gpt-6.1-terra"
    assert reasoning_client[1] == "gpt-6.2-sol"
    assert calls == [("gpt-6.1-terra", None), ("gpt-6.2-sol", "openai")]


class TestExtractOriginalIssueData:
    """Tests for extract_original_issue_data function."""

    def test_extract_sections(self):
        """Extract all standard sections."""
        issue_body = """
## Why

This feature improves user experience by reducing load times.

## Scope

Update the caching layer to use Redis.

## Tasks

- [ ] Install Redis client library
- [ ] Configure connection pooling
- [x] Add environment variables

## Acceptance Criteria

- [ ] Response time < 100ms for cached items
- [ ] Cache hit rate > 90%

## Implementation Notes

Use the `redis-py` library version 4.x.
"""
        data = extract_original_issue_data(issue_body, issue_number=123, title="Test Issue")

        assert data.number == 123
        assert data.title == "Test Issue"
        assert "improves user experience" in data.why
        assert "caching layer" in data.scope
        assert len(data.tasks) == 3
        assert len(data.acceptance_criteria) == 2
        assert "redis-py" in data.implementation_notes

    def test_extract_tasks_with_checkboxes(self):
        """Extract tasks from various checkbox formats."""
        issue_body = """
## Tasks

- [ ] Task with dash
* [ ] Task with asterisk
+ [ ] Task with plus
- [x] Completed task
"""
        data = extract_original_issue_data(issue_body)

        assert len(data.tasks) == 4
        assert "Task with dash" in data.tasks
        assert "Task with asterisk" in data.tasks

    def test_extract_tasks_without_list_marker(self):
        """Extract tasks and acceptance criteria without list markers."""
        issue_body = """
## Tasks

[ ] Task without dash
[x] Completed task without dash

## Acceptance Criteria

[ ] Acceptance without dash
"""
        data = extract_original_issue_data(issue_body)

        assert len(data.tasks) == 2
        assert "Task without dash" in data.tasks
        assert "Completed task without dash" in data.tasks
        assert len(data.acceptance_criteria) == 1
        assert "Acceptance without dash" in data.acceptance_criteria

    def test_extract_tasks_from_task_list_heading(self):
        """Extract tasks from Task List heading with plain bullets."""
        issue_body = """
## Task List

- Draft integration plan
- Update parser for edge cases
"""
        data = extract_original_issue_data(issue_body)

        assert len(data.tasks) == 2
        assert "Draft integration plan" in data.tasks
        assert "Update parser for edge cases" in data.tasks

    def test_extract_alpha_enumerated_tasks_and_acceptance(self):
        """Extract tasks and acceptance criteria from alpha-enumerated lists."""
        issue_body = """
## Tasks

a) First task
b) Second task

## Acceptance Criteria

A) Criteria one
B) Criteria two
"""
        data = extract_original_issue_data(issue_body)

        assert len(data.tasks) == 2
        assert "First task" in data.tasks
        assert "Second task" in data.tasks
        assert len(data.acceptance_criteria) == 2
        assert "Criteria one" in data.acceptance_criteria
        assert "Criteria two" in data.acceptance_criteria

    def test_extract_acceptance_from_definition_of_done(self):
        """Extract acceptance criteria from Definition of Done heading."""
        issue_body = """
## Definition of Done

- All lint checks pass
- Coverage stays above 90%
"""
        data = extract_original_issue_data(issue_body)

        assert len(data.acceptance_criteria) == 2
        assert "All lint checks pass" in data.acceptance_criteria
        assert "Coverage stays above 90%" in data.acceptance_criteria

    def test_handles_missing_sections(self):
        """Handle issues with missing standard sections."""
        issue_body = """
# Summary

Just a basic description without standard sections.
"""
        data = extract_original_issue_data(issue_body)

        assert "basic description" in data.why
        assert data.tasks == []
        assert data.acceptance_criteria == []


class TestGenerateFollowupIssue:
    """Tests for generate_followup_issue function."""

    def test_generate_without_llm(self):
        """Generate follow-up issue using structured extraction only."""
        verification_data = VerificationData(
            provider_verdicts={"openai": {"verdict": "Not Ready", "confidence": 45}},
            concerns=["Missing test coverage", "Error handling incomplete"],
            low_scores={"Testing": 4},
            iteration_count=3,
            tasks_attempted=5,
            tasks_completed=2,
        )

        original_issue = OriginalIssueData(
            number=100,
            title="Add caching feature",
            acceptance_criteria=["Response time < 100ms", "Cache hit rate > 90%"],
        )

        followup = generate_followup_issue(
            verification_data=verification_data,
            original_issue=original_issue,
            pr_number=200,
            use_llm=False,
        )

        assert "Follow-up" in followup.title
        assert "200" in followup.title
        assert "## Source" in followup.body
        assert "- Original PR: #200" in followup.body
        assert "- Parent issue: #100" in followup.body
        assert "Missing test coverage" in followup.body
        assert "Response time < 100ms" in followup.body
        assert "Not Ready" in followup.body
        assert "follow-up" in followup.labels

    def test_split_verdicts_use_worst_case(self):
        """Split verdicts should resolve to the worst-case provider verdict."""
        verification_data = VerificationData(
            provider_verdicts={
                "openai": {"verdict": "PASS", "confidence": 90},
                "anthropic": {"verdict": "CONCERNS", "confidence": 80},
            },
            concerns=["Missing test coverage"],
        )

        verdict = followup_issue_generator._resolve_verdict_policy(verification_data).verdict

        assert verdict == "CONCERNS"

    def test_advisory_concerns_are_notes(self):
        """Advisory concerns should be placed in Notes instead of tasks."""
        verification_data = VerificationData(
            provider_verdicts={"openai": {"verdict": "CONCERNS", "confidence": 70}},
            concerns=["Missing tests for edge cases", "Could add a clarifying comment"],
        )

        original_issue = OriginalIssueData(number=100, title="Add caching feature")

        followup = generate_followup_issue(
            verification_data=verification_data,
            original_issue=original_issue,
            pr_number=200,
            use_llm=False,
        )

        assert "Missing tests for edge cases" in followup.body
        assert "Could add a clarifying comment" in followup.body
        assert "- [ ] Address: Missing tests for edge cases" in followup.body
        assert "- [ ] Address: Could add a clarifying comment" not in followup.body
        assert "## Notes" in followup.body

    def test_split_high_confidence_requires_needs_human(self):
        """High-confidence CONCERNS in a split verdict should trigger needs-human labeling."""
        verification_data = VerificationData(
            provider_verdicts={
                "openai": {"verdict": "PASS", "confidence": 90},
                "anthropic": {"verdict": "CONCERNS", "confidence": 92},
            },
            concerns=["Missing test coverage"],
        )

        original_issue = OriginalIssueData(number=100, title="Add caching feature")

        followup = generate_followup_issue(
            verification_data=verification_data,
            original_issue=original_issue,
            pr_number=200,
            use_llm=False,
        )

        assert "needs-human" in followup.labels

    def test_generate_without_llm_missing_concerns_adds_rerun_task(self):
        """Missing concerns should yield a concrete re-verification task."""
        verification_data = VerificationData(
            provider_verdicts={"openai": {"verdict": "Unknown", "confidence": 0}},
            concerns=[
                "Verification output did not include extractable concerns; "
                "re-run verification to capture verifier-context.md and verifier-diff-summary.md."
            ],
            missing_concerns=True,
        )

        original_issue = OriginalIssueData(number=100, title="Add caching feature")

        followup = generate_followup_issue(
            verification_data=verification_data,
            original_issue=original_issue,
            pr_number=200,
            use_llm=False,
        )

        assert (
            "Re-run verification to capture verifier-context.md and verifier-diff-summary.md."
            in (followup.body)
        )

        decision = followup_issue_generator._format_code_change_decision(verification_data)
        assert "non-PASS output requires code changes: **no**" in decision
        assert "rerun verification with complete context" in decision

    def test_generate_without_llm_restores_verify_compare_sections(self):
        """Non-LLM output should keep analysis/evidence sections for downstream tooling."""
        verification_data = VerificationData(
            provider_verdicts={
                "openai": {
                    "verdict": "CONCERNS",
                    "confidence": 72,
                    "summary": "Missing regression coverage.",
                }
            },
            concerns=["Missing regression coverage."],
        )

        original_issue = OriginalIssueData(number=100, title="Add caching feature")

        followup = generate_followup_issue(
            verification_data=verification_data,
            original_issue=original_issue,
            pr_number=200,
            use_llm=False,
        )

        assert "## verify:compare Analysis" in followup.body
        assert "## verify:compare Evidence" in followup.body
        assert "Concern: Missing regression coverage." in followup.body
        assert "openai: CONCERNS @ 72% (Missing regression coverage.)" in followup.body

    def test_generate_without_llm_normalizes_provider_evidence_confidence(self):
        """Fractional provider confidences should render as percentages."""
        verification_data = VerificationData(
            provider_verdicts={
                "openai": {
                    "verdict": "CONCERNS",
                    "confidence": 0.92,
                    "summary": "Missing regression coverage.",
                }
            },
            concerns=["Missing regression coverage."],
        )
        original_issue = OriginalIssueData(number=100, title="Add caching feature")

        followup = generate_followup_issue(
            verification_data=verification_data,
            original_issue=original_issue,
            pr_number=200,
            use_llm=False,
        )

        assert "openai: CONCERNS @ 92%" in followup.body

    def test_includes_background_context(self):
        """Follow-up should include collapsible background section."""
        verification_data = VerificationData(
            provider_verdicts={"openai": {"verdict": "Needs Work", "confidence": 60}},
            concerns=["Test concern"],
            structural_issues=["Task format issue"],
        )

        original_issue = OriginalIssueData(number=100, title="Test")

        followup = generate_followup_issue(
            verification_data=verification_data,
            original_issue=original_issue,
            pr_number=200,
            use_llm=False,
        )

        assert "<details>" in followup.body
        assert "Structural Issues" in followup.body

    def test_why_section_explains_context(self):
        """Why section should explain the follow-up context."""
        verification_data = VerificationData(
            provider_verdicts={"openai": {"verdict": "Not Ready", "confidence": 45}},
            concerns=["Issue"],
            iteration_count=5,
            tasks_attempted=10,
            tasks_completed=7,
        )

        original_issue = OriginalIssueData(number=100, title="Test")

        followup = generate_followup_issue(
            verification_data=verification_data,
            original_issue=original_issue,
            pr_number=200,
            use_llm=False,
        )

        # Check why section contains relevant info
        assert "#200" in followup.body or "200" in followup.body
        assert "Not Ready" in followup.body
        assert "7" in followup.body and "10" in followup.body  # Completion stats


class TestRealWorldExample:
    """Test with real-world verification data (like issue #4287)."""

    def test_issue_4287_style_input(self):
        """Process data similar to issue #4287 from Trend_Model_Project."""
        verification_comment = """
## PR Verification Comparison

| Provider | Model | Verdict | Confidence |
|----------|-------|---------|------------|
| openai | gpt-4o | Not Ready | 52% |
| anthropic | claude-3.5-sonnet | Needs Work | 48% |

### Concerns

- Missing unit tests for new data processing functions
- Error handling doesn't cover all edge cases
- Configuration validation incomplete

### ⚠️ Issues Detected in Issue Structure

**Problem:** 52 tasks listed, many are code snippets not actionable work items

Agent ran 4 iterations before stopping.

Remaining unchecked items: 8 of 52
"""

        original_issue_body = """
## Why

Implement data processing pipeline for new input format.

## Scope

Create parsers and validators for JSON and CSV formats.

## Tasks

- [ ] Create JSON parser
- [ ] Create CSV parser
- [ ] Add validation layer
- [ ] Write unit tests

## Acceptance Criteria

- [ ] JSON parser handles nested objects up to 5 levels
- [ ] CSV parser supports custom delimiters
- [ ] All edge cases documented and tested
- [ ] Performance: process 1MB file in < 1 second
"""

        verification_data = extract_verification_data(verification_comment)
        original_issue = extract_original_issue_data(
            original_issue_body, issue_number=4184, title="Implement data processing pipeline"
        )

        followup = generate_followup_issue(
            verification_data=verification_data,
            original_issue=original_issue,
            pr_number=4200,
            use_llm=False,
        )

        # Verify structure is agent-ready
        assert "## Why" in followup.body
        assert "## Tasks" in followup.body
        assert "## Acceptance Criteria" in followup.body

        # Verify concerns are converted to tasks
        assert any("test" in line.lower() for line in followup.body.split("\n") if "[ ]" in line)

        # Verify original acceptance criteria carried forward
        assert any("JSON" in line or "CSV" in line for line in followup.body.split("\n"))

        # Verify background context is collapsible
        assert "<details>" in followup.body
        # Verify structural issues are captured in background
        assert "52" in followup.body or "structural" in followup.body.lower()


def test_build_llm_config_includes_standard_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "octo/repo")
    monkeypatch.setenv("GITHUB_RUN_ID", "999")
    monkeypatch.setenv("RUN_ID", "999")

    config = followup_issue_generator._build_llm_config(
        operation="generate_tasks",
        pr_number=42,
        issue_number=7,
    )

    metadata = config["metadata"]
    assert metadata["repo"] == "octo/repo"
    assert metadata["run_id"] == "999"
    assert metadata["issue_or_pr_number"] == "42"
    assert metadata["operation"] == "generate_tasks"
    assert metadata["pr_number"] == "42"
    assert metadata["issue_number"] == "7"

    tags = config["tags"]
    assert "workflows-agents" in tags
    assert "operation:generate_tasks" in tags
    assert "repo:octo/repo" in tags
    assert "issue_or_pr:42" in tags
    assert "run_id:999" in tags


def test_invoke_llm_passes_config_metadata(llm_config_sentinel) -> None:
    class DummyResponse:
        def __init__(self, content: str) -> None:
            self.content = content

    class DummyClient:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def invoke(self, *args: object, **kwargs: object) -> DummyResponse:
            self.calls.append(dict(kwargs))
            return DummyResponse("ok")

    client = DummyClient()
    result, trace_id, trace_url = followup_issue_generator._invoke_llm(
        "prompt",
        client,
        operation="generate_tasks",
        pr_number=111,
        issue_number=222,
    )

    expected_config = llm_config_sentinel(
        operation="generate_tasks",
        pr_number=111,
        issue_number=222,
    )

    assert result == "ok"
    assert trace_id is None  # No trace ID from DummyClient
    assert trace_url is None
    assert client.calls
    assert client.calls[0]["config"] == expected_config


def test_generate_with_llm_passes_config_metadata(llm_config_sentinel) -> None:
    class DummyResponse:
        def __init__(self, content: str) -> None:
            self.content = content

    class DummyClient:
        def __init__(self, responses: list[str]) -> None:
            self.responses = list(responses)
            self.calls: list[dict[str, object]] = []

        def invoke(self, *args: object, **kwargs: object) -> DummyResponse:
            self.calls.append(dict(kwargs))
            return DummyResponse(self.responses.pop(0))

    analysis_payload = {
        "rewritten_acceptance_criteria": [],
        "blockers_to_avoid": [],
        "concrete_tasks": [{"task": "Fix issue"}],
    }
    tasks_payload = {"tasks": ["Task 1"], "deferred": []}
    ac_payload = {"acceptance_criteria": ["AC 1"]}

    reasoning_client = DummyClient([json.dumps(analysis_payload)])
    standard_client = DummyClient([json.dumps(tasks_payload), json.dumps(ac_payload), "Issue body"])

    verification_data = VerificationData(
        provider_verdicts={"default": {"verdict": "FAIL", "confidence": 50}},
        concerns=["Missing tests"],
    )
    original_issue = OriginalIssueData(
        title="Original issue",
        number=99,
        tasks=["Do the thing"],
        acceptance_criteria=["AC 1"],
    )

    issue = followup_issue_generator._generate_with_llm(
        verification_data,
        original_issue,
        pr_number=123,
        codex_log=None,
        blocking_concerns=["Missing tests"],
        advisory_concerns=[],
        verdict="FAIL",
        needs_human_reason="",
        reasoning_client=reasoning_client,
        reasoning_model="o3-mini",
        standard_client=standard_client,
        standard_model="gpt-4o",
    )

    def expected_config(operation: str) -> dict[str, object]:
        return llm_config_sentinel(
            operation=operation,
            pr_number=123,
            issue_number=99,
        )

    assert issue.body == "Issue body"
    assert reasoning_client.calls[0]["config"] == expected_config("analyze_verification")
    assert standard_client.calls[0]["config"] == expected_config("generate_tasks")
    assert standard_client.calls[1]["config"] == expected_config("generate_acceptance_criteria")
    assert standard_client.calls[2]["config"] == expected_config("format_followup_issue")


@pytest.mark.parametrize(
    ("client_kind", "call_index", "operation"),
    [
        ("reasoning", 0, "analyze_verification"),
        ("standard", 0, "generate_tasks"),
        ("standard", 1, "generate_acceptance_criteria"),
        ("standard", 2, "format_followup_issue"),
    ],
)
def test_generate_with_llm_config_propagation(
    client_kind: str,
    call_index: int,
    operation: str,
    llm_config_sentinel,
) -> None:
    class DummyResponse:
        def __init__(self, content: str) -> None:
            self.content = content

    class DummyClient:
        def __init__(self, responses: list[str]) -> None:
            self.responses = list(responses)
            self.calls: list[dict[str, object]] = []

        def invoke(self, *args: object, **kwargs: object) -> DummyResponse:
            self.calls.append(dict(kwargs))
            return DummyResponse(self.responses.pop(0))

    analysis_payload = {
        "rewritten_acceptance_criteria": [],
        "blockers_to_avoid": [],
        "concrete_tasks": [{"task": "Fix issue"}],
    }
    tasks_payload = {"tasks": ["Task 1"], "deferred": []}
    ac_payload = {"acceptance_criteria": ["AC 1"]}

    reasoning_client = DummyClient([json.dumps(analysis_payload)])
    standard_client = DummyClient([json.dumps(tasks_payload), json.dumps(ac_payload), "Issue body"])

    verification_data = VerificationData(
        provider_verdicts={"default": {"verdict": "FAIL", "confidence": 50}},
        concerns=["Missing tests"],
    )
    original_issue = OriginalIssueData(
        title="Original issue",
        number=99,
        tasks=["Do the thing"],
        acceptance_criteria=["AC 1"],
    )

    followup_issue_generator._generate_with_llm(
        verification_data,
        original_issue,
        pr_number=123,
        codex_log=None,
        blocking_concerns=["Missing tests"],
        advisory_concerns=[],
        verdict="FAIL",
        needs_human_reason="",
        reasoning_client=reasoning_client,
        reasoning_model="o3-mini",
        standard_client=standard_client,
        standard_model="gpt-4o",
    )

    expected_config = llm_config_sentinel(
        operation=operation,
        pr_number=123,
        issue_number=99,
    )
    calls = reasoning_client.calls if client_kind == "reasoning" else standard_client.calls
    assert calls[call_index]["config"] == expected_config


@pytest.mark.parametrize(
    ("client_kind", "call_index", "operation"),
    [
        ("reasoning", 0, "analyze_verification"),
        ("standard", 0, "generate_tasks"),
        ("standard", 1, "generate_acceptance_criteria"),
        ("standard", 2, "format_followup_issue"),
    ],
)
def test_generate_with_llm_metadata_propagation(
    client_kind: str,
    call_index: int,
    operation: str,
    llm_metadata_sentinel,
) -> None:
    class DummyResponse:
        def __init__(self, content: str) -> None:
            self.content = content

    class DummyClient:
        def __init__(self, responses: list[str]) -> None:
            self.responses = list(responses)
            self.calls: list[dict[str, object]] = []

        def invoke(self, *args: object, **kwargs: object) -> DummyResponse:
            self.calls.append(dict(kwargs))
            return DummyResponse(self.responses.pop(0))

    analysis_payload = {
        "rewritten_acceptance_criteria": [],
        "blockers_to_avoid": [],
        "concrete_tasks": [{"task": "Fix issue"}],
    }
    tasks_payload = {"tasks": ["Task 1"], "deferred": []}
    ac_payload = {"acceptance_criteria": ["AC 1"]}

    reasoning_client = DummyClient([json.dumps(analysis_payload)])
    standard_client = DummyClient([json.dumps(tasks_payload), json.dumps(ac_payload), "Issue body"])

    verification_data = VerificationData(
        provider_verdicts={"default": {"verdict": "FAIL", "confidence": 50}},
        concerns=["Missing tests"],
    )
    original_issue = OriginalIssueData(
        title="Original issue",
        number=99,
        tasks=["Do the thing"],
        acceptance_criteria=["AC 1"],
    )

    followup_issue_generator._generate_with_llm(
        verification_data,
        original_issue,
        pr_number=123,
        codex_log=None,
        blocking_concerns=["Missing tests"],
        advisory_concerns=[],
        verdict="FAIL",
        needs_human_reason="",
        reasoning_client=reasoning_client,
        reasoning_model="o3-mini",
        standard_client=standard_client,
        standard_model="gpt-4o",
    )

    expected_metadata = llm_metadata_sentinel(
        operation=operation,
        pr_number=123,
        issue_number=99,
    )
    calls = reasoning_client.calls if client_kind == "reasoning" else standard_client.calls
    assert calls[call_index]["config"]["metadata"] == expected_metadata


def test_invoke_llm_typeerror_fallback_logs_and_retries(
    caplog: pytest.LogCaptureFixture,
    llm_typeerror_client_factory,
) -> None:
    class DummyResponse:
        def __init__(self, content: str) -> None:
            self.content = content

    client = llm_typeerror_client_factory(DummyResponse("ok"), message="bad config")
    caplog.set_level(logging.WARNING, logger=followup_issue_generator.__name__)

    result, trace_id, trace_url = followup_issue_generator._invoke_llm(
        "prompt",
        client,
        operation="generate_tasks",
        pr_number=101,
        issue_number=202,
    )

    assert result == "ok"
    assert trace_id is None  # No trace ID from DummyClient
    assert trace_url is None
    assert len(client.calls) == 2
    assert "config" in client.calls[0][1]
    assert "config" not in client.calls[1][1]
    assert "config/metadata fallback" in caplog.text
    assert "bad config" in caplog.text


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


# =================================================================================================
# `_invoke_llm` response normalisation.
#
# Ranked third in this repository by `escaped_defect_priority` and 36 statements unexercised in one
# nested function. What it normalises is the LLM's answer into the text that BECOMES a filed issue,
# so every failure here is silent by construction: a wrong normalisation still returns a string,
# the issue is still opened, and it contains a Python repr instead of prose.
#
# The list branch is not an edge case. Anthropic-style responses return content as a LIST OF
# BLOCKS, so that path is the ordinary one for a whole provider — and it was entirely unexercised.
#
# Driven through `_invoke_llm` with fake clients rather than by reaching into the closure: the
# function is nested, and extracting it would be a production change for a test's convenience.
# =================================================================================================


class _FakeResponse:
    def __init__(self, content):
        self.content = content


class _FakeClient:
    """Accepts the message-list signature, like a real LangChain client."""

    def __init__(self, response):
        self._response = response
        self.calls: list[tuple] = []

    def invoke(self, messages, config=None):
        self.calls.append((messages, config))
        return self._response


def _normalised(response) -> str:
    text, _trace_id, _trace_url = followup_issue_generator._invoke_llm(
        "a prompt",
        _FakeClient(response),
        operation="test",
        pr_number=1,
        issue_number=2,
    )
    return text


def test_a_plain_string_content_passes_through():
    assert _normalised(_FakeResponse("hello")) == "hello"


def test_anthropic_style_content_blocks_are_joined_into_text():
    """The ordinary response shape for a whole provider, and it was never exercised.

    Without this branch the caller receives `[{'type': 'text', 'text': ...}]` — a repr that is
    still a string, so the issue is still filed and still looks like output.
    """
    blocks = [
        {"type": "text", "text": "First half. "},
        {"type": "text", "text": "Second half."},
    ]
    assert _normalised(_FakeResponse(blocks)) == "First half. Second half."


def test_a_block_carrying_content_instead_of_text_is_read():
    assert _normalised(_FakeResponse([{"content": "from content"}])) == "from content"


def test_text_wins_over_content_when_a_block_has_both():
    """Both keys appear in the wild; picking the wrong one silently truncates the answer."""
    block = [{"text": "the answer", "content": "metadata, not the answer"}]
    assert _normalised(_FakeResponse(block)) == "the answer"


def test_bare_strings_in_the_list_are_kept():
    assert _normalised(_FakeResponse(["a", "b"])) == "ab"


def test_an_unrecognised_block_is_serialised_rather_than_dropped():
    """Dropping it would lose part of the answer with nothing to show that anything went missing.

    Serialising is ugly and visible, which is the right trade for a shape nobody anticipated.
    """
    out = _normalised(_FakeResponse([{"type": "tool_use", "id": "abc"}]))
    assert json.loads(out) == {"type": "tool_use", "id": "abc"}


def test_a_non_string_non_dict_item_is_stringified():
    assert _normalised(_FakeResponse([42])) == "42"


def test_a_list_that_normalises_to_nothing_falls_back_to_the_raw_content():
    """Empty output would read as "the model said nothing" rather than "this was not understood"."""
    out = _normalised(_FakeResponse([{"unknown": ""}, "   "]))
    assert out.strip() != "", "an unreadable response must not normalise to an empty string"


def test_dict_content_is_serialised_deterministically():
    """Sorted keys: two identical responses must not produce two different issue bodies."""
    out = _normalised(_FakeResponse({"b": 2, "a": 1}))
    assert out == '{"a": 1, "b": 2}'


def test_a_response_with_no_content_attribute_is_stringified():
    """Some clients return a bare string. Returning None here would file an empty issue."""
    assert _normalised("just a string") == "just a string"


def test_non_ascii_survives_normalisation():
    """`ensure_ascii=False` matters: escaped sequences would reach a human-readable issue body."""
    assert "café" in _normalised(_FakeResponse({"note": "café"}))


# =================================================================================================
# `_prepare_iteration_details` — ENTIRELY unexercised, and it is what tells the next agent what
# went wrong last time.
#
# Three return paths, and they are three different findings that must not be conflated:
#
#   1. no log at all            -> nothing was recorded
#   2. a log with no failures   -> something was recorded, and it went fine
#   3. failures                 -> here is what to avoid
#
# Collapsing 1 into 2 would tell an agent "previous iterations completed without recorded
# failures" when the truth is that nobody looked. It always returns a string, so every way of
# being wrong here is silent, and the cost lands on the next agent repeating the same mistake.
# =================================================================================================


def test_no_log_says_nothing_was_recorded():
    assert (
        followup_issue_generator._prepare_iteration_details("")
        == "No previous iteration details available."
    )


def test_a_clean_log_says_it_went_fine_which_is_not_the_same_thing():
    """The distinction that matters. "No log" and "a log showing success" are opposite facts."""
    out = followup_issue_generator._prepare_iteration_details("step one ok\nstep two ok\n")
    assert "completed without recorded failures" in out
    assert out != followup_issue_generator._prepare_iteration_details("")


def test_a_failure_line_is_reported_with_surrounding_context():
    """Two lines either side, because a bare error line rarely says what led to it."""
    log = "\n".join(f"line {n}" for n in range(1, 11))
    log = log.replace("line 6", "line 6 ERROR: the build failed")
    out = followup_issue_generator._prepare_iteration_details(log)
    assert "ERROR: the build failed" in out
    assert "line 4" in out and "line 8" in out, "context above and below must travel with it"
    assert "line 1" not in out, "context is bounded; the whole log is not the answer"


@pytest.mark.parametrize(
    "needle",
    [
        "error",
        "failed",
        "exception",
        "timeout",
        "could not",
        "unable to",
        "blocked by",
        "missing",
        "not found",
        "rejected",
        "invalid",
    ],
)
def test_every_declared_failure_word_is_actually_matched(needle):
    """The table is the contract. A word listed but not matched is a failure class that silently
    never reaches the next agent."""
    out = followup_issue_generator._prepare_iteration_details(f"something {needle} here")
    assert "completed without recorded failures" not in out
    assert needle in out.lower()


def test_matching_is_case_insensitive():
    """Real logs shout. `ERROR:` and `Timeout` must not slip past a lowercase table."""
    out = followup_issue_generator._prepare_iteration_details("FATAL: Connection TIMEOUT reached")
    assert "TIMEOUT" in out


def test_identical_context_blocks_are_not_repeated():
    """A retry loop emits the same failure many times; five copies of one block crowd out the
    other four contexts the reader is allowed to see."""
    log = "\n".join(["setup", "error: same thing", "teardown"] * 4)
    out = followup_issue_generator._prepare_iteration_details(log)
    assert out.count("error: same thing") < 4


def test_at_most_five_failure_contexts_are_included():
    """A cap, because this text is pasted into an issue body a human and an agent both read."""
    log = "\n".join(f"distinct error number {n}" for n in range(30))
    out = followup_issue_generator._prepare_iteration_details(log)
    assert out.count("```") <= 12, "five fenced blocks is ten fences, plus slack for formatting"


def test_the_output_is_fenced_so_it_survives_markdown():
    """This lands in an issue body. Unfenced log text renders as broken markdown, and a stack
    trace full of underscores and asterisks becomes unreadable."""
    out = followup_issue_generator._prepare_iteration_details("error: *boom* _here_")
    assert "```" in out
    assert "*boom*" in out


def test_extract_verification_data_preserves_supported_mixed_formats() -> None:
    """Malformed table rows must not hide later concerns or an @-style verdict."""
    comment = """
| Provider | Model | Verdict | Confidence |
| --- | --- | --- | --- |
| incomplete | only-two-columns |
| Provider | repeated header | PASS | 100% |

Verdict: Needs Work @0.5
- **Concerns:**
  - This concern is long enough to retain
  - tiny
### Unique Insights
- github-models: A useful insight that is long enough; Another useful finding here
## Next
Non-actionable items found:
- `Requires a human approval`
"""

    data = extract_verification_data(comment)

    assert data.provider_verdicts["default"] == {"verdict": "Needs Work", "confidence": 50}
    assert "This concern is long enough to retain" in data.concerns
    assert "A useful insight that is long enough" in data.concerns
    assert "Another useful finding here" in data.concerns
    assert data.non_actionable_items == ["Requires a human approval"]


def test_json_and_markdown_helpers_preserve_machine_and_human_output() -> None:
    assert followup_issue_generator._extract_json('prefix {"task": 1}') == {"task": 1}
    assert followup_issue_generator._extract_json('```json\n{"task": 1}\n```') == {"task": 1}
    assert followup_issue_generator._extract_json("not json") == {}
    assert followup_issue_generator._strip_markdown_fence("```markdown\nbody\n```") == "body"
    assert followup_issue_generator._strip_markdown_fence("body") == "body"


ISSUE_6041_FENCE_EXAMPLE_BODY = """## Tasks
```markdown
## Summary
- [ ] Example task inside fence
```
- [ ] Ship fence-aware parsing

## Acceptance Criteria
- [ ] Named regression test passes

```markdown
- [ ] Example criterion inside fence
```
"""

ISSUE_6041_JSON_WITH_FENCE_CHARS = '```json\n{"msg": "value with ``` fence chars"}\n```'


def _issue_6041_assert_tasks_heading_inside_fence_does_not_split_section() -> None:
    sections = followup_issue_generator._parse_sections(ISSUE_6041_FENCE_EXAMPLE_BODY)
    assert followup_issue_generator._parse_checklist(sections["tasks"]) == [
        "Ship fence-aware parsing"
    ]


def _issue_6041_assert_acceptance_checkbox_inside_fence_is_ignored() -> None:
    sections = followup_issue_generator._parse_sections(ISSUE_6041_FENCE_EXAMPLE_BODY)
    assert followup_issue_generator._parse_checklist(sections["acceptance"]) == [
        "Named regression test passes"
    ]


def _issue_6041_assert_extract_json_with_fence_chars_in_string() -> None:
    assert followup_issue_generator._extract_json(ISSUE_6041_JSON_WITH_FENCE_CHARS) == {
        "msg": "value with ``` fence chars"
    }


def test_code_fences_do_not_change_sections_or_json() -> None:
    """Regression for #6041: fenced examples must not alter section or JSON parsing.

    Covers (1) a ``## Summary`` heading inside a Tasks fence must not end the Tasks
    section, (2) a fenced checkbox under Acceptance Criteria must not become a
    criterion, and (3) ``_extract_json`` must decode JSON whose string values contain
    literal fence markers.
    """
    _issue_6041_assert_tasks_heading_inside_fence_does_not_split_section()
    _issue_6041_assert_acceptance_checkbox_inside_fence_is_ignored()

    data = followup_issue_generator.extract_original_issue_data(ISSUE_6041_FENCE_EXAMPLE_BODY)
    assert data.tasks == ["Ship fence-aware parsing"]
    assert data.acceptance_criteria == ["Named regression test passes"]

    _issue_6041_assert_extract_json_with_fence_chars_in_string()


def test_commonmark_code_fence_variants_are_respected() -> None:
    """Tilde fences, longer nested fences, info strings, and inline spans obey CommonMark."""
    body = """```markdown
## Tasks
- [ ] Preamble fence before any section must be ignored
```

## Tasks
````markdown
## Summary
```python
# nested shorter fence and info string must not close outer fence
```
- [ ] Still inside four-backtick fence
````
- [ ] Keep task after four-backtick fence
- [ ] Inline ```code``` span stays a real task

## Acceptance Criteria
~~~markdown
```
- [ ] Backticks cannot close a tilde fence
~~~
- [ ] Keep criterion after tilde fence
"""
    data = followup_issue_generator.extract_original_issue_data(body)
    assert data.tasks == [
        "Keep task after four-backtick fence",
        "Inline ```code``` span stays a real task",
    ]
    assert data.acceptance_criteria == ["Keep criterion after tilde fence"]


def test_extract_json_logs_when_object_cannot_be_decoded(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger=followup_issue_generator.LOGGER.name):
        assert followup_issue_generator._extract_json("not json") == {}
        assert followup_issue_generator._extract_json("{not valid}") == {}
    assert any("No JSON object found" in record.message for record in caplog.records)
    assert any("Failed to parse JSON" in record.message for record in caplog.records)


def test_extract_json_with_prose_containing_braces_before_json() -> None:
    """Regression for #6041: _extract_json must handle prose containing {...} before valid JSON."""
    # Prose with invalid braces followed by valid JSON
    text1 = 'The analysis shows: {the result} and then the JSON: {"key": "value"}'
    assert followup_issue_generator._extract_json(text1) == {"key": "value"}

    # Prose with braces and then fenced JSON with fence chars in string
    text2 = """Some text with {curly braces} before the JSON
```json
{"msg": "value with ``` fence chars"}
```"""
    assert followup_issue_generator._extract_json(text2) == {"msg": "value with ``` fence chars"}

    # Multiple invalid braces before valid JSON
    text3 = '{invalid} {also invalid} {"valid": "data"}'
    assert followup_issue_generator._extract_json(text3) == {"valid": "data"}


def _legacy_extract_json_without_raw_decode(text: str) -> dict[str, object]:
    """Pre-#6041 JSON extraction that splits at the first closing fence."""
    json_match = re.search(r"```(?:json)?\s*\n?([\s\S]*?)\n?```", text)
    if json_match:
        text = json_match.group(1)
    text = text.strip()
    if not text.startswith("{"):
        start = text.find("{")
        if start >= 0:
            text = text[start:]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {}


def test_deliberate_break_removing_fence_handling_fails_named_test(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Acceptance for #6041: removing fence handling must fail the named regression test."""
    # Break 1 & 2: disabling fence tracking breaks section-heading and checklist parsing.
    with monkeypatch.context() as patched:
        patched.setattr(
            followup_issue_generator,
            "_match_fence_toggle",
            lambda _line, _active: (None, False),
        )
        with pytest.raises(AssertionError):
            _issue_6041_assert_tasks_heading_inside_fence_does_not_split_section()
        with pytest.raises(AssertionError):
            _issue_6041_assert_acceptance_checkbox_inside_fence_is_ignored()
        with pytest.raises(AssertionError):
            test_code_fences_do_not_change_sections_or_json()

    # Break 3: restoring regex fence extraction breaks JSON strings containing fence chars.
    with monkeypatch.context() as patched:
        patched.setattr(
            followup_issue_generator,
            "_extract_json",
            _legacy_extract_json_without_raw_decode,
        )
        with pytest.raises(AssertionError):
            _issue_6041_assert_extract_json_with_fence_chars_in_string()
        with pytest.raises(AssertionError):
            test_code_fences_do_not_change_sections_or_json()

    # Restored implementation passes the named regression test.
    test_code_fences_do_not_change_sections_or_json()


def test_append_advisory_notes_only_adds_a_single_notes_section() -> None:
    body = followup_issue_generator._append_advisory_notes("## Why\nbody", ["Consider docs"])

    assert "## Notes" in body
    assert "- Consider docs" in body
    assert followup_issue_generator._append_advisory_notes(body, ["Another note"]) == body
    assert followup_issue_generator._append_advisory_notes("body", []) == "body"


def test_disposition_reports_absent_structured_provider_evidence() -> None:
    disposition = generate_disposition_comment(VerificationData(), pr_number=12)

    assert "No structured non-PASS provider output was extracted." in disposition
    assert "### Decision" in disposition


def test_main_reads_file_inputs_and_writes_json_output(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    verification = tmp_path / "verification.md"
    issue = tmp_path / "issue.md"
    codex_log = tmp_path / "codex.jsonl"
    output = tmp_path / "followup.json"
    verification.write_text("Verdict: PASS @100%")
    issue.write_text("## Tasks\n- [ ] Do work")
    codex_log.write_text("iteration complete")

    captured: dict[str, object] = {}

    def fake_generate(**kwargs: object) -> followup_issue_generator.FollowupIssue:
        captured.update(kwargs)
        return followup_issue_generator.FollowupIssue("Generated", "Generated body", ["follow-up"])

    monkeypatch.setattr(followup_issue_generator, "generate_followup_issue", fake_generate)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "followup_issue_generator.py",
            "--pr-number",
            "123",
            "--verification-comment",
            str(verification),
            "--original-issue",
            str(issue),
            "--codex-log",
            str(codex_log),
            "--json",
            "--output",
            str(output),
        ],
    )

    assert followup_issue_generator.main() == 0
    assert json.loads(output.read_text()) == {
        "title": "Generated",
        "body": "Generated body",
        "labels": ["follow-up"],
    }
    assert captured["codex_log"] == "iteration complete"
    assert captured["original_issue"].tasks == ["Do work"]
    assert captured["verification_data"].provider_verdicts == {
        "default": {"verdict": "PASS", "confidence": 100}
    }


def test_main_reads_verification_from_standard_input(
    monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("Verdict: PASS @100%"))
    monkeypatch.setattr(
        sys,
        "argv",
        ["followup_issue_generator.py", "--pr-number", "123", "--no-llm"],
    )

    assert followup_issue_generator.main() == 0
    captured = capsys.readouterr()
    assert "# [Follow-up]" in captured.out
    assert "Extracted 1 provider verdicts" in captured.err


def test_main_bounds_concern_diagnostics_without_truncating_generated_tasks(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    concerns = [
        "Repair malformed record handling " + "without losing valid rows " * 4,
        "Preserve timestamps when parsing valid records",
        "Report invalid records with their original line numbers",
        "Keep processing records after encountering an invalid row",
    ]
    verification = "Verdict: FAIL @100%\n### Concerns\n" + "\n".join(
        f"- {concern}" for concern in concerns
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "followup_issue_generator.py",
            "--pr-number",
            "123",
            "--verification-comment",
            verification,
            "--original-issue",
            "## Tasks\n- [ ] Repair parser\n## Acceptance Criteria\n- [ ] Keep valid rows",
            "--no-llm",
            "--json",
        ],
    )

    assert followup_issue_generator.main() == 0

    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert "Sample concerns:\n" in captured.err
    samples = [line for line in captured.err.splitlines() if line.startswith("  - ")]
    assert samples == [f"  - {concern[:80]}..." for concern in concerns[:3]]
    for concern in concerns:
        assert f"- [ ] Address: {concern.strip()}" in result["body"]
    assert "- [ ] Keep valid rows" in result["body"]


def test_generate_followup_without_available_clients_preserves_actionable_feedback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing clients must still produce a useful follow-up from verifier evidence."""
    requested_clients = []

    def unavailable_client(*, reasoning):
        requested_clients.append(reasoning)
        return None

    monkeypatch.setattr(followup_issue_generator, "_get_followup_client", unavailable_client)

    result = generate_followup_issue(
        VerificationData(
            provider_verdicts={"default": {"verdict": "FAIL", "confidence": 100}},
            concerns=["Fix the failing parser"],
        ),
        OriginalIssueData(number=42, title="Parser", acceptance_criteria=["Parse valid input"]),
        pr_number=123,
    )

    assert requested_clients == [True, False]
    assert "- [ ] Fix the failing parser" in result.body
    assert "- [ ] Parse valid input" in result.body
    assert "- Original PR: #123" in result.body
    assert "- Parent issue: #42" in result.body
    assert result.labels == ["follow-up", "agents:optimize"]


@pytest.mark.parametrize("available", ["both", "reasoning", "standard"])
def test_generate_followup_routes_available_clients_without_losing_model_identity(
    monkeypatch: pytest.MonkeyPatch, available: str
) -> None:
    reasoning_client = object()
    standard_client = object()
    clients = {
        True: (reasoning_client, "reasoning-model") if available != "standard" else None,
        False: (standard_client, "standard-model") if available != "reasoning" else None,
    }
    monkeypatch.setattr(
        followup_issue_generator, "_get_followup_client", lambda *, reasoning: clients[reasoning]
    )
    verification_data = VerificationData(
        provider_verdicts={"default": {"verdict": "FAIL", "confidence": 100}},
        concerns=["Fix the failing parser"],
    )
    original_issue = OriginalIssueData(number=42, title="Parser")
    captured = {}
    expected = followup_issue_generator.FollowupIssue("Follow-up", "Body", ["follow-up"])

    def generate(*args, **kwargs):
        captured.update(kwargs)
        captured["args"] = args
        return expected

    monkeypatch.setattr(followup_issue_generator, "_generate_with_llm", generate)

    result = generate_followup_issue(
        verification_data, original_issue, pr_number=123, codex_log="prior failure"
    )

    assert result is expected
    assert captured["args"] == (verification_data, original_issue, 123, "prior failure")
    assert captured["reasoning_client"] is (
        standard_client if available == "standard" else reasoning_client
    )
    assert captured["standard_client"] is (
        reasoning_client if available == "reasoning" else standard_client
    )
    assert captured["reasoning_model"] == (
        "standard-model" if available == "standard" else "reasoning-model"
    )
    assert captured["standard_model"] == (
        "reasoning-model" if available == "reasoning" else "standard-model"
    )
    assert captured["blocking_concerns"] == ["Fix the failing parser"]
    assert captured["advisory_concerns"] == []
    assert captured["verdict"] == "FAIL"


@pytest.mark.parametrize(
    ("pr_number", "issue_number", "env", "expected_number", "expected_run"),
    [
        (7, 9, {"PR_NUMBER": "11", "GITHUB_RUN_ID": "run-1", "RUN_ID": "run-2"}, "7", "run-1"),
        (None, 9, {"PR_NUMBER": "11", "RUN_ID": "run-2"}, "9", "run-2"),
        (None, None, {"PR_NUMBER": "11", "ISSUE_NUMBER": "13"}, "11", "unknown"),
        (None, None, {"PR_NUMBER": "invalid", "ISSUE_NUMBER": "13"}, "13", "unknown"),
        (None, None, {"PR_NUMBER": "invalid", "ISSUE_NUMBER": "invalid"}, "unknown", "unknown"),
        (None, None, {}, "unknown", "unknown"),
    ],
    ids=["explicit-pr", "explicit-issue", "env-pr", "env-issue", "invalid-env", "missing-env"],
)
def test_followup_metadata_fallback_preserves_context_and_number_precedence(
    monkeypatch: pytest.MonkeyPatch, pr_number, issue_number, env, expected_number, expected_run
) -> None:
    monkeypatch.setitem(sys.modules, "tools.llm_provider", None)
    for name in ("GITHUB_REPOSITORY", "GITHUB_RUN_ID", "RUN_ID", "PR_NUMBER", "ISSUE_NUMBER"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    if env:
        monkeypatch.setenv("GITHUB_REPOSITORY", "example/project")
    expected_repo = "example/project" if env else "unknown"

    config = followup_issue_generator._build_llm_config(
        operation="followup", pr_number=pr_number, issue_number=issue_number
    )

    assert config == {
        "metadata": {
            "repo": expected_repo,
            "run_id": expected_run,
            "issue_or_pr_number": expected_number,
            "operation": "followup",
            "pr_number": str(pr_number) if pr_number is not None else None,
            "issue_number": str(issue_number) if issue_number is not None else None,
        },
        "tags": [
            "workflows-agents",
            "operation:followup",
            f"repo:{expected_repo}",
            f"issue_or_pr:{expected_number}",
            f"run_id:{expected_run}",
        ],
    }


@pytest.mark.parametrize("accepts_config", [True, False], ids=["configured", "fallback"])
def test_invoke_without_langchain_uses_plain_prompts_and_preserves_output(
    monkeypatch: pytest.MonkeyPatch, accepts_config: bool
) -> None:
    monkeypatch.setitem(sys.modules, "langchain_core.messages", None)
    monkeypatch.setitem(sys.modules, "tools.llm_provider", None)
    monkeypatch.setattr(followup_issue_generator, "_build_llm_config", lambda **_: {"tags": []})
    calls = []

    def invoke(prompt, **kwargs):
        calls.append((prompt, kwargs))
        if kwargs and not accepts_config:
            raise TypeError("config unsupported")
        return SimpleNamespace(content=42)

    result = followup_issue_generator._invoke_llm(
        "plain prompt",
        SimpleNamespace(invoke=invoke),
        operation="generate_tasks",
        pr_number=123,
        issue_number=42,
    )

    assert result == ("42", None, None)
    assert calls == [("plain prompt", {"config": {"tags": []}})] + (
        [] if accepts_config else [("plain prompt", {})]
    )


def test_invoke_without_langchain_reports_plain_prompt_failure_with_cause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "langchain_core.messages", None)
    monkeypatch.setattr(followup_issue_generator, "_build_llm_config", lambda **_: {})
    failure = ValueError("plain prompts unsupported")
    calls = []

    def invoke(prompt, **kwargs):
        calls.append((prompt, kwargs))
        if "config" in kwargs:
            raise TypeError("config unsupported")
        raise failure

    with pytest.raises(RuntimeError, match="Install langchain-core") as caught:
        followup_issue_generator._invoke_llm(
            "plain prompt",
            SimpleNamespace(invoke=invoke),
            operation="generate_tasks",
            pr_number=123,
            issue_number=42,
        )

    assert caught.value.__cause__ is failure
    assert calls == [("plain prompt", {"config": {}}), ("plain prompt", {})]


@pytest.mark.parametrize("trace_failure", ["missing-module", "extract-error"])
def test_trace_failures_preserve_generated_text_and_log_the_cause(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, trace_failure: str
) -> None:
    monkeypatch.setattr(followup_issue_generator, "_build_llm_config", lambda **_: {})
    if trace_failure == "missing-module":
        monkeypatch.setitem(sys.modules, "tools.llm_provider", None)
        expected_log = "tools.llm_provider not available for trace extraction"
    else:
        provider = ModuleType("tools.llm_provider")

        def extract_trace_id(response):
            raise RuntimeError("trace response malformed")

        provider.extract_trace_id = extract_trace_id
        provider.derive_langsmith_trace_url = lambda trace_id: f"https://example.test/{trace_id}"
        monkeypatch.setitem(sys.modules, "tools.llm_provider", provider)
        expected_log = "Failed to extract trace ID: trace response malformed"
    caplog.set_level(logging.DEBUG, logger=followup_issue_generator.__name__)

    result = followup_issue_generator._invoke_llm(
        "prompt",
        _FakeClient(_FakeResponse("useful issue body")),
        operation="format_followup_issue",
        pr_number=123,
        issue_number=42,
    )

    assert result == ("useful issue body", None, None)
    assert expected_log in caplog.text


@pytest.mark.parametrize("has_tasks_and_traces", [True, False], ids=["populated", "empty"])
def test_llm_rounds_forward_evidence_and_assemble_issue_with_optional_traces(
    monkeypatch: pytest.MonkeyPatch, has_tasks_and_traces: bool
) -> None:
    task = "Repair parser handling of incomplete records without dropping valid following rows"
    analysis = {
        "concrete_tasks": [{"task": task}] if has_tasks_and_traces else [],
        "rewritten_acceptance_criteria": ["Valid records survive malformed input"],
        "blockers_to_avoid": ["Do not discard the whole batch"],
    }
    tasks = {"tasks": ["Add parser regression"], "deferred": ["Inspect live records"]}
    acceptance = {"acceptance_criteria": ["Parser preserves the valid row"]}
    responses = {
        "analyze_verification": json.dumps(analysis),
        "generate_tasks": json.dumps(tasks),
        "generate_acceptance_criteria": json.dumps(acceptance),
        "format_followup_issue": "```markdown\n## Why\nRepair the parser.\n```",
    }
    reasoning_client, standard_client = object(), object()
    calls = []

    def invoke(prompt, client, *, operation, pr_number, issue_number):
        calls.append((operation, client, pr_number, issue_number, prompt))
        trace_url = f"https://example.test/{operation}" if has_tasks_and_traces else None
        return responses[operation], None, trace_url

    monkeypatch.setattr(followup_issue_generator, "_invoke_llm", invoke)

    issue = followup_issue_generator._generate_with_llm(
        VerificationData(structural_issues=["Acceptance criteria were ambiguous"]),
        OriginalIssueData(number=42, tasks=["Repair parser"]),
        pr_number=123,
        codex_log="error: rejected valid row",
        blocking_concerns=["Parser discarded valid records"],
        advisory_concerns=["Consider a clearer comment"],
        verdict="FAIL",
        needs_human_reason="",
        reasoning_client=reasoning_client,
        reasoning_model="reasoning-model",
        standard_client=standard_client,
        standard_model="standard-model",
    )

    assert [call[:4] for call in calls] == [
        (operation, reasoning_client if index == 0 else standard_client, 123, 42)
        for index, operation in enumerate(responses)
    ]
    assert "error: rejected valid row" in calls[0][4]
    assert "Parser discarded valid records" in calls[0][4]
    assert json.dumps(analysis, indent=2) in calls[1][4]
    assert "- [ ] Repair parser" in calls[1][4]
    assert json.dumps(tasks["tasks"], indent=2) in calls[2][4]
    assert json.dumps(analysis["rewritten_acceptance_criteria"], indent=2) in calls[2][4]
    for payload in (tasks["tasks"], tasks["deferred"], acceptance["acceptance_criteria"]):
        assert json.dumps(payload, indent=2) in calls[3][4]
    assert "Acceptance criteria were ambiguous" in calls[3][4]
    assert "Do not discard the whole batch" in calls[3][4]
    focus = task[:50] if has_tasks_and_traces else "verification concerns"
    assert issue.title == f"[Follow-up] {focus} (PR #123)"
    assert issue.labels == ["follow-up", "agents:optimize"]
    assert issue.body.startswith("## Why\nRepair the parser.")
    assert "```markdown" not in issue.body
    assert "- Consider a clearer comment" in issue.body
    if has_tasks_and_traces:
        for operation in responses:
            assert f"<!-- LangSmith {operation}: https://example.test/{operation} -->" in issue.body
    else:
        assert "<!-- LangSmith" not in issue.body


def test_structured_followup_keeps_structural_findings_and_caps_non_actionable_history() -> None:
    issue = generate_followup_issue(
        VerificationData(
            provider_verdicts={"default": {"verdict": "FAIL", "confidence": 100}},
            concerns=["Fix the parser"],
            structural_issues=["Acceptance criteria lacked a parser example"],
            non_actionable_items=[f"Manual investigation {index}" for index in range(7)],
        ),
        OriginalIssueData(number=42, title="Parser"),
        pr_number=123,
        use_llm=False,
    )

    assert "### Structural Issues Detected\n\n- Acceptance criteria lacked a parser example" in (
        issue.body
    )
    assert "### Non-actionable Items Encountered" in issue.body
    for index in range(5):
        assert f"- `Manual investigation {index}`" in issue.body
    assert "Manual investigation 5" not in issue.body
    assert "Manual investigation 6" not in issue.body


def test_confidence_helpers_preserve_empty_integer_and_percent_provider_edges() -> None:
    assert followup_issue_generator._parse_confidence_value("") == 0
    assert followup_issue_generator._coerce_confidence_percent(87.0) == 87

    data = VerificationData(confidence_percent_providers={"openai"})
    assert (
        followup_issue_generator._provider_confidence_percent(data, "openai", "not-a-number") == 0
    )
    assert followup_issue_generator._provider_confidence_percent(data, "openai", float("nan")) == 0

    policy_data = VerificationData(
        provider_verdicts={"openai": {"verdict": "CONCERNS", "confidence": "bad-percent"}},
        confidence_percent_providers={"openai"},
    )
    policy = followup_issue_generator._resolve_verdict_policy(policy_data)
    assert policy.selected_confidence == 0.0


def test_advisory_unfalsifiable_and_spurious_concern_filters() -> None:
    assert followup_issue_generator._is_advisory_concern(
        "Cannot verify the runtime behavior from code review alone"
    )
    data = extract_verification_data("""
Verdict: Not Ready
### Concerns
- 10 verification concerns
- Parser drops valid rows when a trailing delimiter is present
""")
    assert data.provider_verdicts["default"]["verdict"] == "Not Ready"
    assert "10 verification concerns" not in data.concerns
    assert any("Parser drops valid rows" in concern for concern in data.concerns)


def test_missing_concerns_note_triggers_for_empty_body_and_blank_verdicts() -> None:
    assert followup_issue_generator._should_add_missing_concerns_note("", {})
    assert followup_issue_generator._should_add_missing_concerns_note(
        "body without verdicts", {"openai": {"verdict": "   ", "confidence": 0}}
    )


def test_strip_checkbox_preserves_non_list_text() -> None:
    assert followup_issue_generator._strip_checkbox("plain acceptance criterion text") == (
        "plain acceptance criterion text"
    )


def test_budget_followup_tasks_stops_when_next_task_would_exceed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # budget = EVAL_FOLLOW_UP_BUDGET_TOKENS // 4 = 5
    monkeypatch.setattr(followup_issue_generator, "EVAL_FOLLOW_UP_BUDGET_TOKENS", 20)

    def estimate(value: str) -> int:
        if "first" in value:
            return 3
        if "second" in value:
            return 3
        return 1

    monkeypatch.setattr(followup_issue_generator, "estimate_tokens", estimate)

    selected = followup_issue_generator._budget_followup_tasks(
        ["first task", "second task within alone", "third"]
    )

    assert selected == ["first task"]


def test_truncate_task_to_budget_returns_task_when_already_within_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(followup_issue_generator, "estimate_tokens", lambda value: 2)
    assert followup_issue_generator._truncate_task_to_budget("short task", 10) == "short task"


def test_code_change_decision_skips_split_and_advisory_only_concerns() -> None:
    split = VerificationData(
        provider_verdicts={
            "openai": {"verdict": "PASS", "confidence": 90},
            "anthropic": {"verdict": "CONCERNS", "confidence": 40},
        },
        concerns=["Could clarify the helper docstring"],
    )
    decision = followup_issue_generator._format_code_change_decision(split)
    assert "non-PASS output requires code changes: **no**" in decision
    assert "no code follow-up is required" in decision

    advisory_only = VerificationData(
        provider_verdicts={"openai": {"verdict": "CONCERNS", "confidence": 70}},
        concerns=["Consider renaming the helper for clarity"],
    )
    advisory_decision = followup_issue_generator._format_code_change_decision(advisory_only)
    assert "non-PASS output requires code changes: **no**" in advisory_decision


def test_build_why_section_resolves_verdict_when_omitted() -> None:
    why = followup_issue_generator._build_why_section(
        VerificationData(provider_verdicts={"openai": {"verdict": "FAIL", "confidence": 100}}),
        OriginalIssueData(number=42, title="Parser"),
        pr_number=123,
    )
    assert "verdict: **FAIL**" in why


def test_invoke_llm_records_langsmith_trace_url(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(followup_issue_generator, "_build_llm_config", lambda **_: {})
    provider = ModuleType("tools.llm_provider")
    provider.extract_trace_id = lambda response: "trace-123"
    provider.derive_langsmith_trace_url = lambda trace_id: f"https://smith.test/{trace_id}"
    monkeypatch.setitem(sys.modules, "tools.llm_provider", provider)
    caplog.set_level(logging.INFO, logger=followup_issue_generator.__name__)

    text, trace_id, trace_url = followup_issue_generator._invoke_llm(
        "prompt",
        _FakeClient(_FakeResponse("body")),
        operation="format_followup_issue",
        pr_number=123,
        issue_number=42,
    )

    assert (text, trace_id, trace_url) == ("body", "trace-123", "https://smith.test/trace-123")
    assert "LangSmith trace: https://smith.test/trace-123" in caplog.text


def test_get_followup_client_falls_back_when_reasoning_model_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []
    fallback_client = object()

    def build_client(*, model=None, provider=None):
        calls.append((model, provider))
        if model == "o3-mini":
            return None
        return SimpleNamespace(client=fallback_client, model="gpt-fallback", provider="auto")

    monkeypatch.setenv("FOLLOWUP_REASONING_MODEL", "o3-mini")
    monkeypatch.setattr(followup_issue_generator, "build_client", build_client)

    resolved = followup_issue_generator._get_followup_client(reasoning=True)

    assert resolved == (fallback_client, "gpt-fallback")
    assert calls == [("o3-mini", "openai"), (None, None)]


def test_main_guard_blocked_writes_markdown_output_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    injection_samples: list[dict[str, str]],
) -> None:
    raw = injection_samples[0]["text"]
    output_path = tmp_path / "guard-blocked.md"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "followup_issue_generator.py",
            "--pr-number",
            "123",
            "--verification-comment",
            raw,
            "--original-issue",
            "Original issue body",
            "--output",
            str(output_path),
        ],
    )

    exit_code = followup_issue_generator.main()
    written = output_path.read_text()

    assert exit_code == 0
    assert written.startswith("# ")
    assert "Human review" in written
    assert "```json" not in written


# Continues issue #3956's Orchestrator-ranked target (escaped-defect priority, then churn,
# then uncovered mass): scripts/langchain/followup_issue_generator.py.


def test_concern_label_and_insights_skip_short_and_spurious_fragments() -> None:
    """Plain Concerns:/Unique Insights paths drop short bullets and spurious tallies."""
    data = extract_verification_data("""
Verdict: CONCERNS @ 70%

Concerns:
- tiny
- not dash line should be ignored by the label matcher preamble
- Parser rejects empty pension rows when the CSV trailer is truncated
- Parser rejects empty pension rows when the CSV trailer is truncated

### Unique Insights
plain prose without a dash is ignored
- github-models: short; Fails when the import trailer omits the closing delimiter
- 5 unchecked tasks remain after the follow-up round
""")

    assert data.provider_verdicts["default"]["verdict"] == "CONCERNS"
    assert "tiny" not in data.concerns
    assert "short" not in {c.lower() for c in data.concerns}
    assert not any("unchecked tasks" in c.lower() for c in data.concerns)
    pension = [c for c in data.concerns if "Parser rejects empty pension rows" in c]
    assert len(pension) == 1
    assert any("import trailer omits the closing delimiter" in c for c in data.concerns)


def test_parse_checklist_skips_direct_checkbox_placeholders_and_non_list_lines() -> None:
    """Direct checkbox lines (no list marker) and plain prose must not leak into tasks."""
    lines = [
        "[ ] _Not provided._",
        "[ ] ab",
        "[ ] Add focused regression for the trailer parser",
        "not a list item at all",
        "- plain list without checkbox still counts when long enough",
    ]

    assert followup_issue_generator._parse_checklist(lines) == [
        "Add focused regression for the trailer parser",
        "plain list without checkbox still counts when long enough",
    ]


def test_select_followup_acceptance_criteria_keeps_all_when_feedback_mentions_sync() -> None:
    """When verifier feedback itself discusses workflow sync, keep mixed criteria intact."""
    original_issue = OriginalIssueData(
        title="Mixed consumer and workflow follow-up",
        number=42,
        tasks=[],
        acceptance_criteria=[
            "Database migrations preserve existing records",
            "Workflow template sync PRs are merged across consumers",
        ],
    )
    verification_data = VerificationData(
        concerns=["Workflow template sync PRs were not merged for the consumer"],
    )

    selected = _select_followup_acceptance_criteria(original_issue, verification_data)

    assert selected == [
        "Database migrations preserve existing records",
        "Workflow template sync PRs are merged across consumers",
    ]


def test_select_followup_acceptance_criteria_falls_back_when_mixed_filter_empties(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Defensive fallback: keep original criteria when mixed detection disagrees with filtering."""
    original_issue = OriginalIssueData(
        title="Workflow-only criteria under inconsistent mixed detection",
        number=42,
        tasks=[],
        acceptance_criteria=[
            "Workflow template sync PRs are merged across consumers",
            "Synced scripts stay aligned with the Workflows template",
        ],
    )
    verification_data = VerificationData(concerns=["Database rows were not preserved"])
    monkeypatch.setattr(
        followup_issue_generator,
        "_has_mixed_repo_and_workflow_acceptance_criteria",
        lambda _issue: True,
    )

    selected = _select_followup_acceptance_criteria(original_issue, verification_data)

    assert selected == [
        "Workflow template sync PRs are merged across consumers",
        "Synced scripts stay aligned with the Workflows template",
    ]


def test_module_main_entrypoint_invokes_main(
    tmp_path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Running the module as __main__ must call main() and exit with its return code."""
    import runpy

    verification_path = tmp_path / "verification.md"
    verification_path.write_text("Verdict: PASS @ 100%\n", encoding="utf-8")
    issue_path = tmp_path / "issue.md"
    issue_path.write_text("# Original\n\nBody\n", encoding="utf-8")
    script = Path(followup_issue_generator.__file__).resolve()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(script),
            "--verification-comment",
            str(verification_path),
            "--original-issue",
            str(issue_path),
            "--pr-number",
            "99",
            "--no-llm",
            "--json",
        ],
    )

    with pytest.raises(SystemExit) as excinfo:
        runpy.run_path(str(script), run_name="__main__")

    assert excinfo.value.code == 0
    payload = json.loads(capsys.readouterr().out)
    assert "title" in payload
    assert "body" in payload
    assert isinstance(payload.get("labels"), list)


def test_guard_payloads_annotates_reason_with_nonempty_label(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-empty labels must appear in the blocked reason for triage."""

    monkeypatch.setattr(
        followup_issue_generator,
        "check_prompt_injection",
        lambda _text: {"blocked": True, "reason": "injection detected"},
    )

    result = followup_issue_generator._guard_payloads(
        verification_text="blocked verification text",
        original_issue_text="safe original issue",
        codex_log=None,
    )

    assert result == {
        "blocked": True,
        "reason": "injection detected (source: verification_comment)",
    }


# Issue #3956 ranking: escaped-defect priority, then churn, then uncovered mass.
# OSError fallbacks below close the Path.is_file / read_text defensive paths.


def test_read_existing_file_returns_none_when_is_file_raises_oserror(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Path.is_file() OSError (e.g. ENAMETOOLONG) must treat the value as a non-file."""

    class BoomPath:
        def is_file(self) -> bool:
            raise OSError("File name too long")

        def read_text(self, *args: object, **kwargs: object) -> str:
            raise AssertionError("read_text must not run after is_file OSError")

    monkeypatch.setattr(followup_issue_generator, "Path", lambda _value: BoomPath())

    assert followup_issue_generator._read_existing_file("inline-payload") is None
    assert followup_issue_generator._load_text_arg("Verdict: PASS @100%") == "Verdict: PASS @100%"


def test_read_existing_file_returns_none_when_read_text_raises_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Readable path metadata with failing read_text must also fall back to None."""

    real_file = tmp_path / "locked.txt"
    real_file.write_text("secret")

    class LockedPath:
        def __init__(self, value: str) -> None:
            self._value = value

        def is_file(self) -> bool:
            return True

        def read_text(self, *args: object, **kwargs: object) -> str:
            raise OSError("Permission denied")

    monkeypatch.setattr(followup_issue_generator, "Path", LockedPath)

    assert followup_issue_generator._read_existing_file(str(real_file)) is None


def test_main_oserror_fallbacks_keep_literal_args_and_drop_codex_log(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI must keep verification/issue literals on OSError and drop unreadable codex logs."""

    verification_literal = "Verdict: PASS @100%\n### Concerns\n- Keep literal on OSError"
    issue_literal = "## Tasks\n- [ ] Keep original issue literal"

    class UnreadablePath:
        def __init__(self, value: str) -> None:
            self._value = value

        def is_file(self) -> bool:
            raise OSError("File name too long")

        def read_text(self, *args: object, **kwargs: object) -> str:
            raise AssertionError(f"unexpected read_text for {self._value!r}")

        def write_text(self, *args: object, **kwargs: object) -> None:
            raise AssertionError("output write is not under test")

    captured: dict[str, object] = {}

    def fake_generate(**kwargs: object) -> followup_issue_generator.FollowupIssue:
        captured.update(kwargs)
        return followup_issue_generator.FollowupIssue("Generated", "Generated body", ["follow-up"])

    monkeypatch.setattr(followup_issue_generator, "Path", UnreadablePath)
    monkeypatch.setattr(followup_issue_generator, "generate_followup_issue", fake_generate)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "followup_issue_generator.py",
            "--pr-number",
            "123",
            "--verification-comment",
            verification_literal,
            "--original-issue",
            issue_literal,
            "--codex-log",
            "/tmp/unreadable-codex.jsonl",
            "--no-llm",
            "--json",
        ],
    )

    assert followup_issue_generator.main() == 0
    assert captured["codex_log"] is None
    assert captured["verification_data"].provider_verdicts == {
        "default": {"verdict": "PASS", "confidence": 100}
    }
    assert "Keep literal on OSError" in captured["verification_data"].concerns
    assert captured["original_issue"].tasks == ["Keep original issue literal"]


def test_extract_json_fenced_block():
    text = '```json\n{"key": "value"}\n```'
    result = followup_issue_generator._extract_json(text)
    assert result == {"key": "value"}


def test_extract_json_fenced_block_without_json():
    text = '```\n{"key": "value"}\n```'
    result = followup_issue_generator._extract_json(text)
    assert result == {"key": "value"}


def test_extract_json_non_dict_in_fence():
    text = "```json\n[1, 2, 3]\n```"
    result = followup_issue_generator._extract_json(text)
    assert result == {}


def test_extract_json_invalid_json_in_fence():
    text = "```json\n{invalid}\n```"
    result = followup_issue_generator._extract_json(text)
    assert result == {}


def test_extract_json_from_plain_text():
    text = 'Some text {"key": "value"} more text'
    result = followup_issue_generator._extract_json(text)
    assert result == {"key": "value"}


def test_extract_json_non_dict_in_plain_text():
    text = "Some text [1, 2, 3] more text"
    result = followup_issue_generator._extract_json(text)
    assert result == {}


def test_extract_json_no_json():
    text = "No JSON here"
    result = followup_issue_generator._extract_json(text)
    assert result == {}


def test_extract_json_multiple_braces():
    text = 'First { not json. Second {"key": "value"} is json.'
    result = followup_issue_generator._extract_json(text)
    assert result == {"key": "value"}


def test_guard_payloads_with_codex_log():
    result = followup_issue_generator._guard_payloads(
        verification_text="safe text",
        original_issue_text="safe issue",
        codex_log="safe log",
    )
    assert result == {"blocked": False, "reason": ""}


def test_guard_payloads_without_codex_log():
    result = followup_issue_generator._guard_payloads(
        verification_text="safe text",
        original_issue_text="safe issue",
        codex_log=None,
    )
    assert result == {"blocked": False, "reason": ""}


def test_extract_json_multiple_non_dict_objects():
    text = "First [1, 2]. Second [3, 4]. No dict."
    result = followup_issue_generator._extract_json(text)
    assert result == {}


def test_extract_json_multiple_invalid_json():
    text = "First {invalid. Second {also invalid. No valid JSON."
    result = followup_issue_generator._extract_json(text)
    assert result == {}


def test_extract_json_skips_decoded_non_dict_then_returns_later_object(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    decoder = json.JSONDecoder()
    original = decoder.raw_decode
    calls = {"count": 0}

    def fake_raw_decode(self, text: str, idx: int):
        calls["count"] += 1
        if calls["count"] == 1:
            return ([1, 2], idx + 3)
        return original(text, idx)

    monkeypatch.setattr(json.JSONDecoder, "raw_decode", fake_raw_decode)

    assert followup_issue_generator._extract_json('noise {[]} tail {"ok": true}') == {"ok": True}
