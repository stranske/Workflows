from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from scripts.consumer_sync import check_template_drift
from scripts.consumer_sync.check_template_drift import (
    AllowlistEntry,
    TemplateDriftAllowlist,
    WorkflowPair,
    check_pairs,
    discover_workflow_pairs,
    drift_between,
    main,
    normalize_text,
    read_allowlist,
    read_manifest_workflow_names,
    render_summary,
)


def test_drift_between_false_for_identical_normalized_content() -> None:
    main = "name: Demo\r\njobs:\r\n  check: value  \r\n"
    template = "name: Demo\njobs:\n  check: value\n"

    assert drift_between(main, template) is False


def test_normalize_text_returns_empty_string_for_only_line_endings_and_whitespace() -> None:
    assert normalize_text("  \r\n\t\r") == ""


def test_drift_between_detects_genuine_content_change() -> None:
    assert drift_between("jobs:\n  check: old\n", "jobs:\n  check: new\n") is True


def test_action_pin_sha_bump_is_not_drift() -> None:
    """A Renovate SHA bump on the same action must not read as drift.

    This is the recurrence Health 74 kept firing on: consumer templates SHA-pin
    actions, so every pin bump changed the fingerprint until a human re-baselined.
    """
    before = "    steps:\n      - uses: actions/checkout@9c091bb # v7.0.0\n"
    after = "    steps:\n      - uses: actions/checkout@3d3c42e # v7.0.1\n"
    assert drift_between(before, after) is False


def test_pinned_and_floating_action_refs_are_equivalent() -> None:
    """Root floats major tags; templates SHA-pin. That divergence is intentional
    and must not count as drift once pins are canonicalized."""
    floating = "      - uses: actions/checkout@v7\n"
    pinned = "      - uses: actions/checkout@3d3c42e5aac5ba8058 # v7.0.1\n"
    assert drift_between(floating, pinned) is False


def test_different_action_path_is_still_drift() -> None:
    """Only the @ref is canonicalized; swapping the action itself must still drift."""
    original = "      - uses: actions/checkout@v7\n"
    swapped = "      - uses: someone-else/checkout@v7\n"
    assert drift_between(original, swapped) is True


def test_reusable_workflow_ref_bump_is_not_drift_but_path_change_is() -> None:
    same_path_bump_a = "    uses: stranske/Workflows/.github/workflows/reusable-x.yml@main\n"
    same_path_bump_b = (
        "    uses: stranske/Workflows/.github/workflows/reusable-x.yml@abc123 # pin\n"
    )
    different_path = "    uses: stranske/Workflows/.github/workflows/reusable-y.yml@abc123 # pin\n"
    assert drift_between(same_path_bump_a, same_path_bump_b) is False
    assert drift_between(same_path_bump_a, different_path) is True


def test_genuine_logic_change_still_drifts_despite_pin_canonicalization() -> None:
    """Deliberate-break guard: canonicalizing pins must not mask real logic drift."""
    base = (
        "    steps:\n"
        "      - uses: actions/checkout@v7\n"
        "        if: github.event.action == 'labeled'\n"
    )
    broken = (
        "    steps:\n"
        "      - uses: actions/checkout@3d3c42e # v7.0.1\n"
        "        if: github.event.action == 'closed'\n"
    )
    # Same-action pin differs (ignored) but the `if:` logic differs (must drift).
    assert drift_between(base, broken) is True


def test_drift_between_honors_matching_fingerprinted_allowlist() -> None:
    main = "name: main\njobs:\n  check: true\n"
    template = "name: template\njobs:\n  check: true\n"
    allowlist = TemplateDriftAllowlist(
        (
            AllowlistEntry(
                main_path=".github/workflows/agents-demo.yml",
                template_path="templates/consumer-repo/.github/workflows/agents-demo.yml",
                diff_sha256=check_template_drift.normalized_diff_sha256(main, template),
                reason="intentional baseline",
            ),
        )
    )

    assert (
        drift_between(
            main,
            template,
            allowlist,
            main_path=".github/workflows/agents-demo.yml",
            template_path="templates/consumer-repo/.github/workflows/agents-demo.yml",
        )
        is False
    )


def test_drift_between_rejects_stale_allowlist_fingerprint() -> None:
    main = "name: main\njobs:\n  check: true\n"
    template = "name: template\njobs:\n  check: true\n"
    stale_template = "name: template\njobs:\n  check: false\n"
    allowlist = TemplateDriftAllowlist(
        (
            AllowlistEntry(
                main_path=".github/workflows/agents-demo.yml",
                template_path="templates/consumer-repo/.github/workflows/agents-demo.yml",
                diff_sha256=check_template_drift.normalized_diff_sha256(main, template),
                reason="intentional baseline",
            ),
        )
    )

    assert (
        drift_between(
            main,
            stale_template,
            allowlist,
            main_path=".github/workflows/agents-demo.yml",
            template_path="templates/consumer-repo/.github/workflows/agents-demo.yml",
        )
        is True
    )


def test_cli_fails_on_unallowlisted_agent_template_drift(tmp_path: Path) -> None:
    _write_pair(tmp_path, "agents-demo.yml", "one\n", "two\n")

    result = _run_checker(tmp_path)

    assert result.returncode == 1
    assert "Unallowlisted Drift" in result.stdout
    assert "agents-demo.yml" in result.stdout


def test_cli_fails_when_agent_template_counterpart_is_missing(tmp_path: Path) -> None:
    main_path = tmp_path / ".github" / "workflows" / "agents-demo.yml"
    main_path.parent.mkdir(parents=True)
    main_path.write_text("name: demo\n", encoding="utf-8")
    manifest_path = tmp_path / ".github" / "sync-manifest.yml"
    manifest_path.write_text(
        "\n".join(
            [
                "version: 1",
                "workflows:",
                "  - source: .github/workflows/agents-demo.yml",
                "    description: Demo workflow",
                "",
            ]
        ),
        encoding="utf-8",
    )

    result = _run_checker(tmp_path)

    assert result.returncode == 1
    assert "template counterpart is missing" in result.stdout
    assert "templates/consumer-repo/.github/workflows/agents-demo.yml" in result.stdout


@pytest.mark.parametrize(
    ("has_template", "expected_status", "expected_message"),
    [
        (False, 0, "- unallowlisted drift: 0"),
        (True, 1, "unallowlisted content differs"),
    ],
    ids=["root-only-source", "existing-divergent-counterpart"],
)
def test_cli_respects_root_owned_workflow_source(
    tmp_path: Path, has_template: bool, expected_status: int, expected_message: str
) -> None:
    main_path = tmp_path / ".github" / "workflows" / "agents-demo.yml"
    main_path.parent.mkdir(parents=True)
    main_path.write_text("name: demo\n", encoding="utf-8")
    (tmp_path / ".github" / "sync-manifest.yml").write_text(
        "version: 1\n"
        "workflows:\n"
        "  - source: .github/workflows/agents-demo.yml\n"
        "    source_tree: root\n"
        "    description: Demo workflow\n",
        encoding="utf-8",
    )
    if has_template:
        template = tmp_path / "templates" / "consumer-repo" / ".github" / "workflows"
        template.mkdir(parents=True)
        (template / main_path.name).write_text("name: different consumer\n", encoding="utf-8")

    result = _run_checker(tmp_path)

    assert result.returncode == expected_status
    assert expected_message in result.stdout


def test_cli_passes_on_allowlisted_agent_template_drift(tmp_path: Path) -> None:
    main = "one\n"
    template = "two\n"
    _write_pair(tmp_path, "agents-demo.yml", main, template)
    allowlist = tmp_path / "config" / "template-drift-allowlist.txt"
    allowlist.parent.mkdir(parents=True)
    allowlist.write_text(
        "\n".join(
            [
                "[pair.demo]",
                "main = .github/workflows/agents-demo.yml",
                "template = templates/consumer-repo/.github/workflows/agents-demo.yml",
                f"diff_sha256 = {check_template_drift.normalized_diff_sha256(main, template)}",
                "reason = intentional test baseline",
                "",
            ]
        ),
        encoding="utf-8",
    )

    result = _run_checker(tmp_path)

    assert result.returncode == 0
    assert "allowlisted baseline drift: 1" in result.stdout


def test_main_empty_argv_ignores_process_argv(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "check_template_drift.py",
            "--repo-root",
            str(tmp_path / "missing"),
        ],
    )

    assert main([]) == 0


def test_read_manifest_workflow_names_returns_empty_set_when_manifest_missing(
    tmp_path: Path,
) -> None:
    result = read_manifest_workflow_names(tmp_path)
    assert result == set()


def test_read_manifest_workflow_names_extracts_workflow_sources(tmp_path: Path) -> None:
    manifest_path = tmp_path / ".github" / "sync-manifest.yml"
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(
        """
version: 1
workflows:
  - source: .github/workflows/agents-issue-intake.yml
    description: Issue intake
  - source: .github/workflows/agents-80-pr-event-hub.yml
    description: PR event hub
  - source: .github/workflows/ci.yml
    description: CI workflow
""",
        encoding="utf-8",
    )

    result = read_manifest_workflow_names(tmp_path)
    assert result == {"agents-issue-intake.yml", "agents-80-pr-event-hub.yml", "ci.yml"}


def test_read_manifest_workflow_names_ignores_non_workflow_sources(tmp_path: Path) -> None:
    manifest_path = tmp_path / ".github" / "sync-manifest.yml"
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(
        """
version: 1
workflows:
  - source: .github/workflows/agents-demo.yml
    description: Agent demo
  - source: templates/consumer-repo/AGENTS.md
    description: Docs file
  - source: .github/CODEOWNERS
    description: Code owners
""",
        encoding="utf-8",
    )

    result = read_manifest_workflow_names(tmp_path)
    assert result == {"agents-demo.yml"}


def test_read_manifest_workflow_names_ignores_malformed_entries(tmp_path: Path) -> None:
    manifest_path = tmp_path / ".github" / "sync-manifest.yml"
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(
        """
version: 1
workflows:
  - source: .github/workflows/valid.yml
    description: Valid entry
  - "just a string"
  - 123
  - null
  -
    source: .github/workflows/another-valid.yml
""",
        encoding="utf-8",
    )

    result = read_manifest_workflow_names(tmp_path)
    assert result == {"valid.yml", "another-valid.yml"}


def test_read_manifest_workflow_names_ignores_missing_source(tmp_path: Path) -> None:
    manifest_path = tmp_path / ".github" / "sync-manifest.yml"
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(
        """
version: 1
workflows:
  - description: No source field
  - source: .github/workflows/has-source.yml
    description: Has source
  - source: ""
    description: Empty source
""",
        encoding="utf-8",
    )

    result = read_manifest_workflow_names(tmp_path)
    assert result == {"has-source.yml"}


def test_discover_workflow_pairs_uses_alias_mappings(tmp_path: Path) -> None:
    main_dir = tmp_path / ".github" / "workflows"
    template_dir = tmp_path / "templates" / "consumer-repo" / ".github" / "workflows"
    main_dir.mkdir(parents=True)
    template_dir.mkdir(parents=True)

    main_workflow = main_dir / "agents-63-issue-intake.yml"
    template_workflow = template_dir / "agents-issue-intake.yml"
    main_workflow.write_text("name: main\n", encoding="utf-8")
    template_workflow.write_text("name: template\n", encoding="utf-8")

    pairs = discover_workflow_pairs(tmp_path)
    assert len(pairs) == 1
    assert pairs[0].main_path == main_dir / "agents-63-issue-intake.yml"
    assert pairs[0].template_path == template_dir / "agents-issue-intake.yml"


def test_discover_workflow_pairs_skips_non_manifested_workflows(tmp_path: Path) -> None:
    main_dir = tmp_path / ".github" / "workflows"
    template_dir = tmp_path / "templates" / "consumer-repo" / ".github" / "workflows"
    main_dir.mkdir(parents=True)
    template_dir.mkdir(parents=True)

    manifest_path = tmp_path / ".github" / "sync-manifest.yml"
    manifest_path.write_text("version: 1\nworkflows: []\n", encoding="utf-8")

    non_manifested_workflow = main_dir / "agents-custom.yml"
    non_manifested_workflow.write_text("name: custom\n", encoding="utf-8")

    pairs = discover_workflow_pairs(tmp_path)
    assert len(pairs) == 0


def test_discover_workflow_pairs_includes_manifested_workflows(tmp_path: Path) -> None:
    main_dir = tmp_path / ".github" / "workflows"
    template_dir = tmp_path / "templates" / "consumer-repo" / ".github" / "workflows"
    main_dir.mkdir(parents=True)
    template_dir.mkdir(parents=True)

    manifest_path = tmp_path / ".github" / "sync-manifest.yml"
    manifest_path.write_text(
        "version: 1\nworkflows:\n  - source: .github/workflows/agents-demo.yml\n",
        encoding="utf-8",
    )

    manifested_workflow = main_dir / "agents-demo.yml"
    template_workflow = template_dir / "agents-demo.yml"
    manifested_workflow.write_text("name: demo\n", encoding="utf-8")
    template_workflow.write_text("name: demo\n", encoding="utf-8")

    pairs = discover_workflow_pairs(tmp_path)
    assert len(pairs) == 1
    assert pairs[0].main_path == main_dir / "agents-demo.yml"
    assert pairs[0].template_path == template_dir / "agents-demo.yml"


def test_check_pairs_reports_missing_template_hash(tmp_path: Path) -> None:
    main_dir = tmp_path / ".github" / "workflows"
    template_dir = tmp_path / "templates" / "consumer-repo" / ".github" / "workflows"
    main_dir.mkdir(parents=True)
    template_dir.mkdir(parents=True)

    manifest_path = tmp_path / ".github" / "sync-manifest.yml"
    manifest_path.write_text(
        "version: 1\nworkflows:\n  - source: .github/workflows/agents-demo.yml\n",
        encoding="utf-8",
    )

    main_workflow = main_dir / "agents-demo.yml"
    main_workflow.write_text("name: demo\n", encoding="utf-8")

    pairs = [WorkflowPair(main_workflow, template_dir / "agents-demo.yml")]
    allowlist = TemplateDriftAllowlist()

    results = check_pairs(tmp_path, pairs, allowlist)
    assert len(results) == 1
    assert results[0].status == "drift"
    assert results[0].diff_sha256 == ""
    assert results[0].diff_lines == ()
    assert results[0].reason == "template counterpart is missing"


def test_check_pairs_reports_allowlisted_reason(tmp_path: Path) -> None:
    main_dir = tmp_path / ".github" / "workflows"
    template_dir = tmp_path / "templates" / "consumer-repo" / ".github" / "workflows"
    main_dir.mkdir(parents=True)
    template_dir.mkdir(parents=True)

    main_workflow = main_dir / "agents-demo.yml"
    template_workflow = template_dir / "agents-demo.yml"
    main_text = "name: main\njobs:\n  check: true\n"
    template_text = "name: template\njobs:\n  check: true\n"
    main_workflow.write_text(main_text, encoding="utf-8")
    template_workflow.write_text(template_text, encoding="utf-8")

    expected_diff_hash = check_template_drift.normalized_diff_sha256(main_text, template_text)
    allowlist = TemplateDriftAllowlist(
        (
            AllowlistEntry(
                main_path=".github/workflows/agents-demo.yml",
                template_path="templates/consumer-repo/.github/workflows/agents-demo.yml",
                diff_sha256=expected_diff_hash,
                reason="intentional baseline drift",
            ),
        )
    )

    pairs = [WorkflowPair(main_workflow, template_workflow)]
    results = check_pairs(tmp_path, pairs, allowlist)

    assert len(results) == 1
    assert results[0].status == "allowlisted"
    assert results[0].reason == "intentional baseline drift"
    assert results[0].diff_sha256 == expected_diff_hash
    assert results[0].diff_lines == ()


def test_check_pairs_reports_in_sync_status(tmp_path: Path) -> None:
    main_dir = tmp_path / ".github" / "workflows"
    template_dir = tmp_path / "templates" / "consumer-repo" / ".github" / "workflows"
    main_dir.mkdir(parents=True)
    template_dir.mkdir(parents=True)

    main_workflow = main_dir / "agents-demo.yml"
    template_workflow = template_dir / "agents-demo.yml"
    content = "name: demo\n"
    main_workflow.write_text(content, encoding="utf-8")
    template_workflow.write_text(content, encoding="utf-8")

    pairs = [WorkflowPair(main_workflow, template_workflow)]
    allowlist = TemplateDriftAllowlist()

    results = check_pairs(tmp_path, pairs, allowlist)
    assert len(results) == 1
    assert results[0].status == "in_sync"
    assert results[0].reason == ""


def test_read_allowlist_reads_review_metadata_fields(tmp_path: Path) -> None:
    allowlist_path = tmp_path / "allowlist.ini"
    allowlist_path.write_text(
        """
[pair.demo]
main = .github/workflows/main.yml
template = templates/consumer-repo/.github/workflows/main.yml
diff_sha256 = diff-hash
divergence = intentional
divergence_reviewed = 2026-10-10
fingerprint_refreshed = 2026-10-12
""",
        encoding="utf-8",
    )

    entry = read_allowlist(allowlist_path).entries[0]

    assert entry.reason == "intentional"
    assert entry.divergence_reviewed == "2026-10-10"
    assert entry.fingerprint_refreshed == "2026-10-12"


def test_days_since_counts_whole_days_and_reads_unparseable_dates_as_unknown() -> None:
    today = check_template_drift.date(2026, 10, 17)

    assert check_template_drift._days_since("2026-10-10", today=today) == 7
    assert check_template_drift._days_since("2026-10-17", today=today) == 0
    assert check_template_drift._days_since("not-a-date", today=today) is None


def test_render_summary_reports_review_age_from_the_checkers_clock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FrozenDate(check_template_drift.date):
        @classmethod
        def today(cls):
            return cls(2026, 10, 17)

    monkeypatch.setattr(check_template_drift, "date", FrozenDate)

    summary = render_summary(
        [
            check_template_drift.PairResult("main.yml", "template.yml", "in_sync", "a"),
            check_template_drift.PairResult(
                "drift.yml",
                "template.yml",
                "drift",
                "a",
                "changed",
                diff_lines=("-old", "+new"),
            ),
            check_template_drift.PairResult(
                "allowed.yml",
                "template.yml",
                "allowlisted",
                "a",
                "intentional",
                "2026-10-10",
                "2026-10-10",
            ),
        ]
    )

    assert "unallowlisted drift: 1" in summary
    assert "-old" in summary
    assert "+new" in summary
    assert "pairs where divergence_reviewed == fingerprint_refreshed: 1 of 1" in summary
    assert "(7d ago)" in summary
    assert "(same date as fingerprint_refreshed)" in summary


def test_main_reports_drift_on_stderr_and_prints_an_allowlist_template(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_pair(tmp_path, "agents-demo.yml", "one\n", "two\n")
    summary_path = tmp_path / "summary.md"

    assert main(["--repo-root", str(tmp_path), "--summary", str(summary_path)]) == 1
    captured = capsys.readouterr()
    assert "Unallowlisted Drift" in summary_path.read_text(encoding="utf-8")
    assert "Unallowlisted Drift" in captured.out
    assert "-one" in captured.out
    assert "+two" in captured.out
    assert "::error::Unallowlisted template drift detected." in captured.err

    assert main(["--repo-root", str(tmp_path), "--print-allowlist-template"]) == 0
    template = capsys.readouterr().out
    assert "[pair.1]" in template
    assert "main = .github/workflows/agents-demo.yml" in template
    assert "template = templates/consumer-repo/.github/workflows/agents-demo.yml" in template
    expected_diff = check_template_drift.normalized_diff_sha256("one\n", "two\n")
    assert f"diff_sha256 = {expected_diff}" in template


def test_print_allowlist_template_is_empty_when_the_drift_is_already_allowlisted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_pair(tmp_path, "agents-demo.yml", "one\n", "two\n")
    allowlist_path = tmp_path / "allowlist.ini"
    expected_diff = check_template_drift.normalized_diff_sha256("one\n", "two\n")
    allowlist_path.write_text(
        f"""
[pair.demo]
main = .github/workflows/agents-demo.yml
template = templates/consumer-repo/.github/workflows/agents-demo.yml
diff_sha256 = {expected_diff}
divergence = intentional
""",
        encoding="utf-8",
    )

    args = ["--repo-root", str(tmp_path), "--allowlist", str(allowlist_path)]
    assert main([*args, "--print-allowlist-template"]) == 0
    assert capsys.readouterr().out == ""
    assert main(args) == 0


def test_identical_edit_to_both_files_needs_no_refresh(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main_v1 = (
        "name: Demo\n"
        "on: push\n"
        "jobs:\n"
        "  run:\n"
        "    runs-on: ubuntu-latest\n"
        "    # main-only comment\n"
        "    timeout-minutes: 10\n"
        "    steps:\n"
        "      - run: echo ok\n"
    )
    template_v1 = (
        "name: Demo\n"
        "on: push\n"
        "jobs:\n"
        "  run:\n"
        "    runs-on: ubuntu-latest\n"
        "    # template-only comment\n"
        "    timeout-minutes: 10\n"
        "    steps:\n"
        "      - run: echo ok\n"
    )
    _write_pair(tmp_path, "agents-demo.yml", main_v1, template_v1)

    assert main(["--repo-root", str(tmp_path), "--print-allowlist-template"]) == 0
    generated_allowlist = capsys.readouterr().out
    allowlist_path = tmp_path / "config" / "template-drift-allowlist.txt"
    allowlist_path.parent.mkdir(parents=True)
    allowlist_path.write_text(generated_allowlist, encoding="utf-8")

    args = ["--repo-root", str(tmp_path), "--allowlist", str(allowlist_path)]
    assert main(args) == 0
    capsys.readouterr()

    # Case 1: Identical edit away from the existing difference (shifts line numbers too).
    main_v2 = "# header added to both\n" + main_v1.replace("echo ok", "echo updated")
    template_v2 = "# header added to both\n" + template_v1.replace("echo ok", "echo updated")
    _write_pair(tmp_path, "agents-demo.yml", main_v2, template_v2)

    assert main(args) == 0
    assert allowlist_path.read_text(encoding="utf-8") == generated_allowlist
    capsys.readouterr()

    # Case 2: Identical edit directly beside the existing difference (both lines
    # immediately before and after the differing comment line are edited, plus a
    # shared line is inserted right beside it).
    main_v3 = main_v2.replace(
        "    runs-on: ubuntu-latest\n    # main-only comment\n    timeout-minutes: 10\n",
        (
            "    runs-on: ubuntu-24.04\n"
            "    # main-only comment\n"
            "    permissions: read-all\n"
            "    timeout-minutes: 15\n"
        ),
    )
    template_v3 = template_v2.replace(
        "    runs-on: ubuntu-latest\n    # template-only comment\n    timeout-minutes: 10\n",
        (
            "    runs-on: ubuntu-24.04\n"
            "    # template-only comment\n"
            "    permissions: read-all\n"
            "    timeout-minutes: 15\n"
        ),
    )
    _write_pair(tmp_path, "agents-demo.yml", main_v3, template_v3)

    assert main(args) == 0
    assert allowlist_path.read_text(encoding="utf-8") == generated_allowlist


def test_one_sided_edit_fails_and_names_the_lines(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main_v1 = (
        "name: main\n"
        "jobs:\n"
        "  check:\n"
        "    runs-on: ubuntu-latest\n"
        "    timeout-minutes: 10\n"
    )
    template_v1 = (
        "name: template\n"
        "jobs:\n"
        "  check:\n"
        "    runs-on: ubuntu-latest\n"
        "    timeout-minutes: 10\n"
    )
    _write_pair(tmp_path, "agents-demo.yml", main_v1, template_v1)

    assert main(["--repo-root", str(tmp_path), "--print-allowlist-template"]) == 0
    allowlist_path = tmp_path / "config" / "template-drift-allowlist.txt"
    allowlist_path.parent.mkdir(parents=True)
    allowlist_path.write_text(capsys.readouterr().out, encoding="utf-8")

    args = ["--repo-root", str(tmp_path), "--allowlist", str(allowlist_path)]
    assert main(args) == 0
    capsys.readouterr()

    # Edit template only: check must fail and print the changed lines.
    template_v2 = template_v1.replace(
        "    timeout-minutes: 10\n",
        "    timeout-minutes: 25\n    continue-on-error: true\n",
    )
    _write_pair(tmp_path, "agents-demo.yml", main_v1, template_v2)

    assert main(args) == 1
    output = capsys.readouterr().out
    assert "Unallowlisted Drift" in output
    assert "-    timeout-minutes: 10" in output
    assert "+    timeout-minutes: 25" in output
    assert "+    continue-on-error: true" in output

    # Edit main only: check must fail and print the main-only line.
    main_v2 = main_v1 + "    concurrency: demo\n"
    _write_pair(tmp_path, "agents-demo.yml", main_v2, template_v1)

    assert main(args) == 1
    output = capsys.readouterr().out
    assert "Unallowlisted Drift" in output
    assert "-    concurrency: demo" in output


def _write_pair(tmp_path: Path, filename: str, main: str, template: str) -> None:
    main_path = tmp_path / ".github" / "workflows" / filename
    template_path = tmp_path / "templates" / "consumer-repo" / ".github" / "workflows" / filename
    main_path.parent.mkdir(parents=True, exist_ok=True)
    template_path.parent.mkdir(parents=True, exist_ok=True)
    main_path.write_text(main, encoding="utf-8")
    template_path.write_text(template, encoding="utf-8")


def _run_checker(tmp_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(
                Path(__file__).parents[2] / "scripts" / "consumer_sync" / "check_template_drift.py"
            ),
            "--repo-root",
            str(tmp_path),
        ],
        text=True,
        capture_output=True,
        check=False,
    )


def test_legacy_scripts_check_template_drift_entrypoint_exits_zero() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, str(repo_root / "scripts" / "check_template_drift.py")],
        cwd=repo_root,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
