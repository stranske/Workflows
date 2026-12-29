import scripts.langchain.pr_verifier as pr_verifier


def test_format_comparison_report_includes_sections() -> None:
    result_a = pr_verifier.EvaluationResult(
        verdict="PASS",
        confidence=0.8,
        scores=pr_verifier.EvaluationScores(
            correctness=8,
            completeness=8,
            quality=8,
            testing=7,
            risks=6,
        ),
        concerns=["Missing tests"],
        summary="Looks good overall.",
        provider_used="github-models",
        used_llm=True,
    )
    result_b = pr_verifier.EvaluationResult(
        verdict="CONCERNS",
        confidence=0.6,
        scores=pr_verifier.EvaluationScores(
            correctness=8,
            completeness=7,
            quality=5,
            testing=6,
            risks=6,
        ),
        concerns=["Missing tests", "Edge case in handler"],
        summary="Needs follow-up on edge cases.",
        provider_used="openai",
        used_llm=True,
    )

    report = pr_verifier.format_comparison_report([result_a, result_b])

    assert "## Provider Comparison Report" in report
    assert "| Provider | Model | Verdict | Confidence | Summary |" in report
    assert "### Agreement" in report
    assert "Concern: Missing tests" in report
    assert "### Disagreement" in report
    assert "| Verdict | PASS | CONCERNS |" in report
    assert "| Quality | 8.0/10 | 5.0/10 |" in report
    assert "### Unique Insights" in report
    assert "- openai: Edge case in handler" in report
    assert "80%" in report


def test_format_comparison_report_single_provider_note() -> None:
    result = pr_verifier.EvaluationResult(
        verdict="PASS",
        confidence=0.9,
        scores=pr_verifier.EvaluationScores(
            correctness=9,
            completeness=9,
            quality=9,
            testing=9,
            risks=8,
        ),
        concerns=[],
        summary="All checks passed.",
        provider_used="github-models",
        used_llm=True,
    )

    report = pr_verifier.format_comparison_report([result])

    assert "Only one provider was available; comparison skipped." in report


def test_comparison_reports_coverage_blocked_without_model_review():
    result = pr_verifier.EvaluationResult(
        verdict="UNVERIFIABLE_INPUT",
        used_llm=False,
        summary="Required evidence unavailable",
        input_coverage={"files_total": 10, "files_complete": 10},
    )
    report = pr_verifier.format_comparison_report([result])
    assert report.splitlines()[2] == (
        "- provider: files reviewed 0 of 10; no model review: Required evidence unavailable"
    )


def test_failed_call_is_shown_as_failed() -> None:
    from scripts.langchain import verdict_policy

    failed_call = pr_verifier._fallback_evaluation(
        "LLM invocation failed: HTTP 503 timeout",
        provider="openai",
        model="gpt-5.4",
    )
    passed = pr_verifier.EvaluationResult(
        verdict="PASS",
        confidence=0.9,
        summary="Looks good.",
        provider_used="anthropic",
        model="claude-sonnet-5-5",
        used_llm=True,
    )

    report = pr_verifier.format_comparison_report([failed_call, passed])

    summary_heading_idx = report.index("### Provider Summary")
    table_header_idx = report.index("| Provider | Model | Verdict | Confidence | Summary |")
    above_table = report[summary_heading_idx:table_header_idx]
    assert "Judges asked: 2; answered: 1." in above_table
    assert (
        "| openai | gpt-5.4 | CALL FAILED | N/A | LLM invocation failed: HTTP 503 timeout |"
        in report
    )
    assert "| anthropic | claude-sonnet-5-5 | PASS | 90% | Looks good. |" in report
    assert "| Verdict | CALL FAILED | PASS |" in report
    assert "- **Verdict:** CALL FAILED" in report
    assert "CONCERNS" not in report

    parsed = verdict_policy.extract_provider_verdicts(report)
    assert [(item.provider, item.verdict) for item in parsed] == [
        ("openai", "CALL FAILED"),
        ("anthropic", "PASS"),
    ]
    assert verdict_policy.evaluate_summary(report).verdict_kind == "pass"

    both_failed = pr_verifier.format_comparison_report(
        [
            failed_call,
            pr_verifier._fallback_evaluation(
                "LLM client unavailable",
                provider="anthropic",
                model="claude-sonnet-5-5",
            ),
        ]
    )
    assert "Judges asked: 2; answered: 0." in both_failed
    assert "all providers" not in both_failed
