"""Whole changed-file review and honest incomplete-input disposition (#4036)."""

import json
from types import SimpleNamespace

import pytest
from scripts.langchain import pr_verifier as verifier

from tests.scripts.verifier_capacity_fakes import (
    synthetic_verifier_capacity_contract,  # noqa: F401
    with_capacity,
)

pytestmark = pytest.mark.usefixtures("synthetic_verifier_capacity_contract")


def patch(name, size=20000):
    return (
        f"diff --git a/{name} b/{name}\n--- a/{name}\n+++ b/{name}\n@@ -1 +1 @@\n-old\n"
        + "+"
        + "x" * size
        + "\n"
    )


class Client:
    def __init__(self, verdicts=()):
        with_capacity(self)
        self.prompts = []
        self.verdicts = iter(verdicts)

    def invoke(self, prompt, **kwargs):
        self.prompts.append(prompt)
        verdict = next(self.verdicts, "PASS")
        return SimpleNamespace(
            content=json.dumps(
                {
                    "verdict": verdict,
                    "summary": "File reviewed.",
                    "concerns": ["Real code defect"] if verdict in {"CONCERNS", "FAIL"} else [],
                }
            )
        )


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.delenv("VERIFIER_SEMANTIC_MODE", raising=False)
    monkeypatch.delenv("VERIFIER_EVIDENCE_PROFILE", raising=False)
    monkeypatch.setenv("VERIFIER_DIFF_BUDGET_TOKENS", "16000")
    monkeypatch.setattr(verifier, "_get_llm_clients", lambda *args: [])


def evaluate(monkeypatch, client, diff):
    monkeypatch.setattr(verifier, "_get_llm_client", lambda **kwargs: (client, "openai"))
    return verifier.evaluate_pr("Review the supplied changed files.", diff=diff)


def test_nine_file_diff_reviewed_fully_without_truncated_input(setup, monkeypatch):
    client = Client()
    patches = [patch(f"file_{i}.py") for i in range(9)]
    result = evaluate(monkeypatch, client, "".join(patches))
    for prompt in client.prompts:
        assert "truncated" not in prompt, "truncated provider input"
    assert len(client.prompts) > 1, "single-shot truncated review: expected multiple chunks"
    for item in patches:
        assert sum(item.strip() in prompt for prompt in client.prompts) == 1, "truncated file patch"
    assert result.verdict == "PASS"
    assert result.files_not_reviewed == []
    assert result.input_coverage["files_complete"] == 9
    assert "files reviewed 9 of 9" in verifier.format_comparison_report([result])
    assert "truncated" not in verifier.format_comparison_report([result])


def test_native_oversized_file_is_explicitly_unreviewed(setup, monkeypatch):
    client = Client()
    # Rough grouping estimates no longer exclude whole files. An actual native
    # count refusal keeps this file unreviewed without invoking its judge.
    client.root_client.responses.input_tokens.count.side_effect = lambda **kwargs: SimpleNamespace(
        input_tokens=2_000_000 if "diff --git a/huge.py" in str(kwargs) else 1000
    )
    result = evaluate(monkeypatch, client, patch("small.py") + patch("huge.py", 65000))
    assert result.verdict == "UNVERIFIABLE_INPUT"
    assert result.files_not_reviewed == ["huge.py"]
    assert "files reviewed 1 of 2" in verifier.format_comparison_report([result])
    assert not any("diff --git a/huge.py" in prompt for prompt in client.prompts)


def test_request_limit_preserves_exact_unreviewed_file_list(setup, monkeypatch):
    monkeypatch.setattr(verifier, "MAX_REVIEW_CHUNKS", 2)
    result = evaluate(monkeypatch, Client(), "".join(patch(f"{i}.py", 40000) for i in range(4)))
    assert result.verdict == "UNVERIFIABLE_INPUT"
    assert result.files_not_reviewed == ["2.py", "3.py"]


@pytest.mark.parametrize("finding", ["CONCERNS", "FAIL"])
def test_real_finding_dominates_incomplete_input(setup, monkeypatch, finding):
    result = evaluate(monkeypatch, Client([finding]), patch("small.py") + patch("huge.py", 65000))
    assert result.verdict == finding
    assert result.concerns == ["Real code defect"]
    assert (
        verifier.comparison_verdict(
            [result, verifier.EvaluationResult(verdict="UNVERIFIABLE_INPUT")]
        )
        == finding
    )


def test_comparison_uses_same_chunk_review(setup):
    client = Client()
    diff = "".join(patch(f"{i}.py") for i in range(9))
    runner = verifier.ComparisonRunner("context", diff, "unused single prompt", [])
    result = runner.run_single(client, "openai", "model")
    assert result.verdict == "PASS"
    assert len(client.prompts) == 4  # Three file chunks plus global acceptance reconciliation.


def test_incomplete_coverage_does_not_relabel_real_finding(setup):
    coverage = verifier.prompt_coverage("context", None)
    for verdict in ["PASS", "CONCERNS", "FAIL"]:
        result = verifier._apply_coverage_floor(
            verifier.EvaluationResult(verdict=verdict, used_llm=True), coverage
        )
        assert result.verdict == ("UNVERIFIABLE_INPUT" if verdict == "PASS" else verdict)


def test_tiny_optional_budget_preserves_requirements_and_allows_real_review(setup, monkeypatch):
    from tests.scripts.pr_verifier.test_pr_verifier_prompt_coverage import _context

    context, _ = _context(1, 1000, 1000)
    monkeypatch.setenv("VERIFIER_CONTEXT_BUDGET_TOKENS", "1")
    client = Client(["CONCERNS"])
    monkeypatch.setattr(verifier, "_get_llm_client", lambda **kwargs: (client, "openai"))
    result = verifier.evaluate_pr(context)
    assert result.verdict == "CONCERNS"
    assert len(client.prompts) == 1


def test_provider_unreviewed_file_list_survives_parsing_and_rendering(setup):
    response = json.dumps({"verdict": "UNVERIFIABLE_INPUT", "files_not_reviewed": ["a.py"]})
    result = verifier._parse_llm_response(response, "openai")
    result = verifier._apply_coverage_floor(
        result, verifier.prompt_coverage("context", patch("a.py"))
    )
    assert result.files_not_reviewed == ["a.py"]
    assert "files reviewed 0 of 1" in verifier.format_comparison_report([result])


@pytest.mark.parametrize(
    "error", [RuntimeError("provider unavailable"), verifier.InputCapacityError("limit")]
)
def test_chunk_exception_is_unverifiable_with_exact_unreviewed_files(setup, monkeypatch, error):
    def invoke(*args, **kwargs):
        raise error

    monkeypatch.setattr(verifier, "_invoke_llm", invoke)
    result = evaluate(monkeypatch, Client(), patch("a.py", 40000) + patch("b.py", 40000))
    assert result.verdict == "UNVERIFIABLE_INPUT"
    assert result.files_not_reviewed == ["a.py", "b.py"]
    assert result.input_coverage["files_complete"] == 0
    assert verifier.comparison_verdict([result]) == "UNVERIFIABLE_INPUT"


def test_local_passes_cannot_hide_unimplemented_global_criterion(setup, monkeypatch):
    client = Client(["PASS", "PASS", "PASS", "CONCERNS"])
    monkeypatch.setattr(verifier, "_get_llm_client", lambda **kwargs: (client, "openai"))
    result = verifier.evaluate_pr(
        "Acceptance: implement a cache invalidation function named invalidate_cache.",
        diff="".join(patch(f"{i}.py") for i in range(9)),
    )
    assert result.files_not_reviewed == []
    assert result.verdict == "CONCERNS"
    assert "criterion that no chunk implements" in client.prompts[-1]
    assert "invalidate_cache" in client.prompts[-1]
    assert all(f"{i}.py" in client.prompts[-1] for i in range(9))


def test_chunk_preflight_receives_the_exact_local_prompt(setup, monkeypatch):
    invoke = verifier._invoke_llm

    def checked(client, prompt, *, operation, context=None, diff=None):
        if operation == "evaluate_pr_chunk":
            assert prompt == verifier._prepare_prompt(context, diff)
            assert verifier.prompt_coverage(context, diff).sufficient
        return invoke(client, prompt, operation=operation, context=context, diff=diff)

    monkeypatch.setattr(verifier, "_invoke_llm", checked)
    result = evaluate(monkeypatch, Client(), "".join(patch(f"{i}.py") for i in range(9)))
    assert result.verdict == "PASS"


@pytest.mark.parametrize("reject", [False, True])
def test_expanded_chunks_run_preflight_and_preserve_capacity_failure(setup, monkeypatch, reject):
    from tests.scripts.verifier_capacity_fakes import complete_capture_context, with_capacity

    monkeypatch.setenv("VERIFIER_EVIDENCE_PROFILE", "expanded")
    client = with_capacity(Client())
    if reject:
        client.root_client.responses.input_tokens.count.side_effect = RuntimeError(
            "counter unavailable"
        )
    context = complete_capture_context()
    first, second = patch("a.py", 40000), patch("b.py", 40000)
    old = verifier._strip_diff_fence(dict(verifier._split_verifier_context(context))["full_diff"])
    context = (
        context.replace(old, first + second)
        .replace("- Files changed: 1", "- Files changed: 2")
        .replace("- a.py (+1/-1)", "- a.py (+1/-1)\n- b.py (+1/-1)")
    )
    monkeypatch.setattr(verifier, "_get_llm_client", lambda **kwargs: (client, "openai"))
    result = verifier.evaluate_pr(context, diff=first + second)
    if reject:
        assert result.verdict == "UNVERIFIABLE_INPUT"
        assert result.files_not_reviewed == ["a.py", "b.py"]
        assert "counter unavailable" in result.summary
        assert "counter unavailable" in result.error
        assert not client.prompts
    else:
        assert result.verdict == "PASS", result.summary
        assert result.files_not_reviewed == []
        assert len(client.prompts) == 3
        assert client.root_client.responses.input_tokens.count.call_count == 3


def test_chunk_aggregate_preserves_provider_unreviewed_files(setup, monkeypatch):
    class PartialClient(Client):
        def invoke(self, prompt, **kwargs):
            response = super().invoke(prompt, **kwargs)
            response.content = json.dumps(
                {
                    "verdict": "PASS",
                    "files_not_reviewed": ["a.py"] if "diff --git a/a.py" in prompt else [],
                }
            )
            return response

    result = evaluate(monkeypatch, PartialClient(), patch("a.py", 40000) + patch("b.py", 40000))
    assert result.verdict == "UNVERIFIABLE_INPUT"
    assert result.files_not_reviewed == ["a.py"]
    assert result.input_coverage["files_complete"] == 1


@pytest.mark.parametrize("verdict", ["PASS", "CONCERNS", "FAIL"])
def test_provider_omission_withholds_single_review_pass_but_preserves_findings(setup, verdict):
    result = verifier._apply_coverage_floor(
        verifier.EvaluationResult(verdict=verdict, used_llm=True, files_not_reviewed=["a.py"]),
        verifier.prompt_coverage("context", patch("a.py")),
    )
    assert result.verdict == ("UNVERIFIABLE_INPUT" if verdict == "PASS" else verdict)
    assert result.files_not_reviewed == ["a.py"]


@pytest.mark.parametrize(
    "reason",
    [
        "Acceptance artifacts could not be retrieved.",
        "Unable to retrieve required acceptance artifacts.",
        "Required evidence is unavailable due to API errors.",
        "Workflow artifact retrieval failed.",
        "Files reviewed 34 of 47. Verification failed because acceptance artifacts could not be retrieved.",
    ],
)
def test_retrieval_only_provider_fail_is_unverifiable_input(reason):
    failed = verifier.EvaluationResult(
        verdict="FAIL", used_llm=True, concerns=[reason], summary=reason
    )
    passed = verifier.EvaluationResult(verdict="PASS", used_llm=True)
    incomplete = verifier.EvaluationResult(verdict="UNVERIFIABLE_INPUT")
    assert verifier.comparison_verdict([passed, failed, incomplete]) == "UNVERIFIABLE_INPUT"
    assert verifier.comparison_verdict([failed]) == "UNVERIFIABLE_INPUT"
    # Aggregation changes the disposition, preserving the original provider evidence.
    assert failed.verdict == "FAIL"


@pytest.mark.parametrize(
    "finding",
    [
        "Real code defect: authorization is bypassed.",
        "Acceptance artifacts are absent.",
        "Required evidence was never produced.",
        "Unable to retrieve acceptance artifacts and authorization is broken.",
        "Artifact parser crashes on an empty response.",
        "",
    ],
)
def test_retrieval_unavailability_never_erases_a_concrete_or_unknown_failure(finding):
    failed = verifier.EvaluationResult(verdict="FAIL", used_llm=True, summary=finding)
    retrieval = verifier.EvaluationResult(
        verdict="FAIL", used_llm=True, concerns=["Acceptance artifacts could not be retrieved."]
    )
    assert verifier.comparison_verdict([retrieval, failed]) == "FAIL"
    if finding:
        mixed = retrieval.model_copy(update={"summary": finding})
        assert verifier.comparison_verdict([mixed]) == "FAIL"
        mixed = retrieval.model_copy(update={"concerns": [*retrieval.concerns, finding]})
        assert verifier.comparison_verdict([mixed]) == "FAIL"


def test_real_concern_dominates_retrieval_only_provider_fail():
    retrieval = verifier.EvaluationResult(
        verdict="FAIL", used_llm=True, summary="Acceptance artifacts could not be retrieved."
    )
    concern = verifier.EvaluationResult(verdict="CONCERNS", concerns=["Missing implementation"])
    assert verifier.comparison_verdict([retrieval, concern]) == "CONCERNS"


def test_recorded_concern_survives_an_unparseable_sibling_reply():
    parse_error = "Failed to parse JSON response: ValidationError"
    results = [
        verifier.EvaluationResult(
            verdict="CONCERNS",
            concerns=["x"],
            used_llm=True,
            provider_used="openai",
            error=parse_error,
        ),
        verifier.EvaluationResult(verdict="PASS", used_llm=True),
    ]

    assert verifier.comparison_verdict(results) == "CONCERNS"
    report = verifier.format_comparison_report(results)
    assert f"- **Concerns:**\n  - x\n  - **Parse error:** {parse_error}\n" in report


def test_unparseable_reply_without_concerns_stays_unverifiable():
    assert (
        verifier.comparison_verdict(
            [
                verifier.EvaluationResult(
                    verdict="CONCERNS",
                    concerns=[],
                    used_llm=True,
                    error="Failed to parse JSON response: ValidationError",
                ),
                verifier.EvaluationResult(verdict="PASS", used_llm=True),
            ]
        )
        == "UNVERIFIABLE_INPUT"
    )


def test_concerns_verdict_without_listed_concerns_counts_when_no_parse_error():
    assert (
        verifier.comparison_verdict(
            [
                verifier.EvaluationResult(verdict="CONCERNS", concerns=[], used_llm=True),
                verifier.EvaluationResult(verdict="PASS", used_llm=True),
            ]
        )
        == "CONCERNS"
    )


def test_concerns_survive_fallback_provider_error_with_non_parse_label():
    fallback_error = "Primary provider (openai) failed, used fallback"
    results = [
        verifier.EvaluationResult(
            verdict="CONCERNS",
            concerns=["y"],
            used_llm=True,
            provider_used="anthropic",
            error=fallback_error,
        ),
        verifier.EvaluationResult(verdict="PASS", used_llm=True),
    ]

    assert verifier.comparison_verdict(results) == "CONCERNS"
    report = verifier.format_comparison_report(results)
    assert f"- **Concerns:**\n  - y\n  - **Provider note:** {fallback_error}\n" in report


def test_chunked_review_keeps_concerns_when_sibling_chunk_is_unparseable(setup, monkeypatch):
    class MixedChunkClient:
        def __init__(self):
            with_capacity(self)
            self.prompts = []
            self.calls = 0

        def invoke(self, prompt, **kwargs):
            self.prompts.append(prompt)
            self.calls += 1
            if self.calls == 1:
                return SimpleNamespace(
                    content=json.dumps(
                        {
                            "verdict": "CONCERNS",
                            "summary": "Issue in first chunk.",
                            "concerns": ["x"],
                        }
                    )
                )
            return SimpleNamespace(content="{not valid json")

    monkeypatch.setattr(verifier, "MAX_REVIEW_CHUNKS", 2)
    diff = patch("a.py", 65000) + patch("b.py", 65000)
    result = evaluate(monkeypatch, MixedChunkClient(), diff)
    assert result.verdict == "CONCERNS"
    assert result.concerns == ["x"]
    assert result.error is not None
    assert "Failed to parse JSON response" in result.error
    assert verifier.comparison_verdict([result]) == "CONCERNS"
