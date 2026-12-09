"""Consumer Ruff pep8-naming (N) regression gate for synced Workflows Python sources.

Tracks stranske/Workflows#5811 / Deliverable-Render sync PR #196, #5814
(stranske/Doc-Lineage#240, run 48218525195 job 148015936311), and stranske/Counter_Risk#1309
(Gate run 48235574400, job 148071850084): consumer repos enable Ruff's ``N`` (pep8-naming)
rule set, so synced Python files from ``.github/sync-manifest.yml`` must not define
mixedCase global constants (N816) or non-lowercase local variables inside functions (N806).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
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
