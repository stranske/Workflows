import json
import subprocess
import sys
from pathlib import Path

import pytest
from scripts import gate_detect_output_diff as diff

REPO_ROOT = Path(__file__).resolve().parents[2]
HOST_GATE_WORKFLOW = REPO_ROOT / ".github/workflows/pr-00-gate.yml"
HOST_DETECT_BASELINE = REPO_ROOT / "tests/fixtures/pr-00-gate-known-green-host-detect.yml"
PR_VERIFICATION_EVIDENCE_PLAN = REPO_ROOT / "docs/orchestrator/pr-verification-evidence-plan.md"


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _minimal_detect_workflow(outputs: str, steps: str = "      - id: classify\n") -> str:
    return f"""
jobs:
  detect:
    outputs:
{outputs}
    steps:
{steps}"""


def test_output_refs_extracts_multiple_step_output_references() -> None:
    expression = (
        "${{ steps.detect.outputs.doc_only == 'true' && "
        "steps.path-classifier.outputs.affected_consumers != '' && "
        "steps.reason_builder.outputs.classification_rationale }}"
    )

    assert diff._output_refs(expression) == [
        ("detect", "doc_only"),
        ("path-classifier", "affected_consumers"),
        ("reason_builder", "classification_rationale"),
    ]


def test_compare_detect_outputs_reports_added_keys_without_invalid_refs(tmp_path: Path) -> None:
    baseline = _write(
        tmp_path / "baseline.yml",
        """
jobs:
  detect:
    outputs:
      doc_only: ${{ steps.classify.outputs.doc_only }}
      run_core: ${{ steps.classify.outputs.run_core }}
    steps:
      - id: classify
        run: echo ok
""",
    )
    candidate = _write(
        tmp_path / "candidate.yml",
        """
jobs:
  detect:
    outputs:
      doc_only: ${{ steps.classify.outputs.doc_only }}
      run_core: ${{ steps.classify.outputs.run_core }}
      classification_rationale: ${{ steps.classify.outputs.classification_rationale }}
    steps:
      - id: classify
        run: echo ok
""",
    )

    report = diff.compare_gate_detect_outputs(candidate, baseline)

    assert report["added_outputs_vs_baseline"] == ["classification_rationale"]
    assert report["invalid_step_output_references"] == {}


def test_compare_detect_outputs_flags_missing_step_ids(tmp_path: Path) -> None:
    baseline = _write(
        tmp_path / "baseline.yml",
        """
jobs:
  detect:
    outputs:
      doc_only: ${{ steps.classify.outputs.doc_only }}
    steps:
      - id: classify
        run: echo ok
""",
    )
    candidate = _write(
        tmp_path / "candidate.yml",
        """
jobs:
  detect:
    outputs:
      doc_only: ${{ steps.classify.outputs.doc_only }}
      affected_consumers: ${{ steps.path_classifier.outputs.affected_consumers }}
    steps:
      - id: classify
        run: echo ok
""",
    )

    report = diff.compare_gate_detect_outputs(candidate, baseline)

    assert report["invalid_step_output_references"] == {"affected_consumers": ["path_classifier"]}


def test_compare_detect_outputs_reports_removed_keys_and_counts(tmp_path: Path) -> None:
    baseline = _write(
        tmp_path / "baseline.yml",
        _minimal_detect_workflow("""
      doc_only: ${{ steps.classify.outputs.doc_only }}
      run_core: ${{ steps.classify.outputs.run_core }}
      reason: ${{ steps.classify.outputs.reason }}
"""),
    )
    candidate = _write(
        tmp_path / "candidate.yml",
        _minimal_detect_workflow("""
      doc_only: ${{ steps.classify.outputs.doc_only }}
"""),
    )

    report = diff.compare_gate_detect_outputs(candidate, baseline)

    assert report["candidate_output_count"] == 1
    assert report["baseline_output_count"] == 3
    assert report["removed_outputs_vs_baseline"] == ["reason", "run_core"]
    assert report["added_outputs_vs_baseline"] == []


def test_compare_detect_outputs_treats_missing_and_non_mapping_outputs_as_empty(
    tmp_path: Path,
) -> None:
    baseline = _write(
        tmp_path / "baseline.yml",
        """
jobs:
  detect:
    outputs:
      doc_only: ${{ steps.classify.outputs.doc_only }}
      run_core: ${{ steps.classify.outputs.run_core }}
    steps:
      - id: classify
        run: echo ok
""",
    )
    missing_outputs = _write(
        tmp_path / "missing-outputs.yml",
        """
jobs:
  detect:
    steps:
      - id: classify
        run: echo ok
""",
    )
    non_mapping_outputs = _write(
        tmp_path / "non-mapping-outputs.yml",
        """
jobs:
  detect:
    outputs:
      - doc_only
      - run_core
    steps:
      - id: classify
        run: echo ok
""",
    )

    missing_report = diff.compare_gate_detect_outputs(missing_outputs, baseline)
    non_mapping_report = diff.compare_gate_detect_outputs(non_mapping_outputs, baseline)

    for report in (missing_report, non_mapping_report):
        assert report["candidate_output_count"] == 0
        assert report["baseline_output_count"] == 2
        assert report["removed_outputs_vs_baseline"] == ["doc_only", "run_core"]
        assert report["added_outputs_vs_baseline"] == []
        assert report["invalid_step_output_references"] == {}


def test_compare_detect_outputs_accepts_underscore_and_hyphen_step_ids(
    tmp_path: Path,
) -> None:
    baseline = _write(
        tmp_path / "baseline.yml",
        """
jobs:
  detect:
    outputs:
      affected_consumers: ${{ steps.path-classifier.outputs.affected_consumers }}
    steps:
      - id: path-classifier
        run: echo ok
""",
    )
    candidate = _write(
        tmp_path / "candidate.yml",
        """
jobs:
  detect:
    outputs:
      affected_consumers: ${{ steps.path-classifier.outputs.affected_consumers }}
      classification_rationale: ${{ steps.classify_paths.outputs.classification-rationale }}
      stale_output: ${{ steps.missing-step.outputs.value }}
    steps:
      - id: path-classifier
        run: echo ok
      - id: classify_paths
        run: echo ok
""",
    )

    report = diff.compare_gate_detect_outputs(candidate, baseline)

    assert report["candidate_output_count"] == 3
    assert report["baseline_output_count"] == 1
    assert report["candidate_step_ids"] == ["classify_paths", "path-classifier"]
    assert report["added_outputs_vs_baseline"] == [
        "classification_rationale",
        "stale_output",
    ]
    assert report["invalid_step_output_references"] == {"stale_output": ["missing-step"]}


@pytest.mark.parametrize(
    ("candidate_body", "message"),
    [
        ("name: Gate\n", "workflow missing jobs mapping"),
        ("jobs:\n  build:\n    steps: []\n", "workflow missing jobs.detect"),
    ],
)
def test_compare_detect_outputs_rejects_malformed_workflow_shapes(
    tmp_path: Path, candidate_body: str, message: str
) -> None:
    candidate = _write(tmp_path / "candidate.yml", candidate_body)
    baseline = _write(
        tmp_path / "baseline.yml",
        _minimal_detect_workflow("""
      doc_only: ${{ steps.classify.outputs.doc_only }}
"""),
    )

    with pytest.raises(ValueError, match=message):
        diff.compare_gate_detect_outputs(candidate, baseline)


def test_cli_exits_nonzero_and_reports_invalid_step_output_references(tmp_path: Path) -> None:
    baseline = _write(
        tmp_path / "baseline.yml",
        _minimal_detect_workflow("""
      doc_only: ${{ steps.classify.outputs.doc_only }}
"""),
    )
    candidate = _write(
        tmp_path / "candidate.yml",
        _minimal_detect_workflow("""
      doc_only: ${{ steps.classify.outputs.doc_only }}
      affected_consumers: ${{ steps.path_classifier.outputs.affected_consumers }}
"""),
    )

    result = subprocess.run(
        [
            sys.executable,
            "scripts/gate_detect_output_diff.py",
            "--candidate",
            str(candidate),
            "--baseline",
            str(baseline),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["invalid_step_output_references"] == {"affected_consumers": ["path_classifier"]}


def test_main_preserves_json_report_shape_for_invalid_refs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    baseline = _write(
        tmp_path / "baseline.yml",
        _minimal_detect_workflow("""
      doc_only: ${{ steps.classify.outputs.doc_only }}
"""),
    )
    candidate = _write(
        tmp_path / "candidate.yml",
        _minimal_detect_workflow("""
      doc_only: ${{ steps.classify.outputs.doc_only }}
      affected_consumers: ${{ steps.path_classifier.outputs.affected_consumers }}
"""),
    )

    exit_code = diff.main(["--candidate", str(candidate), "--baseline", str(baseline)])
    captured = capsys.readouterr()
    report = json.loads(captured.out)

    assert exit_code == 1
    assert report["candidate_path"] == str(candidate)
    assert report["baseline_path"] == str(baseline)
    assert report["invalid_step_output_references"] == {"affected_consumers": ["path_classifier"]}
    assert {
        "candidate_output_count",
        "baseline_output_count",
        "added_outputs_vs_baseline",
        "removed_outputs_vs_baseline",
        "candidate_step_ids",
    } <= set(report)


def test_cli_exits_nonzero_when_outputs_removed_vs_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    baseline = _write(
        tmp_path / "baseline.yml",
        _minimal_detect_workflow(
            """
      doc_only: ${{ steps.classify.outputs.doc_only }}
      run_core: ${{ steps.classify.outputs.run_core }}
      reason: ${{ steps.classify.outputs.reason }}
""",
            steps="      - id: classify\n",
        ),
    )
    candidate = _write(
        tmp_path / "candidate.yml",
        _minimal_detect_workflow(
            """
      doc_only: ${{ steps.classify.outputs.doc_only }}
""",
            steps="      - id: classify\n",
        ),
    )

    exit_code = diff.main(["--candidate", str(candidate), "--baseline", str(baseline)])
    captured = capsys.readouterr()
    report = json.loads(captured.out)

    assert exit_code == 1
    assert report["removed_outputs_vs_baseline"] == ["reason", "run_core"]
    assert report["added_outputs_vs_baseline"] == []
    assert report["invalid_step_output_references"] == {}


def test_cli_exits_nonzero_when_outputs_added_vs_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    baseline = _write(
        tmp_path / "baseline.yml",
        _minimal_detect_workflow(
            """
      doc_only: ${{ steps.classify.outputs.doc_only }}
""",
            steps="      - id: classify\n",
        ),
    )
    candidate = _write(
        tmp_path / "candidate.yml",
        _minimal_detect_workflow(
            """
      doc_only: ${{ steps.classify.outputs.doc_only }}
      run_core: ${{ steps.classify.outputs.run_core }}
      reason: ${{ steps.classify.outputs.reason }}
""",
            steps="      - id: classify\n",
        ),
    )

    exit_code = diff.main(["--candidate", str(candidate), "--baseline", str(baseline)])
    captured = capsys.readouterr()
    report = json.loads(captured.out)

    assert exit_code == 1
    assert report["added_outputs_vs_baseline"] == ["reason", "run_core"]
    assert report["removed_outputs_vs_baseline"] == []
    assert report["invalid_step_output_references"] == {}


def test_cli_exits_zero_when_outputs_match_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    baseline = _write(
        tmp_path / "baseline.yml",
        _minimal_detect_workflow(
            """
      doc_only: ${{ steps.classify.outputs.doc_only }}
      run_core: ${{ steps.classify.outputs.run_core }}
""",
            steps="      - id: classify\n",
        ),
    )
    candidate = _write(
        tmp_path / "candidate.yml",
        _minimal_detect_workflow(
            """
      doc_only: ${{ steps.classify.outputs.doc_only }}
      run_core: ${{ steps.classify.outputs.run_core }}
""",
            steps="      - id: classify\n",
        ),
    )

    exit_code = diff.main(["--candidate", str(candidate), "--baseline", str(baseline)])
    captured = capsys.readouterr()
    report = json.loads(captured.out)

    assert exit_code == 0
    assert report["added_outputs_vs_baseline"] == []
    assert report["removed_outputs_vs_baseline"] == []
    assert report["invalid_step_output_references"] == {}


def test_template_gate_detect_outputs_expand_known_green_minimal_baseline() -> None:
    candidate = REPO_ROOT / "templates/consumer-repo/.github/workflows/pr-00-gate.yml"
    baseline = REPO_ROOT / "tests/fixtures/pr-00-gate-known-green-minimal.yml"

    report = diff.compare_gate_detect_outputs(candidate, baseline)

    assert report["removed_outputs_vs_baseline"] == []
    assert {
        "is_template_change",
        "is_test_only",
        "affected_consumers",
        "classification_rationale",
    } <= set(report["added_outputs_vs_baseline"])


def test_host_gate_detect_outputs_match_committed_baseline() -> None:
    report = diff.compare_gate_detect_outputs(HOST_GATE_WORKFLOW, HOST_DETECT_BASELINE)

    assert report["invalid_step_output_references"] == {}
    assert report["added_outputs_vs_baseline"] == []
    assert report["removed_outputs_vs_baseline"] == []
    assert (
        diff.main(["--candidate", str(HOST_GATE_WORKFLOW), "--baseline", str(HOST_DETECT_BASELINE)])
        == 0
    )


def test_issue_6121_pr_verification_plan_rejects_stale_unwired_claim() -> None:
    """Issue #6121: Known gaps must not claim host Gate omits gate_detect_output_diff."""
    text = PR_VERIFICATION_EVIDENCE_PLAN.read_text(encoding="utf-8")
    assert "not yet wired into Gate CI" not in text
    assert "template-drift-allowlist.txt" in text
    assert "Workflows host — satisfied:" in text


def test_cli_exits_nonzero_when_strict_baseline_detect_output_key_removed(tmp_path: Path) -> None:
    baseline = _write(
        tmp_path / "baseline.yml",
        _minimal_detect_workflow("""
      doc_only: ${{ steps.classify.outputs.doc_only }}
      run_core: ${{ steps.classify.outputs.run_core }}
"""),
    )
    candidate = _write(
        tmp_path / "candidate.yml",
        _minimal_detect_workflow("""
      doc_only: ${{ steps.classify.outputs.doc_only }}
"""),
    )

    result = subprocess.run(
        [
            sys.executable,
            "scripts/gate_detect_output_diff.py",
            "--candidate",
            str(candidate),
            "--baseline",
            str(baseline),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["invalid_step_output_references"] == {}
    assert report["removed_outputs_vs_baseline"] == ["run_core"]


def test_deliberate_break_gate_detect_output_baseline_fixture(tmp_path: Path) -> None:
    """Deliberate-break hook for Gate step ``Check Gate detect-job output baseline``.

    Delete one detect output key from ``tests/fixtures/pr-00-gate-known-green-host-detect.yml``
    (for example ``app_baseline_kit_required``) and ``pytest tests/scripts/test_gate_detect_output_diff.py``
    must fail until the baseline is restored.
    """
    baseline = _write(tmp_path / "baseline.yml", HOST_DETECT_BASELINE.read_text(encoding="utf-8"))
    text = baseline.read_text(encoding="utf-8")
    assert "app_baseline_kit_required:" in text
    baseline.write_text(
        "\n".join(
            line
            for line in text.splitlines()
            if not line.strip().startswith("app_baseline_kit_required:")
        )
        + "\n",
        encoding="utf-8",
    )

    exit_code = diff.main(["--candidate", str(HOST_GATE_WORKFLOW), "--baseline", str(baseline)])

    assert exit_code == 1


def test_deliberate_break_pr_verification_plan_doc_content(tmp_path: Path) -> None:
    """Deliberate-break hook for issue #6121 doc-content regression.

    Create a temporary pr-verification-evidence-plan.md with the stale claim
    that Gate CI does not run the checker (add ``not yet wired into Gate CI`` to
    the Known gaps section) and verify that
    ``test_issue_6121_pr_verification_plan_rejects_stale_unwired_claim``
    would fail on that content.
    """
    bad_text = (
        PR_VERIFICATION_EVIDENCE_PLAN.read_text(encoding="utf-8") + "\n\nnot yet wired into Gate CI"
    )
    bad_plan = _write(tmp_path / "pr-verification-evidence-plan.md", bad_text)

    # The bad text should contain the stale claim
    assert "not yet wired into Gate CI" in bad_plan.read_text(encoding="utf-8")
    # The actual file should not
    assert "not yet wired into Gate CI" not in PR_VERIFICATION_EVIDENCE_PLAN.read_text(
        encoding="utf-8"
    )
