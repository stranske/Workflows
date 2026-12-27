from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from tools import evaluate_model_benchmark as evaluator

CATEGORIES = [
    "clean-pass",
    "missing-acceptance-criterion",
    "stale-verifier-claim",
    "review-thread-debt",
    "follow-up-required",
]


def _policy():
    return {
        "policy_id": "test-policy",
        "profiles": {
            "verifier-balanced": {
                "candidate_stage": {"required_case_categories": CATEGORIES},
                "approval_stage": {
                    "confidence_level": 0.95,
                    "minimum_adjudicated_cases": 75,
                    "minimum_cases_per_category": 10,
                    "quality_gates": {
                        "task_success_rate_wilson_lower_bound": 0.85,
                        "false_pass_rate_wilson_upper_bound": 0.05,
                        "false_fail_rate_wilson_upper_bound": 0.1,
                        "schema_error_rate_wilson_upper_bound": 0.05,
                        "paired_success_noninferiority_margin": 0.02,
                    },
                },
            }
        },
    }


def _cases(*, cost: float, latency: float, false_passes: int = 0):
    cases = []
    case_index = 0
    for category in CATEGORIES:
        count = 40 if category == "clean-pass" else 20
        expected = "PASS" if category == "clean-pass" else "NON_PASS"
        for _ in range(count):
            actual = expected
            if expected == "NON_PASS" and false_passes > 0:
                actual = "PASS"
                false_passes -= 1
            cases.append(
                {
                    "case_id": f"case-{case_index}",
                    "category": category,
                    "expected_verdict": expected,
                    "actual_verdict": actual,
                    "schema_valid": True,
                    "input_tokens": 100,
                    "output_tokens": 10,
                    "total_cost_usd": cost,
                    "latency_ms": latency,
                }
            )
            case_index += 1
    return cases


def _payload(*, candidate_false_passes: int = 0):
    return {
        "benchmark_id": "bench-1",
        "profile": "verifier-balanced",
        "corpus_version": "corpus-v1",
        "prompt_version": "prompt-v1",
        "measured_at": "2026-07-10",
        "baseline_model_id": "baseline",
        "candidates": [
            {
                "provider": "openai",
                "model_id": "baseline",
                "cases": _cases(cost=0.02, latency=900),
            },
            {
                "provider": "openai",
                "model_id": "candidate",
                "cases": _cases(
                    cost=0.01,
                    latency=800,
                    false_passes=candidate_false_passes,
                ),
            },
        ],
    }


def test_wilson_interval_is_conservative_for_zero_errors():
    lower, upper = evaluator.wilson_interval(0, 80)
    assert lower == 0.0
    assert 0.04 < upper < 0.05


def test_invalid_confidence_level_is_rejected():
    policy = _policy()
    policy["profiles"]["verifier-balanced"]["approval_stage"]["confidence_level"] = 1.0
    with pytest.raises(ValueError, match="confidence_level"):
        evaluator.evaluate_benchmark(_payload(), policy)


def test_near_one_confidence_level_has_finite_interval():
    policy = _policy()
    policy["profiles"]["verifier-balanced"]["approval_stage"]["confidence_level"] = math.nextafter(
        1.0, 0.0
    )
    report = evaluator.evaluate_benchmark(_payload(), policy)
    wilson_metrics = (
        "task_success_rate_wilson_lower_bound",
        "false_pass_rate_wilson_upper_bound",
        "false_fail_rate_wilson_upper_bound",
        "schema_error_rate_wilson_upper_bound",
    )
    assert all(
        math.isfinite(result["metrics"][metric])
        for result in report["results"]
        for metric in wilson_metrics
    )


def test_passing_models_rank_by_cost_after_quality_gates():
    report = evaluator.evaluate_benchmark(_payload(), _policy())
    assert all(result["status"] == "passed" for result in report["results"])
    assert report["recommended_model_id"] == "candidate"
    assert report["results"][1]["metrics"]["sample_count"] == 120
    assert report["registry_evidence"][1]["status"] == "passed"
    assert report["registry_evidence"][1]["model_id"] == "candidate"


def test_false_passes_cannot_be_offset_by_lower_cost():
    report = evaluator.evaluate_benchmark(_payload(candidate_false_passes=8), _policy())
    candidate = report["results"][1]
    assert candidate["status"] == "failed"
    assert candidate["gate_results"]["false_pass_rate_wilson_upper_bound"] is False
    assert report["recommended_model_id"] == "baseline"


def test_unpaired_candidate_cases_are_rejected():
    payload = _payload()
    payload["candidates"][1]["cases"].pop()
    try:
        evaluator.evaluate_benchmark(payload, _policy())
    except ValueError as exc:
        assert "paired case IDs" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("unpaired benchmark should fail")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("total_cost_usd", math.nan),
        ("total_cost_usd", math.inf),
        ("total_cost_usd", -0.01),
        ("total_cost_usd", True),
        ("total_cost_usd", False),
        ("total_cost_usd", "not-a-number"),
        ("total_cost_usd", 10**400),
        ("latency_ms", math.nan),
        ("latency_ms", math.inf),
        ("latency_ms", -1),
        ("latency_ms", True),
        ("latency_ms", False),
        ("latency_ms", "not-a-number"),
        ("latency_ms", 10**400),
    ],
)
def test_nonfinite_or_negative_metrics_are_rejected(field, value):
    payload = _payload()
    payload["candidates"][1]["cases"][0][field] = value
    with pytest.raises(ValueError, match=f"invalid {field}"):
        evaluator.evaluate_benchmark(payload, _policy())


@pytest.mark.parametrize("field", ["total_cost_usd", "latency_ms"])
def test_missing_metrics_are_rejected_instead_of_treated_as_zero(field):
    payload = _payload()
    del payload["candidates"][1]["cases"][0][field]

    with pytest.raises(ValueError, match=f"missing {field}"):
        evaluator.evaluate_benchmark(payload, _policy())


def test_nonobject_candidate_is_rejected_as_configuration_error():
    payload = _payload()
    payload["candidates"][1] = None
    with pytest.raises(ValueError, match="candidate must be an object"):
        evaluator.evaluate_benchmark(payload, _policy())


def _thin_owner_cases(*, cost: float, latency: float):
    """Corpus shaped like the real one: owner-sourced categories are thin.

    clean-pass is at its harvest cap and follow-up-required is machine-grown, but
    the three owner-sourced categories only ever get hand-labelled examples.
    """
    counts = {
        "clean-pass": 50,
        "follow-up-required": 20,
        "stale-verifier-claim": 5,
        "review-thread-debt": 2,
        "missing-acceptance-criterion": 1,
    }
    cases = []
    index = 0
    for category, count in counts.items():
        expected = "PASS" if category == "clean-pass" else "NON_PASS"
        for _ in range(count):
            cases.append(
                {
                    "case_id": f"thin-{index}",
                    "category": category,
                    "expected_verdict": expected,
                    "actual_verdict": expected,
                    "schema_valid": True,
                    "input_tokens": 100,
                    "output_tokens": 10,
                    "total_cost_usd": cost,
                    "latency_ms": latency,
                }
            )
            index += 1
    return cases


def _thin_payload():
    payload = _payload()
    payload["candidates"] = [
        {
            "provider": "openai",
            "model_id": "baseline",
            "cases": _thin_owner_cases(cost=0.02, latency=900),
        },
        {
            "provider": "openai",
            "model_id": "candidate",
            "cases": _thin_owner_cases(cost=0.01, latency=800),
        },
    ]
    return payload


def _gate(report, model_id, gate_name):
    result = next(r for r in report["results"] if r["model_id"] == model_id)
    return result["gate_results"][gate_name]


def test_owner_sourced_categories_block_approval_without_overrides():
    """Without overrides the thin owner-sourced categories fail the floor."""
    report = evaluator.evaluate_benchmark(_thin_payload(), _policy())

    assert _gate(report, "candidate", "minimum_cases_per_category") is False
    assert _gate(report, "candidate", "minimum_adjudicated_cases") is True


def test_per_category_overrides_admit_thin_owner_sourced_categories():
    """Overrides let the un-harvestable categories assert representation only."""
    policy = _policy()
    policy["profiles"]["verifier-balanced"]["approval_stage"][
        "minimum_cases_per_category_overrides"
    ] = {
        "stale-verifier-claim": 1,
        "review-thread-debt": 1,
        "missing-acceptance-criterion": 1,
    }

    report = evaluator.evaluate_benchmark(_thin_payload(), policy)

    assert _gate(report, "candidate", "minimum_cases_per_category") is True
    # The machine-harvestable floor is untouched.
    assert (
        policy["profiles"]["verifier-balanced"]["approval_stage"]["minimum_cases_per_category"]
        == 10
    )


def test_override_still_requires_each_category_to_be_represented():
    """A category with zero cases fails even at the lowest legal floor of 1."""
    policy = _policy()
    policy["profiles"]["verifier-balanced"]["approval_stage"][
        "minimum_cases_per_category_overrides"
    ] = {"missing-acceptance-criterion": 1}
    payload = _thin_payload()
    for candidate in payload["candidates"]:
        candidate["cases"] = [
            case
            for case in candidate["cases"]
            if case["category"] != "missing-acceptance-criterion"
        ]

    report = evaluator.evaluate_benchmark(payload, policy)

    assert _gate(report, "candidate", "minimum_cases_per_category") is False


@pytest.mark.parametrize("floor", [0, -1])
def test_override_floor_below_one_is_rejected(floor):
    policy = _policy()
    policy["profiles"]["verifier-balanced"]["approval_stage"][
        "minimum_cases_per_category_overrides"
    ] = {"review-thread-debt": floor}

    with pytest.raises(ValueError, match="must be >= 1"):
        evaluator.evaluate_benchmark(_thin_payload(), policy)


@pytest.mark.parametrize("floor", [1.9, "2", None, True])
def test_override_floor_must_be_an_integer(floor):
    policy = _policy()
    policy["profiles"]["verifier-balanced"]["approval_stage"][
        "minimum_cases_per_category_overrides"
    ] = {"review-thread-debt": floor}

    with pytest.raises(ValueError, match="must be integers"):
        evaluator.evaluate_benchmark(_thin_payload(), policy)


def test_override_for_unknown_category_is_rejected():
    policy = _policy()
    policy["profiles"]["verifier-balanced"]["approval_stage"][
        "minimum_cases_per_category_overrides"
    ] = {"not-a-category": 1}

    with pytest.raises(
        ValueError,
        match=r"approval_stage\.minimum_cases_per_category_overrides.*not.*required",
    ):
        evaluator.evaluate_benchmark(_thin_payload(), policy)


@pytest.mark.parametrize(
    "invalid_overrides",
    [["stale-verifier-claim"], [], ""],
)
def test_override_must_be_an_object(invalid_overrides):
    policy = _policy()
    policy["profiles"]["verifier-balanced"]["approval_stage"][
        "minimum_cases_per_category_overrides"
    ] = invalid_overrides

    with pytest.raises(ValueError, match="must be an object"):
        evaluator.evaluate_benchmark(_thin_payload(), policy)


def test_wilson_interval_zero_total():
    result = evaluator.wilson_interval(0, 0)
    assert result == (0.0, 1.0)


def test_nearest_rank_p95_empty_values():
    result = evaluator._nearest_rank_p95([])
    assert result == 0.0


def test_case_outcome_invalid_expected_verdict():
    with pytest.raises(ValueError, match="invalid expected_verdict"):
        evaluator._case_outcome(
            {
                "case_id": "1",
                "expected_verdict": "INVALID",
                "actual_verdict": "PASS",
                "schema_valid": True,
            }
        )


def test_case_outcome_invalid_actual_verdict():
    with pytest.raises(ValueError, match="invalid actual_verdict"):
        evaluator._case_outcome(
            {
                "case_id": "1",
                "expected_verdict": "PASS",
                "actual_verdict": "INVALID",
                "schema_valid": True,
            }
        )


def test_required_nonnegative_metric_missing_field():
    with pytest.raises(ValueError, match="missing"):
        evaluator._required_nonnegative_metric({"case_id": "1"}, "1", "total_cost_usd")


def test_required_nonnegative_metric_invalid_bool():
    with pytest.raises(ValueError, match="invalid"):
        evaluator._required_nonnegative_metric(
            {"case_id": "1", "total_cost_usd": True}, "1", "total_cost_usd"
        )


def test_required_nonnegative_metric_non_finite():
    with pytest.raises(ValueError, match="invalid"):
        evaluator._required_nonnegative_metric(
            {"case_id": "1", "total_cost_usd": float("inf")}, "1", "total_cost_usd"
        )


def test_required_nonnegative_metric_negative():
    with pytest.raises(ValueError, match="invalid"):
        evaluator._required_nonnegative_metric(
            {"case_id": "1", "total_cost_usd": -1.0}, "1", "total_cost_usd"
        )


def test_validate_paired_cases_non_dict_candidate():
    with pytest.raises(ValueError, match="must be an object"):
        evaluator._validate_paired_cases(["not-a-dict"])


def test_validate_paired_cases_missing_cases_list():
    with pytest.raises(ValueError, match="requires a cases list"):
        evaluator._validate_paired_cases([{"not_cases": []}])


def test_validate_paired_cases_duplicate_case_ids():
    with pytest.raises(ValueError, match="unique non-empty case_id values"):
        evaluator._validate_paired_cases(
            [
                {
                    "cases": [
                        {
                            "case_id": "1",
                            "category": "test",
                            "expected_verdict": "PASS",
                            "actual_verdict": "PASS",
                            "schema_valid": True,
                            "total_cost_usd": 0.1,
                            "latency_ms": 100,
                        },
                        {
                            "case_id": "1",
                            "category": "test",
                            "expected_verdict": "PASS",
                            "actual_verdict": "PASS",
                            "schema_valid": True,
                            "total_cost_usd": 0.1,
                            "latency_ms": 100,
                        },
                    ]
                }
            ]
        )


def test_validate_paired_cases_empty_case_id():
    with pytest.raises(ValueError, match="unique non-empty case_id values"):
        evaluator._validate_paired_cases(
            [
                {
                    "cases": [
                        {
                            "case_id": "",
                            "category": "test",
                            "expected_verdict": "PASS",
                            "actual_verdict": "PASS",
                            "schema_valid": True,
                            "total_cost_usd": 0.1,
                            "latency_ms": 100,
                        }
                    ]
                }
            ]
        )


def test_validate_paired_cases_mismatched_case_ids():
    with pytest.raises(ValueError, match="same paired case IDs"):
        evaluator._validate_paired_cases(
            [
                {
                    "cases": [
                        {
                            "case_id": "1",
                            "category": "test",
                            "expected_verdict": "PASS",
                            "actual_verdict": "PASS",
                            "schema_valid": True,
                            "total_cost_usd": 0.1,
                            "latency_ms": 100,
                        }
                    ]
                },
                {
                    "cases": [
                        {
                            "case_id": "2",
                            "category": "test",
                            "expected_verdict": "PASS",
                            "actual_verdict": "PASS",
                            "schema_valid": True,
                            "total_cost_usd": 0.1,
                            "latency_ms": 100,
                        }
                    ]
                },
            ]
        )


def test_metrics_missing_category():
    with pytest.raises(ValueError, match="every case requires case_id and category"):
        evaluator._metrics(
            [
                {
                    "case_id": "1",
                    "category": "",
                    "expected_verdict": "PASS",
                    "actual_verdict": "PASS",
                    "schema_valid": True,
                    "total_cost_usd": 0.1,
                    "latency_ms": 100,
                }
            ]
        )


def test_metrics_duplicate_case_id():
    with pytest.raises(ValueError, match="duplicate case_id"):
        evaluator._metrics(
            [
                {
                    "case_id": "1",
                    "category": "test",
                    "expected_verdict": "PASS",
                    "actual_verdict": "PASS",
                    "schema_valid": True,
                    "total_cost_usd": 0.1,
                    "latency_ms": 100,
                },
                {
                    "case_id": "1",
                    "category": "test",
                    "expected_verdict": "PASS",
                    "actual_verdict": "PASS",
                    "schema_valid": True,
                    "total_cost_usd": 0.1,
                    "latency_ms": 100,
                },
            ]
        )


def test_evaluate_benchmark_unknown_profile():
    policy = {"profiles": {}}
    with pytest.raises(ValueError, match="unknown benchmark profile"):
        evaluator.evaluate_benchmark({"profile": "unknown", "candidates": []}, policy)


def test_evaluate_benchmark_invalid_candidates():
    policy = _policy()
    with pytest.raises(ValueError, match="baseline and at least one candidate"):
        evaluator.evaluate_benchmark({"profile": "verifier-balanced", "candidates": []}, policy)


def test_evaluate_benchmark_empty_model_id():
    policy = _policy()
    # Two distinct candidates clear the count check, so only the empty id can reject.
    with pytest.raises(ValueError, match="provider/model_id values must be non-empty and unique"):
        evaluator.evaluate_benchmark(
            {
                "profile": "verifier-balanced",
                "candidates": [
                    {"model_id": "  ", "provider": "openai", "cases": []},
                    {"model_id": "m1", "provider": "openai", "cases": []},
                ],
            },
            policy,
        )


def test_evaluate_benchmark_duplicate_model_id():
    policy = _policy()
    with pytest.raises(ValueError, match="provider/model_id values must be non-empty and unique"):
        evaluator.evaluate_benchmark(
            {
                "profile": "verifier-balanced",
                "candidates": [
                    {"model_id": "m1", "provider": "openai", "cases": []},
                    {"model_id": "m1", "provider": "openai", "cases": []},
                ],
            },
            policy,
        )


def test_evaluate_benchmark_baseline_not_in_candidates():
    policy = _policy()
    with pytest.raises(ValueError, match="baseline_model_id must identify one candidate"):
        evaluator.evaluate_benchmark(
            {
                "profile": "verifier-balanced",
                "baseline_model_id": "m1",
                "candidates": [
                    {"model_id": "m2", "provider": "openai", "cases": []},
                    {"model_id": "m3", "provider": "openai", "cases": []},
                ],
            },
            policy,
        )


def test_evaluate_benchmark_missing_required_fields():
    policy = _policy()
    with pytest.raises(
        ValueError, match="benchmark_id.*corpus_version.*prompt_version.*measured_at"
    ):
        evaluator.evaluate_benchmark(
            {
                "profile": "verifier-balanced",
                "baseline_model_id": "m1",
                "benchmark_id": "",
                "corpus_version": "v1",
                "prompt_version": "v1",
                "measured_at": "2026-01-01",
                "candidates": [
                    {"model_id": "m1", "provider": "openai", "cases": []},
                    {"model_id": "m2", "provider": "openai", "cases": []},
                ],
            },
            policy,
        )


def test_load_object_non_dict_json(tmp_path):
    path = tmp_path / "test.json"
    path.write_text("[1, 2, 3]")
    with pytest.raises(ValueError, match="must contain a JSON object"):
        evaluator._load_object(path)


def test_main_writes_report_and_exits_zero_when_recommendation_exists(
    tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    benchmark = tmp_path / "benchmark.json"
    policy = tmp_path / "policy.json"
    output = tmp_path / "out.json"
    benchmark.write_text(json.dumps(_payload()), encoding="utf-8")
    policy.write_text(json.dumps(_policy()), encoding="utf-8")

    assert evaluator.main([str(benchmark), "--policy", str(policy), "--output", str(output)]) == 0

    rendered = capsys.readouterr().out
    assert json.loads(rendered)["recommended_model_id"] == "candidate"
    assert json.loads(output.read_text(encoding="utf-8"))["recommended_model_id"] == "candidate"


def test_main_exits_one_when_no_candidate_passes_gates(
    tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    benchmark = tmp_path / "benchmark.json"
    policy = tmp_path / "policy.json"
    payload = _payload(candidate_false_passes=8)
    payload["candidates"][0]["cases"] = _cases(cost=0.02, latency=900, false_passes=8)
    benchmark.write_text(json.dumps(payload), encoding="utf-8")
    policy.write_text(json.dumps(_policy()), encoding="utf-8")

    assert evaluator.main([str(benchmark), "--policy", str(policy)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["recommended_model_id"] is None


def test_main_exits_two_on_invalid_benchmark_json(
    tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    benchmark = tmp_path / "broken.json"
    policy = tmp_path / "policy.json"
    benchmark.write_text("{not json", encoding="utf-8")
    policy.write_text(json.dumps(_policy()), encoding="utf-8")

    assert evaluator.main([str(benchmark), "--policy", str(policy)]) == 2
    assert "benchmark error:" in capsys.readouterr().err


def _write_json(path: Path, payload) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_main_prints_and_writes_report_with_recommendation(tmp_path, capsys):
    benchmark = _write_json(tmp_path / "bench.json", _payload())
    policy = _write_json(tmp_path / "policy.json", _policy())
    output = tmp_path / "report.json"

    exit_code = evaluator.main([str(benchmark), "--policy", str(policy), "--output", str(output)])

    assert exit_code == 0
    printed = capsys.readouterr().out
    report = json.loads(printed)
    assert report["recommended_model_id"] == "candidate"
    assert report["benchmark_id"] == "bench-1"
    assert output.read_text(encoding="utf-8") == printed


def test_main_returns_one_when_no_model_is_recommended(tmp_path, capsys):
    benchmark = _write_json(tmp_path / "bench.json", _thin_payload())
    policy = _write_json(tmp_path / "policy.json", _policy())
    output = tmp_path / "report.json"

    assert evaluator.main([str(benchmark), "--policy", str(policy), "--output", str(output)]) == 1
    printed = capsys.readouterr().out
    report = json.loads(printed)
    assert report["recommended_model_id"] is None
    assert output.read_text(encoding="utf-8") == printed

    output.unlink()
    assert evaluator.main([str(benchmark), "--policy", str(policy)]) == 1
    assert capsys.readouterr().out == printed
    assert sorted(path.name for path in tmp_path.iterdir()) == ["bench.json", "policy.json"]


def test_main_rejects_non_object_benchmark(tmp_path, capsys):
    benchmark = _write_json(tmp_path / "bench.json", ["not", "an", "object"])
    policy = _write_json(tmp_path / "policy.json", _policy())

    assert evaluator.main([str(benchmark), "--policy", str(policy)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"benchmark error: {benchmark} must contain a JSON object\n"


@pytest.mark.parametrize("problem", ["missing", "bad-json", "invalid-benchmark"])
def test_main_reports_load_and_validation_errors(tmp_path, capsys, problem):
    policy = _write_json(tmp_path / "policy.json", _policy())
    benchmark = tmp_path / "bench.json"
    output = tmp_path / "report.json"
    if problem == "bad-json":
        benchmark.write_text("{not json", encoding="utf-8")
    elif problem == "invalid-benchmark":
        _write_json(benchmark, {"profile": "unknown-profile", "candidates": []})

    assert evaluator.main([str(benchmark), "--policy", str(policy), "--output", str(output)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert not output.exists()
    assert captured.err.startswith("benchmark error: ")
    if problem == "missing":
        assert str(benchmark) in captured.err
    elif problem == "bad-json":
        assert "Expecting" in captured.err
    else:
        assert "unknown benchmark profile: unknown-profile" in captured.err
