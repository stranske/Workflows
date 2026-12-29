"""Keep direct workflow uploads independent of the repository retention default."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = re.compile(r"(?<![\w./:-])(?:[\w.-]+/)*[\w.-]+\.(?:py|sh|[cm]?js)(?![\w./-])")
ARTIFACT_QUERY = re.compile(r"""actions/artifacts(?:\?([^\s"'`]*))?(?=$|[\s"'`])""")


def _mapping(node):
    assert isinstance(node, yaml.MappingNode), "Expected a workflow YAML mapping"
    return {key.value: value for key, value in node.value}


def _has_unfiltered_artifact_query(source: str) -> bool:
    for query in ARTIFACT_QUERY.findall(source):
        parameters = query.split("&")
        if not any(
            parameter.startswith("name=") and parameter != "name=" for parameter in parameters
        ):
            return True
    return False


def _unfiltered_artifact_listings(workflow: yaml.Node, root: Path) -> list[str]:
    scans = []
    for job in _mapping(_mapping(workflow)["jobs"]).values():
        steps = _mapping(job).get("steps")
        if steps is None:
            continue
        for node in steps.value:
            step = _mapping(node)
            body = step.get("run")
            uses = step.get("uses")
            if uses is not None and uses.value.startswith("actions/github-script@"):
                body = _mapping(step["with"]).get("script")
            if body is None:
                continue
            if _has_unfiltered_artifact_query(body.value):
                scans.append(
                    step["name"].value if "name" in step else f"line {body.start_mark.line + 1}"
                )
            for script in SCRIPT_PATH.findall(body.value):
                if _has_unfiltered_artifact_query((root / script).read_text(encoding="utf-8")):
                    scans.append(script)
    return scans


def test_health44_does_not_list_all_artifacts():
    path = ROOT / ".github/workflows/health-44-gate-branch-protection.yml"
    workflow = yaml.compose(path.read_text(encoding="utf-8"))
    scans = _unfiltered_artifact_listings(workflow, ROOT)
    assert not scans, f"Health 44 lists repository-wide artifacts via {scans}"


@pytest.mark.parametrize(
    "step, script",
    [
        (
            {"name": "Inline shell", "run": "printf '%s' 'actions/artifacts?per_page=100&page=2'"},
            None,
        ),
        ({"run": "timeout 5m python .github/scripts/scan.py"}, ".github/scripts/scan.py"),
        ({"run": "bash ./scripts/scan.sh"}, "./scripts/scan.sh"),
        (
            {
                "uses": "actions/github-script@v9",
                "with": {"script": "require('./.github/scripts/scan.js')"},
            },
            "./.github/scripts/scan.js",
        ),
    ],
    ids=["inline", "python", "shell", "github-script"],
)
def test_artifact_listing_scanner_checks_step_bodies_and_scripts(tmp_path, step, script):
    if script is not None:
        source = tmp_path / script
        source.parent.mkdir(parents=True)
        source.write_text("'actions/artifacts?per_page=100&page=2'", encoding="utf-8")
    workflow = yaml.compose(yaml.safe_dump({"jobs": {"enforce": {"steps": [step]}}}))

    assert _unfiltered_artifact_listings(workflow, tmp_path) == [script or "Inline shell"]


@pytest.mark.parametrize(
    "suffix, unfiltered",
    [
        ("?per_page=100", True),
        ("?per_page=30", True),
        ("?page=1", True),
        ("", True),
        ("?per_page=100&name=", True),
        ("?per_page=100&filename=snapshot", True),
        ("?per_page=100&name=snapshot", False),
        ("?name=snapshot&per_page=100", False),
        ("?name=snapshot", False),
        ("/42/zip", False),
    ],
)
def test_artifact_listing_scanner_accepts_name_filters(suffix, unfiltered):
    assert _has_unfiltered_artifact_query(f"'actions/artifacts{suffix}'") is unfiltered


def test_health44_preserves_branch_check_and_snapshot_upload():
    path = ROOT / ".github/workflows/health-44-gate-branch-protection.yml"
    workflow = _mapping(yaml.compose(path.read_text(encoding="utf-8")))
    steps = [
        _mapping(node) for node in _mapping(_mapping(workflow["jobs"])["enforce"])["steps"].value
    ]
    names = {step["name"].value: step for step in steps if "name" in step}
    for scope in ("admin scope", "read-only"):
        verify = names[f"Verify gate branch protection is required ({scope})"]["run"].value
        assert "tools/enforce_gate_branch_protection.py" in verify
        assert "--check" in verify
        assert '--snapshot "${SNAPSHOT_DIR}/verification.json"' in verify
    upload = names["Upload branch protection snapshots"]
    assert upload["uses"].value.startswith("actions/upload-artifact@")
    settings = _mapping(upload["with"])
    assert settings["name"].value == "gate-branch-protection-${{ github.run_id }}"
    assert settings["path"].value == "${{ env.SNAPSHOT_DIR }}"


def test_every_upload_artifact_step_sets_retention_days():
    uploads = 0
    missing = []
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        workflow = _mapping(yaml.compose(path.read_text(encoding="utf-8")))
        for job in _mapping(workflow["jobs"]).values():
            steps = _mapping(job).get("steps")
            if steps is None:  # Reusable-workflow jobs have no steps.
                continue
            for node in steps.value:
                step = _mapping(node)
                uses = step.get("uses")
                if uses is None or uses.value.split("@", 1)[0] != "actions/upload-artifact":
                    continue
                uploads += 1
                settings = step.get("with")
                retention = (
                    _mapping(settings).get("retention-days")
                    if isinstance(settings, yaml.MappingNode)
                    else None
                )
                if (
                    not isinstance(retention, yaml.ScalarNode)
                    or retention.tag == "tag:yaml.org,2002:null"
                    or not retention.value.strip()
                ):
                    missing.append(
                        f"{path.relative_to(ROOT)}:{uses.start_mark.line + 1}: "
                        "actions/upload-artifact must set retention-days"
                    )
    assert uploads > 0, "No actions/upload-artifact steps were inspected"
    assert not missing, "\n".join(missing)


@pytest.mark.parametrize(
    "settings",
    [
        "",
        "        with: {}\n",
        "        with: null\n",
        "        with:\n          name: output\n",
        "        with:\n          retention-days:\n",
        "        with:\n          retention-days: null\n",
        "        with:\n          retention-days: ~\n",
        "        with:\n          retention-days: ''\n",
        "        with:\n          retention-days: '   '\n",
        "        with:\n          retention-days: []\n",
        "        with:\n          retention-days: {}\n",
    ],
    ids=[
        "no-with",
        "empty-with",
        "null-with",
        "missing-key",
        "implicit-null",
        "explicit-null",
        "tilde-null",
        "empty-string",
        "blank-string",
        "sequence",
        "mapping",
    ],
)
def test_missing_retention_value_reports_upload_location(tmp_path, monkeypatch, settings):
    workflow = tmp_path / ".github/workflows/missing-retention.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text(
        "jobs:\n  upload:\n    steps:\n      - uses: actions/upload-artifact@v7\n" + settings,
        encoding="utf-8",
    )
    monkeypatch.setitem(globals(), "ROOT", tmp_path)

    with pytest.raises(AssertionError) as failure:
        test_every_upload_artifact_step_sets_retention_days()

    assert str(failure.value).splitlines()[0] == (
        ".github/workflows/missing-retention.yml:4: "
        "actions/upload-artifact must set retention-days"
    )


def test_retention_scanner_checks_every_file_job_and_upload(tmp_path, monkeypatch):
    workflows = tmp_path / ".github/workflows"
    workflows.mkdir(parents=True)
    (workflows / "a.yml").write_text(
        "jobs:\n"
        "  reusable:\n"
        "    uses: example/workflows/.github/workflows/build.yml@main\n"
        "  build:\n"
        "    steps:\n"
        "      - run: echo actions/upload-artifact\n"
        "      - uses: example/upload-artifact@v7\n"
        "      - uses: actions/upload-artifact@v7\n"
        "        with:\n"
        "          retention-days: 30\n"
        "  publish:\n"
        "    steps:\n"
        "      - uses: actions/upload-artifact@v7\n",
        encoding="utf-8",
    )
    (workflows / "z.yml").write_text(
        "jobs:\n"
        "  upload:\n"
        "    steps:\n"
        "      - uses: actions/upload-artifact@0123456789abcdef0123456789abcdef01234567\n"
        "        with:\n"
        "          name: missing-retention\n"
        "      - uses: actions/upload-artifact@v7\n"
        "        with:\n"
        "          retention-days: '14'\n",
        encoding="utf-8",
    )
    monkeypatch.setitem(globals(), "ROOT", tmp_path)

    with pytest.raises(AssertionError) as failure:
        test_every_upload_artifact_step_sets_retention_days()

    assert [line.strip() for line in str(failure.value).splitlines()[:2]] == [
        ".github/workflows/a.yml:13: actions/upload-artifact must set retention-days",
        ".github/workflows/z.yml:4: actions/upload-artifact must set retention-days",
    ]


def test_codex_retention_deletion_reports_file_and_line(tmp_path, monkeypatch):
    """Exercise the named scanner against a copy of the production workflow."""
    relative_path = Path(".github/workflows/reusable-codex-run.yml")
    source_path = ROOT / relative_path
    original = source_path.read_bytes()
    retention_line = b"          retention-days: 14\n"
    lines = original.splitlines()
    output_step = b"      - name: Upload Codex output"
    assert lines.count(output_step) == 1, "Expected one named Codex output upload"
    step_index = lines.index(output_step)
    step_end = next(
        (
            index
            for index in range(step_index + 1, len(lines))
            if lines[index].startswith(b"      - ")
        ),
        len(lines),
    )
    retention_indices = [
        index
        for index in range(step_index + 1, step_end)
        if lines[index] == retention_line.rstrip(b"\n")
    ]
    assert len(retention_indices) == 1, "Expected one named Codex output retention setting"
    retention_index = retention_indices[0]
    upload_line = max(
        index + 1
        for index, line in enumerate(lines[:retention_index])
        if b"uses: actions/upload-artifact@" in line
    )

    copied_path = tmp_path / relative_path
    copied_path.parent.mkdir(parents=True)
    copied_path.write_bytes(original)
    monkeypatch.setitem(globals(), "ROOT", tmp_path)

    # The unchanged production copy must pass before exercising the deletion.
    test_every_upload_artifact_step_sets_retention_days()
    copied_path.write_bytes(
        b"\n".join(lines[:retention_index] + lines[retention_index + 1 :]) + b"\n"
    )
    with pytest.raises(AssertionError) as failure:
        test_every_upload_artifact_step_sets_retention_days()
    assert str(failure.value).splitlines()[0] == (
        f".github/workflows/reusable-codex-run.yml:{upload_line}: "
        "actions/upload-artifact must set retention-days"
    )

    copied_path.write_bytes(original)
    assert copied_path.read_bytes() == original
    test_every_upload_artifact_step_sets_retention_days()
    assert source_path.read_bytes() == original, "Production workflow must remain unchanged"


# These policy values are independent of the mutable evidence inventory.
@pytest.mark.parametrize(
    "workflow_path, artifact_name, expected_days",
    [
        (".github/workflows/agents-63-issue-intake.yml", "chatgpt-sync-debug", 30),
        (
            ".github/workflows/health-40-repo-selfcheck.yml",
            "repo-health-selfcheck-${{ github.run_id }}",
            30,
        ),
        (
            ".github/workflows/health-44-gate-branch-protection.yml",
            "gate-branch-protection-${{ github.run_id }}",
            30,
        ),
        (".github/workflows/health-70-validate-sync-manifest.yml", "workflow-action-pins", 30),
        (".github/workflows/health-78-backplane-contract.yml", "backplane-contract-integrity", 30),
        (
            ".github/workflows/health-83-dependency-sync-efficiency.yml",
            "dependency-sync-efficiency-${{ github.run_id }}",
            30,
        ),
        (".github/workflows/maint-45-cosmetic-repair.yml", "cosmetic-repair-artifacts", 30),
        (".github/workflows/maint-71-merge-sync-prs.yml", "sync-canary-evidence-premerge", 30),
        (".github/workflows/maint-71-merge-sync-prs.yml", "sync-pr-merge-and-canary-evidence", 30),
        (
            ".github/workflows/maint-77-model-registry-freshness.yml",
            "model-catalog-discovery-${{ github.run_id }}",
            30,
        ),
        (
            ".github/workflows/maint-77-model-registry-freshness.yml",
            "maint-77-pilot-candidates",
            30,
        ),
        (
            ".github/workflows/maint-78-model-evaluation-pilot.yml",
            "maint-78-decision-readiness-${{ github.run_id }}",
            30,
        ),
        (".github/workflows/pr-11-ci-smoke.yml", "pr-source-context", 30),
        (
            ".github/workflows/reusable-18-autofix.yml",
            "autofix-patch-pr-${{ inputs.pr_number }}",
            30,
        ),
        (
            ".github/workflows/reusable-18-autofix.yml",
            "autofix-history-pr-${{ inputs.pr_number }}",
            30,
        ),
        (
            ".github/workflows/reusable-18-autofix.yml",
            "autofix-report-pr-${{ inputs.pr_number }}",
            30,
        ),
        (
            ".github/workflows/reusable-backplane-conformance.yml",
            "backplane-conformance-report",
            30,
        ),
        (
            ".github/workflows/reusable-claude-run.yml",
            "claude-output-${{ inputs.pr_number || github.run_id }}",
            14,
        ),
        (
            ".github/workflows/reusable-codex-run.yml",
            "codex-output-${{ inputs.pr_number || github.run_id }}",
            14,
        ),
        (
            ".github/workflows/reusable-cursor-run.yml",
            "cursor-output-${{ inputs.pr_number || github.run_id }}",
            14,
        ),
        (
            ".github/workflows/reusable-gemini-run.yml",
            "gemini-output-${{ inputs.pr_number || github.run_id }}",
            14,
        ),
        (
            ".github/workflows/reusable-muse-run.yml",
            "muse-output-${{ inputs.pr_number || github.run_id }}",
            14,
        ),
        (".github/workflows/selftest-ci.yml", "selftest-autofix-${{ matrix.python }}", 30),
        (".github/workflows/selftest-reusable-ci.yml", "selftest-report", 30),
    ],
)
def test_new_uploads_keep_required_retention(workflow_path, artifact_name, expected_days):
    workflow = _mapping(yaml.compose((ROOT / workflow_path).read_text(encoding="utf-8")))
    matches = []
    for job in _mapping(workflow["jobs"]).values():
        steps = _mapping(job).get("steps")
        if steps is None:
            continue
        for node in steps.value:
            step = _mapping(node)
            uses = step.get("uses")
            if uses is None or uses.value.split("@", 1)[0] != "actions/upload-artifact":
                continue
            settings = _mapping(step["with"])
            name = settings.get("name")
            if name is not None and name.value == artifact_name:
                matches.append(settings["retention-days"].value)
    assert matches == [str(expected_days)], (
        f"{workflow_path}: {artifact_name} must uniquely request {expected_days} days; "
        f"found {matches}"
    )
