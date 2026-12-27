from __future__ import annotations

import importlib.util
import json
import runpy
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import docs_drift_fix_agent as fix_agent  # noqa: E402
from scripts.repo_review_publication.issue_quality import issue_body_is_agent_ready  # noqa: E402


def _write(path: Path, content: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _repo(root: Path, *, workflows: tuple[str, ...], workflows_doc: str) -> Path:
    _write(root / "docs/ci/WORKFLOWS.md", workflows_doc)
    for workflow in workflows:
        _write(root / ".github/workflows" / workflow, "name: test\n")
    return root


def test_findings_from_scan_json_filters_accurate_instances() -> None:
    payload = {
        "by_repo": [
            {
                "repo": "stranske/Workflows",
                "drift_instances": [
                    {
                        "doc_path": "README.md",
                        "claim": "Old command",
                        "authoritative_source": "scripts/new.py:1",
                        "classification": "stale",
                    },
                    {
                        "doc_path": "README.md",
                        "claim": "Verified",
                        "classification": "accurate-no-drift",
                    },
                ],
            }
        ]
    }

    findings = fix_agent.findings_from_scan_json(payload, repo="stranske/Workflows")

    assert len(findings) == 1
    assert findings[0].source == "semantic-scan"
    assert findings[0].classification == "stale"


def test_findings_from_scan_json_rejects_non_mapping_payload() -> None:
    with pytest.raises(ValueError, match="top-level mapping"):
        fix_agent.findings_from_scan_json([], repo="stranske/Workflows")  # type: ignore[arg-type]


def test_docs_arg_quotes_shell_sensitive_paths() -> None:
    docs = ["docs/plain.md", "docs/my guide.md", "docs/$(unsafe).md", "docs/a'b.md"]

    command = "python3 scripts/check_docs_drift.py" + fix_agent._docs_arg(docs)

    assert shlex.split(command) == ["python3", "scripts/check_docs_drift.py", "--docs", *docs]


def test_verification_commands_are_bounded_to_deterministic_batch_targets() -> None:
    findings = [
        fix_agent.Finding(
            source="deterministic",
            kind="dangling_reference",
            doc_path="AGENTS.md",
            target="docs/z path.md",
            detail="missing",
        ),
        fix_agent.Finding(
            source="deterministic",
            kind="dangling_reference",
            doc_path="AGENTS.md",
            target="docs/a.md",
            detail="missing",
        ),
    ]

    commands = fix_agent.verification_commands(["AGENTS.md"], findings)

    assert shlex.split(commands[0]) == [
        "python3",
        "scripts/check_docs_drift.py",
        "--json",
        "--docs",
        "AGENTS.md",
        "--only",
        "docs/a.md",
        "docs/z path.md",
    ]


def test_verification_commands_keep_semantic_only_batch_actionable() -> None:
    finding = fix_agent.Finding(
        source="semantic-scan",
        kind="stale_claim",
        doc_path="AGENTS.md",
        target="a claim",
        detail="stale",
    )

    commands = fix_agent.verification_commands(["AGENTS.md"], [finding])

    assert commands == (
        "python3 -m py_compile scripts/check_docs_drift.py scripts/docs_drift_fix_agent.py",
    )


def test_semantic_findings_with_same_display_prefix_keep_full_identities() -> None:
    prefix = "shared prefix " + "x" * 160
    payload = {
        "by_repo": [
            {
                "repo": "stranske/Workflows",
                "drift_instances": [
                    {
                        "doc_path": "README.md",
                        "claim": prefix + " first ending",
                        "classification": "stale",
                    },
                    {
                        "doc_path": "README.md",
                        "claim": prefix + " second ending",
                        "classification": "stale",
                    },
                ],
            }
        ]
    }

    findings = fix_agent.findings_from_scan_json(payload, repo="stranske/Workflows")

    assert len({finding.target for finding in findings}) == 1
    assert len(fix_agent.dedupe_findings(findings)) == 2
    assert len({fix_agent._finding_marker(finding) for finding in findings}) == 2


def test_semantic_batch_requires_authoritative_source_evidence() -> None:
    finding = fix_agent.Finding(
        source="semantic-scan",
        kind="semantic_drift",
        doc_path="AGENTS.md",
        target="Old command",
        detail="Old command",
        classification="stale",
        authoritative_source="scripts/new.py:1",
    )
    batch = fix_agent.RepairBatch(batch_id="docs-drift-01", findings=(finding,))

    requirement = fix_agent.semantic_verification_requirements(batch.findings)[0]

    assert "Manually compare `AGENTS.md` claim `Old command`" in requirement
    assert "`scripts/new.py:1`" in requirement
    assert requirement in fix_agent.build_repair_prompt(batch)
    assert f"- [ ] {requirement}" in fix_agent.build_pr_plan(batch)
    assert f"- [ ] {requirement}" in fix_agent.build_issue_body(batch)


def test_verification_commands_keep_mixed_semantic_batch_actionable() -> None:
    findings = [
        fix_agent.Finding(
            source="deterministic",
            kind="dangling_reference",
            doc_path="AGENTS.md",
            target="scripts/missing.py",
            detail="missing",
        ),
        fix_agent.Finding(
            source="semantic-scan",
            kind="semantic_drift",
            doc_path="AGENTS.md",
            target="stale claim",
            detail="stale",
        ),
    ]

    commands = fix_agent.verification_commands(["AGENTS.md"], findings)

    assert shlex.split(commands[0])[-2:] == ["--only", "scripts/missing.py"]


def test_default_docs_from_config_rejects_missing_configured_docs(tmp_path: Path) -> None:
    root = tmp_path / "consumer"
    _write(root / "AGENTS.md", "Consumer guidance.\n")
    _write(
        root / fix_agent.DEFAULT_DOCS_CONFIG,
        "repos:\n  stranske/consumer:\n    docs:\n      - path: AGENTS.md\n      - path: docs/missing.md\n",
    )

    with pytest.raises(
        FileNotFoundError,
        match=r"configured docs not found for stranske/consumer: docs/missing.md",
    ):
        fix_agent.default_docs_from_config(root, repo="stranske/consumer")


def test_trend_config_uses_historical_agents_filename(tmp_path: Path) -> None:
    root = tmp_path / "Trend_Model_Project"
    _write(root / "README.md", "Trend docs.\n")
    _write(
        root / "Agents.md",
        "Read `docs/WORKFLOW_GUIDE.md` from stranske/Workflows before editing.\n",
    )
    _write(
        root / "docs/TARGET_WORK_ENVIRONMENT.md",
        "Confirmed work-environment delivery constraints.\n",
    )
    _write(
        root / fix_agent.DEFAULT_DOCS_CONFIG,
        (ROOT / fix_agent.DEFAULT_DOCS_CONFIG).read_text(encoding="utf-8"),
    )

    assert fix_agent.default_docs_from_config(root, repo="stranske/Trend_Model_Project") == [
        "README.md",
        "Agents.md",
        "docs/TARGET_WORK_ENVIRONMENT.md",
    ]
    assert (
        fix_agent.build_plan(repo_root=root, repo="stranske/Trend_Model_Project")["finding_count"]
        == 0
    )


def test_cli_rejects_missing_configured_docs(tmp_path: Path, capsys) -> None:
    root = tmp_path / "consumer"
    _write(root / "AGENTS.md", "Consumer guidance.\n")
    _write(
        root / fix_agent.DEFAULT_DOCS_CONFIG,
        "repos:\n  stranske/consumer:\n    docs:\n      - path: AGENTS.md\n      - path: docs/missing.md\n",
    )

    exit_code = fix_agent.main(["--repo-root", str(root), "--repo", "stranske/consumer", "--json"])

    assert exit_code == 2
    assert (
        "configured docs not found for stranske/consumer: docs/missing.md"
        in capsys.readouterr().err
    )


def test_default_docs_from_config_returns_complete_configured_set(tmp_path: Path) -> None:
    root = tmp_path / "consumer"
    _write(root / "AGENTS.md", "Consumer guidance.\n")
    _write(root / "docs/guide.md", "Guide.\n")
    _write(
        root / fix_agent.DEFAULT_DOCS_CONFIG,
        "repos:\n  stranske/consumer:\n    docs:\n      - path: AGENTS.md\n      - path: docs/guide.md\n",
    )

    assert fix_agent.default_docs_from_config(root, repo="stranske/consumer") == [
        "AGENTS.md",
        "docs/guide.md",
    ]


def test_consumer_config_scans_only_local_docs_and_preserves_agents_casing(
    tmp_path: Path,
) -> None:
    root = tmp_path / "Trend_Model_Project"
    _write(root / "README.md", "Trend docs.\n")
    _write(root / "Agents.md", "Agent guidance.\n")
    _write(
        root / fix_agent.DEFAULT_DOCS_CONFIG,
        """consumer:
  docs:
    - path: README.md
    - path: AGENTS.md
      case_insensitive: true
""",
    )

    assert fix_agent.default_docs_from_config(root, repo="stranske/Trend_Model_Project") == [
        "README.md",
        "Agents.md",
    ]


def test_consumer_config_rejects_missing_local_doc(tmp_path: Path) -> None:
    root = tmp_path / "consumer"
    _write(root / "README.md", "Consumer docs.\n")
    _write(
        root / fix_agent.DEFAULT_DOCS_CONFIG,
        "consumer:\n  docs:\n    - path: README.md\n    - path: AGENTS.md\n",
    )

    with pytest.raises(FileNotFoundError, match=r"configured docs not found.*AGENTS.md"):
        fix_agent.default_docs_from_config(root, repo="stranske/consumer")


def test_consumer_config_rejects_invalid_docs_shape(tmp_path: Path) -> None:
    root = tmp_path / "consumer"
    _write(root / fix_agent.DEFAULT_DOCS_CONFIG, "consumer:\n  docs: README.md\n")

    with pytest.raises(ValueError, match=r"docs config 'docs' must be a list"):
        fix_agent.default_docs_from_config(root, repo="stranske/consumer")


@pytest.mark.parametrize(
    "loader",
    [
        lambda root: fix_agent.detect_configured_repo(root),
        lambda root: fix_agent.default_docs_from_config(root, repo="stranske/consumer"),
    ],
)
def test_docs_config_malformed_yaml_is_a_value_error(tmp_path: Path, loader) -> None:
    root = tmp_path / "consumer"
    _write(root / fix_agent.DEFAULT_DOCS_CONFIG, "repos: [\n")

    with pytest.raises(ValueError, match="invalid docs config YAML"):
        loader(root)


def test_detect_repo_slug_uses_origin_remote(tmp_path: Path, monkeypatch) -> None:
    class Result:
        returncode = 0
        stdout = "git@github.com:stranske/consumer.git\n"

    monkeypatch.setattr(fix_agent.subprocess, "run", lambda *args, **kwargs: Result())

    assert fix_agent.detect_repo_slug(tmp_path) == "stranske/consumer"


def test_detect_repo_slug_returns_none_for_unknown_origin(tmp_path: Path, monkeypatch) -> None:
    class Result:
        returncode = 1
        stdout = ""

    monkeypatch.setattr(fix_agent.subprocess, "run", lambda *args, **kwargs: Result())

    assert fix_agent.detect_repo_slug(tmp_path) is None


def test_repo_detection_falls_back_when_git_is_unavailable(tmp_path: Path, monkeypatch) -> None:
    def unavailable(*args, **kwargs):
        raise OSError("no git")

    monkeypatch.setattr(fix_agent.subprocess, "run", unavailable)
    assert fix_agent.detect_repo_root(tmp_path) == tmp_path.resolve()
    assert fix_agent.detect_repo_slug(tmp_path) is None


def test_config_and_scan_helpers_reject_bad_shapes_and_use_defaults(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root / "README.md", "ok\n")
    assert fix_agent.default_docs_from_config(root) == []
    _write(root / fix_agent.DEFAULT_DOCS_CONFIG, "repos: []\n")
    assert fix_agent.detect_configured_repo(root) is None
    with pytest.raises(ValueError, match="repos.*mapping"):
        fix_agent.default_docs_from_config(root)
    bad = root / "bad.json"
    bad.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="top-level mapping"):
        fix_agent.load_scan_json(bad)
    assert fix_agent.load_scan_json(None) == {"by_repo": []}


def test_plan_output_writer_and_batch_limit_are_executable(tmp_path: Path) -> None:
    finding = fix_agent.Finding(
        "deterministic", "dangling_reference", "README.md", "missing", "detail"
    )
    with pytest.raises(ValueError, match="positive"):
        fix_agent.batch_findings([finding], max_per_batch=0)
    plan = {
        "batches": [
            {
                "batch_id": "docs-drift-01",
                "repair_prompt": "prompt",
                "issue_body": "issue",
                "pr_plan": "pr",
            }
        ]
    }
    fix_agent.write_plan_outputs(plan, tmp_path / "plans")
    assert (tmp_path / "plans" / "plan.json").is_file()
    assert (tmp_path / "plans" / "docs-drift-01-pr-plan.md").read_text(encoding="utf-8") == "pr"


def test_detect_configured_repo_uses_checkout_name_when_origin_is_unavailable(
    tmp_path: Path,
) -> None:
    root = tmp_path / "Portable-Alpha-Extension-Model"
    root.mkdir()
    _write(
        root / fix_agent.DEFAULT_DOCS_CONFIG,
        "repos:\n  stranske/Portable-Alpha-Extension-Model:\n    local_path: Portable-Alpha-Extension-Model\n",
    )

    assert fix_agent.detect_configured_repo(root) == "stranske/Portable-Alpha-Extension-Model"


def test_cli_requires_repo_when_origin_is_unknown(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(fix_agent, "detect_repo_slug", lambda root: None)

    assert fix_agent.main(["--repo-root", str(tmp_path), "--json"]) == 2
    assert "could not determine GitHub repo" in capsys.readouterr().err


def test_build_plan_propagates_selected_docs_to_every_batch_artifact(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write(root / "AGENTS.md", "Missing `scripts/missing.py`.\n")

    plan = fix_agent.build_plan(
        repo_root=root,
        repo="stranske/consumer",
        docs=["AGENTS.md"],
    )

    batch = plan["batches"][0]
    expected_check = (
        "python3 scripts/check_docs_drift.py --json --docs AGENTS.md --only scripts/missing.py"
    )
    expected_refresh = (
        "python3 scripts/docs_drift_fix_agent.py --repo-root . --json --docs AGENTS.md"
    )
    assert expected_check in batch["repair_prompt"]
    assert expected_check in batch["issue_body"]
    assert expected_check in batch["pr_plan"]
    assert expected_refresh in batch["repair_prompt"]
    assert expected_refresh in batch["issue_body"]
    assert expected_refresh in batch["pr_plan"]


def test_batch_findings_respects_max_per_batch() -> None:
    findings = [
        fix_agent.Finding(
            source="deterministic",
            kind="dangling_reference",
            doc_path=f"docs/{index}.md",
            target=f"scripts/missing_{index}.py",
            detail="missing",
        )
        for index in range(10)
    ]

    batches = fix_agent.batch_findings(findings, max_per_batch=8)

    assert [len(batch.findings) for batch in batches] == [8, 2]
    assert [batch.batch_id for batch in batches] == ["docs-drift-01", "docs-drift-02"]


def test_batch_findings_keeps_duplicate_deterministic_target_atomic() -> None:
    findings = [
        fix_agent.Finding(
            source="deterministic",
            kind="dangling_reference",
            doc_path=doc_path,
            target="scripts/shared_missing.py",
            detail="missing",
        )
        for doc_path in ("docs/a.md", "docs/b.md")
    ]

    batches = fix_agent.batch_findings(findings, max_per_batch=1)

    assert len(batches) == 1
    assert {finding.doc_path for finding in batches[0].findings} == {
        "docs/a.md",
        "docs/b.md",
    }
    assert fix_agent._only_arg(batches[0].findings) == " --only scripts/shared_missing.py"


def test_dedupe_prefers_deterministic_finding() -> None:
    semantic = fix_agent.Finding(
        source="semantic-scan",
        kind="dangling_reference",
        doc_path="docs/ci/WORKFLOWS.md",
        target="scripts/missing.py",
        detail="semantic",
    )
    deterministic = fix_agent.Finding(
        source="deterministic",
        kind="dangling_reference",
        doc_path="docs/ci/WORKFLOWS.md",
        target="scripts/missing.py",
        detail="deterministic",
    )

    assert fix_agent.dedupe_findings([semantic, deterministic]) == [deterministic]


def test_issue_body_is_agent_ready() -> None:
    batch = fix_agent.RepairBatch(
        batch_id="docs-drift-01",
        findings=(
            fix_agent.Finding(
                source="deterministic",
                kind="undocumented_workflow",
                doc_path="docs/ci/WORKFLOWS.md",
                target="new.yml",
                detail="Exists in .github/workflows/ but is not mentioned",
            ),
        ),
    )

    body = fix_agent.build_issue_body(batch)

    assert issue_body_is_agent_ready(body)
    assert "## Why" in body
    assert "python3 scripts/check_docs_drift.py --json --only new.yml" in body
    assert (
        "python3 -m py_compile scripts/check_docs_drift.py scripts/docs_drift_fix_agent.py" in body
    )
    assert "## Informational Checks" in body
    assert "was reviewed for remaining non-batch findings" in body
    assert "python3 scripts/docs_drift_fix_agent.py --repo-root . --json" in body
    assert "workflow-inventory verification" not in body


def test_repair_prompt_includes_required_verification() -> None:
    batch = fix_agent.RepairBatch(
        batch_id="docs-drift-01",
        findings=(
            fix_agent.Finding(
                source="deterministic",
                kind="documented_but_missing",
                doc_path="docs/ci/WORKFLOWS.md",
                target="old.yml",
                detail="missing from .github/workflows",
            ),
        ),
    )

    prompt = fix_agent.build_repair_prompt(batch)

    assert "open one focused docs-only fix PR" in prompt
    assert "python3 scripts/check_docs_drift.py --json --only old.yml" in prompt
    assert (
        "python3 -m py_compile scripts/check_docs_drift.py scripts/docs_drift_fix_agent.py"
        in prompt
    )
    assert "Informational full-plan refresh" in prompt
    assert "python3 scripts/docs_drift_fix_agent.py --repo-root . --json" in prompt
    assert "Do not change workflows" in prompt


def test_cli_clean_repo_exit_zero(tmp_path: Path, capsys) -> None:
    root = _repo(
        tmp_path / "repo",
        workflows=("build.yml",),
        workflows_doc="Active workflows: `build.yml`.\n",
    )

    exit_code = fix_agent.main(
        ["--repo-root", str(root), "--repo", "stranske/consumer", "--docs", "docs/ci/WORKFLOWS.md"]
    )

    assert exit_code == 0
    assert "0 finding(s)" in capsys.readouterr().out


def test_cli_by_path_bootstraps_repo_imports(tmp_path: Path, monkeypatch, capsys) -> None:
    _write(tmp_path / "docs/guide.md", "Run the standard checks.\n")
    script = ROOT / "scripts/docs_drift_fix_agent.py"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", [entry for entry in sys.path if Path(entry).resolve() != ROOT])
    monkeypatch.setattr(
        sys,
        "argv",
        [str(script), "--repo-root", ".", "--repo", "example/repo", "--docs", "docs/guide.md"],
    )

    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(script), run_name="__main__")

    assert result.value.code == 0
    assert sys.path[0] == str(ROOT)
    assert "0 finding(s)" in capsys.readouterr().out


def test_cli_drift_fixture_exit_one_and_writes_outputs(tmp_path: Path, capsys) -> None:
    root = _repo(
        tmp_path / "repo",
        workflows=("build.yml", "new.yml"),
        workflows_doc="Active workflows: `build.yml`.\nMissing path: `scripts/missing.py`.\n",
    )
    out_dir = tmp_path / "out"

    exit_code = fix_agent.main(
        [
            "--repo-root",
            str(root),
            "--repo",
            "stranske/consumer",
            "--docs",
            "docs/ci/WORKFLOWS.md",
            "--out-dir",
            str(out_dir),
        ]
    )

    assert exit_code == 1
    stdout = capsys.readouterr().out
    assert "2 finding(s)" in stdout
    plan = json.loads((out_dir / "plan.json").read_text(encoding="utf-8"))
    assert plan["finding_count"] == 2
    assert (out_dir / "docs-drift-01-repair-prompt.md").is_file()
    assert (out_dir / "docs-drift-01-issue-body.md").is_file()
    assert (out_dir / "docs-drift-01-pr-plan.md").is_file()


@pytest.mark.parametrize("priority", [None, "priority:normal"])
def test_cli_apply_creates_one_issue_per_batch(
    tmp_path: Path, monkeypatch, capsys, priority: str | None
) -> None:
    root = _repo(
        tmp_path / "repo",
        workflows=("a.yml", "b.yml"),
        workflows_doc="No workflows listed.\n",
    )
    calls: list[list[str]] = []

    class Result:
        returncode = 0
        stderr = ""

        def __init__(self, stdout: str) -> None:
            self.stdout = stdout

    def fake_run(args, **kwargs):  # noqa: ANN001
        calls.append(list(args))
        if list(args)[:3] == ["gh", "issue", "list"]:
            return Result("[]")
        return Result("https://github.com/stranske/Workflows/issues/1\n")

    monkeypatch.setattr(fix_agent.subprocess, "run", fake_run)

    exit_code = fix_agent.main(
        [
            "--repo-root",
            str(root),
            "--repo",
            "stranske/consumer",
            "--docs",
            "docs/ci/WORKFLOWS.md",
            "--max-per-batch",
            "1",
            "--apply",
            *(["--priority-label", priority] if priority else []),
        ]
    )

    assert exit_code == 0
    capsys.readouterr()
    issue_calls = [call for call in calls if call[:3] == ["gh", "issue", "create"]]
    assert len(issue_calls) == 2
    assert all("<!-- docs-drift-finding:" in call[call.index("--body") + 1] for call in issue_calls)
    expected_labels = ["documentation", *([priority] if priority else [])]
    for call in issue_calls:
        labels = [call[i + 1] for i, arg in enumerate(call) if arg == "--label"]
        assert labels == expected_labels, labels


def test_finding_marker_is_stable_across_mutable_batch_text() -> None:
    finding = fix_agent.Finding(
        source="deterministic",
        kind="dangling_reference",
        doc_path="docs/ci/WORKFLOWS.md",
        target="scripts/missing.py",
        detail="first detail",
    )
    revised = fix_agent.Finding(
        source=finding.source,
        kind=finding.kind,
        doc_path=finding.doc_path,
        target=finding.target,
        detail="new detail after plan refresh",
        classification="changed classification",
    )

    assert fix_agent._finding_marker(finding) == fix_agent._finding_marker(revised)


def test_apply_issues_excludes_findings_already_covered_by_open_issue(monkeypatch) -> None:
    covered = fix_agent.Finding(
        source="deterministic",
        kind="dangling_reference",
        doc_path="docs/a.md",
        target="scripts/covered.py",
        detail="missing",
    )
    uncovered = fix_agent.Finding(
        source="deterministic",
        kind="dangling_reference",
        doc_path="docs/b.md",
        target="scripts/new.py",
        detail="missing",
    )
    plan = {
        "repo": "stranske/Workflows",
        "docs": ["docs/a.md", "docs/b.md"],
        "batches": [
            {
                "batch_id": "docs-drift-01",
                "issue_title": "[Docs Drift] Repair docs-drift-01",
                "issue_body": "Mutable original body.\n",
                "findings": [
                    fix_agent.asdict(covered),
                    fix_agent.asdict(uncovered),
                ],
            }
        ],
    }
    covered_marker = fix_agent._finding_marker(covered)
    uncovered_marker = fix_agent._finding_marker(uncovered)
    calls: list[list[str]] = []

    class Result:
        returncode = 0
        stderr = ""

        def __init__(self, stdout: str) -> None:
            self.stdout = stdout

    def fake_run(args, **kwargs):  # noqa: ANN001
        call = list(args)
        calls.append(call)
        if call[:3] == ["gh", "issue", "list"]:
            marker = call[call.index("--search") + 1]
            if covered_marker in marker:
                return Result(
                    json.dumps(
                        [
                            {
                                "body": f"Existing.\n\n{covered_marker}\n",
                                "url": "https://github.com/stranske/Workflows/issues/1",
                            }
                        ]
                    )
                )
            return Result("[]")
        return Result("https://github.com/stranske/Workflows/issues/2\n")

    monkeypatch.setattr(fix_agent.subprocess, "run", fake_run)

    result = fix_agent.apply_issues(plan, priority_label="priority:normal")

    assert result[0]["disposition"] == "created"
    create_call = next(call for call in calls if call[:3] == ["gh", "issue", "create"])
    labels = [create_call[i + 1] for i, arg in enumerate(create_call) if arg == "--label"]
    assert labels == ["documentation", "priority:normal"], labels
    body = create_call[create_call.index("--body") + 1]
    assert "scripts/new.py" in body
    assert uncovered_marker in body
    assert "scripts/covered.py" not in body
    assert covered_marker not in body


def test_apply_issues_reuses_legacy_markers_after_atomic_regrouping(monkeypatch) -> None:
    findings = [
        fix_agent.Finding(
            source="deterministic",
            kind="dangling_reference",
            doc_path=doc_path,
            target=target,
            detail="missing",
        )
        for doc_path, target in (
            ("docs/a.md", "scripts/shared.py"),
            ("docs/b.md", "scripts/other.py"),
            ("docs/c.md", "scripts/shared.py"),
        )
    ]
    batches = fix_agent.batch_findings(findings, max_per_batch=2)
    plan = {
        "repo": "stranske/Workflows",
        "docs": [finding.doc_path for finding in findings],
        "max_per_batch": 2,
        "findings": [fix_agent.asdict(finding) for finding in findings],
        "batches": [
            {
                "batch_id": batch.batch_id,
                "issue_title": f"[Docs Drift] Repair {batch.batch_id}",
                "issue_body": fix_agent.build_issue_body(batch),
                "findings": [fix_agent.asdict(finding) for finding in batch.findings],
            }
            for batch in batches
        ],
    }
    old_markers = set(fix_agent._legacy_markers_by_finding(plan).values())
    calls: list[list[str]] = []

    class Result:
        returncode = 0
        stderr = ""

        def __init__(self, stdout: str) -> None:
            self.stdout = stdout

    def fake_run(args, **kwargs):  # noqa: ANN001
        call = list(args)
        calls.append(call)
        search = call[call.index("--search") + 1]
        marker = next((candidate for candidate in old_markers if candidate in search), None)
        if marker:
            return Result(
                fix_agent.json.dumps(
                    [{"body": f"Existing legacy issue.\n\n{marker}\n", "url": "https://x/1"}]
                )
            )
        return Result("[]")

    monkeypatch.setattr(fix_agent.subprocess, "run", fake_run)

    result = fix_agent.apply_issues(plan)

    assert {row["disposition"] for row in result} == {"already-open"}
    assert not [call for call in calls if call[:3] == ["gh", "issue", "create"]]


def test_legacy_semantic_marker_renderer_remains_frozen() -> None:
    claim = "shared prefix " + "x" * 160 + " first ending"
    finding = fix_agent.Finding(
        source="semantic-scan",
        kind="semantic_drift",
        doc_path="README.md",
        target=claim[:160],
        detail=claim,
        classification="stale",
        authoritative_source="scripts/source.py",
    )
    plan = {
        "repo": "stranske/Workflows",
        "docs": ["README.md"],
        "max_per_batch": 5,
        "findings": [fix_agent.asdict(finding)],
        "batches": [],
    }

    markers = fix_agent._legacy_markers_by_finding(plan)

    assert fix_agent._legacy_v1_finding_marker(finding) == (
        "<!-- docs-drift-finding:385af7eefcea21bd -->"
    )
    assert markers[finding] == "<!-- docs-drift-fix-agent:1eb8a2ac0eb58e5f -->"


def test_legacy_semantic_dedupe_reconstructs_only_preexisting_truncated_claim() -> None:
    prefix = "shared prefix " + "x" * 160
    findings = [
        fix_agent.Finding(
            source="semantic-scan",
            kind="semantic_drift",
            doc_path="README.md",
            target=(prefix + ending)[:160],
            detail=prefix + ending,
            classification="stale",
        )
        for ending in (" first ending", " second ending")
    ]

    assert len(fix_agent.dedupe_findings(findings)) == 2
    assert len(fix_agent._legacy_v1_dedupe_findings(findings)) == 1


def test_apply_issues_reuses_legacy_semantic_per_finding_marker(monkeypatch) -> None:
    claim = "shared prefix " + "x" * 160 + " first ending"
    finding = fix_agent.Finding(
        source="semantic-scan",
        kind="semantic_drift",
        doc_path="README.md",
        target=claim[:160],
        detail=claim,
        classification="stale",
        authoritative_source="scripts/source.py",
    )
    batch = fix_agent.RepairBatch("docs-drift-01", (finding,))
    plan = {
        "repo": "stranske/Workflows",
        "docs": ["README.md"],
        "max_per_batch": 5,
        "findings": [fix_agent.asdict(finding)],
        "batches": [
            {
                "batch_id": batch.batch_id,
                "issue_title": "[Docs Drift] Repair docs-drift-01",
                "issue_body": fix_agent.build_issue_body(batch),
                "findings": [fix_agent.asdict(finding)],
            }
        ],
    }
    old_marker = fix_agent._legacy_v1_finding_marker(finding)
    calls: list[list[str]] = []

    class Result:
        returncode = 0
        stderr = ""

        def __init__(self, stdout: str) -> None:
            self.stdout = stdout

    def fake_run(args, **kwargs):  # noqa: ANN001
        call = list(args)
        calls.append(call)
        if call[:3] == ["gh", "issue", "list"]:
            search = call[call.index("--search") + 1]
            if old_marker in search:
                return Result(
                    fix_agent.json.dumps(
                        [
                            {
                                "body": (
                                    "Existing legacy semantic issue.\n\n"
                                    f"{fix_agent._finding_line(finding)}\n\n{old_marker}\n"
                                ),
                                "url": "https://x/1",
                            }
                        ]
                    )
                )
            return Result("[]")
        return Result("https://x/2\n")

    monkeypatch.setattr(fix_agent.subprocess, "run", fake_run)

    result = fix_agent.apply_issues(plan)

    assert result[0]["disposition"] == "already-open"
    assert not [call for call in calls if call[:3] == ["gh", "issue", "create"]]


@pytest.mark.parametrize(
    ("max_per_batch", "covered_finding", "expected_dispositions"),
    [
        pytest.param(5, 0, ["created"], id="same-batch"),
        pytest.param(1, 0, ["already-open", "created"], id="first-batch-matches"),
        pytest.param(1, 1, ["created", "already-open"], id="second-batch-matches"),
        pytest.param(1, None, ["created", "created"], id="missing-legacy-issue"),
    ],
)
def test_apply_issues_legacy_semantic_marker_covers_only_original_representative(
    monkeypatch: pytest.MonkeyPatch,
    max_per_batch: int,
    covered_finding: int | None,
    expected_dispositions: list[str],
) -> None:
    prefix = "shared prefix " + "x" * 160
    findings = tuple(
        fix_agent.Finding(
            source="semantic-scan",
            kind="semantic_drift",
            doc_path="README.md",
            target=(prefix + ending)[:160],
            detail=prefix + ending,
            classification="stale",
        )
        for ending in (" first ending", " second ending")
    )
    batches = fix_agent.batch_findings(findings, max_per_batch=max_per_batch)
    plan = {
        "repo": "stranske/Workflows",
        "docs": ["README.md"],
        "max_per_batch": max_per_batch,
        "findings": [fix_agent.asdict(finding) for finding in findings],
        "batches": [
            {
                "batch_id": batch.batch_id,
                "issue_title": f"[Docs Drift] Repair {batch.batch_id}",
                "issue_body": fix_agent.build_issue_body(batch),
                "findings": [fix_agent.asdict(finding) for finding in batch.findings],
            }
            for batch in batches
        ],
    }
    old_marker = fix_agent._legacy_v1_finding_marker(findings[0])
    calls: list[list[str]] = []

    class Result:
        returncode = 0
        stderr = ""

        def __init__(self, stdout: str) -> None:
            self.stdout = stdout

    def fake_run(args, **kwargs):  # noqa: ANN001
        call = list(args)
        calls.append(call)
        if call[:3] == ["gh", "issue", "list"]:
            search = call[call.index("--search") + 1]
            if covered_finding is not None and old_marker in search:
                return Result(
                    fix_agent.json.dumps(
                        [
                            {
                                "body": (
                                    "Legacy issue.\n\n"
                                    f"{fix_agent._finding_line(findings[covered_finding])}\n\n"
                                    f"{old_marker}\n"
                                ),
                                "url": "https://x/1",
                            }
                        ]
                    )
                )
            return Result("[]")
        return Result("https://x/2\n")

    monkeypatch.setattr(fix_agent.subprocess, "run", fake_run)

    result = fix_agent.apply_issues(plan)

    assert [item["disposition"] for item in result] == expected_dispositions
    shared_search = f'"{old_marker}" in:body'
    assert sum(shared_search in call for call in calls) == 1
    created_bodies = [
        call[call.index("--body") + 1] for call in calls if call[:3] == ["gh", "issue", "create"]
    ]
    expected_findings = [finding for idx, finding in enumerate(findings) if idx != covered_finding]
    assert len(created_bodies) == len(expected_findings)
    for body, expected in zip(created_bodies, expected_findings, strict=True):
        assert [finding for finding in findings if finding.detail in body] == [expected]


def test_apply_issues_legacy_marker_matches_claim_stored_in_existing_issue(
    monkeypatch,
) -> None:
    prefix = "shared prefix " + "x" * 160
    findings = tuple(
        fix_agent.Finding(
            source="semantic-scan",
            kind="semantic_drift",
            doc_path="README.md",
            target=(prefix + ending)[:160],
            detail=prefix + ending,
            classification="stale",
        )
        for ending in (" a-new-claim", " b-existing-claim")
    )
    batch = fix_agent.RepairBatch("docs-drift-01", findings)
    plan = {
        "repo": "stranske/Workflows",
        "docs": ["README.md"],
        "max_per_batch": 5,
        "findings": [fix_agent.asdict(finding) for finding in findings],
        "batches": [
            {
                "batch_id": batch.batch_id,
                "issue_title": "[Docs Drift] Repair docs-drift-01",
                "issue_body": fix_agent.build_issue_body(batch),
                "findings": [fix_agent.asdict(finding) for finding in findings],
            }
        ],
    }
    old_marker = fix_agent._legacy_v1_finding_marker(findings[1])
    calls: list[list[str]] = []

    class Result:
        returncode = 0
        stderr = ""

        def __init__(self, stdout: str) -> None:
            self.stdout = stdout

    def fake_run(args, **kwargs):  # noqa: ANN001
        call = list(args)
        calls.append(call)
        if call[:3] == ["gh", "issue", "list"]:
            search = call[call.index("--search") + 1]
            if old_marker in search:
                return Result(
                    fix_agent.json.dumps(
                        [
                            {
                                "body": (
                                    "Existing issue for claim B.\n\n"
                                    f"{fix_agent._finding_line(findings[1])}\n\n{old_marker}\n"
                                ),
                                "url": "https://x/1",
                            }
                        ]
                    )
                )
            return Result("[]")
        return Result("https://x/2\n")

    monkeypatch.setattr(fix_agent.subprocess, "run", fake_run)

    result = fix_agent.apply_issues(plan)

    assert result[0]["disposition"] == "created"
    [create_call] = [call for call in calls if call[:3] == ["gh", "issue", "create"]]
    body = create_call[create_call.index("--body") + 1]
    assert findings[0].detail in body
    assert findings[1].detail not in body


def test_apply_issues_reuses_matching_open_issue(monkeypatch) -> None:
    plan = {
        "repo": "stranske/Workflows",
        "batches": [
            {
                "batch_id": "docs-drift-01",
                "issue_title": "[Docs Drift] Repair docs-drift-01",
                "issue_body": "Repair the drift.\n",
            }
        ],
    }
    digest = fix_agent.hashlib.sha256(
        b"[Docs Drift] Repair docs-drift-01\0Repair the drift.\n"
    ).hexdigest()[:16]
    calls: list[list[str]] = []

    class Result:
        returncode = 0
        stderr = ""

        def __init__(self, stdout: str) -> None:
            self.stdout = stdout

    def fake_run(args, **kwargs):  # noqa: ANN001
        calls.append(list(args))
        return Result(
            json.dumps(
                [
                    {
                        "body": f"Repair the drift.\n\n<!-- docs-drift-fix-agent:{digest} -->\n",
                        "url": "https://github.com/stranske/Workflows/issues/1",
                    }
                ]
            )
        )

    monkeypatch.setattr(fix_agent.subprocess, "run", fake_run)

    result = fix_agent.apply_issues(plan)

    assert result[0]["disposition"] == "already-open"
    assert result[0]["stdout"].endswith("/issues/1")
    assert [call[:3] for call in calls] == [["gh", "issue", "list"]]
    assert "--search" in calls[0]
    assert calls[0][calls[0].index("--limit") + 1] == "1"
    assert "1000" not in calls[0]


def test_apply_issues_reuses_issue_created_after_search_miss(monkeypatch) -> None:
    batch = {
        "batch_id": "docs-drift-01",
        "issue_title": "[Docs Drift] Repair docs-drift-01",
        "issue_body": "Repair the drift.\n",
    }
    issue_url = "https://github.com/stranske/Workflows/issues/1"
    calls: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        stdout = "[]" if args[:3] == ["gh", "issue", "list"] else f"{issue_url}\n"
        return subprocess.CompletedProcess(args, 0, stdout, "")

    monkeypatch.setattr(fix_agent.subprocess, "run", fake_run)

    [created, reused] = fix_agent.apply_issues(
        {"repo": "stranske/Workflows", "batches": [batch, batch]}
    )

    assert created["disposition"] == "created"
    assert reused["disposition"] == "already-open"
    assert created["stdout"] == reused["stdout"] == issue_url
    assert [call[:3] for call in calls] == [["gh", "issue", "list"], ["gh", "issue", "create"]]


def test_apply_issues_ignores_search_hit_without_exact_marker(monkeypatch) -> None:
    batch = {
        "batch_id": "docs-drift-01",
        "issue_title": "[Docs Drift] Repair docs-drift-01",
        "issue_body": "Repair the drift.\n",
    }
    marker = fix_agent._legacy_batch_marker(batch["issue_title"], batch["issue_body"])
    created_url = "https://github.com/stranske/Workflows/issues/2"
    calls: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        if args[:3] == ["gh", "issue", "list"]:
            stdout = json.dumps(
                [
                    {
                        "body": "An older repair whose body has since been edited.",
                        "url": "https://github.com/stranske/Workflows/issues/1",
                    }
                ]
            )
        else:
            stdout = created_url + "\n"
        return subprocess.CompletedProcess(args, 0, stdout, "")

    monkeypatch.setattr(fix_agent.subprocess, "run", fake_run)

    [result] = fix_agent.apply_issues({"repo": "stranske/Workflows", "batches": [batch]})

    assert result["disposition"] == "created"
    assert result["stdout"] == created_url
    search_call, create_call = calls
    assert search_call[search_call.index("--search") + 1] == f'"{marker}" in:body'
    assert create_call[:3] == ["gh", "issue", "create"]
    assert marker in create_call[create_call.index("--body") + 1]


def test_apply_issues_queries_exact_marker_instead_of_capped_inventory(monkeypatch) -> None:
    plan = {
        "repo": "stranske/Workflows",
        "batches": [
            {
                "batch_id": "docs-drift-01",
                "issue_title": "[Docs Drift] Repair docs-drift-01",
                "issue_body": "Repair item beyond the first thousand issues.\n",
            }
        ],
    }
    digest = fix_agent.hashlib.sha256(
        b"[Docs Drift] Repair docs-drift-01\0Repair item beyond the first thousand issues.\n"
    ).hexdigest()[:16]
    marker = f"<!-- docs-drift-fix-agent:{digest} -->"
    calls: list[list[str]] = []

    class Result:
        returncode = 0
        stderr = ""

        def __init__(self, stdout: str) -> None:
            self.stdout = stdout

    def fake_run(args, **kwargs):  # noqa: ANN001
        calls.append(list(args))
        assert list(args)[:3] == ["gh", "issue", "list"]
        search = list(args)[list(args).index("--search") + 1]
        assert marker in search
        return Result(
            json.dumps(
                [
                    {
                        "body": f"Older issue.\n\n{marker}\n",
                        "url": "https://github.com/stranske/Workflows/issues/1001",
                    }
                ]
            )
        )

    monkeypatch.setattr(fix_agent.subprocess, "run", fake_run)

    result = fix_agent.apply_issues(plan)

    assert result[0]["disposition"] == "already-open"
    assert result[0]["stdout"].endswith("/issues/1001")
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("- not-a-mapping\n", "top-level mapping"),
        ("repos: []\n", "'repos' must be a mapping"),
        ("repos:\n  stranske/Workflows: []\n", "entry for 'stranske/Workflows'"),
    ],
)
def test_default_docs_from_config_rejects_invalid_mapping_shapes(
    tmp_path: Path, content: str, message: str
) -> None:
    root = tmp_path / "repo"
    _write(root / fix_agent.DEFAULT_DOCS_CONFIG, content)

    with pytest.raises(ValueError, match=message):
        fix_agent.default_docs_from_config(root)


def test_default_docs_from_config_accepts_null_maps_and_skips_bad_items(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write(root / "AGENTS.md", "# agents\n")
    _write(
        root / fix_agent.DEFAULT_DOCS_CONFIG,
        """
repos: null
consumer:
  docs:
    - not-a-mapping
    - path: AGENTS.md
      case_insensitive: true
""",
    )
    assert fix_agent.default_docs_from_config(root, repo="stranske/missing") == ["AGENTS.md"]

    _write(
        root / fix_agent.DEFAULT_DOCS_CONFIG,
        """
repos:
  stranske/Workflows: null
consumer: null
""",
    )
    # No configured docs and no default docs present in this temp root.
    assert fix_agent.default_docs_from_config(root) == []

    _write(
        root / fix_agent.DEFAULT_DOCS_CONFIG,
        "repos: {}\nconsumer: []\n",
    )
    with pytest.raises(ValueError, match="'consumer' must be a mapping"):
        fix_agent.default_docs_from_config(root)


def test_findings_helpers_and_scan_json_load_cover_skip_paths(tmp_path: Path) -> None:
    assert fix_agent._doc_from_detail("no marker here") == "docs/ci/WORKFLOWS.md"
    assert fix_agent.findings_from_deterministic_report(
        {"drift": [None, {"type": "x", "path": "p", "detail": ""}]}
    ) == [
        fix_agent.Finding(
            source="deterministic",
            kind="x",
            doc_path="docs/ci/WORKFLOWS.md",
            target="p",
            detail="",
            classification="x",
            authoritative_source="p",
        )
    ]
    assert (
        fix_agent.findings_from_scan_json(
            {
                "by_repo": [
                    {"repo": "other/repo", "drift_instances": [{"classification": "stale"}]},
                    {
                        "repo": "stranske/Workflows",
                        "drift_instances": [None, {"classification": "accurate-no-drift"}],
                    },
                ]
            },
            repo="stranske/Workflows",
        )
        == []
    )
    finding = fix_agent.Finding(
        source="deterministic",
        kind="k",
        doc_path="README.md",
        target="t",
        detail="d",
        classification="k",
        authoritative_source="t",
    )
    assert fix_agent.dedupe_findings([finding, finding]) == [finding]

    scan = tmp_path / "scan.json"
    scan.write_text('{"by_repo":[]}', encoding="utf-8")
    assert fix_agent.load_scan_json(scan) == {"by_repo": []}


def test_legacy_markers_and_apply_issue_failure_paths(monkeypatch, tmp_path: Path) -> None:
    finding = {
        "source": "deterministic",
        "kind": "dangling_reference",
        "doc_path": "docs/ci/WORKFLOWS.md",
        "target": ".github/workflows/missing.yml",
        "detail": "Referenced in docs/ci/WORKFLOWS.md",
        "classification": "dangling_reference",
        "authoritative_source": ".github/workflows/missing.yml",
    }
    plan = {
        "repo": "stranske/Workflows",
        "max_per_batch": "bad",
        "docs": ["docs/ci/WORKFLOWS.md"],
        "findings": [finding],
        "batches": [{"batch_id": "docs-drift-01", "findings": [finding]}],
    }
    markers = fix_agent._legacy_markers_by_finding(plan)
    assert len(markers) == 1

    plan["max_per_batch"] = -1
    markers_zero = fix_agent._legacy_markers_by_finding(plan)
    assert markers_zero == markers
    default_plan = {**plan}
    default_plan.pop("max_per_batch")
    assert fix_agent._legacy_markers_by_finding(default_plan) == markers

    # Multiple batches make the fallback size observable in marker digests.
    batch_findings = [
        {**finding, "target": f".github/workflows/missing-{index}.yml"}
        for index in range(fix_agent.DEFAULT_MAX_PER_BATCH + 1)
    ]
    default_plan["findings"] = batch_findings
    expected = fix_agent._legacy_markers_by_finding(default_plan)
    assert len(set(expected.values())) == 2
    for invalid in ("bad", -1):
        assert (
            fix_agent._legacy_markers_by_finding({**default_plan, "max_per_batch": invalid})
            == expected
        )

    class FailList:
        returncode = 1
        stdout = ""
        stderr = "list failed"

    monkeypatch.setattr(fix_agent.subprocess, "run", lambda *args, **kwargs: FailList())
    with pytest.raises(RuntimeError, match="gh issue list failed"):
        fix_agent.apply_issues(
            {
                "repo": "stranske/Workflows",
                "batches": [
                    {
                        "batch_id": "docs-drift-01",
                        "issue_title": "[Docs Drift] Repair docs-drift-01",
                        "issue_body": "body\n",
                        "findings": [finding],
                    }
                ],
            }
        )

    class BadPayload:
        returncode = 0
        stdout = "{}"
        stderr = ""

    monkeypatch.setattr(fix_agent.subprocess, "run", lambda *args, **kwargs: BadPayload())
    with pytest.raises(ValueError, match="non-list"):
        fix_agent.apply_issues(
            {
                "repo": "stranske/Workflows",
                "batches": [
                    {
                        "batch_id": "docs-drift-01",
                        "issue_title": "[Docs Drift] Repair docs-drift-01",
                        "issue_body": "body\n",
                        "findings": [finding],
                    }
                ],
            }
        )

    create_calls: list[list[str]] = []

    class CreateFail:
        returncode = 1
        stdout = ""
        stderr = "create failed"

        def __init__(self, args):  # noqa: ANN001
            self.args = args

    def fake_run(args, **kwargs):  # noqa: ANN001
        create_calls.append(list(args))
        if args[1] == "issue" and args[2] == "list":
            return type("Ok", (), {"returncode": 0, "stdout": "[]", "stderr": ""})()
        return type("Fail", (), {"returncode": 1, "stdout": "", "stderr": "create failed"})()

    monkeypatch.setattr(fix_agent.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="gh issue create failed"):
        fix_agent.apply_issues(
            {
                "repo": "stranske/Workflows",
                "batches": [
                    {
                        "batch_id": "docs-drift-01",
                        "issue_title": "[Docs Drift] Repair docs-drift-01",
                        "issue_body": "legacy body\n",
                        "findings": [],
                    }
                ],
            }
        )
    assert any(call[2] == "create" for call in create_calls)


def test_main_validation_and_json_output(tmp_path: Path, monkeypatch, capsys) -> None:
    missing = tmp_path / "missing-root"
    assert fix_agent.main(["--repo-root", str(missing), "--repo", "stranske/Workflows"]) == 2
    assert f"error: repo root not found: {missing}" in capsys.readouterr().err

    root = tmp_path / "repo"
    root.mkdir()
    missing_scan = tmp_path / "no-scan.json"
    assert (
        fix_agent.main(
            [
                "--repo-root",
                str(root),
                "--repo",
                "stranske/Workflows",
                "--scan-json",
                str(missing_scan),
                "--docs",
                "README.md",
            ]
        )
        == 2
    )

    assert f"error: scan json not found: {missing_scan}" in capsys.readouterr().err

    _write(root / "README.md", "# ok\n")
    monkeypatch.setattr(
        fix_agent,
        "build_plan",
        lambda **kwargs: {
            "repo": "stranske/Workflows",
            "finding_count": 0,
            "batch_count": 0,
            "findings": [],
            "batches": [],
            "docs": ["README.md"],
        },
    )
    assert (
        fix_agent.main(
            [
                "--repo-root",
                str(root),
                "--repo",
                "stranske/Workflows",
                "--docs",
                "README.md",
                "--json",
            ]
        )
        == 0
    )
    assert '"finding_count": 0' in capsys.readouterr().out


def _git(root: Path, *args: str) -> None:
    import subprocess

    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
        env={
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.invalid",
            "HOME": str(root),
            "PATH": __import__("os").environ["PATH"],
        },
    )


def _history_repo(root: Path) -> Path:
    """A repo whose guide cites one removed file and one file that never existed."""
    _write(root / "scripts/gone.py", "x = 1\n")
    _write(root / "scripts/kept.py", "x = 1\n")
    _write(
        root / "docs/guides/GUIDE.md",
        "Run `scripts/gone.py`, then `scripts/never.py`, then `scripts/kept.py`.\n",
    )
    _write(root / "docs/archive/OLD.md", "Historic: `scripts/ancient.py`.\n")
    _write(root / "docs/evidence/issue-1/README.md", "Snapshot: `scripts/ancient.py`.\n")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    (root / "scripts/gone.py").unlink()
    _git(root, "commit", "-q", "-am", "remove gone.py")
    return root


def test_all_docs_scans_docs_tree_and_skips_archives(tmp_path: Path) -> None:
    root = _history_repo(tmp_path)
    docs = fix_agent.all_markdown_docs(root, repo="stranske/example")
    assert "docs/guides/GUIDE.md" in docs
    assert not [doc for doc in docs if "archive" in doc or "evidence" in doc]


def test_apply_issues_all_docs_scopes_verification_to_uncovered_batch_docs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _history_repo(tmp_path)
    unrelated_doc = "docs/other/UNRELATED.md"
    _write(root / unrelated_doc, "A living document with no drift.\n")
    plan = fix_agent.build_plan(
        repo_root=root, repo="stranske/example", all_docs=True, require_history=True
    )
    assert unrelated_doc in plan["docs"]
    [batch] = plan["batches"]
    assert unrelated_doc not in batch["issue_body"]
    calls: list[list[str]] = []

    class Result:
        returncode = 0
        stderr = ""

        def __init__(self, stdout: str) -> None:
            self.stdout = stdout

    def fake_run(args, **kwargs):  # noqa: ANN001
        call = list(args)
        calls.append(call)
        if call[:3] == ["gh", "issue", "list"]:
            return Result("[]")
        return Result("https://github.com/stranske/example/issues/1\n")

    monkeypatch.setattr(fix_agent.subprocess, "run", fake_run)

    fix_agent.apply_issues(plan)

    create_call = next(call for call in calls if call[:3] == ["gh", "issue", "create"])
    body = create_call[create_call.index("--body") + 1]
    assert "--docs docs/guides/GUIDE.md" in body
    assert unrelated_doc not in body


def test_require_history_keeps_removed_targets_and_drops_never_existing(tmp_path: Path) -> None:
    root = _history_repo(tmp_path)
    plan = fix_agent.build_plan(
        repo_root=root, repo="stranske/example", all_docs=True, require_history=True
    )
    targets = sorted(finding["target"] for finding in plan["findings"])
    assert targets == ["scripts/gone.py"], targets
    assert plan["history_filtered_count"] == 1
    assert [row["target"] for row in plan["history_filtered"]] == ["scripts/never.py"]
    assert plan["scope"] == "all-docs"
    # Per-batch commands name only the batch's own docs, not every scanned doc.
    [batch] = plan["batches"]
    assert "--docs docs/guides/GUIDE.md" in batch["issue_body"]
    assert "docs/archive" not in batch["issue_body"]


def test_without_require_history_every_dangling_reference_is_kept(tmp_path: Path) -> None:
    root = _history_repo(tmp_path)
    plan = fix_agent.build_plan(repo_root=root, repo="stranske/example", all_docs=True)
    targets = sorted(finding["target"] for finding in plan["findings"])
    assert targets == ["scripts/gone.py", "scripts/never.py"], targets
    assert plan["history_filtered_count"] == 0


def test_require_history_refuses_a_shallow_clone(tmp_path: Path) -> None:
    origin = _history_repo(tmp_path / "origin")
    shallow = tmp_path / "shallow"
    _git(tmp_path, "clone", "-q", "--depth", "1", f"file://{origin}", str(shallow))
    with pytest.raises(RuntimeError, match="shallow clone"):
        fix_agent.build_plan(
            repo_root=shallow, repo="stranske/example", all_docs=True, require_history=True
        )
    # The CLI turns that into exit 2, which the workflow treats as a failed run, never as zero.
    assert (
        fix_agent.main(
            [
                "--repo-root",
                str(shallow),
                "--repo",
                "stranske/example",
                "--all-docs",
                "--require-history",
            ]
        )
        == 2
    )


def test_main_all_docs_apply_preserves_batch_scoped_issue_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _history_repo(tmp_path)
    unrelated_doc = "docs/other/UNRELATED.md"
    _write(root / unrelated_doc, "A living document with no drift.\n")
    calls: list[list[str]] = []

    class Result:
        returncode = 0
        stderr = ""

        def __init__(self, stdout: str) -> None:
            self.stdout = stdout

    real_run = fix_agent.subprocess.run

    def fake_run(args, **kwargs):  # noqa: ANN001
        call = list(args)
        if call[:1] != ["gh"]:
            return real_run(args, **kwargs)
        calls.append(call)
        if call[:3] == ["gh", "issue", "list"]:
            return Result("[]")
        return Result("https://github.com/stranske/example/issues/1\n")

    monkeypatch.setattr(fix_agent.subprocess, "run", fake_run)

    assert (
        fix_agent.main(
            [
                "--repo-root",
                str(root),
                "--repo",
                "stranske/example",
                "--all-docs",
                "--require-history",
                "--apply",
            ]
        )
        == 0
    )
    create_call = next(call for call in calls if call[:3] == ["gh", "issue", "create"])
    body = create_call[create_call.index("--body") + 1]
    assert "--docs docs/guides/GUIDE.md" in body
    assert unrelated_doc not in body


# --worst-page: one repair per page, the worst page first, one open repair at a time (2026-12-25).


def _drift_repo(root: Path) -> Path:
    """Removed files cited 3 times by one page, once by another, once by a dated record."""
    for name in ("a", "b", "c"):
        _write(root / f"scripts/{name}.py", "x = 1\n")
    _write(root / "docs/aaa.md", "Run `scripts/a.py`.\n")
    _write(root / "docs/worst.md", "Run `scripts/a.py`, `scripts/b.py` and `scripts/c.py`.\n")
    _write(root / "docs/PR3429_evaluation.md", "It ran `scripts/a.py`.\n")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    for name in ("a", "b", "c"):
        (root / f"scripts/{name}.py").unlink()
    _git(root, "commit", "-q", "-am", "remove the scripts")
    return root


def _worst_page_plan(root: Path) -> dict:
    return fix_agent.build_plan(
        repo_root=root,
        repo="stranske/example",
        all_docs=True,
        require_history=True,
        worst_page=True,
        max_per_batch=2,
    )


def _fake_gh(monkeypatch: pytest.MonkeyPatch, open_issues: list[dict], returncode: int = 0) -> list:
    calls: list[list[str]] = []

    class Result:
        def __init__(self, stdout: str) -> None:
            self.returncode, self.stdout, self.stderr = returncode, stdout, "no answer"

    def fake_run(args, **_kwargs):  # noqa: ANN001
        calls.append(list(args))
        if args[:3] == ["gh", "issue", "list"]:
            return Result(json.dumps(open_issues))
        return Result("https://github.com/stranske/example/issues/9\n")

    monkeypatch.setattr(fix_agent.subprocess, "run", fake_run)
    return calls


def test_worst_page_puts_a_whole_page_in_one_repair_and_counts_dated_records(
    tmp_path: Path,
) -> None:
    plan = _worst_page_plan(_drift_repo(tmp_path))
    pages = [(b["issue_title"], len(b["findings"])) for b in plan["batches"]]
    # Three findings stay together although max_per_batch is 2.
    assert pages == [
        ("[Docs Drift] Repair docs/worst.md", 3),
        ("[Docs Drift] Repair docs/aaa.md", 1),
    ]
    # The dated record stays in the total, so leaving it alone never looks like a repair.
    assert plan["finding_count"] == 5 and plan["dated_record_count"] == 1
    assert "docs/aaa.md" not in plan["batches"][0]["issue_body"]
    assert "not filed: 1 finding(s)" in fix_agent.format_summary(plan)


def test_worst_page_files_one_issue_that_passes_the_lanes_format_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = _worst_page_plan(_drift_repo(tmp_path))
    calls = _fake_gh(monkeypatch, [{"number": 3, "title": "Other documentation work"}])
    [filed] = fix_agent.apply_worst_page(plan, priority_label="priority:normal")
    assert filed["returncode"] == 0
    assert [call[:3] for call in calls] == [["gh", "issue", "list"], ["gh", "issue", "create"]]
    create = calls[1]
    assert create[create.index("--title") + 1] == "[Docs Drift] Repair docs/worst.md"
    body = create[create.index("--body") + 1]
    assert body.count("<!-- docs-drift-finding:") == 3
    # Loaded by path: an `import` of it reads as an undeclared package to the dependency check.
    source = Path(__file__).resolve().parents[2] / ".github/scripts/issue_format.py"
    spec = importlib.util.spec_from_file_location("issue_format", source)
    assert spec is not None and spec.loader is not None
    issue_format = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "issue_format", issue_format)
    spec.loader.exec_module(issue_format)
    assert issue_format.validate(body, tmp_path).problems == []


def test_worst_page_files_nothing_while_a_repair_is_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = _worst_page_plan(_drift_repo(tmp_path))
    waiting = {
        "number": 7,
        "title": "[Docs Drift] Repair docs/old.md",
        "url": "https://github.com/stranske/example/issues/7",
        "createdAt": "2027-01-04T08:05:00Z",
    }
    calls = _fake_gh(monkeypatch, [waiting])
    [held] = fix_agent.apply_worst_page(plan)
    assert [call[:3] for call in calls] == [["gh", "issue", "list"]]
    assert held["disposition"] == "waiting-for-open-repair" and held["returncode"] == 0
    # The hold names what it waits for, since when, and how much waits behind it.
    assert (held["stdout"], held["open_since"], held["pages_waiting"]) == (
        waiting["url"],
        waiting["createdAt"],
        2,
    )
    said = fix_agent.format_summary({**plan, "created_issues": [held]})
    assert (
        f"nothing filed; {waiting['url']} is still open since 2027-01-04T08:05:00Z, 2 page" in said
    )


def test_worst_page_issue_checks_only_its_own_page_with_explicit_docs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another page cites the same missing file: repairing this page must be able to pass."""
    plan = fix_agent.build_plan(
        repo_root=_drift_repo(tmp_path),
        repo="stranske/example",
        docs=["docs/aaa.md", "docs/worst.md"],
        worst_page=True,
    )
    calls = _fake_gh(monkeypatch, [])
    fix_agent.apply_worst_page(plan)
    body = calls[1][calls[1].index("--body") + 1]
    assert "--docs docs/worst.md --only" in body and "docs/aaa.md" not in body


def test_a_repair_that_could_not_be_filed_is_not_a_clean_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _drift_repo(tmp_path)
    failed = {"batch_id": "docs-drift-01", "returncode": 1, "stdout": "", "stderr": "label missing"}
    monkeypatch.setattr(fix_agent, "apply_worst_page", lambda *_a, **_k: [failed])
    args = ["--repo-root", str(root), "--repo", "stranske/example", "--docs", "docs/worst.md"]
    assert fix_agent.main([*args, "--worst-page", "--apply"]) == 2
    assert "apply: FAILED for docs-drift-01: label missing" in capsys.readouterr().out


def test_worst_page_never_reads_a_failed_lookup_as_none_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = _worst_page_plan(_drift_repo(tmp_path))
    calls = _fake_gh(monkeypatch, [], returncode=1)
    with pytest.raises(RuntimeError, match="no answer"):
        fix_agent.apply_worst_page(plan)
    assert not [call for call in calls if call[:3] == ["gh", "issue", "create"]]
    assert fix_agent.apply_worst_page({**plan, "batches": []}) == []


@pytest.mark.parametrize(
    ("name", "dated"),
    [
        ("PR3429_keepalive_evaluation.md", True),
        ("issue-2814-plan.md", True),
        ("coverage_round1.md", True),
        ("regression-tracker-2025-11.md", True),
        ("ProgressLog.md", True),
        ("WORKFLOWS.md", False),
        ("PR_REVIEW_PROCESS.md", False),
        ("issue_format.md", False),
        ("ISSUE_INTAKE.md", False),
        ("background.md", False),
        ("streamlit-test-improvements.md", False),
    ],
)
def test_only_a_name_that_marks_one_moment_is_a_dated_record(name: str, dated: bool) -> None:
    finding = fix_agent.Finding(
        source="deterministic",
        kind="dangling_reference",
        doc_path=f"docs/{name}",
        target="scripts/x.py",
        detail="missing",
    )
    living, records = fix_agent.split_dated_records([finding])
    assert (len(living), len(records)) == ((0, 1) if dated else (1, 0))


# --- issue #6292: remaining uncovered branches ---


class _Completed:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_detect_repo_root_uses_git_toplevel_when_git_answers(tmp_path: Path, monkeypatch) -> None:
    top = tmp_path / "top"
    top.mkdir()
    probe = top / "nested"
    probe.mkdir()
    monkeypatch.setattr(fix_agent.subprocess, "run", lambda *a, **k: _Completed(0, f"{top}\n"))
    assert fix_agent.detect_repo_root(probe) == top.resolve()
    monkeypatch.setattr(fix_agent.subprocess, "run", lambda *a, **k: _Completed(128, ""))
    assert fix_agent.detect_repo_root(probe) == probe.resolve()


def test_case_insensitive_doc_needs_exactly_one_match(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "consumer"
    _write(root / "Agents.md", "one\n")
    _write(
        root / fix_agent.DEFAULT_DOCS_CONFIG,
        "repos:\n  stranske/consumer:\n    docs:\n"
        "      - path: AGENTS.md\n        case_insensitive: true\n",
    )
    assert fix_agent.default_docs_from_config(root, repo="stranske/consumer") == ["Agents.md"]
    # Two casings (possible on case-sensitive filesystems) are ambiguous: the configured
    # spelling is kept, and it does not exist, so the doc is reported missing.
    real_iterdir = Path.iterdir

    def two_casings(self):
        if self == root:
            return iter([root / "Agents.md", root / "agents.MD"])
        return real_iterdir(self)

    monkeypatch.setattr(Path, "iterdir", two_casings)
    real_is_file = Path.is_file
    exists = {"Agents.md": True, "agents.MD": True, "AGENTS.md": False}

    def is_file(self):
        return exists[self.name] if self.name in exists else real_is_file(self)

    monkeypatch.setattr(Path, "is_file", is_file)
    with pytest.raises(FileNotFoundError, match="AGENTS.md"):
        fix_agent.default_docs_from_config(root, repo="stranske/consumer")


def test_all_markdown_docs_without_docs_dir_and_without_duplicates(tmp_path: Path) -> None:
    root = tmp_path / "consumer"
    _write(root / "README.md", "readme\n")
    _write(
        root / fix_agent.DEFAULT_DOCS_CONFIG,
        "repos:\n  stranske/consumer:\n    docs:\n      - path: README.md\n",
    )
    assert fix_agent.all_markdown_docs(root, repo="stranske/consumer") == ["README.md"]
    _write(root / "docs/guide.md", "guide\n")
    _write(
        root / fix_agent.DEFAULT_DOCS_CONFIG,
        "repos:\n  stranske/consumer:\n    docs:\n"
        "      - path: docs/guide.md\n      - path: README.md\n",
    )
    assert fix_agent.all_markdown_docs(root, repo="stranske/consumer") == [
        "docs/guide.md",
        "README.md",
    ]


def _dangling(target: str) -> fix_agent.Finding:
    return fix_agent.Finding(
        source="deterministic",
        kind="dangling_reference",
        doc_path="docs/a.md",
        target=target,
        detail="missing",
    )


def test_filter_by_history_failure_paths_and_passthrough(tmp_path: Path, monkeypatch) -> None:
    other = fix_agent.Finding(
        source="deterministic", kind="stale_count", doc_path="docs/a.md", target="x", detail="d"
    )
    calls: list[list[str]] = []

    def run(answers):
        replies = iter(answers)

        def fake(cmd, **kwargs):
            calls.append(cmd)
            return next(replies)

        return fake

    monkeypatch.setattr(
        fix_agent.subprocess, "run", run([_Completed(128, stderr="not a git repo\n")])
    )
    with pytest.raises(RuntimeError, match="git history unavailable: not a git repo"):
        fix_agent.filter_by_history([other], tmp_path)

    monkeypatch.setattr(
        fix_agent.subprocess,
        "run",
        run([_Completed(0, "false\n"), _Completed(0, "abc123\n"), _Completed(0, "")]),
    )
    kept, dropped = fix_agent.filter_by_history(
        [other, _dangling("gone.py"), _dangling("never.py")], tmp_path
    )
    assert kept == [other, _dangling("gone.py")]
    assert dropped == [_dangling("never.py")]

    monkeypatch.setattr(
        fix_agent.subprocess,
        "run",
        run([_Completed(0, "false\n"), _Completed(1, stderr="bad revision\n")]),
    )
    with pytest.raises(RuntimeError, match="git log failed for gone.py: bad revision"):
        fix_agent.filter_by_history([_dangling("gone.py")], tmp_path)


def test_collect_findings_merges_scan_json(tmp_path: Path, monkeypatch) -> None:
    root = _repo(tmp_path / "repo", workflows=(), workflows_doc="# Workflows\n")
    scan = tmp_path / "scan.json"
    scan.write_text("{}", encoding="utf-8")
    semantic = fix_agent.Finding(
        source="semantic-scan",
        kind="claim",
        doc_path="docs/ci/WORKFLOWS.md",
        target="t",
        detail="d",
    )
    seen: dict[str, object] = {}

    def from_scan(payload, *, repo):
        seen["payload"] = payload
        seen["repo"] = repo
        return [semantic]

    monkeypatch.setattr(fix_agent, "findings_from_scan_json", from_scan)
    findings = fix_agent.collect_findings(
        repo_root=root, repo="stranske/x", docs=["docs/ci/WORKFLOWS.md"], scan_json=scan
    )
    assert semantic in findings
    assert seen == {"payload": {}, "repo": "stranske/x"}


def test_open_repairs_rejects_non_list_payload(monkeypatch) -> None:
    monkeypatch.setattr(fix_agent.subprocess, "run", lambda *a, **k: _Completed(0, '{"a": 1}'))
    with pytest.raises(ValueError, match="non-list payload"):
        fix_agent.open_repairs("stranske/x")


def test_legacy_v1_body_lists_a_shared_semantic_requirement_once() -> None:
    def semantic(detail: str) -> fix_agent.Finding:
        return fix_agent.Finding(
            source="semantic-scan",
            kind="claim",
            doc_path="docs/a.md",
            target="claim-x",
            detail=detail,
            authoritative_source="scripts/x.py",
        )

    batch = fix_agent.RepairBatch(batch_id="b1", findings=(semantic("one"), semantic("two")))
    body = fix_agent._legacy_v1_issue_body(batch, repo="stranske/x", docs=["docs/a.md"])
    requirement = "Manually compare `docs/a.md` claim `claim-x` against `scripts/x.py`"
    assert body.count(requirement) == 1
