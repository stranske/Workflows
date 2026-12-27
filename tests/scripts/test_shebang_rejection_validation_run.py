"""Verify retained shebang-rejection Black, Ruff, and template receipts."""

import json
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence/issue-3743/shebang-rejection"
CAPTURE = EVIDENCE / "capture_validation_run.py"
RUN = EVIDENCE / "validation-run"


def load_capture():
    return runpy.run_path(str(CAPTURE))


def test_validation_commands_use_documented_arguments():
    module = load_capture()
    black = Path("/usr/bin/black")
    ruff = Path("/usr/bin/ruff")
    python = Path("/usr/bin/python3")
    assert module["black_argv"](black) == [
        "/usr/bin/black",
        "--check",
        "--line-length",
        "100",
        "--exclude",
        r"(\.workflows-lib|node_modules)",
        ".",
    ]
    assert module["ruff_argv"](ruff)[:2] == ["/usr/bin/ruff", "check"]
    assert module["ruff_argv"](ruff)[2:] == list(module["FOCUSED_RUFF"])
    assert "scripts/check_deliberate_break.py" in module["FOCUSED_RUFF"]
    assert "templates/consumer-repo/scripts/check_deliberate_break.py" in module["FOCUSED_RUFF"]
    assert module["template_argv"](python) == [
        "/usr/bin/python3",
        "scripts/consumer_sync/validate_template_completeness.py",
        "--workflows-dir",
        ".github/workflows",
        "--template-dir",
        "templates/consumer-repo/.github/workflows",
        "--manifest",
        ".github/sync-manifest.yml",
        "--source",
        "sync-manifest",
        "--strict",
    ]
    assert module["diff_argv"]() == ["git", "diff", "--check"]


def test_black_file_count_reads_the_unchanged_report():
    module = load_capture()
    stdout = "All done! ✨ 🍰 ✨\n754 files would be left unchanged.\n"
    assert module["black_file_count"](stdout) == 754
    assert module["black_file_count"]("1 file would be left unchanged.\n") == 1
    assert module["black_file_count"]("\n923 files would be left unchanged.\n") == 923
    assert module["black_file_count"]("would reformat file.py\n") is None


def test_capture_validation_rejects_unequal_production_helpers(monkeypatch):
    module = load_capture()
    read_json = module["read_json"]
    real_tree = module["production_helper_tree_bindings"]

    def unequal_tree(root):
        bindings = real_tree(root)
        return {**bindings, "equal_each_other": False}

    def aligned_summary(path):
        payload = read_json(path)
        if path == RUN / "summary.json":
            helpers = dict(payload["production_helpers"])
            helpers["equal_each_other"] = False
            payload = dict(payload)
            payload["production_helpers"] = helpers
        return payload

    validate_globals = module["validate_retained"].__globals__
    monkeypatch.setitem(validate_globals, "production_helper_tree_bindings", unequal_tree)
    monkeypatch.setitem(validate_globals, "read_json", aligned_summary)
    with pytest.raises(AssertionError, match="production helpers equal_each_other"):
        module["validate_retained"](ROOT)


def test_retained_validation_receipts_record_exits_and_file_counts():
    module = load_capture()
    summary = module["validate_retained"](ROOT)
    assert summary["cwd"]
    assert summary["check_date"]
    assert summary["historical_unchanged"] is True
    stored_helpers = summary["production_helpers"]
    tree_helpers = module["production_helper_tree_bindings"](ROOT)
    for key in ("equal_each_other", "sha256", "bytes"):
        assert stored_helpers[key] == tree_helpers[key]
    assert stored_helpers == module["production_helpers"](ROOT)
    assert tree_helpers["equal_each_other"] is True
    exits = {name: command["exit"] for name, command in summary["commands"].items()}
    assert exits == {"black": 0, "ruff": 0, "template": 0, "diffcheck": 0}
    counts = summary["measured_file_counts"]
    assert counts["black_files"] > 0
    assert counts["ruff_files"] == len(module["FOCUSED_RUFF"])
    assert counts["workflows_directory_yml"] > 0
    assert counts["template_directory_yml"] > 0
    assert counts["manifest_workflow_targets"] > 0
    assert counts["strict_validation_inputs"] == (
        counts["workflows_directory_yml"] + counts["template_directory_yml"] + 1
    )
    for tool in ("python", "black", "ruff"):
        recorded = summary["interpreters"][tool]["path"]
        assert recorded
        assert Path(recorded).is_absolute()
    readme = (RUN / "README.md").read_text(encoding="utf-8")
    assert "Historical" in readme
    assert summary["interpreters"]["python"]["path"] in readme
    assert str(counts["black_files"]) in readme
    stored = json.loads((RUN / "summary.json").read_text(encoding="utf-8"))
    assert stored["measured_file_counts"] == counts


@pytest.mark.parametrize("validator", ["capture", "archives"])
@pytest.mark.parametrize(
    "field",
    [
        "black_files",
        "ruff_files",
        "workflows_directory_yml",
        "template_directory_yml",
        "manifest_workflow_targets",
        "strict_validation_inputs",
    ],
)
@pytest.mark.parametrize("invalid", [0, -1, True, 1.5, "1", None])
def test_retained_counts_must_be_positive_integers(monkeypatch, validator, field, invalid):
    _assert_invalid_count(monkeypatch, validator, field, invalid, "positive integer required")


@pytest.mark.parametrize("validator", ["capture", "archives"])
@pytest.mark.parametrize(
    "field, message",
    [
        ("black_files", "black file count"),
        ("ruff_files", "ruff file count"),
        ("workflows_directory_yml", "strict validation input count"),
        ("template_directory_yml", "strict validation input count"),
        ("strict_validation_inputs", "strict validation input count"),
    ],
)
def test_retained_counts_must_match_receipt_records(monkeypatch, validator, field, message):
    summary = json.loads((RUN / "summary.json").read_text())
    invalid = summary["measured_file_counts"][field] + 1
    _assert_invalid_count(monkeypatch, validator, field, invalid, message)


def _assert_invalid_count(monkeypatch, validator, field, invalid, message):
    module = (
        load_capture()
        if validator == "capture"
        else runpy.run_path(str(EVIDENCE / "verify_archives.py"))
    )
    read_json = module["read_json"]

    def damaged_summary(path):
        payload = read_json(path)
        if path == RUN / "summary.json":
            payload["measured_file_counts"][field] = invalid
        return payload

    validate = module["validate_retained"] if validator == "capture" else module["validate"]
    monkeypatch.setitem(validate.__globals__, "read_json", damaged_summary)
    error = AssertionError if validator == "capture" else ValueError
    with pytest.raises(error, match=message):
        validate(ROOT)
