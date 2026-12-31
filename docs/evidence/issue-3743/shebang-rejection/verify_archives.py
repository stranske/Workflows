"""Open every delivered shebang-rejection archive and verify its recorded hashes.

Each archive and receipt directory is verified strictly against its own recorded
manifest, summary, and archived copies rather than comparing against files in
the current working tree. The generated note records the verified archives,
stored interpreter paths, and measured validation file counts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import runpy
import tarfile
from collections import Counter
from pathlib import Path

EVIDENCE = Path("docs/evidence/issue-3743/shebang-rejection")
DOC = EVIDENCE / "current-acceptance.md"
HISTORICAL = (
    EVIDENCE / "summary.json",
    EVIDENCE / "path-lookup/summary.json",
    EVIDENCE / "replay-validation/summary.json",
)
CURRENT = (
    EVIDENCE / "matched-comparison/summary.json",
    EVIDENCE / "raw-comparison-validation/summary.json",
)
COUNT_LABELS = (
    ("black_files", "Black files left unchanged"),
    ("ruff_files", "Focused Ruff paths"),
    ("workflows_directory_yml", "Workflow directory YAML files"),
    ("template_directory_yml", "Template workflow YAML files"),
    ("manifest_workflow_targets", "Manifest workflow targets"),
    ("strict_validation_inputs", "Strict validation input files"),
)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def verify_archive(root: Path, summary_rel: Path, kind: str) -> dict:
    """Require unique regular-file members and check every manifest hash and length."""
    summary_path = root / summary_rel
    summary = read_json(summary_path)
    meta = summary["archive"]
    archive = summary_path.parent / meta["path"]
    payload = archive.read_bytes()
    mismatches: list[str] = []
    with tarfile.open(archive, "r:gz") as tar:
        members = tar.getmembers()
        counts = Counter(member.name for member in members)
        mismatches.extend(f"{name}:duplicate" for name, count in counts.items() if count != 1)
        manifest_member = tar.getmember("manifest.json")
        if not manifest_member.isfile():
            raise ValueError(f"{archive} manifest.json is not a regular file")
        extracted = tar.extractfile(manifest_member)
        if extracted is None:
            raise ValueError(f"{archive} has no manifest.json")
        manifest_bytes = extracted.read()
        manifest = json.loads(manifest_bytes)
        names = {member.name for member in members if member.isfile()}
        for member in members:
            if not member.isfile():
                mismatches.append(f"{member.name}:not-regular-file")
                continue
            if member.name == "manifest.json":
                continue
            body_file = tar.extractfile(member)
            if body_file is None:
                mismatches.append(member.name)
                continue
            body = body_file.read()
            spec = manifest.get(member.name)
            if spec is None:
                mismatches.append(f"{member.name}:unmanifested")
                continue
            if digest(body) != spec["sha256"] or len(body) != spec["bytes"]:
                mismatches.append(member.name)
            if kind == "current" and body != (summary_path.parent / member.name).read_bytes():
                mismatches.append(f"{member.name}:loose")
    checked = {
        "summary": summary_rel.as_posix(),
        "kind": kind,
        "archive": archive.relative_to(root).as_posix(),
        "members": len(manifest),
        "sha256_matches_summary": digest(payload) == meta["sha256"],
        "bytes_match_summary": len(payload) == meta["bytes"],
        "manifest_sha256_matches_summary": digest(manifest_bytes) == meta["manifest_sha256"],
        "member_count_matches_summary": len(manifest) == meta["verified_manifest_members"],
        "manifest_covers_archive_files": names - {"manifest.json"} == set(manifest),
        "member_mismatches": mismatches,
    }
    flags = (
        "sha256_matches_summary",
        "bytes_match_summary",
        "manifest_sha256_matches_summary",
        "member_count_matches_summary",
        "manifest_covers_archive_files",
    )
    checked["verified"] = all(checked[flag] for flag in flags) and not mismatches
    return checked


def _problem(problems: list[str], condition: bool, message: str) -> None:
    if not condition:
        problems.append(message)


def verify_comparison(root: Path, summary: dict) -> dict:
    """Recompute counts and outcomes; archive integrity cannot certify summary claims."""
    compare = runpy.run_path(str(root / EVIDENCE / "compare_matched.py"))
    directory = root / EVIDENCE / "matched-comparison"
    computed = compare["build_comparison"](
        compare["junit_nodes"](directory / "baseline.xml"),
        compare["junit_nodes"](directory / "candidate.xml"),
        read_json(directory / "baseline.json"),
        read_json(directory / "candidate.json"),
        compare["expected_added_nodes"](root),
    )
    if summary["comparison"] != computed:
        raise ValueError("summary comparison drifted from raw inputs")
    if read_json(directory / "comparison.json") != computed:
        raise ValueError("stored comparison drifted from raw inputs")
    problems = compare["contract_errors"](computed)
    if problems:
        raise ValueError("; ".join(problems))
    return computed


SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _valid_binding_spec(spec: object) -> bool:
    return (
        isinstance(spec, dict)
        and isinstance(spec.get("sha256"), str)
        and bool(SHA256_RE.fullmatch(spec["sha256"]))
        and type(spec.get("bytes")) is int
        and spec["bytes"] > 0
    )


def _historical_archive_rows(root: Path) -> list[dict]:
    """Check each historical summary's input_sha256 against its archive-internal copy."""
    rows: list[dict] = []
    for summary_rel in HISTORICAL:
        summary_path = root / summary_rel
        summary = read_json(summary_path)
        archive = summary_path.parent / summary["archive"]["path"]
        with tarfile.open(archive, "r:gz") as handle:
            names = set(handle.getnames())
            for path, expected in summary["input_sha256"].items():
                member_name = f"current-inputs/{path}"
                if member_name not in names:
                    archived_sha = None
                else:
                    extracted = handle.extractfile(member_name)
                    archived_sha = digest(extracted.read()) if extracted is not None else None
                rows.append(
                    {
                        "summary": summary_rel.as_posix(),
                        "path": path,
                        "expected": expected,
                        "archive_copy_sha256": archived_sha,
                        "archive_copy_matches_summary": (
                            archived_sha is not None and archived_sha == expected
                        ),
                    }
                )
    return rows


def _recorded_bindings(root: Path, problems: list[str]) -> None:
    matched_summary = read_json(root / CURRENT[0])
    bindings = matched_summary["input_sha256"]
    stored = read_json(root / EVIDENCE / "matched-comparison/input-bindings.json")
    _problem(problems, stored == bindings, "matched input-bindings.json drifted from summary")
    for relative, spec in bindings.items():
        _problem(
            problems,
            _valid_binding_spec(spec),
            f"invalid recorded binding in matched-comparison: {relative}",
        )
    acceptance_summary = read_json(root / EVIDENCE / "acceptance-run/summary.json")
    proof_inputs = root / EVIDENCE / "acceptance-run/mutation-proof/inputs"
    for relative, expected in acceptance_summary["production_sha256"].items():
        _problem(
            problems,
            acceptance_summary["historical_sha256"].get(relative) == expected,
            f"acceptance-run summary binding mismatch: {relative}",
        )
        archived_input = proof_inputs / relative
        _problem(
            problems,
            archived_input.is_file() and digest(archived_input.read_bytes()) == expected,
            f"acceptance-run archived input copy drifted: {relative}",
        )
    validation = runpy.run_path(str(root / EVIDENCE / "capture_validation_run.py"))
    validation_summary = read_json(root / EVIDENCE / "validation-run/summary.json")
    stored_helpers = validation_summary["production_helpers"]
    _problem(
        problems,
        stored_helpers.get("equal_each_other") is True,
        "validation-run production helpers unequal",
    )
    for helper in validation["HELPERS"]:
        recorded = validation_summary["historical_sha256"].get(helper, {})
        _problem(
            problems,
            recorded.get("sha256") == stored_helpers.get("sha256")
            and recorded.get("bytes") == stored_helpers.get("bytes"),
            f"validation-run recorded helper mismatch: {helper}",
        )
    try:
        validation["validate_measured_file_counts"](
            validation_summary,
            read_json(root / EVIDENCE / "validation-run/black.json"),
            read_json(root / EVIDENCE / "validation-run/ruff.json"),
        )
    except AssertionError as exc:
        problems.append(f"validation-run measured counts: {exc}")
    for summary_rel in CURRENT[1:]:
        summary_path = root / summary_rel
        summary_bindings = read_json(summary_path)["input_sha256"]
        retained_bindings = read_json(summary_path.with_name("input-bindings.json"))
        _problem(
            problems,
            retained_bindings == summary_bindings,
            f"{summary_rel.parent.name} input-bindings.json drifted from summary",
        )
        for relative, spec in summary_bindings.items():
            _problem(
                problems,
                _valid_binding_spec(spec),
                f"invalid recorded binding in {summary_rel.parent.name}: {relative}",
            )


def collect(root: Path) -> dict:
    """Verify archives and recorded bindings. The returned report is safe to render."""
    problems: list[str] = []
    archives = [verify_archive(root, path, "historical") for path in HISTORICAL]
    archives.extend(verify_archive(root, path, "current") for path in CURRENT)
    for archive in archives:
        _problem(problems, archive["verified"], f"archive verification failed: {archive}")
    _recorded_bindings(root, problems)
    rows = _historical_archive_rows(root)
    copies_ok = all(row["archive_copy_matches_summary"] is True for row in rows)
    _problem(problems, copies_ok, "historical archive input copy does not match its summary")
    validation_summary = read_json(root / EVIDENCE / "validation-run/summary.json")
    acceptance_summary = read_json(root / EVIDENCE / "acceptance-run/summary.json")
    matched_summary = read_json(root / CURRENT[0])
    comparison = verify_comparison(root, matched_summary)
    interpreters = validation_summary["interpreters"]
    return {
        "problems": problems,
        "archives": archives,
        "historical_archive_input_rows": len(rows),
        "interpreters": {
            "acceptance_run": acceptance_summary["receipt_interpreter"],
            "matched_comparison": matched_summary["interpreter"]["path"],
            "validation_python": interpreters["python"]["path"],
            "validation_black": interpreters["black"]["path"],
            "validation_ruff": interpreters["ruff"]["path"],
        },
        "measured_file_counts": validation_summary["measured_file_counts"],
        "matched_comparison": {
            "added": len(comparison["added_nodes"]),
            "removed": len(comparison["removed_nodes"]),
            "changed": len(comparison["changed_old_outcomes"]),
            "universes_identical": comparison["universes_identical"],
            "exclusions": comparison["exclusions"],
            "line_regressions": len(comparison["covered_line_regressions"]),
            "branch_regressions": len(comparison["covered_branch_regressions"]),
        },
    }


def render(report: dict) -> str:
    """Describe historical receipts separately from the recorded acceptance runs."""
    interpreters = report["interpreters"]
    comparison = report["matched_comparison"]
    lines = [
        "# Current shebang-rejection acceptance",
        "",
        "Historical receipts are `README.md`, `summary.json`, `proof.tar.gz`, "
        "`path-lookup/`, and `replay-validation/`.",
        "Their input hashes describe earlier bytes and are not current acceptance.",
        "Historical summary archive-internal input rows verified: "
        f"{report['historical_archive_input_rows']}.",
        "Archive-internal copies in those historical receipts match their own summaries.",
        "",
        "Current acceptance is `acceptance-run/`, `validation-run/`, and `matched-comparison/`.",
        "`raw-comparison-validation/` records the verifier and its regression tests; "
        "its literal command attempts returned 127 because the required interpreter is absent.",
        "Each record describes the input versions named in its own summary and manifest.",
        "`main-acceptance-map.json` remains the pre-change inspection record.",
        "",
        "## Actual interpreter paths",
        "",
        f"- Acceptance-run receipt interpreter: `{interpreters['acceptance_run']}`",
        f"- Matched-comparison interpreter: `{interpreters['matched_comparison']}`",
        f"- Validation Python: `{interpreters['validation_python']}`",
        f"- Validation Black: `{interpreters['validation_black']}`",
        f"- Validation Ruff: `{interpreters['validation_ruff']}`",
        "",
        "## Measured validation file counts",
        "",
    ]
    for key, label in COUNT_LABELS:
        lines.append(f"- {label}: {report['measured_file_counts'][key]}")
    lines.extend(["", "## Delivered archives", ""])
    for archive in report["archives"]:
        lines.append(
            f"- {archive['kind']} `{archive['archive']}`: "
            f"{archive['members']} members, verified {archive['verified']}"
        )
    lines.extend(
        [
            "",
            "## Matched comparison",
            "",
            f"Added passing nodes: {comparison['added']}. "
            f"Removed nodes: {comparison['removed']}. "
            f"Changed old outcomes: {comparison['changed']}. "
            f"Universes identical: {comparison['universes_identical']}. "
            f"Exclusions: {comparison['exclusions']}. "
            f"Covered-line regressions: {comparison['line_regressions']}. "
            f"Covered-branch regressions: {comparison['branch_regressions']}.",
            "",
        ]
    )
    return "\n".join(lines)


def validate(root: Path) -> dict:
    """Recompute archive verification and require the acceptance note to match."""
    report = collect(root)
    if report["problems"]:
        raise ValueError("; ".join(report["problems"]))
    note = root / DOC
    if note.read_text(encoding="utf-8") != render(report):
        raise ValueError("current-acceptance.md does not match the verified report")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify the shebang-rejection archives and note.")
    parser.add_argument(
        "--write-note",
        action="store_true",
        help="Regenerate the note after verifying the archives.",
    )
    args = parser.parse_args()
    root = repo_root()
    try:
        if args.write_note:
            report = collect(root)
            if report["problems"]:
                raise ValueError("; ".join(report["problems"]))
            (root / DOC).write_text(render(report), encoding="utf-8")
        else:
            report = validate(root)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    print(
        json.dumps(
            {
                "archives": len(report["archives"]),
                "historical_archive_input_rows": report["historical_archive_input_rows"],
                "added_nodes": report["matched_comparison"]["added"],
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
