from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired, run

import pytest
from scripts import check_docs_drift as docs_drift
from scripts.check_docs_drift import (
    _inline_code_tokens,
    _is_repo_path_token,
    _is_root_workflow_path,
    _mentioned_workflow_filenames,
    _workflow_token_context,
    build_report,
    check_dangling_references,
    check_workflow_inventory,
    format_human_report,
    main,
)


@pytest.mark.parametrize("error", [OSError("git unavailable"), TimeoutExpired("git", 5)])
def test_missing_reference_still_reported_when_git_ignore_check_fails(
    tmp_path: Path, monkeypatch, error: Exception
) -> None:
    _write(tmp_path / "docs/guide.md", "Read `scripts/missing.py`.\n")
    calls = []

    def unavailable(command, **kwargs):
        calls.append((command, kwargs))
        raise error

    monkeypatch.setattr(docs_drift.subprocess, "run", unavailable)

    assert check_dangling_references(tmp_path, [tmp_path / "docs/guide.md"]) == [
        {
            "type": "dangling_reference",
            "path": "scripts/missing.py",
            "detail": "Referenced in docs/guide.md",
        }
    ]
    assert calls[0][0] == [
        "git",
        "-C",
        str(tmp_path),
        "check-ignore",
        "--quiet",
        "--",
        "scripts/missing.py",
    ]
    assert calls[0][1]["timeout"] == 5


@pytest.mark.parametrize(
    "text",
    [
        "## Source Of Truth\n1. stranske/Workflows\n   See upstream guidance\n   `docs/upstream.md`\n2. `docs/local.md`",
        "# Guidance\n\n## Source Of Truth\n1. stranske/Workflows\n   `docs/upstream.md`\n\n`docs/local.md`",
        "## Source Of Truth\n1. stranske/Workflows\n   `docs/upstream.md`\n## Local Notes\n`docs/local.md`",
    ],
)
def test_upstream_qualification_stops_at_list_blank_and_section_boundaries(
    tmp_path: Path, text: str
) -> None:
    _write(tmp_path / "AGENTS.md", text)

    assert [record["path"] for record in check_dangling_references(tmp_path, ["AGENTS.md"])] == [
        "docs/local.md"
    ]


def test_later_continuation_line_can_qualify_upstream_reference(tmp_path: Path) -> None:
    _write(
        tmp_path / "AGENTS.md",
        "## Source Of Truth\n"
        "1. Read `docs/upstream.md`.\n"
        "   Follow the shared standards there.\n"
        "   The document lives in stranske/Workflows.\n"
        "2. Read `docs/local.md`.\n",
    )

    assert check_dangling_references(tmp_path, ["AGENTS.md"]) == [
        {
            "type": "dangling_reference",
            "path": "docs/local.md",
            "detail": "Referenced in AGENTS.md",
        }
    ]


def test_source_of_truth_intro_keeps_local_references(tmp_path: Path) -> None:
    _write(
        tmp_path / "AGENTS.md",
        "## Source Of Truth\n"
        "Read `docs/local.md` for this repository.\n"
        "The shared standards come from stranske/Workflows.\n"
        "\n"
        "1. stranske/Workflows\n"
        "   Read `docs/upstream.md` for shared guidance.\n",
    )

    assert [record["path"] for record in check_dangling_references(tmp_path, ["AGENTS.md"])] == [
        "docs/local.md"
    ]


def test_explicit_upstream_reference_outside_source_of_truth(tmp_path: Path) -> None:
    _write(
        tmp_path / "AGENTS.md",
        "Read `docs/custom.md` in stranske/Workflows.\nRead `docs/local.md` in this repository.\n",
    )

    assert [record["path"] for record in check_dangling_references(tmp_path, ["AGENTS.md"])] == [
        "docs/local.md"
    ]


def test_cli_detects_git_root_and_prints_human_report(tmp_path: Path, monkeypatch, capsys) -> None:
    _write(tmp_path / "docs/guide.md", "No dangling paths.\n")
    calls = []

    def git_root(command, **kwargs):
        calls.append(command)
        return CompletedProcess(command, 0, f" {tmp_path}\n")

    monkeypatch.setattr(docs_drift.subprocess, "run", git_root)

    assert main(["--docs", "docs/guide.md"]) == 0
    assert capsys.readouterr().out == "Docs drift: 0\n"
    assert calls == [["git", "rev-parse", "--show-toplevel"]]


def test_cli_reports_invalid_document_encoding(tmp_path: Path, capsys) -> None:
    (tmp_path / "guide.md").write_bytes(b"\xff")

    assert main(["--repo-root", str(tmp_path), "--docs", "guide.md"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "error:" in captured.err
    assert "decode" in captured.err


def _write(path: Path, content: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _repo(
    root: Path,
    *,
    workflows: Iterable[str] = (),
    workflows_doc: str = "",
    extra_files: Iterable[str] = (),
) -> Path:
    _write(root / "docs/ci/WORKFLOWS.md", workflows_doc)
    for workflow in workflows:
        _write(root / ".github/workflows" / workflow, "name: test\n")
    for extra_file in extra_files:
        _write(root / extra_file, "")
    return root


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        (".github/workflows/ci.yml", True),
        ("../../.github/workflows/ci.yml", True),
        ("templates/consumer-repo/.github/workflows/ci.yml", False),
        ("scripts/check_docs_drift.py", False),
    ],
)
def test_is_root_workflow_path(token: str, expected: bool) -> None:
    assert _is_root_workflow_path(token) is expected


def test_mentioned_workflow_filenames_counts_root_workflow_paths() -> None:
    text = "Inventory link: [CI](../../.github/workflows/ci.yml).\n"

    assert _mentioned_workflow_filenames(text, {"ci.yml"}) == {"ci.yml"}


def test_cli_rejects_missing_explicit_document(tmp_path: Path, capsys) -> None:
    exit_code = main(["--repo-root", str(tmp_path), "--docs", "docs/missing.md", "--json"])

    assert exit_code == 2
    assert "requested docs not found: docs/missing.md" in capsys.readouterr().err


def test_detect_repo_root_falls_back_when_git_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_git(*_args, **_kwargs):
        raise OSError("git unavailable")

    monkeypatch.setattr(docs_drift.subprocess, "run", no_git)

    assert docs_drift.detect_repo_root() == Path(docs_drift.__file__).resolve().parent.parent


def test_cli_rejects_non_directory_repo_root(tmp_path: Path, capsys) -> None:
    file_root = tmp_path / "not-a-directory"
    file_root.write_text("x", encoding="utf-8")

    assert main(["--repo-root", str(file_root)]) == 2
    assert "repo root not found" in capsys.readouterr().err


def test_mentioned_workflow_filenames_counts_bare_backtick_references() -> None:
    text = "The `health-72-template-sync.yml` workflow validates synchronization.\n"

    assert _mentioned_workflow_filenames(text, {"health-72-template-sync.yml"}) == {
        "health-72-template-sync.yml"
    }


def test_mentioned_workflow_filenames_unwraps_escaped_tokens() -> None:
    text = r"Release workflow \\n.release.pipeline.v2.yml is listed here.\n"

    assert _mentioned_workflow_filenames(text, {"n.release.pipeline.v2.yml"}) == {
        "release.pipeline.v2.yml"
    }


def test_mentioned_workflow_filenames_counts_backslash_escaped_root_paths() -> None:
    text = r"Inventory link: \\.github/workflows/ci.yml\n"

    assert _mentioned_workflow_filenames(text, {"ci.yml"}) == {"ci.yml"}


def test_mentioned_workflow_filenames_skips_template_consumer_context() -> None:
    text = """
Consumer template examples use `agents-80-pr-event-hub.yml` and
[Template](../../templates/consumer-repo/.github/workflows/template-only.yml).
"""

    assert _mentioned_workflow_filenames(text, set()) == set()


def test_mentioned_workflow_filenames_skips_template_context_for_root_filename() -> None:
    text = "Consumer-template workflow `health-72-template-sync.yml` is copied.\n"

    assert _mentioned_workflow_filenames(text, {"health-72-template-sync.yml"}) == set()


def test_mentioned_workflow_filenames_excludes_consumer_only_root_shaped_link() -> None:
    text = (
        "Consumer setup uses `.github/workflows/consumer-only.yml` and `.github/workflows/ci.yml`.\n"
        "The Workflows inventory also lists `.github/workflows/retired.yml`.\n"
    )

    assert _mentioned_workflow_filenames(text, {"ci.yml"}) == {"ci.yml", "retired.yml"}


def test_check_workflow_inventory_reports_undocumented_workflow(tmp_path: Path) -> None:
    root = _repo(
        tmp_path,
        workflows=("orphan.yml",),
        workflows_doc="This doc intentionally names no workflow files.\n",
    )

    drift = check_workflow_inventory(root)

    assert [(record["type"], record["path"]) for record in drift] == [
        ("undocumented_workflow", "orphan.yml")
    ]


def test_check_workflow_inventory_reports_documented_but_missing_workflow(
    tmp_path: Path,
) -> None:
    root = _repo(
        tmp_path,
        workflows_doc="The retired `missing.yml` workflow is still listed.\n",
    )

    drift = check_workflow_inventory(root)

    assert [(record["type"], record["path"]) for record in drift] == [
        ("documented_but_missing", "missing.yml")
    ]


def test_check_workflow_inventory_detects_root_path_after_escaped_newline(tmp_path: Path) -> None:
    root = _repo(
        tmp_path,
        workflows_doc=r"Inventory entry: \n.github/workflows/retired.yml" + "\n",
    )

    assert [(record["type"], record["path"]) for record in check_workflow_inventory(root)] == [
        ("documented_but_missing", "retired.yml")
    ]


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("scripts/check_docs_drift.py", True),
        ("tests/scripts/test_check_docs_drift.py", True),
        ("docs/ci/WORKFLOWS.md", True),
        ("scripts/*.py", False),
        ("scripts/file?.py", False),
        ("scripts/[abc].py", False),
        ("docs/{old,new}.md", False),
        ("tests/!excluded.py", False),
        (" scripts/leading-space.py", False),
        ("scripts/trailing-space.py ", False),
        ("scripts/has\ttab.py", False),
        ("/scripts/abs.py", False),
        ("scripts/../escape.py", False),
        ("README.md", False),
        ("scripts/no-extension", False),
    ],
)
def test_is_repo_path_token(token: str, expected: bool) -> None:
    assert _is_repo_path_token(token) is expected


def test_check_dangling_references_dedupes_tokens_within_one_doc(tmp_path: Path) -> None:
    root = _repo(
        tmp_path,
        workflows_doc=("First cite: `scripts/missing.py`.\nSecond cite: `scripts/missing.py`.\n"),
    )

    drift = check_dangling_references(root)

    assert len(drift) == 1
    assert drift[0]["path"] == "scripts/missing.py"


def test_check_dangling_references_reports_only_missing_files(tmp_path: Path) -> None:
    root = _repo(
        tmp_path,
        workflows=("build.yml",),
        workflows_doc=(
            "Existing path: `scripts/existing.py`.\n"
            "Missing path: `scripts/missing.py`.\n"
            "`build.yml` is a workflow token, not a repo-path token.\n"
        ),
        extra_files=("scripts/existing.py",),
    )

    drift = check_dangling_references(root)

    assert [(record["type"], record["path"]) for record in drift] == [
        ("dangling_reference", "scripts/missing.py")
    ]


def test_check_dangling_references_ignores_missing_generated_outputs(tmp_path: Path) -> None:
    run(["git", "init", "--quiet", str(tmp_path)], check=True, capture_output=True)
    _write(tmp_path / ".gitignore", "/docs/generated/\n")
    _write(
        tmp_path / "docs/guide.md",
        "Read `docs/generated/report.md` and `docs/missing.md`.\n",
    )

    assert check_dangling_references(tmp_path, ["docs/guide.md"]) == [
        {
            "type": "dangling_reference",
            "path": "docs/missing.md",
            "detail": "Referenced in docs/guide.md",
        }
    ]


def test_build_report_sorts_records_and_summarizes_by_type() -> None:
    drift = [
        {"type": "undocumented_workflow", "path": "zeta.yml", "detail": "z"},
        {"type": "dangling_reference", "path": "scripts/missing.py", "detail": "d"},
        {"type": "undocumented_workflow", "path": "alpha.yml", "detail": "a"},
        {"type": "documented_but_missing", "path": "beta.yml", "detail": "b"},
    ]

    report = build_report(drift)

    assert report["summary"] == {
        "drift": 4,
        "by_type": {
            "dangling_reference": 1,
            "documented_but_missing": 1,
            "undocumented_workflow": 2,
        },
    }
    assert [(record["type"], record["path"]) for record in report["drift"]] == [
        ("dangling_reference", "scripts/missing.py"),
        ("documented_but_missing", "beta.yml"),
        ("undocumented_workflow", "alpha.yml"),
        ("undocumented_workflow", "zeta.yml"),
    ]


def test_format_human_report_emits_stable_summary_lines() -> None:
    report = build_report(
        [
            {
                "type": "dangling_reference",
                "path": "scripts/missing.py",
                "detail": "Referenced in docs/ci/WORKFLOWS.md",
            }
        ]
    )

    rendered = format_human_report(report)

    assert rendered.splitlines() == [
        "Docs drift: 1",
        "dangling_reference  scripts/missing.py  \u2014 Referenced in docs/ci/WORKFLOWS.md",
    ]


def test_mentioned_workflow_filenames_skips_non_root_with_context() -> None:
    text = "Consumer template: `health-72-template-sync.yml` in the template."
    # This should skip the workflow because it's in a consumer context
    assert _mentioned_workflow_filenames(text, {"health-72-template-sync.yml"}) == set()


def test_mentioned_workflow_filenames_handles_dot_prefix() -> None:
    text = "The `.github/workflows/ci.yml` file."
    # filename starts with "." so it should be stripped
    assert _mentioned_workflow_filenames(text, {"ci.yml"}) == {"ci.yml"}


def test_mentioned_workflow_filenames_handles_workflow_suffixes() -> None:
    text = "The workflow is `ci.yml` and also `ci.yaml`."
    assert _mentioned_workflow_filenames(text, {"ci.yml", "ci.yaml"}) == {"ci.yml", "ci.yaml"}


def test_mentioned_workflow_filenames_skips_suffix_only() -> None:
    text = "The suffix is `.yml`."
    assert _mentioned_workflow_filenames(text, set()) == set()


def test_workflow_token_context_returns_correct_context() -> None:
    text = "Line 1\nLine 2 with `.yml` file\nLine 3"
    result = _workflow_token_context(text, text.index(".yml"), text.index(".yml") + 4)
    assert result == "Line 2 with `` file"


def test_is_root_workflow_path_handles_relative_paths() -> None:
    assert _is_root_workflow_path("../../.github/workflows/ci.yml") is True


def test_check_dangling_references_handles_git_ignore_error(tmp_path: Path, monkeypatch) -> None:
    _write(tmp_path / "docs/guide.md", "Read `scripts/missing.py`.\n")

    def unavailable(command, **kwargs):
        raise OSError("git unavailable")

    monkeypatch.setattr(docs_drift.subprocess, "run", unavailable)

    result = check_dangling_references(tmp_path, [tmp_path / "docs/guide.md"])
    assert result == [
        {
            "type": "dangling_reference",
            "path": "scripts/missing.py",
            "detail": "Referenced in docs/guide.md",
        }
    ]


def test_inline_code_tokens_extracts_all_tokens() -> None:
    text = "Code: `a.py`, `b.py`, and `c.py`."
    result = _inline_code_tokens(text)
    assert result == ["a.py", "b.py", "c.py"]


def test_cli_only_filter(tmp_path: Path, capsys) -> None:
    root = _repo(
        tmp_path,
        workflows=("orphan.yml",),
        workflows_doc="`missing.yml`.",
    )
    report_path = tmp_path / "report.json"

    # Unfiltered, both records drift; --only must narrow the CLI result to orphan.yml.
    exit_code = main(
        [
            "--repo-root",
            str(root),
            "--only",
            "orphan.yml",
            "--json",
            "--report",
            str(report_path),
        ]
    )

    assert exit_code == 1
    stdout = capsys.readouterr().out
    payload = json.loads(stdout)
    assert payload == {
        "summary": {"drift": 1, "by_type": {"undocumented_workflow": 1}},
        "drift": [
            {
                "type": "undocumented_workflow",
                "path": "orphan.yml",
                "detail": (
                    "Exists in .github/workflows/ but is not mentioned in docs/ci/WORKFLOWS.md"
                ),
            }
        ],
    }
    assert report_path.read_text(encoding="utf-8") == stdout


def test_cli_only_filter_with_no_matching_path_exits_clean(tmp_path: Path, capsys) -> None:
    root = _repo(tmp_path, workflows=("orphan.yml",), workflows_doc="`missing.yml`.")

    assert main(["--repo-root", str(root), "--only", "unrelated.yml"]) == 0
    assert capsys.readouterr().out == "Docs drift: 0\n"
    # Without --only the same repository drifts, so the clean exit is the filter's doing.
    assert main(["--repo-root", str(root)]) == 1
    out = capsys.readouterr().out
    assert out.startswith("Docs drift: 2\n")
    assert "orphan.yml" in out and "missing.yml" in out


def test_cli_without_docs_skips_absent_default_docs(tmp_path: Path, capsys) -> None:
    _write(tmp_path / ".github/workflows/ci.yml", "name: ci\n")

    # No docs/ci/WORKFLOWS.md: the default doc is dropped instead of raising.
    assert main(["--repo-root", str(tmp_path)]) == 0
    assert capsys.readouterr().out == "Docs drift: 0\n"


def test_cli_json_and_report_outputs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _repo(tmp_path, workflows_doc="Inventory intentionally empty.\n")
    report_path = tmp_path / "drift.json"

    assert main(["--repo-root", str(root), "--json", "--report", str(report_path)]) == 0

    stdout_report = json.loads(capsys.readouterr().out)
    file_report = json.loads(report_path.read_text(encoding="utf-8"))
    assert stdout_report["summary"]["drift"] == 0
    assert file_report["summary"]["drift"] == 0


def test_cli_only_filter_limits_json_drift_records(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _repo(
        tmp_path,
        workflows=("orphan.yml", "unselected.yml", "other.yml"),
        workflows_doc="Documents `other.yml` only.\n",
    )

    assert main(["--repo-root", str(root), "--only", "orphan.yml", "--json"]) == 1

    payload = json.loads(capsys.readouterr().out)
    assert [item["path"] for item in payload["drift"]] == ["orphan.yml"]


def test_cli_missing_requested_doc_returns_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--repo-root", str(tmp_path), "--docs", "missing.md"]) == 2
    captured = capsys.readouterr()
    assert "requested docs not found" in captured.err


def test_template_context_slash_path_is_not_a_root_mention() -> None:
    text = "Consumer template copies `.github/workflows/consumer-only.yml` into repos."

    assert _mentioned_workflow_filenames(text, set()) == set()
    # A root workflow of the same name is still counted despite the template context.
    assert _mentioned_workflow_filenames(text, {"consumer-only.yml"}) == {"consumer-only.yml"}


def test_dot_prefixed_workflow_filename_is_normalised() -> None:
    assert _mentioned_workflow_filenames("See `.ci.yml` here.") == {"ci.yml"}


def test_bare_suffix_token_is_not_a_workflow_filename() -> None:
    # `..yml` normalises to the bare suffix `.yml`, which names no workflow.
    assert _mentioned_workflow_filenames("Odd token `..yml` and `ci.yml`.") == {"ci.yml"}


def test_source_of_truth_bounds_requires_a_section_heading() -> None:
    text = "Intro paragraph `docs/x.md`\n"

    assert docs_drift._source_of_truth_section_bounds(text, text.index("docs")) is None


def test_source_of_truth_bounds_accepts_heading_at_start_of_text() -> None:
    text = "## Source Of Truth\n1. `docs/x.md`\n## Next\n"

    assert docs_drift._source_of_truth_section_bounds(text, text.index("docs")) == (
        len("## Source Of Truth\n"),
        text.index("\n## Next"),
    )


def test_numbered_list_block_bounds_rejects_offset_outside_section_content() -> None:
    text = "## Source Of Truth\n1. item\n"

    # Offsets in the heading line (< content_start) or at/past section_end are rejected.
    assert docs_drift._numbered_list_block_bounds(text, 3) is None
    assert docs_drift._numbered_list_block_bounds(text, len(text)) is None


def test_unnumbered_content_lines_return_none() -> None:
    text = "## Source Of Truth\n`docs/local.md` stays local\nstranske/Workflows later\n"
    offset = text.index("docs/local.md")

    assert docs_drift._numbered_list_block_bounds(text, offset) is None
    # Scanning upward from a continuation line in an unnumbered block also returns None.
    assert docs_drift._numbered_list_block_bounds(text, text.index("stranske/Workflows")) is None


def test_numbered_item_continuation_lines_extend_block(tmp_path: Path) -> None:
    text = (
        "## Source Of Truth\n"
        "1. `docs/upstream.md`\n"
        "   continued description\n"
        "   owned by stranske/Workflows\n"
        "2. `docs/local.md`\n"
    )
    _write(tmp_path / "AGENTS.md", text)

    # The upstream qualification sits two continuation lines below the token.
    assert [record["path"] for record in check_dangling_references(tmp_path, ["AGENTS.md"])] == [
        "docs/local.md"
    ]
    start = text.index("1. ")
    assert docs_drift._numbered_list_block_bounds(text, text.index("docs/upstream.md")) == (
        start,
        text.index("2. "),
    )


def test_same_line_upstream_reference_is_skipped(tmp_path: Path) -> None:
    _write(
        tmp_path / "AGENTS.md",
        "See `docs/upstream.md` in stranske/Workflows.\nAlso `docs/local.md`.\n",
    )

    assert [record["path"] for record in check_dangling_references(tmp_path, ["AGENTS.md"])] == [
        "docs/local.md"
    ]


def test_duplicate_reference_in_one_doc_reported_once(tmp_path: Path) -> None:
    _write(tmp_path / "docs/guide.md", "`docs/gone.md` and again `docs/gone.md`.\n")

    assert check_dangling_references(tmp_path, ["docs/guide.md"]) == [
        {
            "type": "dangling_reference",
            "path": "docs/gone.md",
            "detail": "Referenced in docs/guide.md",
        }
    ]


def test_git_ignored_missing_reference_is_not_drift(tmp_path: Path, monkeypatch) -> None:
    _write(tmp_path / "docs/guide.md", "`docs/generated.md` and `docs/gone.md`.\n")

    def check_ignore(command, **kwargs):
        return CompletedProcess(command, 0 if command[-1] == "docs/generated.md" else 1)

    monkeypatch.setattr(docs_drift.subprocess, "run", check_ignore)

    assert [r["path"] for r in check_dangling_references(tmp_path, ["docs/guide.md"])] == [
        "docs/gone.md"
    ]
