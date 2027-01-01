"""Verify delivered shebang-rejection archives and current input bindings."""

import io
import json
import runpy
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence/issue-3743/shebang-rejection"
VERIFIER = EVIDENCE / "verify_archives.py"
NOTE = EVIDENCE / "current-acceptance.md"


def load_verifier():
    return runpy.run_path(str(VERIFIER))


@pytest.mark.parametrize(
    "field, replacement",
    [
        (None, None),
        ("baseline_nodes", 0),
        ("added_outcomes", ["failure"] * 8),
        ("universes_identical", False),
        ("exclusions", 1),
        ("covered_line_regressions", [["scripts/check_deliberate_break.py", 1]]),
        ("covered_branch_regressions", [["scripts/check_deliberate_break.py", [1, 2]]]),
    ],
)
def test_comparison_summary_must_match_raw_junit_and_coverage(tmp_path, field, replacement):
    module = load_verifier()
    evidence = tmp_path / module["EVIDENCE"]
    comparison = evidence / "matched-comparison"
    comparison.mkdir(parents=True)
    for name in ("compare_matched.py", "replay.py"):
        shutil.copyfile(EVIDENCE / name, evidence / name)
    for name in (
        "baseline.xml",
        "candidate.xml",
        "baseline.json",
        "candidate.json",
        "comparison.json",
    ):
        shutil.copyfile(EVIDENCE / "matched-comparison" / name, comparison / name)
    summary = json.loads((EVIDENCE / "matched-comparison/summary.json").read_text())
    if field is None:
        assert module["verify_comparison"](tmp_path, summary) == summary["comparison"]
    else:
        summary["comparison"][field] = replacement
        with pytest.raises(ValueError, match="summary comparison drifted from raw inputs"):
            module["verify_comparison"](tmp_path, summary)


def test_collection_rejects_a_summary_claim_without_changing_archive_bytes(monkeypatch):
    module = load_verifier()
    read_json = module["read_json"]

    def damaged_summary(path):
        payload = read_json(path)
        if path == ROOT / module["CURRENT"][0]:
            payload["comparison"]["added_outcomes"] = ["failure"] * 8
        return payload

    monkeypatch.setitem(module["collect"].__globals__, "read_json", damaged_summary)
    with pytest.raises(ValueError, match="summary comparison drifted from raw inputs"):
        module["collect"](ROOT)


@pytest.mark.parametrize(
    "defect",
    [
        None,
        "duplicate-payload",
        "duplicate-manifest",
        "directory",
        "symlink",
        "hardlink",
        "unlisted-file",
        "missing-file",
        "wrong-hash",
        "wrong-length",
    ],
)
def test_archive_verification_requires_unique_manifested_regular_members(tmp_path, defect):
    module = load_verifier()
    payload = b"retained proof bytes\n"
    manifest = {"receipt.txt": {"sha256": module["digest"](payload), "bytes": len(payload)}}
    if defect == "missing-file":
        manifest["missing.txt"] = dict(manifest["receipt.txt"])
    elif defect == "wrong-hash":
        manifest["receipt.txt"]["sha256"] = "0" * 64
    elif defect == "wrong-length":
        manifest["receipt.txt"]["bytes"] += 1
    manifest_bytes = json.dumps(manifest).encode()
    archive = tmp_path / "proof.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:

        def add_file(name, data):
            member = tarfile.TarInfo(name)
            member.size = len(data)
            tar.addfile(member, io.BytesIO(data))

        add_file("receipt.txt", payload)
        add_file("manifest.json", manifest_bytes)
        if defect == "duplicate-payload":
            add_file("receipt.txt", payload)
        elif defect == "duplicate-manifest":
            add_file("manifest.json", manifest_bytes)
        elif defect in {"directory", "symlink", "hardlink"}:
            member = tarfile.TarInfo("extra")
            member.type = {
                "directory": tarfile.DIRTYPE,
                "symlink": tarfile.SYMTYPE,
                "hardlink": tarfile.LNKTYPE,
            }[defect]
            if defect != "directory":
                member.linkname = "receipt.txt"
            tar.addfile(member)
        elif defect == "unlisted-file":
            add_file("extra.txt", payload)
    data = archive.read_bytes()
    summary = {
        "archive": {
            "path": archive.name,
            "sha256": module["digest"](data),
            "bytes": len(data),
            "manifest_sha256": module["digest"](manifest_bytes),
            "verified_manifest_members": len(manifest),
        }
    }
    (tmp_path / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    # Outer archive hashes are valid even for defects in the member inventory.
    report = module["verify_archive"](tmp_path, Path("summary.json"), "historical")
    assert report["sha256_matches_summary"] is True
    assert report["bytes_match_summary"] is True
    assert report["verified"] is (defect is None)


def test_delivered_archives_and_current_bindings_match_the_note():
    module = load_verifier()
    report = module["validate"](ROOT)
    archives = report["archives"]
    assert [item["kind"] for item in archives] == [
        "historical",
        "historical",
        "historical",
        "current",
        "current",
    ]
    assert all(item["verified"] for item in archives)
    assert all(item["member_mismatches"] == [] for item in archives)
    assert all(item["members"] > 0 for item in archives)
    assert report["problems"] == []
    assert report["historical_archive_input_rows"] > 0
    assert report["matched_comparison"] == {
        "added": 8,
        "removed": 0,
        "changed": 0,
        "universes_identical": True,
        "exclusions": 0,
        "line_regressions": 0,
        "branch_regressions": 0,
    }
    note = NOTE.read_text(encoding="utf-8")
    assert note == module["render"](report)
    assert "Historical receipts" in note
    assert "are not current acceptance" in note
    assert "Current acceptance" in note
    for path in report["interpreters"].values():
        assert path in note
        assert Path(path).is_absolute()
    counts = report["measured_file_counts"]
    assert counts["black_files"] > 0
    assert counts["ruff_files"] > 0
    assert counts["workflows_directory_yml"] > 0
    assert counts["template_directory_yml"] > 0
    assert counts["manifest_workflow_targets"] > 0
    assert counts["strict_validation_inputs"] == (
        counts["workflows_directory_yml"] + counts["template_directory_yml"] + 1
    )
    for value in counts.values():
        assert str(value) in note


def test_verifier_cli_requires_explicit_note_refresh(tmp_path):
    evidence = tmp_path / EVIDENCE.relative_to(ROOT)
    shutil.copytree(EVIDENCE, evidence)
    note = evidence / NOTE.name
    original = note.read_text(encoding="utf-8")
    stale = original + "Stale note.\n"
    note.write_text(stale, encoding="utf-8")
    command = [sys.executable, str(evidence / VERIFIER.name)]

    result = subprocess.run(command, capture_output=True, text=True)

    assert result.returncode == 1
    assert "current-acceptance.md does not match the verified report" in result.stderr
    assert note.read_text(encoding="utf-8") == stale

    subprocess.run([*command, "--write-note"], check=True, capture_output=True, text=True)
    assert note.read_text(encoding="utf-8") == original
    subprocess.run(command, check=True, capture_output=True, text=True)


def test_comment_only_change_does_not_break_the_archive(tmp_path):
    module = load_verifier()
    evidence_rel = module["EVIDENCE"]
    shutil.copytree(EVIDENCE, tmp_path / evidence_rel)
    for relative in (
        "scripts/check_deliberate_break.py",
        "templates/consumer-repo/scripts/check_deliberate_break.py",
    ):
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
    helper = tmp_path / "scripts/check_deliberate_break.py"
    helper.write_bytes(helper.read_bytes() + b"\n# comment-only change\n")

    assert module["validate"](tmp_path)["problems"] == []
    acceptance = runpy.run_path(str(tmp_path / evidence_rel / "capture_acceptance_run.py"))
    assert acceptance["validate_retained"](tmp_path)["pair_count"] == 8
    validation = runpy.run_path(str(tmp_path / evidence_rel / "capture_validation_run.py"))
    assert validation["validate_retained"](tmp_path)["measured_file_counts"]


@pytest.mark.parametrize("defect", ["archived-input", "recorded-bindings", "note"])
def test_validate_rejects_isolated_archive_binding_and_note_corruption(tmp_path, defect):
    module = load_verifier()
    evidence_rel = module["EVIDENCE"]
    shutil.copytree(EVIDENCE, tmp_path / evidence_rel)
    # The unmodified isolated archive tree must validate before its single corruption.
    assert module["validate"](tmp_path)["problems"] == []
    if defect == "archived-input":
        archived = (
            tmp_path
            / evidence_rel
            / "acceptance-run/mutation-proof/inputs/scripts/check_deliberate_break.py"
        )
        archived.write_bytes(archived.read_bytes() + b"\n# corrupted archived copy\n")
        message = "acceptance-run archived input copy drifted: scripts/check_deliberate_break.py"
    elif defect == "recorded-bindings":
        bindings_path = tmp_path / evidence_rel / "matched-comparison/input-bindings.json"
        payload = json.loads(bindings_path.read_text(encoding="utf-8"))
        payload["scripts/check_deliberate_break.py"]["sha256"] = "0" * 64
        bindings_path.write_text(json.dumps(payload), encoding="utf-8")
        message = "matched input-bindings.json drifted from summary"
    else:
        note = tmp_path / module["DOC"]
        note.write_text(note.read_text(encoding="utf-8") + "Stale note.\n", encoding="utf-8")
        message = "current-acceptance.md does not match the verified report"
    with pytest.raises(ValueError, match=message):
        module["validate"](tmp_path)
