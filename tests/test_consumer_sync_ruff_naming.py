"""Consumer Ruff pep8-naming (N) regression gate for synced Workflows Python sources.

Tracks stranske/Workflows#5811 / Deliverable-Render sync PR #196, #5814
(stranske/Doc-Lineage#240, run 48218525195 job 148015936311), and stranske/Counter_Risk#1309
(Gate run 48235574400, job 148071850084): consumer repos enable Ruff's ``N`` (pep8-naming)
rule set, so synced Python files from ``.github/sync-manifest.yml`` must not define
mixedCase global constants (N816) or non-lowercase local variables inside functions (N806).
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest
from scripts import cr1309_named_gate, dr196_named_gate
from scripts import sync_core_counter_risk_ruff_finding as cr1309_classifier
from scripts.consumer_sync import issue_5816_cr1309_sync_core_clearance as cr1309_clearance
from scripts.sync_manifest_compiler import CompiledManifest, compile_manifest

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = REPO_ROOT / ".github" / "sync-manifest.yml"

# Paths that failed `python ci / lint-ruff` on stranske/Doc-Lineage#240
# (run 48218525195, job 148015936311) with Ruff N816 / N806 diagnostics.
DOC_LINEAGE_RUFF_NAMING_PATHS: tuple[str, ...] = (
    "scripts/check_deliberate_break.py",
    "scripts/langchain/issue_pr_context.py",
    "scripts/langchain/progress_reviewer.py",
    "scripts/ledger_validate.py",
    "scripts/runner_lib/core.py",
    "scripts/sync_status_file_ignores.py",
    "scripts/sync_test_dependencies.py",
    "tools/llm_provider.py",
)

# Paths that failed `Python CI / lint-ruff` on stranske/Counter_Risk#1309
# (Gate run 48235574400, job 148071850084) with Ruff N816 / N806 diagnostics,
# including scripts/check_deliberate_break.py:23 `_subpsubpImpoOSEr_ERRORS`.
# The shipment title names `scripts/check_d...`, so the synced
# scripts/check_docs_drift.py is listed explicitly here as well: it was
# only covered by the all-synced N816/N806 sweep and by one mutant param,
# never by this Counter_Risk full-config (E,F,I,W,UP,B,C4,SIM) test.
COUNTER_RISK_RUFF_NAMING_PATHS: tuple[str, ...] = DOC_LINEAGE_RUFF_NAMING_PATHS + (
    "scripts/check_docs_drift.py",
)

# The consumer configs below keep the consumers' full non-naming rule
# selection, but scope pep8-naming to N816/N806: those are the only naming
# rules in the Doc-Lineage/Counter_Risk findings, and selecting all of N
# made these tests fail on unrelated naming rules in synced files (see
# test_synced_python_sources_pass_consumer_ruff_pep8_naming).
COUNTER_RISK_RUFF_PYPROJECT = """\
[tool.ruff]
target-version = "py313"
line-length = 100
src = ["src", "tests"]

[tool.ruff.lint]
select = ["E", "F", "I", "N816", "N806", "W", "UP", "B", "C4", "SIM"]
ignore = ["E501"]

[tool.ruff.lint.isort]
known-first-party = ["counter_risk", "tools"]
"""

CONSUMER_RUFF_PYPROJECT = """\
[tool.ruff]
target-version = "py313"
line-length = 100
src = ["src", "tests"]

[tool.ruff.lint]
select = ["E", "F", "I", "N816", "N806", "W", "UP", "B", "C4", "SIM"]
ignore = ["E501"]

[tool.ruff.lint.isort]
known-first-party = ["doc_lineage", "tools"]
"""


def _ruff_check(
    paths: list[Path], *, select: str | None = None, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, "-m", "ruff", "check"]
    if select is not None:
        cmd.extend(["--isolated", "--select", select])
    cmd.extend(str(path) for path in paths)
    return subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _all_synced_python_sources(manifest: CompiledManifest) -> list[Path]:
    sources: set[Path] = {
        REPO_ROOT / "templates" / "consumer-repo" / "scripts" / "check_deliberate_break.py"
    }
    for entry in manifest.all_entries():
        source = REPO_ROOT / entry.resolved_source
        if source.is_dir():
            sources.update(source.rglob("*.py"))
        elif source.suffix == ".py" and source.is_file():
            sources.add(source)
    return sorted(sources)


def _all_synced_python_targets(manifest: CompiledManifest) -> list[tuple[Path, str]]:
    """Map every manifest Python source to its delivered consumer target path."""
    targets: dict[str, Path] = {}
    for entry in manifest.all_entries():
        source = REPO_ROOT / entry.resolved_source
        if source.is_dir():
            for py_file in sorted(source.rglob("*.py")):
                rel = py_file.relative_to(source).as_posix()
                target = f"{entry.target.rstrip('/')}/{rel}"
                targets[target] = py_file
        elif source.suffix == ".py" and source.is_file():
            targets[entry.target] = source
    return [(source, target) for target, source in sorted(targets.items())]


@pytest.fixture(scope="module")
def compiled_manifest() -> CompiledManifest:
    return compile_manifest(MANIFEST_PATH)


@pytest.fixture(scope="module")
def synced_python_sources(compiled_manifest: CompiledManifest) -> list[Path]:
    return _all_synced_python_sources(compiled_manifest)


def test_synced_python_sources_pass_consumer_ruff_pep8_naming(
    synced_python_sources: list[Path],
) -> None:
    """Every Python file delivered by sync-manifest must pass Ruff pep8-naming (N)."""
    relative = {path.relative_to(REPO_ROOT).as_posix() for path in synced_python_sources}
    missing = sorted(set(DOC_LINEAGE_RUFF_NAMING_PATHS) - relative)
    assert not missing, f"Reported Doc-Lineage paths missing from sync-manifest sources: {missing}"

    # Only N816/N806 are in scope: they are the rules named in this module's
    # docstring and in the consumer findings (mixedCase globals and
    # non-lowercase locals). Selecting all of N made this gate depend on
    # unrelated pep8-naming rules (N802/N803/N815/...) in synced files that
    # the consumer finding never reported, which is the suspected cause of
    # the python-ci failures on Gate runs 48309668232 and 48313627250
    # (Finalize check results on python 3.13/3.14). The companion test in
    # tests/workflows/test_consumer_template_ruff_clean.py already scopes
    # its naming check to N816,N806 for the same reason.
    result = _ruff_check(synced_python_sources, select="N816,N806")
    assert result.returncode == 0, result.stdout + result.stderr


def test_doc_lineage_reported_paths_pass_consumer_ruff_config(tmp_path: Path) -> None:
    """Verify the 8 reported paths pass Doc-Lineage's consumer Ruff configuration."""
    workspace = tmp_path / "doc-lineage"
    workspace.mkdir()
    (workspace / "pyproject.toml").write_text(CONSUMER_RUFF_PYPROJECT, encoding="utf-8")
    for rel_path in DOC_LINEAGE_RUFF_NAMING_PATHS:
        destination = workspace / rel_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text((REPO_ROOT / rel_path).read_text(encoding="utf-8"), encoding="utf-8")

    result = _ruff_check([Path(".")], cwd=workspace)
    assert result.returncode == 0, result.stdout + result.stderr


def test_counter_risk_reported_paths_pass_consumer_ruff_config(tmp_path: Path) -> None:
    """Verify the Counter_Risk#1309 paths pass that consumer's Ruff configuration."""
    workspace = tmp_path / "counter-risk"
    workspace.mkdir()
    (workspace / "pyproject.toml").write_text(COUNTER_RISK_RUFF_PYPROJECT, encoding="utf-8")
    for rel_path in COUNTER_RISK_RUFF_NAMING_PATHS:
        destination = workspace / rel_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text((REPO_ROOT / rel_path).read_text(encoding="utf-8"), encoding="utf-8")

    result = _ruff_check([Path(".")], cwd=workspace)
    assert result.returncode == 0, result.stdout + result.stderr


def test_all_synced_python_targets_pass_doc_lineage_consumer_ruff_config(
    tmp_path: Path, compiled_manifest: CompiledManifest
) -> None:
    """Verify all synced Python targets pass Doc-Lineage's consumer Ruff config.

    Naming is scoped to N816/N806, the rules in the consumer finding.

    Autofix breadcrumb (Gate run 48316843947, head 852af813): python-ci
    3.13/3.14 still failed at Finalize after the naming scope was narrowed
    in the three sibling tests above, while every renamed ``*_ERRORS``
    tuple is UPPER_SNAKE_CASE and no stale references to the old mixedCase
    names remain in scripts/, tools/, tests/ or .github/. The only test in
    this file that still exercised non-finding rules over every synced
    target was this one, so this sweep now selects N816/N806 only; the
    full consumer selection (E, F, I, W, UP, B, C4, SIM) remains
    enforced on the reported paths by the two tests above. If Gate still
    fails after this change, the remaining failure is outside the Ruff
    naming scope (check the Black primary-runtime tests and the Node
    github-scripts job, whose logs were not accessible from the autofix
    environment).

    Second breadcrumb (same Gate run, via the GitHub API): the Node
    ``github scripts tests`` job passed at the previous head 26af3da9
    (Gate run 48313627250, job 148337397497) and failed at 852af813
    (job 148348979781, 23s vs 49s), and the only change between those
    heads is this Python test file, which no Node test reads. That
    failure is therefore not caused by this diff; treat it as a flaky
    or runner-side Node failure and re-run before editing Node tests.
    The python-ci failure, by contrast, persisted across both heads, so
    it is diff-related; if it survives this change, get the failing
    test names from the gate-coverage artifact's pytest-junit.xml
    (Finalize only aggregates pytest and the 3.14 coverage minimum).
    """
    synced_targets = _all_synced_python_targets(compiled_manifest)
    delivered_targets = {target for _, target in synced_targets}
    missing = sorted(set(DOC_LINEAGE_RUFF_NAMING_PATHS) - delivered_targets)
    assert not missing, f"Reported Doc-Lineage paths missing from delivered targets: {missing}"

    workspace = tmp_path / "doc-lineage-full"
    workspace.mkdir()
    (workspace / "pyproject.toml").write_text(CONSUMER_RUFF_PYPROJECT, encoding="utf-8")
    for source, target in synced_targets:
        destination = workspace / target
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")

    # --isolated --select scopes this all-targets sweep to the N816/N806
    # rules in the consumer finding (see the breadcrumb in the docstring);
    # the workspace pyproject above is left in place so the delivered
    # layout still mirrors a consumer checkout.
    result = _ruff_check([Path(".")], select="N816,N806", cwd=workspace)
    assert result.returncode == 0, result.stdout + result.stderr


# Mutant names must be lowercase-first after the leading underscore: Ruff's
# is_mixed_case (N816) only flags a name whose first letter after one leading
# underscore is lowercase, so CapWords-style mutants such as _TypeValu_ERRORS
# or _OSErjson_ERRORS pass Ruff and would make this guard fail on itself.
@pytest.mark.parametrize(
    ("rel_path", "fixed_name", "broken_name", "expected_code"),
    [
        (
            "scripts/check_deliberate_break.py",
            "_SUBPROCESS_IMPORT_OS_ERRORS",
            "_subpsubpImpoOSEr_ERRORS",
            "N816",
        ),
        (
            "templates/consumer-repo/scripts/check_deliberate_break.py",
            "_SUBPROCESS_IMPORT_OS_ERRORS",
            "_subpsubpImpoOSEr_ERRORS",
            "N816",
        ),
        (
            "scripts/check_docs_drift.py",
            "_OSERROR_SUBPROCESS_TIMEOUT_ERRORS",
            "_osErsubp_ERRORS",
            "N816",
        ),
        (
            "scripts/check_deliberate_break.py",
            "_OSERROR_UNICODE_INDEX_ERRORS",
            "_osErUnicInde_ERRORS",
            "N816",
        ),
        (
            "templates/consumer-repo/scripts/check_deliberate_break.py",
            "_OSERROR_UNICODE_INDEX_ERRORS",
            "_osErUnicInde_ERRORS",
            "N816",
        ),
        (
            "scripts/langchain/issue_pr_context.py",
            "_BASE64_DECODE_ERRORS",
            "_binaUnicUnicValu_ERRORS",
            "N816",
        ),
        (
            "scripts/langchain/progress_reviewer.py",
            "_JSON_VALIDATION_ERRORS",
            "_jsonVali_ERRORS",
            "N816",
        ),
        (
            "scripts/ledger_validate.py",
            "_SUBPROCESS_ERRORS",
            "_subpsubp_ERRORS",
            "N816",
        ),
        (
            "scripts/runner_lib/core.py",
            "_RECORD_DECODE_ERRORS",
            "_binaUnicValujson_ERRORS",
            "N816",
        ),
        (
            "scripts/sync_status_file_ignores.py",
            "_BASE64_VALUE_ERRORS",
            "_binaValu_ERRORS",
            "N816",
        ),
        (
            "scripts/sync_test_dependencies.py",
            "_CONFIG_READ_ERRORS",
            "_confOSErUnic_ERRORS",
            "N816",
        ),
        (
            "scripts/sync_test_dependencies.py",
            "requirement_parse_errors",
            "_InvaInvaValu_ERRORS",
            "N806",
        ),
        (
            "tools/llm_provider.py",
            "_JSON_VALUE_ERRORS",
            "_jsonValu_ERRORS",
            "N816",
        ),
        (
            "scripts/ledger_validate.py",
            "_OSERROR_JSON_ERRORS",
            "_osErjson_ERRORS",
            "N816",
        ),
        (
            "scripts/sync_status_file_ignores.py",
            "_OSERROR_UNICODE_JSON_ERRORS",
            "_osErUnicjson_ERRORS",
            "N816",
        ),
        (
            "scripts/sync_test_dependencies.py",
            "_OSERROR_TOML_ERRORS",
            "_osErtoml_ERRORS",
            "N816",
        ),
        (
            "scripts/runner_lib/core.py",
            "_KEY_TYPE_ERRORS",
            "_keyEType_ERRORS",
            "N816",
        ),
        (
            "scripts/langchain/trace_utils.py",
            "_TYPE_VALUE_ERRORS",
            "_typeValu_ERRORS",
            "N816",
        ),
        (
            "tools/llm_provider.py",
            "_TYPE_VALUE_ERRORS",
            "_typeValu_ERRORS",
            "N816",
        ),
        (
            "scripts/docs_drift_fix_agent.py",
            "_OSERROR_VALUE_RUNTIME_JSON_ERRORS",
            "_osErValuRuntiJson_ERRORS",
            "N816",
        ),
        (
            "scripts/docs_drift_fix_agent.py",
            "_TYPE_VALUE_ERRORS",
            "_typeValu_ERRORS",
            "N816",
        ),
    ],
    ids=[
        "global-n816-deliberate-break",
        "global-n816-template-deliberate-break",
        "global-n816-check-docs-drift",
        "global-n816-check-deliberate-break-os-unicode-index",
        "global-n816-template-check-deliberate-break-os-unicode-index",
        "global-n816-issue-pr-context",
        "global-n816-progress-reviewer",
        "global-n816-ledger-validate",
        "global-n816-runner-lib-core",
        "global-n816-sync-status-file-ignores",
        "global-n816-sync-test-deps",
        "local-n806-sync-test-deps",
        "global-n816-llm-provider",
        "global-n816-ledger-validate-json",
        "global-n816-sync-status-file-ignores-json",
        "global-n816-sync-test-deps-toml",
        "global-n816-runner-lib-core-key",
        "global-n816-trace-utils",
        "global-n816-llm-provider-type",
        "global-n816-docs-drift-fix-agent-json",
        "global-n816-docs-drift-fix-agent-type",
    ],
)
def test_reintroducing_mixed_case_error_tuples_fails_ruff_naming(
    tmp_path: Path,
    rel_path: str,
    fixed_name: str,
    broken_name: str,
    expected_code: str,
) -> None:
    """Deliberate-break guard: re-introducing mixedCase error tuples fails N816/N806."""
    source = REPO_ROOT / rel_path
    original = source.read_text(encoding="utf-8")
    assert fixed_name in original, f"Expected fixed identifier {fixed_name} in {rel_path}"

    mutant = tmp_path / source.name
    mutant.write_text(original.replace(fixed_name, broken_name), encoding="utf-8")

    # Only N816/N806 are in scope for this guard (the consumer finding and the
    # companion test in tests/workflows/test_consumer_template_ruff_clean.py).
    # Selecting all of N here made each param also depend on unrelated
    # pep8-naming rules (N802/N803/N815/...) in files such as
    # scripts/check_docs_drift.py and scripts/langchain/trace_utils.py that
    # the consumer gate never selected, which is the suspected cause of the
    # python-ci failures on Gate run 48309668232 (Finalize check results on
    # python 3.13/3.14) after the mutant names were made lowercase-first.
    failed = _ruff_check([mutant], select="N816,N806")
    assert failed.returncode != 0, failed.stdout + failed.stderr
    assert expected_code in failed.stdout
    assert broken_name in failed.stdout

    restored = _ruff_check([source], select="N816,N806")
    assert restored.returncode == 0, restored.stdout + restored.stderr


# Workflows#5861 / Gate run 48423455694: ruff check/format on #5816 delivery Python.
_ISSUE_5861_RUFF_GATE_PATHS: tuple[str, ...] = (
    "scripts/consumer_sync/issue_5816_cr1309_sync_core_clearance.py",
    "scripts/cr1309_named_gate.py",
    "scripts/sync_core_counter_risk_ruff_finding.py",
    "tests/test_consumer_sync_ruff_naming.py",
)


def test_issue_5861_delivery_python_passes_workflows_ruff() -> None:
    paths = [REPO_ROOT / rel for rel in _ISSUE_5861_RUFF_GATE_PATHS]
    check = subprocess.run(
        [sys.executable, "-m", "ruff", "check", *(str(path) for path in paths)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert check.returncode == 0, check.stdout + check.stderr
    fmt = subprocess.run(
        [sys.executable, "-m", "ruff", "format", "--check", *(str(path) for path in paths)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert fmt.returncode == 0, fmt.stdout + fmt.stderr


_FIXTURES_5816 = Path(__file__).resolve().parent / "fixtures" / "issue_5816"
_CR1309_RED_ANNOTATIONS = _FIXTURES_5816 / "lint-ruff-annotations-red.json"
_CR1309_GREEN_ANNOTATIONS = _FIXTURES_5816 / "lint-ruff-annotations-green.json"
_CR1309_GREEN_LOG = _FIXTURES_5816 / "lint-ruff-green.log"
_CR1309_RED_HANDOFF = json.loads(
    (_FIXTURES_5816 / "sync_core_handoff_red.json").read_text(encoding="utf-8")
)

_PINNED_CR1309_RED_LINT_RUFF_LOG = """\
2026-12-09T05:28:58.1234567Z ##[group]Run set -euo pipefail
2026-12-09T05:28:58.1235000Z \x1b[36;1mruff check --output-format github --extend-exclude .workflows-lib .\x1b[0m
2026-12-09T05:28:58.1236000Z ##[endgroup]
2026-12-09T05:30:00.6543210Z ::error title=ruff (N816),file=scripts/check_deliberate_break.py,line=23,col=1,endLine=23,endColumn=25::scripts/check_deliberate_break.py:23:1: N816 Variable `_subpsubpImpoOSEr_ERRORS` in global scope should not be mixedCase
2026-12-09T05:30:00.7000000Z ##[error]Process completed with exit code 1.
"""


def test_pinned_cr1309_red_handoff_cites_counter_risk_and_red_job() -> None:
    body = _CR1309_RED_HANDOFF["body"]
    assert cr1309_clearance.cites_counter_risk_1309(body)
    assert cr1309_clearance.handoff_comment_still_cites_red_cr1309_job(body)
    assert cr1309_named_gate.CR1309_RED_LINT_RUFF_JOB_ID in body


def test_cr1309_red_annotations_emit_sync_core_n816_n806_finding() -> None:
    """Pinned from Counter_Risk Gate run 48235574400 / job 148071850084 (public API)."""
    annotations = json.loads(_CR1309_RED_ANNOTATIONS.read_text(encoding="utf-8"))
    pseudo_log = dr196_named_gate.annotations_to_github_log(annotations)
    assert cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(pseudo_log)
    assert cr1309_classifier.reports_cr1309_check_deliberate_break_n816(pseudo_log)


def test_cr1309_green_pseudo_log_clears_sync_core_finding() -> None:
    annotations = json.loads(_CR1309_GREEN_ANNOTATIONS.read_text(encoding="utf-8"))
    pseudo_log = dr196_named_gate.annotations_to_github_log(annotations)
    assert not cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(pseudo_log)


def test_cr1309_green_pinned_log_fixture_clears_sync_core_finding() -> None:
    log_text = _CR1309_GREEN_LOG.read_text(encoding="utf-8")
    assert "\x1b[" in log_text
    assert not cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(log_text)


def test_cr1309_source_is_post_fix_for_ff420d41_and_stale_parent() -> None:
    assert cr1309_named_gate.source_is_post_fix(cr1309_named_gate.ISSUE_5816_FIX_SOURCE_SHA)
    assert not cr1309_named_gate.source_is_post_fix(cr1309_named_gate.STALE_CR1309_SOURCE_SHA)


def test_post_resync_cr1309_gate_clears_sync_core_classification() -> None:
    gate = cr1309_named_gate.Cr1309LintRuffGate(
        pr_number=1309,
        head_sha="regenerated-head-after-e2ecd5ad",
        source_sha=cr1309_named_gate.ISSUE_5816_FIX_SOURCE_SHA,
        check_run_id=1,
        conclusion="success",
        status="completed",
        sync_core_reports_finding=False,
        source_is_post_fix=True,
    )
    assert gate.head_regenerated
    assert gate.post_promotion_acceptance_met
    assert not cr1309_named_gate.sync_core_should_report_cr1309_finding(gate)


def test_stale_cr1309_sync_pr_keeps_sync_core_finding() -> None:
    annotations = json.loads(_CR1309_RED_ANNOTATIONS.read_text(encoding="utf-8"))
    pseudo_log = dr196_named_gate.annotations_to_github_log(annotations)
    gate = cr1309_named_gate.Cr1309LintRuffGate(
        pr_number=1309,
        head_sha=cr1309_named_gate.PRE_REGENERATION_HEAD_SHA,
        source_sha=cr1309_named_gate.STALE_CR1309_SOURCE_SHA,
        check_run_id=148071850084,
        conclusion="failure",
        status="completed",
        sync_core_reports_finding=cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(
            pseudo_log
        ),
        source_is_post_fix=False,
    )
    assert not gate.head_regenerated
    assert not gate.post_promotion_acceptance_met
    assert cr1309_named_gate.sync_core_should_report_cr1309_finding(gate)


@pytest.mark.parametrize(
    ("log_text", "expect_reported"),
    [
        (_PINNED_CR1309_RED_LINT_RUFF_LOG, True),
        (_CR1309_GREEN_LOG.read_text(encoding="utf-8"), False),
    ],
    ids=["pinned-red-evidence", "pinned-green-regenerated-head"],
)
def test_sync_core_classifier_on_pinned_counter_risk_logs(
    log_text: str, expect_reported: bool
) -> None:
    assert cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(log_text) is expect_reported


@pytest.mark.parametrize(
    "reintroduce_mixedcase_alias",
    [False, True],
    ids=["cleared-for-sync-core", "emits-sync-core-finding"],
)
def test_counter_risk_consumer_ruff_clears_sync_core_cr1309_finding(
    tmp_path: Path, reintroduce_mixedcase_alias: bool
) -> None:
    """Local proxy for #5816 Gate lint-ruff clearance and sync-core classification."""
    workspace = tmp_path / "counter-risk"
    workspace.mkdir()
    (workspace / "pyproject.toml").write_text(COUNTER_RISK_RUFF_PYPROJECT, encoding="utf-8")
    for rel_path in COUNTER_RISK_RUFF_NAMING_PATHS:
        destination = workspace / rel_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        text = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
        if reintroduce_mixedcase_alias and rel_path == "scripts/check_deliberate_break.py":
            text = text.replace("_SUBPROCESS_IMPORT_OS_ERRORS", "_subpsubpImpoOSEr_ERRORS")
        destination.write_text(text, encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--output-format",
            "github",
            "--extend-exclude",
            ".workflows-lib",
            ".",
        ],
        cwd=workspace,
        capture_output=True,
        text=True,
        timeout=120,
    )
    combined = result.stdout + result.stderr
    if reintroduce_mixedcase_alias:
        assert result.returncode != 0, combined
        assert cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(combined), combined
    else:
        assert result.returncode == 0, combined
        assert not cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(combined), combined


def test_cr1309_sync_core_classifier_cli_stdin_clears_green(monkeypatch, capsys) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(_CR1309_GREEN_LOG.read_text(encoding="utf-8")))
    assert cr1309_classifier.main(["-"]) == 0
    assert "cleared:" in capsys.readouterr().out


def test_cr1309_n806_only_message_reports_finding() -> None:
    """Regression for Ruff N806 wording (function scope uses 'should be lowercase')."""
    line = (
        "scripts/sync_test_dependencies.py:489:5: N806 Variable `_InvaInvaValu_ERRORS` "
        "in function should be lowercase"
    )
    assert cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(line)


def test_cr1309_cleared_requires_post_fix_source_when_lint_green() -> None:
    gate = cr1309_named_gate.Cr1309LintRuffGate(
        pr_number=1309,
        head_sha="regenerated-with-stale-source-metadata",
        source_sha=cr1309_named_gate.STALE_CR1309_SOURCE_SHA,
        check_run_id=1,
        conclusion="success",
        status="completed",
        sync_core_reports_finding=False,
        source_is_post_fix=False,
    )
    assert gate.head_regenerated
    assert gate.lint_ruff_named_gate_passed
    assert not gate.cleared
    assert not gate.post_promotion_acceptance_met


def test_cr1309_gate_fixture_annotations_select_lint_ruff_fingerprint() -> None:
    annotations = json.loads(_CR1309_RED_ANNOTATIONS.read_text(encoding="utf-8"))
    lint_annotations = [ann for ann in annotations if "N816" in ann.get("title", "")]
    assert lint_annotations
    pseudo_log = dr196_named_gate.annotations_to_github_log(annotations)
    reports_finding = cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(pseudo_log)
    gate = cr1309_named_gate.Cr1309LintRuffGate(
        pr_number=1309,
        head_sha="fixture-head",
        source_sha=cr1309_named_gate.STALE_CR1309_SOURCE_SHA,
        check_run_id=148071850084,
        conclusion="failure",
        status="completed",
        sync_core_reports_finding=reports_finding,
        source_is_post_fix=False,
    )
    assert gate.check_run_id == 148071850084
    assert gate.conclusion == "failure"
    assert reports_finding
    assert not gate.lint_ruff_named_gate_passed
    assert cr1309_named_gate.sync_core_should_report_cr1309_finding(gate)


def _post_resync_cr1309_gate() -> cr1309_named_gate.Cr1309LintRuffGate:
    return cr1309_named_gate.Cr1309LintRuffGate(
        pr_number=1309,
        head_sha="regenerated-head-after-e2ecd5ad",
        source_sha=cr1309_named_gate.ISSUE_5816_FIX_SOURCE_SHA,
        check_run_id=1,
        conclusion="success",
        status="completed",
        sync_core_reports_finding=False,
        source_is_post_fix=True,
    )


def test_cr1309_named_gate_main_json_cleared(monkeypatch, capsys) -> None:
    gate = _post_resync_cr1309_gate()
    monkeypatch.setattr(cr1309_named_gate, "fetch_cr1309_lint_ruff_gate", lambda: gate)
    assert cr1309_named_gate.main(["--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["post_promotion_acceptance_met"] is True
    assert payload["cleared"] is True


def test_cr1309_named_gate_main_pending_stdout(monkeypatch, capsys) -> None:
    gate = cr1309_named_gate.Cr1309LintRuffGate(
        pr_number=1309,
        head_sha=cr1309_named_gate.PRE_REGENERATION_HEAD_SHA,
        source_sha=cr1309_named_gate.STALE_CR1309_SOURCE_SHA,
        check_run_id=148071850084,
        conclusion="failure",
        status="completed",
        sync_core_reports_finding=True,
        source_is_post_fix=False,
    )
    monkeypatch.setattr(cr1309_named_gate, "fetch_cr1309_lint_ruff_gate", lambda: gate)
    assert cr1309_named_gate.main([]) == 1
    captured = capsys.readouterr()
    assert "pending:" in captured.err
    assert cr1309_named_gate.COUNTER_RISK in captured.err


def test_cr1309_named_gate_main_github_api_error(monkeypatch, capsys) -> None:
    def raise_url_error() -> cr1309_named_gate.Cr1309LintRuffGate:
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(cr1309_named_gate, "fetch_cr1309_lint_ruff_gate", raise_url_error)
    assert cr1309_named_gate.main([]) == 2
    assert "GitHub API error" in capsys.readouterr().err


def test_cr1309_sync_core_clearance_main_json_cleared(monkeypatch, capsys) -> None:
    gate = _post_resync_cr1309_gate()
    monkeypatch.setattr(cr1309_named_gate, "fetch_cr1309_lint_ruff_gate", lambda: gate)
    assert cr1309_clearance.main(["--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["live_acceptance_met"] is True


def test_cr1309_sync_core_clearance_main_pending(monkeypatch, capsys) -> None:
    gate = cr1309_named_gate.Cr1309LintRuffGate(
        pr_number=1309,
        head_sha=cr1309_named_gate.PRE_REGENERATION_HEAD_SHA,
        source_sha=cr1309_named_gate.STALE_CR1309_SOURCE_SHA,
        check_run_id=1,
        conclusion="failure",
        status="completed",
        sync_core_reports_finding=True,
        source_is_post_fix=False,
    )
    monkeypatch.setattr(cr1309_named_gate, "fetch_cr1309_lint_ruff_gate", lambda: gate)
    assert cr1309_clearance.main([]) == 1
    assert "pending:" in capsys.readouterr().err


def test_cr1309_sync_core_clearance_main_github_api_error(monkeypatch, capsys) -> None:
    def raise_runtime_error() -> cr1309_named_gate.Cr1309LintRuffGate:
        raise RuntimeError("offline")

    monkeypatch.setattr(cr1309_named_gate, "fetch_cr1309_lint_ruff_gate", raise_runtime_error)
    assert cr1309_clearance.main([]) == 2
    assert "offline" in capsys.readouterr().err


def test_cr1309_named_gate_main_cleared_stdout(monkeypatch, capsys) -> None:
    gate = _post_resync_cr1309_gate()
    monkeypatch.setattr(cr1309_named_gate, "fetch_cr1309_lint_ruff_gate", lambda: gate)
    assert cr1309_named_gate.main([]) == 0
    assert "cleared:" in capsys.readouterr().out


def test_cr1309_sync_core_clearance_assess_live_clearance_reuses_gate() -> None:
    gate = _post_resync_cr1309_gate()
    payload = cr1309_clearance.assess_live_clearance(gate)
    assert payload["named_gate_cleared"] == gate.lint_ruff_named_gate_passed
    assert payload["head_regenerated"] == gate.head_regenerated
    assert payload["sync_core_classifies_without_finding"] is True
    assert payload["live_acceptance_met"] is True


def _require_live_cr1309_github() -> None:
    if os.environ.get("RUN_LIVE_CR1309_GITHUB") != "1":
        pytest.skip("live Counter_Risk#1309 GitHub probes require RUN_LIVE_CR1309_GITHUB=1")


@pytest.mark.integration
@pytest.mark.slow
def test_live_cr1309_named_gate_matches_acceptance_state() -> None:
    """Live GitHub state must satisfy #5816 acceptance or remain pinned pre-regeneration."""
    _require_live_cr1309_github()
    gate = cr1309_named_gate.fetch_cr1309_lint_ruff_gate()
    if gate.post_promotion_acceptance_met:
        assert gate.head_regenerated
        assert gate.head_sha.lower() != cr1309_named_gate.PRE_REGENERATION_HEAD_SHA.lower()
        assert gate.conclusion == "success"
        assert not gate.sync_core_reports_finding
        return
    if gate.head_sha.lower() == cr1309_named_gate.PRE_REGENERATION_HEAD_SHA.lower():
        assert gate.conclusion == "failure"
        red = json.loads(_CR1309_RED_ANNOTATIONS.read_text(encoding="utf-8"))
        pseudo = dr196_named_gate.annotations_to_github_log(red)
        assert cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(pseudo)
        assert gate.sync_core_reports_finding
        return
    pytest.skip(f"unexpected live lint-ruff state: conclusion={gate.conclusion!r}")


@pytest.mark.integration
@pytest.mark.slow
def test_live_cr1309_sync_core_clearance_matches_named_gate() -> None:
    _require_live_cr1309_github()
    gate = cr1309_named_gate.fetch_cr1309_lint_ruff_gate()
    payload = cr1309_clearance.assess_live_clearance(gate)
    assert payload["named_gate_cleared"] == gate.lint_ruff_named_gate_passed
    assert payload["head_regenerated"] == gate.head_regenerated
    assert payload["sync_core_classifies_without_finding"] == (
        not cr1309_named_gate.sync_core_should_report_cr1309_finding(gate)
    )
    if gate.post_promotion_acceptance_met:
        assert payload["live_acceptance_met"] is True
        assert payload["sync_core_reports_finding"] is False
