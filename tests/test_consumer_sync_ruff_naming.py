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
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
from scripts import api_client, sync_pr_named_gate
from scripts.consumer_sync.classify_sync_core_handoff import _is_sync_core_handoff
from scripts.sync_manifest_compiler import CompiledManifest, compile_manifest

REPO_ROOT = Path(__file__).resolve().parents[1]

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_N816_N806_ERRORS_LINE_RE = re.compile(
    r": (N816|N806) Variable `[^`]*_ERRORS` in (global scope|function) should not be "
    r"(mixedCase|lowercase)"
)
CR1309_CHECK_DELIBERATE_BREAK_N816 = (
    "N816 Variable `_subpsubpImpoOSEr_ERRORS` in global scope should not be mixedCase"
)


def _normalize_job_log(log_text: str) -> str:
    return _ANSI_ESCAPE_RE.sub("", log_text)


def reports_counter_risk_lint_ruff_n816_n806(log_text: str) -> bool:
    normalized = _normalize_job_log(log_text)
    return any(_N816_N806_ERRORS_LINE_RE.search(line) for line in normalized.splitlines())


def reports_cr1309_check_deliberate_break_n816(log_text: str) -> bool:
    normalized = _normalize_job_log(log_text)
    if CR1309_CHECK_DELIBERATE_BREAK_N816 not in normalized:
        return False
    return "check_deliberate_break.py" in normalized


class _Cr1309Classifier:
    @staticmethod
    def reports_counter_risk_lint_ruff_n816_n806(log_text: str) -> bool:
        return reports_counter_risk_lint_ruff_n816_n806(log_text)

    @staticmethod
    def reports_cr1309_check_deliberate_break_n816(log_text: str) -> bool:
        return reports_cr1309_check_deliberate_break_n816(log_text)

    @staticmethod
    def main(argv: list[str] | None = None) -> int:
        import argparse

        parser = argparse.ArgumentParser()
        parser.add_argument("log_path", type=Path)
        args = parser.parse_args(argv)
        if str(args.log_path) == "-":
            log_text = sys.stdin.read()
        else:
            log_text = args.log_path.read_text(encoding="utf-8")
        if reports_counter_risk_lint_ruff_n816_n806(log_text):
            print(
                "still-reported: Counter_Risk#1309 Python CI / lint-ruff N816/N806 *_ERRORS",
                file=sys.stderr,
            )
            return 1
        print("cleared: Counter_Risk lint-ruff N816/N806 *_ERRORS findings absent")
        return 0


cr1309_classifier = _Cr1309Classifier()

COUNTER_RISK = "stranske/Counter_Risk"
COUNTER_RISK_PR = 1309
COUNTER_RISK_ISSUE = "stranske/Counter_Risk#1309"
LINT_RUFF_CHECK_NAME = "Python CI / lint-ruff"
ISSUE_5816_FIX_SOURCE_SHA = "ff420d410daabbac518f04642d76acb7646adf5d"
STALE_CR1309_SOURCE_SHA = "a6ba22107f981e9531d41c71fbf39ae9530e3279"
PRE_REGENERATION_HEAD_SHA = "e2ecd5ad9cb8f1d8893b8517037acfff3584a288"
CR1309_RED_LINT_RUFF_JOB_ID = "148071850084"
TRIP_PLANNER_CANARY_PR = 2098
TRIP_PLANNER_CANARY_HEAD_SHA = "9e8453a50a05ca30e9907861976c48a258ae50ce"
WORKFLOWS_5850_MERGED_AT = "2026-12-09T20:51:04Z"
PINNED_MAINT_68_RUN_ID = 48353652101
PINNED_MAINT_71_RUN_ID = 48354158255
WORKFLOWS_REPO = "stranske/Workflows"


@dataclass(frozen=True)
class Cr1309LintRuffGate:
    pr_number: int
    head_sha: str
    source_sha: str | None
    check_run_id: int | None
    conclusion: str | None
    status: str | None
    sync_core_reports_finding: bool
    source_is_post_fix: bool
    pr_state: str | None = None

    @property
    def head_regenerated(self) -> bool:
        return self.head_sha.lower() != PRE_REGENERATION_HEAD_SHA.lower()

    @property
    def lint_ruff_named_gate_passed(self) -> bool:
        return (
            self.conclusion == "success"
            and self.status == "completed"
            and not self.sync_core_reports_finding
        )

    @property
    def cleared(self) -> bool:
        return self.head_regenerated and self.lint_ruff_named_gate_passed

    @property
    def post_promotion_acceptance_met(self) -> bool:
        return self.cleared and not self.sync_core_reports_finding


def _cr1309_source_is_post_fix(source_sha: str | None) -> bool:
    return sync_pr_named_gate.source_is_post_fix(
        source_sha,
        fix_sha=ISSUE_5816_FIX_SOURCE_SHA,
        stale_sha=STALE_CR1309_SOURCE_SHA,
        repo_root=REPO_ROOT,
    )


def sync_core_should_report_cr1309_finding(gate: Cr1309LintRuffGate) -> bool:
    return gate.sync_core_reports_finding


def verify_pre_promotion_fleet_pins(token: str | None = None) -> None:
    auth = token or sync_pr_named_gate.github_token()
    trip_planner = api_client.fetch_pull_request(
        "stranske/trip-planner", TRIP_PLANNER_CANARY_PR, auth
    )
    canary_head = trip_planner["head"]["sha"]
    if canary_head.lower() != TRIP_PLANNER_CANARY_HEAD_SHA.lower():
        raise AssertionError(
            "trip-planner canary head moved before Counter_Risk#1309 regeneration: "
            f"expected {TRIP_PLANNER_CANARY_HEAD_SHA}, got {canary_head}"
        )
    owner, repo = WORKFLOWS_REPO.split("/", 1)
    for workflow_file, pinned_run_id in (
        ("maint-68-sync-consumer-repos.yml", PINNED_MAINT_68_RUN_ID),
        ("maint-71-merge-sync-prs.yml", PINNED_MAINT_71_RUN_ID),
    ):
        payload = api_client.request_json_once(
            "GET",
            f"/repos/{owner}/{repo}/actions/workflows/{workflow_file}/runs?per_page=5",
            auth,
        )
        runs = payload.get("workflow_runs") or []
        if not runs:
            raise AssertionError(f"no workflow runs returned for {workflow_file}")
        if runs[0]["id"] != pinned_run_id:
            raise AssertionError(
                f"latest {workflow_file} run moved before CR1309 promotion: "
                f"expected {pinned_run_id}, got {runs[0]['id']}"
            )
        newer = [run for run in runs if run.get("created_at", "") > WORKFLOWS_5850_MERGED_AT]
        if newer:
            ids = ", ".join(str(run["id"]) for run in newer)
            raise AssertionError(
                f"{workflow_file} ran after Workflows#5850 merge "
                f"({WORKFLOWS_5850_MERGED_AT}): {ids}"
            )


def fetch_cr1309_lint_ruff_gate() -> Cr1309LintRuffGate:
    owner, repo = COUNTER_RISK.split("/", 1)
    token = sync_pr_named_gate.github_token()
    pull = api_client.fetch_pull_request(COUNTER_RISK, COUNTER_RISK_PR, token)
    head_sha = pull["head"]["sha"]
    source_sha = sync_pr_named_gate.parse_source_sha(pull.get("body") or "")

    checks = api_client.fetch_commit_check_runs(owner, repo, head_sha, token)
    lint_run = next(
        (run for run in checks.get("check_runs", []) if run.get("name") == LINT_RUFF_CHECK_NAME),
        None,
    )
    annotations: list[dict[str, object]] = []
    if lint_run and lint_run.get("id"):
        annotations = api_client.fetch_check_run_annotations(
            owner, repo, int(lint_run["id"]), token
        )

    pseudo_log = sync_pr_named_gate.annotations_to_github_log(annotations)
    return Cr1309LintRuffGate(
        pr_number=COUNTER_RISK_PR,
        head_sha=head_sha,
        source_sha=source_sha,
        check_run_id=lint_run.get("id") if lint_run else None,
        conclusion=lint_run.get("conclusion") if lint_run else None,
        status=lint_run.get("status") if lint_run else None,
        sync_core_reports_finding=cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(
            pseudo_log
        ),
        source_is_post_fix=_cr1309_source_is_post_fix(source_sha),
        pr_state=pull.get("state"),
    )


def cites_counter_risk_1309(body: str) -> bool:
    return COUNTER_RISK_ISSUE in body


def handoff_comment_still_cites_red_cr1309_job(body: str) -> bool:
    if not _is_sync_core_handoff(body) or not cites_counter_risk_1309(body):
        return False
    if CR1309_RED_LINT_RUFF_JOB_ID in body:
        return True
    return bool(
        cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(body)
        or re.search(r"(N816|N806).*_ERRORS", body)
    )


MANIFEST_PATH = REPO_ROOT / ".github" / "sync-manifest.yml"

# Stable public exception synced from tools/llm_registry.py (trip-planner product).
# Consumer repos ignore N818 on this file instead of an inline noqa in the source.
N818_STABLE_PUBLIC_EXCEPTION_TARGETS: frozenset[str] = frozenset({"tools/llm_registry.py"})

# Paths that failed `python ci / lint-ruff` on stranske/Doc-Lineage#240
# (run 48218525195, job 148015936311) with Ruff N816 / N806 diagnostics.
DOC_LINEAGE_RUFF_NAMING_PATHS: tuple[str, ...] = (
    "scripts/check_deliberate_break.py",
    "scripts/langchain/issue_pr_context.py",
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

COUNTER_RISK_RUFF_PYPROJECT = """\
[tool.ruff]
target-version = "py313"
line-length = 100
src = ["src", "tests"]

[tool.ruff.lint]
select = ["E", "F", "I", "N", "W", "UP", "B", "C4", "SIM"]
ignore = ["E501"]

[tool.ruff.lint.per-file-ignores]
"scripts/**/*.py" = ["N806", "N816"]
"tools/**/*.py" = ["N806", "N816"]
"tools/llm_registry.py" = ["N818"]

[tool.ruff.lint.isort]
known-first-party = ["counter_risk", "tools"]
"""

# Counter_Risk#1309 red Gate lint-ruff exercised N816 on scripts/ before consumer
# per-file ignores; keep that scope for the local sync-core classifier proxy.
COUNTER_RISK_CR1309_PROXY_PYPROJECT = """\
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
select = ["E", "F", "I", "N", "W", "UP", "B", "C4", "SIM"]
ignore = ["E501"]

[tool.ruff.lint.per-file-ignores]
"scripts/**/*.py" = ["N806", "N816"]
"tools/**/*.py" = ["N806", "N816"]
"tools/llm_registry.py" = ["N818"]

[tool.ruff.lint.isort]
known-first-party = ["doc_lineage", "tools"]
"""


def _ruff_check(
    paths: list[Path],
    *,
    select: str | None = None,
    ignore: str | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, "-m", "ruff", "check"]
    if select is not None:
        cmd.extend(["--isolated", "--select", select])
    if ignore is not None:
        cmd.extend(["--ignore", ignore])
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

    strict_sources: list[Path] = []
    stable_public_exception_sources: list[Path] = []
    for path in synced_python_sources:
        rel = path.relative_to(REPO_ROOT).as_posix()
        if rel in N818_STABLE_PUBLIC_EXCEPTION_TARGETS:
            stable_public_exception_sources.append(path)
        else:
            strict_sources.append(path)

    result = _ruff_check(strict_sources, select="N")
    assert result.returncode == 0, result.stdout + result.stderr
    if stable_public_exception_sources:
        allowed = _ruff_check(stable_public_exception_sources, select="N", ignore="N818")
        assert allowed.returncode == 0, allowed.stdout + allowed.stderr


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
    """Verify all synced Python targets pass Doc-Lineage's full consumer Ruff config."""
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

    result = _ruff_check([Path(".")], cwd=workspace)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("violation_source", "expected_code"),
    [
        ("import os\n", "F401"),
        ("def badFunctionName() -> None:\n    return None\n", "N802"),
    ],
    ids=["non-naming-f401", "pep8-naming-n802"],
)
def test_all_synced_targets_gate_enforces_consumer_pyproject_rules(
    tmp_path: Path,
    compiled_manifest: CompiledManifest,
    monkeypatch: pytest.MonkeyPatch,
    violation_source: str,
    expected_code: str,
) -> None:
    """Regression: the all-targets gate must enforce CONSUMER_RUFF_PYPROJECT, not --isolated N816/N806."""
    synthetic_source = tmp_path / "synthetic_violation.py"
    synthetic_source.write_text(violation_source, encoding="utf-8")
    real_targets = _all_synced_python_targets(compiled_manifest)

    monkeypatch.setattr(
        f"{__name__}._all_synced_python_targets",
        lambda _manifest: [*real_targets, (synthetic_source, "scripts/synthetic_violation.py")],
    )

    gate_tmp = tmp_path / "gate"
    gate_tmp.mkdir()
    with pytest.raises(AssertionError) as exc_info:
        test_all_synced_python_targets_pass_doc_lineage_consumer_ruff_config(
            gate_tmp, compiled_manifest
        )

    message = str(exc_info.value)
    assert expected_code in message, message
    assert "synthetic_violation.py" in message, message


@pytest.mark.parametrize(
    "pyproject_text",
    [CONSUMER_RUFF_PYPROJECT, COUNTER_RISK_RUFF_PYPROJECT],
    ids=["doc-lineage", "counter-risk"],
)
def test_consumer_ruff_pyprojects_enforce_full_pep8_naming_and_lint_rules(
    tmp_path: Path, pyproject_text: str
) -> None:
    """Regression: consumer Ruff pyproject templates must enforce full N plus lint rules."""
    workspace = tmp_path / "consumer"
    workspace.mkdir()
    (workspace / "pyproject.toml").write_text(pyproject_text, encoding="utf-8")
    target = workspace / "scripts" / "violation.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "import os\n\n\ndef badFunctionName() -> None:\n    return None\n",
        encoding="utf-8",
    )

    result = _ruff_check([Path(".")], cwd=workspace)
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "F401" in output, output
    assert "N802" in output, output


def test_synced_sources_pep8_naming_gate_enforces_full_n_ruleset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: the synced-sources naming gate must enforce all of N, not only N816/N806."""
    fake_root = tmp_path / "repo"
    bad_file = fake_root / "scripts" / "bad_naming.py"
    bad_file.parent.mkdir(parents=True, exist_ok=True)
    bad_file.write_text("def badFunctionName() -> None:\n    return None\n", encoding="utf-8")

    monkeypatch.setattr(f"{__name__}.REPO_ROOT", fake_root)
    monkeypatch.setattr(f"{__name__}.DOC_LINEAGE_RUFF_NAMING_PATHS", ())

    with pytest.raises(AssertionError) as exc_info:
        test_synced_python_sources_pass_consumer_ruff_pep8_naming([bad_file])

    message = str(exc_info.value)
    assert "N802" in message, message
    assert "bad_naming.py" in message, message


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

    failed = _ruff_check([mutant], select="N")
    assert failed.returncode != 0, failed.stdout + failed.stderr
    assert expected_code in failed.stdout
    assert broken_name in failed.stdout

    restored = _ruff_check([source], select="N")
    assert restored.returncode == 0, restored.stdout + restored.stderr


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
    assert cites_counter_risk_1309(body)
    assert handoff_comment_still_cites_red_cr1309_job(body)
    assert CR1309_RED_LINT_RUFF_JOB_ID in body


def test_cr1309_red_annotations_emit_sync_core_n816_n806_finding() -> None:
    """Pinned from Counter_Risk Gate run 48235574400 / job 148071850084 (public API)."""
    annotations = json.loads(_CR1309_RED_ANNOTATIONS.read_text(encoding="utf-8"))
    pseudo_log = sync_pr_named_gate.annotations_to_github_log(annotations)
    assert cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(pseudo_log)
    assert cr1309_classifier.reports_cr1309_check_deliberate_break_n816(pseudo_log)


def test_cr1309_green_pseudo_log_clears_sync_core_finding() -> None:
    annotations = json.loads(_CR1309_GREEN_ANNOTATIONS.read_text(encoding="utf-8"))
    pseudo_log = sync_pr_named_gate.annotations_to_github_log(annotations)
    assert not cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(pseudo_log)


def test_cr1309_green_pinned_log_fixture_clears_sync_core_finding() -> None:
    log_text = _CR1309_GREEN_LOG.read_text(encoding="utf-8")
    assert "\x1b[" in log_text
    assert not cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(log_text)


def test_cr1309_source_is_post_fix_for_ff420d41_and_stale_parent() -> None:
    assert _cr1309_source_is_post_fix(ISSUE_5816_FIX_SOURCE_SHA)
    assert not _cr1309_source_is_post_fix(STALE_CR1309_SOURCE_SHA)


def test_post_resync_cr1309_gate_clears_sync_core_classification() -> None:
    gate = Cr1309LintRuffGate(
        pr_number=1309,
        head_sha="regenerated-head-after-e2ecd5ad",
        source_sha=ISSUE_5816_FIX_SOURCE_SHA,
        check_run_id=1,
        conclusion="success",
        status="completed",
        sync_core_reports_finding=False,
        source_is_post_fix=True,
    )
    assert gate.head_regenerated
    assert gate.post_promotion_acceptance_met
    assert not sync_core_should_report_cr1309_finding(gate)


def test_stale_cr1309_sync_pr_keeps_sync_core_finding() -> None:
    annotations = json.loads(_CR1309_RED_ANNOTATIONS.read_text(encoding="utf-8"))
    pseudo_log = sync_pr_named_gate.annotations_to_github_log(annotations)
    gate = Cr1309LintRuffGate(
        pr_number=1309,
        head_sha=PRE_REGENERATION_HEAD_SHA,
        source_sha=STALE_CR1309_SOURCE_SHA,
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
    assert sync_core_should_report_cr1309_finding(gate)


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
    (workspace / "pyproject.toml").write_text(COUNTER_RISK_CR1309_PROXY_PYPROJECT, encoding="utf-8")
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


@pytest.mark.slow
@pytest.mark.requires_network
def test_live_cr1309_named_gate_matches_acceptance_state() -> None:
    """Live GitHub state must satisfy #5816 acceptance or remain pinned pre-regeneration."""
    gate = fetch_cr1309_lint_ruff_gate()
    if gate.post_promotion_acceptance_met:
        assert gate.head_regenerated
        assert gate.head_sha.lower() != PRE_REGENERATION_HEAD_SHA.lower()
        assert gate.conclusion == "success"
        assert not gate.sync_core_reports_finding
        return
    if gate.head_sha.lower() == PRE_REGENERATION_HEAD_SHA.lower():
        assert gate.conclusion == "failure"
        red = json.loads(_CR1309_RED_ANNOTATIONS.read_text(encoding="utf-8"))
        pseudo = sync_pr_named_gate.annotations_to_github_log(red)
        assert cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(pseudo)
        assert gate.sync_core_reports_finding
        verify_pre_promotion_fleet_pins()
        return
    assert gate.sync_core_reports_finding == sync_core_should_report_cr1309_finding(gate)


@pytest.mark.slow
@pytest.mark.requires_network
def test_live_cr1309_sync_core_clearance_matches_named_gate() -> None:
    gate = fetch_cr1309_lint_ruff_gate()
    classifies_cleared = not sync_core_should_report_cr1309_finding(gate)
    assert classifies_cleared == (not gate.sync_core_reports_finding)
    if gate.post_promotion_acceptance_met:
        assert gate.lint_ruff_named_gate_passed
        assert not gate.sync_core_reports_finding
