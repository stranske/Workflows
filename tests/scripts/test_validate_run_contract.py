"""Focused unit tests for scripts/validate_run_contract.py (issue #2630).

Covers opt-in skip, consumer ingest validation, producer/bridge required sections,
unsafe raw payload path reporting, and manifest artifact cross-checks. Uses temp
registries and inline envelopes only — no network or schema edits.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml
from scripts import validate_run_contract as vrc
from scripts.sync_manifest_compiler import compile_manifest

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DIR = ROOT / "docs" / "contracts" / "schemas"
FIXTURES = ROOT / "tests" / "fixtures" / "backplane"


def _minimal_run_envelope(**overrides: object) -> dict:
    envelope = {
        "schema_version": "run-contract/v1",
        "repo": "stranske/Test-Producer",
        "tool": "test-tool",
        "run_id": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "status": "success",
        "github_issue": "stranske/Workflows#2630",
        "actor": {"kind": "ci", "id": "test", "intent": "unit test"},
        "inputs": {"validated": True},
        "outputs": {
            "manifest_ref": "artifact:manifest.json",
            "summary": {},
            "artifact_ids": [],
        },
        "provenance": {"tool_version": "0.1.0"},
        "cost": {"usd": 0.01, "input_tokens": 1, "output_tokens": 1},
        "latency": {"wall_ms": 10.0},
        "warnings": [],
        "data_quality": {"overall_status": "ok"},
        "evidence_refs": [],
        "identity_refs": ["manager:test"],
    }
    envelope.update(overrides)
    return envelope


def test_document_page_checks_reject_conflicts_and_noncanonical_dates() -> None:
    report = vrc.Report(repo="owner/repo")
    vrc._check_document_page(
        {
            "document_ref": {
                "sha256": "abc",
                "supersedes": "abc",
                "page": 1,
                "doc_key": "document/2026-2-03",
            },
            "locator": {"page": 2},
        },
        report,
    )

    assert not report.conformant
    assert [violation.path for violation in report.violations] == [
        "document_ref/supersedes",
        "document_ref/page",
        "document_ref/doc_key",
    ]


def _participant(
    repo: str,
    *,
    role: str = "producer",
    status: str = "emitting",
    required_sections: list[str] | None = None,
    ingests: list[str] | None = None,
) -> dict:
    entry: dict = {
        "repo": repo,
        "role": role,
        "status": status,
        "contract_version": "run-contract/v1",
    }
    if required_sections is not None:
        entry["required_sections"] = required_sections
    if ingests is not None:
        entry["ingests"] = ingests
    return entry


def _registry(*participants: dict) -> dict:
    return {"participants": list(participants)}


def _validate(
    envelope: dict,
    *,
    repo: str,
    registry: dict,
    manifest: dict | None = None,
    run_json: Path | None = None,
):
    return vrc.validate_envelope(
        envelope=envelope,
        schema_dir=SCHEMA_DIR,
        registry=registry,
        repo=repo,
        manifest=manifest,
        run_json=run_json,
    )


@pytest.mark.parametrize(
    "context,expected_path,expected_message",
    [
        ("no-manifest", "manifest", "emitted_evidence_policy requires an artifact manifest object"),
        ("no-run", "run_json", "emitted_evidence_policy requires run_json artifact context"),
        ("missing-parent", "run_json", "run_json parent is not an existing artifact directory"),
        (
            "bad-artifacts",
            "manifest.artifacts",
            "manifest artifacts must be a list for evidence closure",
        ),
    ],
)
def test_evidence_closure_requires_complete_artifact_context(
    tmp_path: Path, context: str, expected_path: str, expected_message: str
) -> None:
    manifest = (
        None
        if context == "no-manifest"
        else {"artifacts": {"bad": True} if context == "bad-artifacts" else []}
    )
    run_json = None if context == "no-run" else tmp_path / "run.json"
    if context == "missing-parent":
        run_json = tmp_path / "absent" / "run.json"
    report = vrc.Report(repo="closure")

    vrc._validate_manifest_evidence_closure(
        envelope={}, manifest=manifest, run_json=run_json, schema_dir=SCHEMA_DIR, report=report
    )

    assert not report.conformant
    assert [(v.path, v.message) for v in report.violations] == [(expected_path, expected_message)]


@pytest.mark.parametrize("kind", ["file-link", "directory-link", "directory"])
def test_evidence_paths_reject_symlink_components_and_directories(
    tmp_path: Path, kind: str
) -> None:
    folder = tmp_path / "artifacts"
    folder.mkdir()
    (folder / "evidence.json").write_text("{}", encoding="utf-8")
    if kind == "file-link":
        (tmp_path / "link.json").symlink_to(folder / "evidence.json")
        path = "link.json"
    elif kind == "directory-link":
        (tmp_path / "link").symlink_to(folder, target_is_directory=True)
        path = "link/evidence.json"
    else:
        path = "artifacts"
    report = vrc.Report(repo="closure")

    assert vrc._safe_evidence_path(tmp_path, {"path": path}, report, 3) is None
    assert not report.conformant
    assert report.violations == [
        vrc.Violation(
            path="manifest.artifacts[3].path",
            message=(
                "evidence artifact must be an existing regular file"
                if kind == "directory"
                else "evidence artifact path must not traverse a symlink"
            ),
        )
    ]


@pytest.mark.parametrize("failure", ["hash", "json", "utf8"])
def test_evidence_closure_reports_unreadable_artifact_bytes(
    tmp_path: Path, monkeypatch, failure: str
) -> None:
    path = tmp_path / "evidence-test.json"
    path.write_bytes(b"\xff" if failure == "utf8" else b"{")
    manifest = {
        "artifacts": [
            {
                "name": path.name,
                "path": path.name,
                "kind": "evidence",
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        ]
    }
    if failure == "hash":

        def cannot_hash(_path):
            raise OSError("artifact removed during hashing")

        monkeypatch.setattr(vrc, "_sha256_file", cannot_hash)
    report = vrc.Report(repo="closure")

    vrc._validate_manifest_evidence_closure(
        envelope={"evidence_refs": []},
        manifest=manifest,
        run_json=tmp_path / "run.json",
        schema_dir=SCHEMA_DIR,
        report=report,
    )

    assert not report.conformant
    assert len(report.violations) == 1
    assert report.violations[0].path == str(path)
    assert report.violations[0].message.startswith(
        "cannot hash evidence artifact:" if failure == "hash" else "cannot load evidence artifact:"
    )


@pytest.mark.parametrize("refs", [None, "evidence:a", [7]])
def test_evidence_closure_rejects_malformed_reference_lists(tmp_path: Path, refs) -> None:
    report = vrc.Report(repo="closure")

    vrc._validate_manifest_evidence_closure(
        envelope={"evidence_refs": refs},
        manifest={"artifacts": []},
        run_json=tmp_path / "run.json",
        schema_dir=SCHEMA_DIR,
        report=report,
    )

    assert not report.conformant
    assert report.violations == [
        vrc.Violation(
            path="evidence_refs",
            message="evidence_refs must be a list of strings for evidence closure",
        )
    ]


@pytest.mark.parametrize("valid", [True, False])
def test_evidence_cli_writes_report_and_appends_actual_conformance_in_warn_only_mode(
    tmp_path: Path, capsys, valid: bool
) -> None:
    evidence = tmp_path / "evidence.json"
    evidence.write_bytes(
        (FIXTURES / "valid_native_document_evidence.json").read_bytes() if valid else b"{"
    )
    report_path = tmp_path / "report.json"
    output = tmp_path / "github-output"
    output.write_text("existing=value\n", encoding="utf-8")

    assert (
        vrc.main(
            [
                "--evidence-objects",
                str(evidence),
                "--schema-dir",
                str(SCHEMA_DIR),
                "--report-json",
                str(report_path),
                "--github-output",
                str(output),
                "--warn-only",
            ]
        )
        == 0
    )

    report = json.loads(report_path.read_text())
    assert report["repo"] == "evidence-object/v1"
    assert report["conformant"] is valid
    assert report["skipped"] is False
    assert bool(report["violations"]) is not valid
    assert output.read_text() == f"existing=value\nconformant={str(valid).lower()}\n"
    captured = capsys.readouterr()
    if valid:
        assert captured.out == "evidence-object/v1: 1 file(s) conform to schema\n"
        assert captured.err == ""
    else:
        assert captured.out == ""
        assert "cannot load evidence object" in captured.err


@pytest.mark.parametrize("invalid_evidence", [False, True])
def test_consumer_tracked_variable_resolves_embedded_evidence_offline(
    invalid_evidence: bool, monkeypatch
) -> None:
    def reject_remote_schema(*args, **kwargs):
        raise AssertionError("Schema validation must use bundled evidence schema")

    monkeypatch.setattr("urllib.request.urlopen", reject_remote_schema)
    envelope = json.loads((FIXTURES / "valid_tracked_variable.json").read_text())
    if invalid_evidence:
        envelope["evidence"].pop("method")
    repo = "stranske/Tracked-Consumer"
    report = _validate(
        envelope,
        repo=repo,
        registry=_registry(_participant(repo, role="consumer", ingests=["tracked-variable/v1"])),
    )
    assert report.conformant is not invalid_evidence
    assert not report.skipped
    if invalid_evidence:
        assert any("method" in v.message for v in report.violations)


@pytest.mark.parametrize("path", ["", "..", "/absolute.json", "folder\\evidence.json"])
def test_manifest_evidence_paths_reject_nonportable_or_escaping_locations(
    tmp_path: Path, path: str
) -> None:
    report = vrc.Report(repo="test")

    resolved = vrc._safe_evidence_path(tmp_path, {"path": path}, report, 2)

    assert resolved is None
    assert report.violations[0].path == "manifest.artifacts[2].path"
    expected = (
        "evidence artifact path must be a non-empty relative POSIX path"
        if path in {"", "folder\\evidence.json"}
        else "evidence artifact path must not be absolute or traverse parents"
    )
    assert report.violations[0].message == expected


@pytest.mark.parametrize(
    "status",
    [None, "none", "candidate"],
)
def test_opt_in_skip_for_non_emitting_registry_status(status: str | None) -> None:
    repo = "stranske/Skip-Me"
    entry = _participant(repo, status=status or "none")
    if status is None:
        entry.pop("status")
    report = _validate(_minimal_run_envelope(), repo=repo, registry=_registry(entry))
    assert report.skipped
    assert report.conformant
    assert not report.violations


def test_opt_in_skip_for_absent_registry_entry() -> None:
    report = _validate(
        _minimal_run_envelope(),
        repo="stranske/not-in-registry",
        registry=_registry(),
    )
    assert report.skipped
    assert report.conformant


def test_cli_missing_envelope_skips_for_candidate_and_absent(tmp_path: Path) -> None:
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(
        json.dumps(_registry(_participant("stranske/Candidate", status="candidate"))),
        encoding="utf-8",
    )
    missing = tmp_path / "missing" / "run.json"
    for repo in ("stranske/Candidate", "stranske/absent"):
        rc = vrc.main(
            [
                str(missing),
                "--registry",
                str(registry_path),
                "--schema-dir",
                str(SCHEMA_DIR),
                "--repo",
                repo,
            ]
        )
        assert rc == 0, repo


def test_consumer_validates_ingested_schema_without_run_envelope() -> None:
    repo = "stranske/Evidence-Consumer"
    evidence = {
        "schema_version": "evidence-object/v1",
        "evidence_id": "ev-2630",
        "fact_ref": "metric.alpha",
        "source_id": "source-1",
        "method": "computed",
        "excerpt": "Computed from source-1.",
    }
    registry = _registry(
        _participant(
            repo,
            role="consumer",
            status="conformant",
            ingests=["evidence-object/v1"],
        )
    )

    report = _validate(evidence, repo=repo, registry=registry)

    assert report.conformant
    assert report.role == "consumer"
    assert not report.skipped
    assert "schema_version" not in {v.path for v in report.violations}


def test_consumer_without_declared_ingests_fails() -> None:
    repo = "stranske/Bare-Consumer"
    registry = _registry(_participant(repo, role="consumer", status="conformant"))

    report = _validate({"any": "payload"}, repo=repo, registry=registry)

    assert not report.conformant
    assert any(v.path == "ingests" for v in report.violations)


@pytest.mark.parametrize("role", ["producer", "bridge"])
def test_required_section_absent_fails_for_emitting_roles(role: str) -> None:
    repo = f"stranske/{role.title()}-Required"
    envelope = _minimal_run_envelope(repo=repo)
    envelope.pop("cost")
    registry = _registry(
        _participant(
            repo,
            role=role,
            status="emitting",
            required_sections=["cost", "latency"],
        )
    )

    report = _validate(envelope, repo=repo, registry=registry)

    assert not report.conformant
    assert report.role == role
    assert any(v.path == "cost" and "key absent" in v.message for v in report.violations)


def test_required_section_present_but_empty_fails_for_cost() -> None:
    repo = "stranske/Empty-Cost"
    envelope = _minimal_run_envelope(repo=repo, cost={})
    registry = _registry(
        _participant(
            repo,
            status="emitting",
            required_sections=["cost"],
        )
    )

    report = _validate(envelope, repo=repo, registry=registry)

    assert not report.conformant
    assert any(v.path == "cost" and "populated" in v.message for v in report.violations)


def test_required_empty_ok_sections_do_not_fail() -> None:
    repo = "stranske/Empty-Ok-Sections"
    envelope = _minimal_run_envelope(
        repo=repo,
        warnings=[],
        evidence_refs=[],
        identity_refs=[],
    )
    registry = _registry(
        _participant(
            repo,
            status="emitting",
            required_sections=["warnings", "evidence_refs", "identity_refs"],
        )
    )

    report = _validate(envelope, repo=repo, registry=registry)

    assert report.conformant


def test_unsafe_raw_payload_reports_nested_path() -> None:
    repo = "stranske/Unsafe-Nested"
    envelope = _minimal_run_envelope(
        repo=repo,
        outputs={
            "manifest_ref": "artifact:manifest.json",
            "summary": {"rows": [{"id": 1}]},
            "artifact_ids": [],
        },
    )
    registry = _registry(_participant(repo, status="emitting"))

    report = _validate(envelope, repo=repo, registry=registry)

    assert not report.conformant
    unsafe = [v for v in report.violations if "unsafe raw payload" in v.message]
    assert any(v.path == "outputs.summary.rows" for v in unsafe)
    assert all("id" not in v.message for v in unsafe)


def test_unsafe_raw_payload_reports_list_index_path() -> None:
    repo = "stranske/Unsafe-List"
    envelope = _minimal_run_envelope(
        repo=repo,
        inputs={"refs": [{"prompt": "secret"}]},
    )
    registry = _registry(_participant(repo, status="emitting"))

    report = _validate(envelope, repo=repo, registry=registry)

    assert not report.conformant
    unsafe = [v for v in report.violations if "unsafe raw payload" in v.message]
    assert any(
        v.path == "inputs.refs[0].prompt" and "unsafe raw payload field 'prompt'" in v.message
        for v in unsafe
    )
    assert all("secret" not in v.message for v in unsafe)


def test_unsafe_raw_payload_allows_empty_sentinel_values() -> None:
    repo = "stranske/Unsafe-Empty-Ok"
    envelope = _minimal_run_envelope(
        repo=repo,
        inputs={
            "prompt": "",
            "raw_output": None,
            "rows": [],
            "document_text": {},
        },
    )
    registry = _registry(_participant(repo, status="emitting"))

    report = _validate(envelope, repo=repo, registry=registry)

    unsafe = [v for v in report.violations if "unsafe raw payload" in v.message]
    assert unsafe == []


def test_manifest_cross_check_passes_when_artifact_refs_match() -> None:
    repo = "stranske/Manifest-Ok"
    artifact_id = "report-xlsx"
    envelope = _minimal_run_envelope(
        repo=repo,
        outputs={
            "manifest_ref": "artifact:manifest.json",
            "summary": {},
            "artifact_ids": [artifact_id],
        },
    )
    manifest = {
        "schema_version": "artifact-manifest/v1",
        "run_id": envelope["run_id"],
        "tool": envelope["tool"],
        "artifacts": [
            {
                "artifact_id": artifact_id,
                "name": "report.xlsx",
                "path": "report.xlsx",
                "sha256": "b" * 64,
            }
        ],
    }
    registry = _registry(_participant(repo, status="emitting"))

    report = _validate(envelope, repo=repo, registry=registry, manifest=manifest)

    assert report.conformant
    assert not any("manifest" in v.message.lower() for v in report.violations)


def test_manifest_cross_check_fails_when_artifact_id_missing() -> None:
    repo = "stranske/Manifest-Missing-Id"
    envelope = _minimal_run_envelope(
        repo=repo,
        outputs={
            "manifest_ref": "artifact:manifest.json",
            "summary": {},
            "artifact_ids": ["missing-artifact"],
        },
    )
    manifest = {
        "schema_version": "artifact-manifest/v1",
        "run_id": envelope["run_id"],
        "tool": envelope["tool"],
        "artifacts": [
            {
                "artifact_id": "other-artifact",
                "name": "other.bin",
                "path": "other.bin",
                "sha256": "c" * 64,
            }
        ],
    }
    registry = _registry(_participant(repo, status="emitting"))

    report = _validate(envelope, repo=repo, registry=registry, manifest=manifest)

    assert not report.conformant
    assert any(
        v.path == "outputs.artifact_ids"
        and "artifact_id 'missing-artifact' not in manifest" in v.message
        for v in report.violations
    )


def test_manifest_cross_check_fails_when_sha256_missing() -> None:
    repo = "stranske/Manifest-No-Hash"
    artifact_id = "report-xlsx"
    envelope = _minimal_run_envelope(
        repo=repo,
        outputs={
            "manifest_ref": "artifact:manifest.json",
            "summary": {},
            "artifact_ids": [artifact_id],
        },
    )
    manifest = {
        "schema_version": "artifact-manifest/v1",
        "run_id": envelope["run_id"],
        "tool": envelope["tool"],
        "artifacts": [
            {
                "artifact_id": artifact_id,
                "name": "report.xlsx",
                "path": "report.xlsx",
            }
        ],
    }
    registry = _registry(_participant(repo, status="emitting"))

    report = _validate(envelope, repo=repo, registry=registry, manifest=manifest)

    assert not report.conformant
    assert any(
        v.path == "manifest.artifacts"
        and f"manifest artifact '{artifact_id}' missing sha256" in v.message
        for v in report.violations
    )


def test_fixture_valid_run_passes_with_matching_manifest() -> None:
    envelope = json.loads((FIXTURES / "valid_run.json").read_text())
    manifest = json.loads((FIXTURES / "valid_manifest.json").read_text())
    registry = json.loads((ROOT / "config" / "backplane_participants.json").read_text())

    report = _validate(
        envelope,
        repo="stranske/Pension-Data",
        registry=registry,
        manifest=manifest,
    )

    assert report.conformant
    assert not report.skipped


def _write_evidence_closure_run(
    tmp_path: Path,
    *,
    evidence: list[tuple[str, dict]],
    refs: list[str] | None = None,
    mutate_manifest: Callable[[dict], None] | None = None,
) -> tuple[dict, dict, Path]:
    """Create an on-disk producer run whose evidence paths are manifest-relative."""
    repo = "stranske/Evidence-Closure"
    envelope = _minimal_run_envelope(
        repo=repo,
        evidence_refs=refs if refs is not None else [item[1]["evidence_id"] for item in evidence],
    )
    artifacts = []
    for artifact_id, document in evidence:
        filename = f"{artifact_id}.json"
        path = tmp_path / filename
        path.write_text(json.dumps(document), encoding="utf-8")
        artifacts.append(
            {
                "artifact_id": artifact_id,
                "name": filename,
                "kind": "evidence",
                "path": filename,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    manifest = {
        "schema_version": "artifact-manifest/v1",
        "run_id": envelope["run_id"],
        "tool": envelope["tool"],
        "artifacts": artifacts,
    }
    if mutate_manifest:
        mutate_manifest(manifest)
    run_json = tmp_path / "run.json"
    run_json.write_text(json.dumps(envelope), encoding="utf-8")
    return envelope, manifest, run_json


def _evidence(evidence_id: str = "ev-closure") -> dict:
    return {
        "schema_version": "evidence-object/v1",
        "evidence_id": evidence_id,
        "fact_ref": "metric.alpha",
        "source_id": "source-1",
        "method": "computed",
        "excerpt": "Computed from source-1.",
    }


def _closure_registry(repo: str, *, enabled: bool = True, role: str = "producer") -> dict:
    entry = _participant(repo, status="emitting", role=role)
    if enabled:
        entry["emitted_evidence_policy"] = "manifest-evidence-closure/v1"
    return _registry(entry)


@pytest.mark.parametrize("role", ["producer", "bridge"])
def test_manifest_evidence_closure_accepts_hashed_evidence_files(tmp_path: Path, role: str) -> None:
    envelope, manifest, run_json = _write_evidence_closure_run(
        tmp_path, evidence=[("evidence-1", _evidence())]
    )
    report = _validate(
        envelope,
        repo=envelope["repo"],
        registry=_closure_registry(envelope["repo"], role=role),
        manifest=manifest,
        run_json=run_json,
    )
    assert report.conformant, [violation.message for violation in report.violations]


def test_manifest_evidence_closure_ignores_non_object_explainability_artifact(
    tmp_path: Path,
) -> None:
    """Inv-Man labels its explainability summary as evidence, not evidence-object/v1."""
    envelope, manifest, run_json = _write_evidence_closure_run(
        tmp_path, evidence=[("evidence-1", _evidence())]
    )
    explanation = tmp_path / "explainability.json"
    explanation.write_text(json.dumps({"summary": "not an evidence object"}), encoding="utf-8")
    manifest["artifacts"].append(
        {
            "artifact_id": "explainability.json",
            "name": explanation.name,
            "kind": "evidence",
            "path": explanation.name,
            "sha256": hashlib.sha256(explanation.read_bytes()).hexdigest(),
        }
    )

    report = _validate(
        envelope,
        repo=envelope["repo"],
        registry=_closure_registry(envelope["repo"]),
        manifest=manifest,
        run_json=run_json,
    )
    assert report.conformant, [violation.message for violation in report.violations]


def test_manifest_evidence_closure_rejects_schema_break_even_with_updated_hash(
    tmp_path: Path,
) -> None:
    bad_evidence = _evidence()
    bad_evidence["method"] = "corrupt-but-rehashed"
    envelope, manifest, run_json = _write_evidence_closure_run(
        tmp_path, evidence=[("evidence-1", bad_evidence)]
    )
    report = _validate(
        envelope,
        repo=envelope["repo"],
        registry=_closure_registry(envelope["repo"]),
        manifest=manifest,
        run_json=run_json,
    )
    assert not report.conformant
    assert not any("SHA-256" in violation.message for violation in report.violations)
    assert any(
        "evidence schema validation failed (enum)" in violation.message
        for violation in report.violations
    )
    assert all("corrupt-but-rehashed" not in violation.message for violation in report.violations)


def test_manifest_evidence_schema_error_redacts_excerpt(tmp_path: Path) -> None:
    secret_excerpt = "PRIVATE-SOURCE-TEXT" + "x" * 2000
    bad_evidence = _evidence()
    bad_evidence["excerpt"] = secret_excerpt
    envelope, manifest, run_json = _write_evidence_closure_run(
        tmp_path, evidence=[("evidence-1", bad_evidence)]
    )
    report = _validate(
        envelope,
        repo=envelope["repo"],
        registry=_closure_registry(envelope["repo"]),
        manifest=manifest,
        run_json=run_json,
    )
    assert not report.conformant
    assert any(
        "evidence schema validation failed (maxLength)" in v.message for v in report.violations
    )
    assert all("PRIVATE-SOURCE-TEXT" not in v.message for v in report.violations)


def test_standalone_evidence_schema_error_redacts_excerpt(tmp_path: Path) -> None:
    secret_excerpt = "PRIVATE-STANDALONE-TEXT" + "x" * 2000
    evidence = _evidence()
    evidence["excerpt"] = secret_excerpt
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(evidence), encoding="utf-8")
    report = vrc.validate_evidence_objects(paths=[path], schema_dir=SCHEMA_DIR)
    assert not report.conformant
    assert any(
        "evidence schema validation failed (maxLength)" in v.message for v in report.violations
    )
    assert all("PRIVATE-STANDALONE-TEXT" not in v.message for v in report.violations)


@pytest.mark.parametrize(
    "case",
    [
        "dangling",
        "orphan",
        "duplicate",
        "hash",
        "traversal",
        "missing",
        "missing_manifest",
        "missing_file",
        "malformed",
        "malformed_entry",
    ],
)
def test_manifest_evidence_closure_rejects_broken_closure(tmp_path: Path, case: str) -> None:
    evidence = [("evidence-1", _evidence("ev-1"))]
    refs: list[str] | None = None
    mutate = None
    if case == "dangling":
        refs = ["ev-missing"]
    elif case == "orphan":
        refs = []
    elif case == "duplicate":
        evidence.append(("evidence-2", _evidence("ev-1")))
    elif case == "hash":

        def mutate(manifest: dict) -> None:
            manifest["artifacts"][0].update(sha256="0" * 64)

    elif case == "traversal":

        def mutate(manifest: dict) -> None:
            manifest["artifacts"][0].update(path="../escape.json")

    elif case == "missing_file":

        def mutate(manifest: dict) -> None:
            manifest["artifacts"][0].update(path="missing.json")

    elif case == "malformed":

        def mutate(manifest: dict) -> None:
            manifest["artifacts"][0].update(path=7)

    elif case == "malformed_entry":

        def mutate(manifest: dict) -> None:
            manifest["artifacts"].append(None)

    envelope, manifest, run_json = _write_evidence_closure_run(
        tmp_path, evidence=evidence, refs=refs, mutate_manifest=mutate
    )
    report = _validate(
        envelope,
        repo=envelope["repo"],
        registry=_closure_registry(envelope["repo"]),
        manifest=None if case == "missing_manifest" else manifest,
        run_json=None if case == "missing" else run_json,
    )
    assert not report.conformant, case
    expected = {
        "dangling": "has no emitted evidence artifact",
        "orphan": "is absent from evidence_refs",
        "duplicate": "duplicate evidence_id",
        "hash": "SHA-256 does not match",
        "traversal": "must not be absolute or traverse parents",
        "missing": "requires run_json artifact context",
        "missing_manifest": "requires an artifact manifest",
        "missing_file": "cannot resolve evidence artifact",
        "malformed": "must be a non-empty relative POSIX path",
        "malformed_entry": "manifest:",
    }[case]
    assert any(expected in violation.message for violation in report.violations)


def test_manifest_evidence_closure_is_disabled_without_exact_policy(tmp_path: Path) -> None:
    envelope, manifest, run_json = _write_evidence_closure_run(
        tmp_path,
        evidence=[("evidence-1", _evidence())],
        mutate_manifest=lambda manifest: manifest["artifacts"][0].update(path="missing.json"),
    )
    report = _validate(
        envelope,
        repo=envelope["repo"],
        registry=_closure_registry(envelope["repo"], enabled=False),
        manifest=manifest,
        run_json=run_json,
    )
    assert report.conformant


def test_required_format_checker_fails_closed_for_missing_and_ineffective_formats(
    monkeypatch,
) -> None:
    monkeypatch.delitem(vrc.FormatChecker.checkers, "uri", raising=False)
    with pytest.raises(RuntimeError, match="unavailable: uri"):
        vrc._required_format_checker("uri")

    monkeypatch.setattr(vrc.FormatChecker, "conforms", lambda *_args: True)
    with pytest.raises(RuntimeError, match="ineffective: date-time"):
        vrc._required_format_checker("date-time")


def test_standalone_validators_enforce_document_page_consistency(tmp_path: Path) -> None:
    evidence = _evidence("ev-page")
    evidence["document_ref"] = {"sha256": "same", "supersedes": "same", "doc_key": "a/2026-1-01"}
    evidence["locator"] = {"page": 2}
    evidence["document_ref"]["page"] = 1
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(evidence), encoding="utf-8")

    report = vrc.validate_evidence_objects(paths=[path], schema_dir=SCHEMA_DIR)

    assert not report.conformant
    assert {violation.path for violation in report.violations} >= {
        f"{path}:/document_ref/supersedes",
        f"{path}:/document_ref/page",
        f"{path}:/document_ref/doc_key",
    }


@pytest.mark.parametrize(
    ("mode", "fixture", "expected_repo"),
    [
        ("--tracked-variables", "valid_tracked_variable.json", "tracked-variable/v1"),
        ("--mirror-manifest", "valid_document_mirror.json", "document-mirror/v1"),
    ],
)
def test_standalone_cli_modes_write_success_reports(
    tmp_path: Path, mode: str, fixture: str, expected_repo: str
) -> None:
    report_path = tmp_path / "report.json"
    output_path = tmp_path / "github-output"

    assert (
        vrc.main(
            [
                mode,
                str(FIXTURES / fixture),
                "--schema-dir",
                str(SCHEMA_DIR),
                "--report-json",
                str(report_path),
                "--github-output",
                str(output_path),
            ]
        )
        == 0
    )
    assert json.loads(report_path.read_text())["repo"] == expected_repo
    assert output_path.read_text() == "conformant=true\n"


def test_consumer_convention_only_and_unknown_ingests_are_distinguished() -> None:
    repo = "stranske/Convention-Only"
    convention = _validate(
        {"anything": "allowed"},
        repo=repo,
        registry=_registry(
            _participant(repo, role="consumer", ingests=["identity-map-conventions"])
        ),
    )
    assert convention.conformant

    unknown = _validate(
        {"anything": "allowed"},
        repo=repo,
        registry=_registry(_participant(repo, role="consumer", ingests=["unknown/v1"])),
    )
    assert not unknown.conformant
    assert "unknown ingest schema token 'unknown/v1'" in unknown.violations[0].message


def test_missing_active_envelope_is_a_failure_and_cli_persists_result(tmp_path: Path) -> None:
    repo = "stranske/Active"
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(_registry(_participant(repo))), encoding="utf-8")
    report_path = tmp_path / "report.json"
    output_path = tmp_path / "github-output"

    assert (
        vrc.main(
            [
                str(tmp_path / "missing.json"),
                "--registry",
                str(registry_path),
                "--repo",
                repo,
                "--schema-dir",
                str(SCHEMA_DIR),
                "--report-json",
                str(report_path),
                "--github-output",
                str(output_path),
            ]
        )
        == 1
    )
    assert json.loads(report_path.read_text())["conformant"] is False
    assert output_path.read_text() == "conformant=false\n"


def test_unknown_evidence_policy_and_noncanonical_schema_version_fail() -> None:
    repo = "stranske/Bad-Policy"
    registry = _registry(_participant(repo))
    registry["participants"][0]["emitted_evidence_policy"] = "unknown/v1"
    report = _validate(
        _minimal_run_envelope(repo=repo, schema_version="wrong/v1"),
        repo=repo,
        registry=registry,
    )

    assert not report.conformant
    assert {violation.path for violation in report.violations} >= {
        "schema_version",
        "emitted_evidence_policy",
    }


def test_standalone_validators_report_unreadable_and_invalid_documents(tmp_path: Path) -> None:
    missing = tmp_path / "missing.json"
    tracked = vrc.validate_tracked_variables(paths=[missing], schema_dir=SCHEMA_DIR)
    mirror = vrc.validate_mirror_manifests(paths=[missing], schema_dir=SCHEMA_DIR)

    assert tracked.violations[0].path == str(missing)
    assert mirror.violations[0].path == str(missing)

    invalid_tracked = FIXTURES / "invalid_tracked_variable_missing_evidence.json"
    invalid_mirror = FIXTURES / "invalid_document_mirror_bad_urls.json"
    assert not vrc.validate_tracked_variables(
        paths=[invalid_tracked], schema_dir=SCHEMA_DIR
    ).conformant
    assert not vrc.validate_mirror_manifests(
        paths=[invalid_mirror], schema_dir=SCHEMA_DIR
    ).conformant


def test_self_smoke_exercises_bundled_schemas_and_fixtures(capsys) -> None:
    assert vrc._self_smoke(SCHEMA_DIR, ROOT / "config" / "backplane_participants.json") == 0
    output = capsys.readouterr().out
    assert "PASS schema loads + valid Draft202012: run-contract-v1.schema.json" in output
    assert "PASS fixture valid_run.json: expected conform" in output


IDENTITY_MAP_SCHEMA = "docs/contracts/schemas/identity-map-v1.schema.json"


def _minimal_identity_map_payload() -> dict:
    return {
        "schema_version": "identity-map/v1",
        "entity_type": "manager",
        "publisher": "stranske/Workflows",
        "published_at": "2024-06-30T12:00:00Z",
        "entries": [
            {
                "canonical_id": "manager:unresolved_test",
                "aliases": ["Test Manager"],
                "native_keys": {},
                "confidence": 1.0,
            }
        ],
    }


@pytest.mark.parametrize(
    ("publisher", "canonical_id", "confidence", "expected_exit"),
    [
        pytest.param("stranske/Workflows", "manager:unresolved_test", 1.0, 0, id="unresolved"),
        pytest.param("stranske/Inv-Man-Intake", "manager:test_manager", 0.9, 0, id="intake"),
        pytest.param(
            "stranske/Inv-Man-Intake", "manager:test_manager", 1.0, 1, id="full-confidence"
        ),
        pytest.param("stranske/Workflows", "manager:test_manager", 0.9, 1, id="other-publisher"),
    ],
)
def test_sync_manifest_ships_identity_map_schema_for_default_cli(
    tmp_path: Path,
    publisher: str,
    canonical_id: str,
    confidence: float,
    expected_exit: int,
) -> None:
    """Consumer sync must bundle identity-map-v1.schema.json for --identity-map without --schema-dir."""
    manifest = yaml.safe_load((ROOT / ".github" / "sync-manifest.yml").read_text(encoding="utf-8"))
    validator_entries = [
        entry
        for entry in manifest.get("scripts") or []
        if entry.get("source") == "scripts/validate_run_contract.py"
    ]
    assert len(validator_entries) == 1
    requires = set(validator_entries[0].get("requires") or [])
    assert IDENTITY_MAP_SCHEMA in requires

    plan_targets = {
        entry["target"]
        for entry in compile_manifest(
            ROOT / ".github" / "sync-manifest.yml", repo_root=ROOT
        ).to_plan()["entries"]
    }
    assert IDENTITY_MAP_SCHEMA in plan_targets

    repo_root = tmp_path / "consumer"
    validator_path = repo_root / validator_entries[0]["source"]
    validator_path.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / validator_entries[0]["source"], validator_path)
    map_path = repo_root / "identity_map.json"
    payload = _minimal_identity_map_payload()
    payload["publisher"] = publisher
    payload["entries"][0].update(canonical_id=canonical_id, confidence=confidence)
    map_path.write_text(json.dumps(payload), encoding="utf-8")

    command = [sys.executable, "-I", str(validator_path), "--identity-map", map_path.name]
    missing_schema = subprocess.run(
        command, cwd=repo_root, capture_output=True, text=True, check=False
    )
    assert missing_schema.returncode == 1
    assert "FileNotFoundError" in missing_schema.stderr
    assert "identity-map-v1.schema.json" in missing_schema.stderr

    schema_path = repo_root / IDENTITY_MAP_SCHEMA
    schema_path.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / IDENTITY_MAP_SCHEMA, schema_path)
    result = subprocess.run(command, cwd=repo_root, capture_output=True, text=True, check=False)
    assert result.returncode == expected_exit, result.stderr
    if expected_exit:
        assert "manager without CIK or CRD requires an unresolved canonical_id" in result.stderr
        assert "/entries/0/canonical_id" in result.stderr


def test_identity_map_intake_fallback_checks_publisher_per_file(tmp_path: Path) -> None:
    intake_path = tmp_path / "intake.json"
    other_path = tmp_path / "other.json"
    payload = _minimal_identity_map_payload()
    payload["entries"][0].update(canonical_id="manager:test_manager", confidence=0.9)
    payload["publisher"] = "stranske/Inv-Man-Intake"
    intake_path.write_text(json.dumps(payload), encoding="utf-8")
    payload["publisher"] = "stranske/Pension-Data"
    other_path.write_text(json.dumps(payload), encoding="utf-8")

    report = vrc.validate_identity_maps(paths=[intake_path, other_path], schema_dir=SCHEMA_DIR)

    assert not report.conformant
    assert [(violation.path, violation.message) for violation in report.violations] == [
        (
            f"{other_path}:/entries/0/canonical_id",
            "manager without CIK or CRD requires an unresolved canonical_id",
        ),
    ]


def test_main_rejects_ambiguous_or_missing_envelope_arguments() -> None:
    with pytest.raises(SystemExit, match="2"):
        vrc.main(["--evidence-objects", "one.json", "--tracked-variables", "two.json"])
    with pytest.raises(SystemExit, match="2"):
        vrc.main([])


def test_main_reports_missing_positional_envelope_after_registry_load(
    tmp_path: Path, capsys
) -> None:
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(_registry()), encoding="utf-8")

    assert vrc.main(["--registry", str(registry_path), "--repo", "stranske/None"]) == 2
    assert "run_json path is required" in capsys.readouterr().err


def test_document_page_accepts_unknown_and_skips_non_string_doc_key() -> None:
    report = vrc.Report(repo="owner/repo")
    vrc._check_document_page(
        {"document_ref": {"sha256": "a" * 64, "doc_key": "document/unknown"}}, report
    )
    vrc._check_document_page({"document_ref": {"sha256": "a" * 64, "doc_key": 3}}, report)
    assert report.conformant


def test_safe_evidence_path_rejects_parent_traversal(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    report = vrc.Report(repo="owner/repo")
    assert vrc._safe_evidence_path(run_dir, {"path": "../outside.json"}, report, 0) is None
    assert any("must not be absolute or traverse parents" in v.message for v in report.violations)


def test_safe_evidence_path_escape_check_after_resolve(tmp_path: Path, monkeypatch) -> None:
    """Cover the post-resolve escape fail (377–378).

    Explicit ``..`` / symlink rejects run first, so a normal relative path cannot
    reach this branch. Force ``is_relative_to`` false after resolve succeeds.
    """
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    evidence = run_dir / "evidence.json"
    evidence.write_text("{}", encoding="utf-8")

    real_is_relative_to = Path.is_relative_to

    def _force_escape(self: Path, other: Path) -> bool:
        if self.resolve() == evidence.resolve():
            return False
        return real_is_relative_to(self, other)

    monkeypatch.setattr(Path, "is_relative_to", _force_escape)
    report = vrc.Report(repo="owner/repo")
    assert vrc._safe_evidence_path(run_dir, {"path": "evidence.json"}, report, 0) is None
    assert any("escapes the run directory" in v.message for v in report.violations)


def test_manifest_evidence_requires_string_sha256(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    evidence = run_dir / "evidence-1.json"
    evidence.write_text(
        json.dumps(
            {
                "schema_version": "evidence-object/v1",
                "evidence_id": "ev-1",
                "kind": "citation",
                "document_ref": {"sha256": "a" * 64, "doc_key": "document/unknown"},
                "locator": {"page": 1},
                "excerpt": "ok",
            }
        ),
        encoding="utf-8",
    )
    repo = "stranske/Evidence-Sha"
    registry = _registry(
        {
            **_participant(repo),
            "emitted_evidence_policy": vrc.EMITTED_EVIDENCE_POLICY,
            "status": "emitting",
        }
    )
    envelope = _minimal_run_envelope(repo=repo)
    manifest = {
        "schema_version": "artifact-manifest/v1",
        "run_id": envelope["run_id"],
        "artifacts": [
            {
                "artifact_id": "evidence-1",
                "kind": "evidence",
                "name": "evidence-1.json",
                "path": "evidence-1.json",
                "sha256": 12,
            }
        ],
    }
    report = _validate(
        envelope,
        repo=repo,
        registry=registry,
        manifest=manifest,
        run_json=run_dir / "run.json",
    )
    (run_dir / "run.json").write_text("{}", encoding="utf-8")
    report = _validate(
        envelope,
        repo=repo,
        registry=registry,
        manifest=manifest,
        run_json=run_dir / "run.json",
    )
    assert any("sha256 must be a string" in v.message for v in report.violations)


def test_unknown_required_section_and_non_list_manifest_artifacts() -> None:
    repo = "stranske/Unknown-Section"
    registry = _registry(_participant(repo, required_sections=["not_a_real_section", "cost"]))
    report = _validate(
        _minimal_run_envelope(repo=repo, cost={"usd": 1}),
        repo=repo,
        registry=registry,
        manifest={"schema_version": "artifact-manifest/v1", "artifacts": "bad"},
    )
    assert any("unknown required section" in v.message for v in report.violations)
    assert any(
        v.path == "artifacts" and "not of type 'array'" in v.message for v in report.violations
    )


def test_identity_ref_without_colon_fails() -> None:
    repo = "stranske/Bad-Identity"
    report = _validate(
        _minimal_run_envelope(repo=repo, identity_refs=["not-canonical"]),
        repo=repo,
        registry=_registry(_participant(repo)),
    )
    assert any("canonical <type>:<id>" in v.message for v in report.violations)


@pytest.mark.parametrize(
    "ingest,fixture,format_name",
    [
        ("document-mirror/v1", "valid_document_mirror.json", "uri"),
        ("mosaic-core/v1", "valid_mosaic_thesis_check.json", "date"),
    ],
)
def test_consumer_schema_fails_closed_without_required_format(
    ingest, fixture, format_name, monkeypatch
) -> None:
    document = json.loads((FIXTURES / fixture).read_text())
    monkeypatch.delitem(vrc.FormatChecker.checkers, format_name)
    repo = "owner/mirror-consumer"
    with pytest.raises(RuntimeError, match=f"unavailable: {format_name}"):
        _validate(
            document,
            repo=repo,
            registry=_registry(_participant(repo, role="consumer", ingests=[ingest])),
        )


@pytest.mark.parametrize("package", [False, True], ids=["builtin-rule", "package"])
@pytest.mark.parametrize("valid_timestamp", [False, True], ids=["invalid", "valid"])
def test_consumer_mirror_enforces_catalog_timestamp(valid_timestamp, package, monkeypatch) -> None:
    if not package:
        monkeypatch.delitem(vrc.FormatChecker.checkers, "date-time", raising=False)
    elif "date-time" not in vrc.FormatChecker.checkers:
        pytest.skip("rfc3339-validator is not installed")
    document = json.loads((FIXTURES / "valid_document_mirror.json").read_text())
    if not valid_timestamp:
        document["created_at"] = "not-a-timestamp"
    repo = "owner/mirror-consumer"
    report = _validate(
        document,
        repo=repo,
        registry=_registry(_participant(repo, role="consumer", ingests=["document-mirror/v1"])),
    )
    expected = (
        [] if valid_timestamp else [("/created_at", "ingested-as-document-mirror/v1: (format)")]
    )
    assert report.conformant is valid_timestamp
    assert [(v.path, v.message) for v in report.violations] == expected


_INGEST_DIAGNOSTIC_MARKER = "diagnostic-marker-issue-6133"


def _consumer_registry_file(tmp_path: Path, repo: str, ingests: list[str]) -> Path:
    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps(
            _registry(_participant(repo, role="consumer", status="conformant", ingests=ingests))
        ),
        encoding="utf-8",
    )
    return registry


@pytest.mark.parametrize(
    "document,ingests",
    [
        pytest.param(
            {
                "schema_version": "capability-bundle/v1",
                "capability_id": "keepalive/test-bundle",
                "version": _INGEST_DIAGNOSTIC_MARKER,
                "content_hash": "sha256:" + ("a" * 64),
                "selector": {"repo": "stranske/Workflows", "agent": "codex"},
                "owner": "stranske/Workflows",
                "fragments": {"task": "t", "acceptance": "a"},
                "gates": ["frontend_verify@1"],
                "rollback": "Remove bundle from registry.",
                _INGEST_DIAGNOSTIC_MARKER: "unexpected-extra",
            },
            ["capability-bundle/v1"],
            id="capability-bundle",
        ),
        pytest.param(
            {
                **json.loads(
                    (FIXTURES / "valid_native_document_evidence.json").read_text(encoding="utf-8")
                ),
                _INGEST_DIAGNOSTIC_MARKER: "must-not-leak",
                "method": _INGEST_DIAGNOSTIC_MARKER,
            },
            ["evidence-object/v1"],
            id="evidence-object",
        ),
    ],
)
def test_rejected_ingest_diagnostics_omit_values(
    tmp_path: Path, capsys, document: dict, ingests: list[str]
) -> None:
    repo = "stranske/Ingest-Diagnostic-Consumer"
    run_json = tmp_path / "ingest.json"
    run_json.write_text(json.dumps(document), encoding="utf-8")
    registry = _consumer_registry_file(tmp_path, repo, ingests)
    report_path = tmp_path / "report.json"

    assert (
        vrc.main(
            [
                str(run_json),
                "--registry",
                str(registry),
                "--repo",
                repo,
                "--schema-dir",
                str(SCHEMA_DIR),
                "--report-json",
                str(report_path),
            ]
        )
        == 1
    )

    captured = capsys.readouterr()
    report_blob = report_path.read_text(encoding="utf-8")
    assert _INGEST_DIAGNOSTIC_MARKER not in captured.out
    assert _INGEST_DIAGNOSTIC_MARKER not in captured.err
    assert _INGEST_DIAGNOSTIC_MARKER not in report_blob

    report = json.loads(report_blob)
    assert report["conformant"] is False
    assert report["violations"]
    diagnostic_keywords = ("enum", "pattern", "additionalProperties")
    all_output = captured.out + captured.err + report_blob
    assert any(f"({kw})" in all_output for kw in diagnostic_keywords)
    for violation in report["violations"]:
        path = violation["path"]
        assert path in all_output
        assert f"[{path}]" in captured.err
        assert f'"{path}"' in report_blob


def test_deliberate_break_consumer_ingest_restoring_e_message_leaks_marker(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    """Deliberate-break guard: jsonschema ``e.message`` echoes rejected instance values."""
    monkeypatch.setattr(vrc, "_consumer_ingest_diagnostic_keyword", lambda err: err.message)
    document = {
        "schema_version": "capability-bundle/v1",
        "capability_id": "keepalive/test-bundle",
        "version": _INGEST_DIAGNOSTIC_MARKER,
        "content_hash": "sha256:" + ("a" * 64),
        "selector": {"repo": "stranske/Workflows", "agent": "codex"},
        "owner": "stranske/Workflows",
        "fragments": {"task": "t", "acceptance": "a"},
        "gates": ["frontend_verify@1"],
        "rollback": "Remove bundle from registry.",
        _INGEST_DIAGNOSTIC_MARKER: "unexpected-extra",
    }
    repo = "stranske/Ingest-Diagnostic-Consumer"
    run_json = tmp_path / "ingest.json"
    run_json.write_text(json.dumps(document), encoding="utf-8")
    registry = _consumer_registry_file(tmp_path, repo, ["capability-bundle/v1"])
    report_path = tmp_path / "report.json"

    assert (
        vrc.main(
            [
                str(run_json),
                "--registry",
                str(registry),
                "--repo",
                repo,
                "--schema-dir",
                str(SCHEMA_DIR),
                "--report-json",
                str(report_path),
            ]
        )
        == 1
    )

    captured = capsys.readouterr()
    report_blob = report_path.read_text(encoding="utf-8")
    combined = captured.out + captured.err + report_blob
    assert _INGEST_DIAGNOSTIC_MARKER in combined


_READY_792_CANARY_RAW_PROMPT = "CANARY_RAW_PROMPT_XYZ791"
_READY_792_CANARY_CREDENTIALS = "CANARY_CREDENTIALS_XYZ791"
_READY_792_CANARY_BAD_CONTENT_HASH = "CANARY_BAD_CONTENT_HASH_XYZ791"


def _ready_792_valid_capability_bundle() -> dict[str, object]:
    return {
        "schema_version": "capability-bundle/v1",
        "capability_id": "test.capability",
        "version": "1",
        "content_hash": ("sha256:" + ("a" * 64)),
        "selector": {},
        "owner": "test-owner",
        "fragments": {"task": "validate capability-bundle consumer path"},
        "gates": ["gate1"],
        "rollback": "revert",
    }


def _ready_792_capability_bundle_registry() -> dict[str, object]:
    return {
        "participants": [
            {
                "repo": "stranske/Ready",
                "role": "consumer",
                "status": "emitting",
                "ingests": ["capability-bundle/v1"],
            }
        ]
    }


def _load_sync_delivered_validate_run_contract(tmp_path: Path):
    """Mirror maint-68 copy of scripts/validate_run_contract.py into a consumer tree."""
    scripts_dir = tmp_path / "consumer" / "scripts"
    scripts_dir.mkdir(parents=True)
    delivered = scripts_dir / "validate_run_contract.py"
    shutil.copy(ROOT / "scripts" / "validate_run_contract.py", delivered)
    spec = importlib.util.spec_from_file_location("sync_delivered_validate_run_contract", delivered)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module, delivered


@pytest.mark.parametrize(
    ("mutator", "expected_keyword", "expected_path"),
    [
        (
            lambda bundle: {**bundle, "raw_prompt": _READY_792_CANARY_RAW_PROMPT},
            "not",
            "",
        ),
        (
            lambda bundle: {**bundle, "credentials": _READY_792_CANARY_CREDENTIALS},
            "not",
            "",
        ),
        (
            lambda bundle: {
                **bundle,
                "content_hash": f"sha256:{_READY_792_CANARY_BAD_CONTENT_HASH}",
            },
            "pattern",
            "/content_hash",
        ),
    ],
    ids=["raw_prompt", "credentials", "content_hash"],
)
def test_sync_delivered_validate_run_contract_ready_792_gates(
    tmp_path: Path,
    capsys,
    monkeypatch: pytest.MonkeyPatch,
    mutator: Callable[[dict[str, object]], dict[str, object]],
    expected_keyword: str,
    expected_path: str,
) -> None:
    """Copied validator must satisfy stranske/Ready#792 ingest disclosure gates."""
    delivered_mod, delivered_path = _load_sync_delivered_validate_run_contract(tmp_path)
    source = delivered_path.read_text(encoding="utf-8")
    start = source.index("def _validate_consumer(")
    end = source.index("\ndef _sha256_file(", start)
    consumer_block = source[start:end]
    assert "e.message" not in consumer_block
    assert "err.message" not in consumer_block

    envelope = mutator(_ready_792_valid_capability_bundle())
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(_ready_792_capability_bundle_registry()), encoding="utf-8")
    envelope_path = tmp_path / "capability-bundle.json"
    envelope_path.write_text(json.dumps(envelope), encoding="utf-8")
    report_path = tmp_path / "report.json"
    canaries = (
        _READY_792_CANARY_RAW_PROMPT,
        _READY_792_CANARY_CREDENTIALS,
        _READY_792_CANARY_BAD_CONTENT_HASH,
    )

    exit_code = delivered_mod.main(
        [
            str(envelope_path),
            "--registry",
            str(registry_path),
            "--repo",
            "stranske/Ready",
            "--schema-dir",
            str(SCHEMA_DIR),
            "--report-json",
            str(report_path),
        ]
    )
    captured = capsys.readouterr()
    report_text = report_path.read_text(encoding="utf-8")
    report = json.loads(report_text)
    combined = captured.out + captured.err + report_text

    assert "ingested-as-capability-bundle/v1" in captured.err
    for canary in canaries:
        assert canary not in combined

    assert exit_code == 1
    assert not report["conformant"]
    assert report["violations"]
    matching = [
        violation
        for violation in report["violations"]
        if violation["path"] == expected_path and f"({expected_keyword})" in violation["message"]
    ]
    assert matching, report["violations"]
    for violation in report["violations"]:
        message = violation["message"]
        assert message.startswith("ingested-as-capability-bundle/v1: (")
        assert message.endswith(")")
        assert set(violation.keys()) == {"path", "message"}
        for canary in canaries:
            assert canary not in violation["message"]
            assert canary not in violation["path"]

    class FakeError:
        message = f"instance echoed forbidden value {_READY_792_CANARY_RAW_PROMPT}"
        validator = "not"
        absolute_path = ["raw_prompt"]

    class FakeValidator:
        def iter_errors(self, document: object):
            return [FakeError()]

    monkeypatch.setattr(
        delivered_mod,
        "_validator_for_schema",
        lambda schema_dir, schema_file: FakeValidator(),
    )
    fake_report = delivered_mod.validate_envelope(
        envelope=_ready_792_valid_capability_bundle(),
        schema_dir=SCHEMA_DIR,
        registry=_ready_792_capability_bundle_registry(),
        repo="stranske/Ready",
        manifest=None,
    )
    fake_combined = " ".join(f"{v.path} {v.message}" for v in fake_report.violations)
    assert _READY_792_CANARY_RAW_PROMPT not in fake_combined
    assert all("(not)" in v.message for v in fake_report.violations)
    assert all(v.path == "/raw_prompt" for v in fake_report.violations)


@pytest.mark.parametrize("failure", ["missing", "directory", "invalid-json"])
def test_main_rejects_unreadable_artifact_manifest(tmp_path, capsys, failure) -> None:
    manifest = tmp_path / "manifest.json"
    if failure == "directory":
        manifest.mkdir()
    elif failure == "invalid-json":
        manifest.write_text("{not-json")
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps(_registry()))
    assert (
        vrc.main(
            [
                str(FIXTURES / "valid_run.json"),
                "--manifest",
                str(manifest),
                "--registry",
                str(registry),
                "--repo",
                "owner/producer",
                "--schema-dir",
                str(SCHEMA_DIR),
            ]
        )
        == 2
    )
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith(f"ERROR: cannot load artifact manifest {manifest}: ")


def test_main_persists_valid_run_conformance(tmp_path, capsys) -> None:
    report = tmp_path / "report.json"
    output = tmp_path / "github-output"
    output.write_text("earlier=value\n")
    repo = "stranske/Pension-Data"
    assert (
        vrc.main(
            [
                str(FIXTURES / "valid_run.json"),
                "--manifest",
                str(FIXTURES / "valid_manifest.json"),
                "--registry",
                str(ROOT / "config/backplane_participants.json"),
                "--repo",
                repo,
                "--schema-dir",
                str(SCHEMA_DIR),
                "--report-json",
                str(report),
                "--github-output",
                str(output),
            ]
        )
        == 0
    )
    assert json.loads(report.read_text()) == {
        "repo": repo,
        "role": "producer",
        "conformant": True,
        "skipped": False,
        "violations": [],
    }
    assert output.read_text() == "earlier=value\nconformant=true\n"
    assert capsys.readouterr().out == f"{repo}: run envelope conforms to run-contract/v1\n"


def test_mirror_cli_reports_without_optional_output_files(capsys) -> None:
    assert (
        vrc.main(
            [
                "--mirror-manifest",
                str(FIXTURES / "valid_document_mirror.json"),
                "--schema-dir",
                str(SCHEMA_DIR),
            ]
        )
        == 0
    )
    captured = capsys.readouterr()
    assert captured.out == "document-mirror/v1: 1 file(s) conform to schema\n"
    assert captured.err == ""


@pytest.mark.parametrize("partial", [False, True], ids=["empty", "missing-registered"])
def test_self_smoke_rejects_incomplete_schema_inventory(tmp_path, capsys, partial) -> None:
    schema_dir = tmp_path / "schemas"
    schema_dir.mkdir()
    if partial:
        (schema_dir / "run-contract-v1.schema.json").write_text("{}")
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps(_registry()))
    assert vrc._self_smoke(schema_dir, registry) == 1
    if partial:
        expected = "missing registered schemas: " + ", ".join(
            sorted(set(vrc.INGEST_SCHEMA_FILES.values()) - {"run-contract-v1.schema.json"})
        )
    else:
        expected = "no *.schema.json files found; self-smoke cannot validate schemas"
    assert capsys.readouterr().out == f"FAIL schema dir {schema_dir}: {expected}\n"


def test_main_reports_unreadable_run_envelope(tmp_path: Path, capsys) -> None:
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(_registry()), encoding="utf-8")
    bad = tmp_path / "run.json"
    bad.write_text("{not-json", encoding="utf-8")
    assert (
        vrc.main(
            [
                str(bad),
                "--registry",
                str(registry_path),
                "--repo",
                "stranske/None",
                "--schema-dir",
                str(SCHEMA_DIR),
            ]
        )
        == 2
    )
    assert "cannot load run envelope" in capsys.readouterr().err


def test_self_smoke_notes_missing_fixture_directory(tmp_path: Path, capsys, monkeypatch) -> None:
    schema_dir = tmp_path / "schemas"
    schema_dir.mkdir()
    for name in vrc.INGEST_SCHEMA_FILES.values():
        (schema_dir / name).write_text(
            json.dumps(
                {
                    "$schema": "https://json-schema.org/draft/2020-12/schema",
                    "type": "object",
                }
            ),
            encoding="utf-8",
        )
    # Also need run-contract schema files that _self_smoke loads by glob
    for name in ("run-contract-v1.schema.json", "artifact-manifest-v1.schema.json"):
        (schema_dir / name).write_text(
            json.dumps(
                {
                    "$schema": "https://json-schema.org/draft/2020-12/schema",
                    "type": "object",
                }
            ),
            encoding="utf-8",
        )
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(_registry()), encoding="utf-8")
    monkeypatch.setattr(vrc, "__file__", str(tmp_path / "validate_run_contract.py"))
    assert vrc._self_smoke(schema_dir, registry_path) == 0
    assert "no fixtures found; schema-only self-smoke" in capsys.readouterr().out


def test_standalone_mode_writes_github_output_on_failure(tmp_path: Path) -> None:
    output = tmp_path / "out.txt"
    missing = tmp_path / "missing.json"
    assert (
        vrc.main(
            [
                "--evidence-objects",
                str(missing),
                "--schema-dir",
                str(SCHEMA_DIR),
                "--github-output",
                str(output),
            ]
        )
        == 1
    )
    assert "conformant=false" in output.read_text(encoding="utf-8")


def test_document_page_rejects_compact_iso_date_that_normalizes() -> None:
    """fromisoformat accepts YYYYMMDD, but doc_key must keep the canonical dashed form."""
    report = vrc.Report(repo="owner/repo")
    vrc._check_document_page(
        {"document_ref": {"sha256": "a" * 64, "doc_key": "document/20260203"}},
        report,
    )
    assert not report.conformant
    assert [violation.path for violation in report.violations] == ["document_ref/doc_key"]


def test_main_self_smoke_returns_via_cli(capsys) -> None:
    rc = vrc.main(
        [
            "--self-smoke",
            "--registry",
            str(ROOT / "config" / "backplane_participants.json"),
            "--repo",
            "stranske/Pension-Data",
            "--schema-dir",
            str(SCHEMA_DIR),
        ]
    )
    assert rc == 0
    assert "PASS schema loads + valid Draft202012" in capsys.readouterr().out


def test_validate_tracked_variables_skips_non_object_documents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    array_doc = tmp_path / "array.json"
    array_doc.write_text("[]", encoding="utf-8")

    def unexpected_page_check(*_args, **_kwargs):
        pytest.fail("non-object documents must skip page validation")

    monkeypatch.setattr(vrc, "_check_document_page", unexpected_page_check)
    report = vrc.validate_tracked_variables(paths=[array_doc], schema_dir=SCHEMA_DIR)
    assert any("not of type 'object'" in v.message for v in report.violations)


def test_manifest_evidence_closure_skips_non_string_evidence_id(tmp_path: Path) -> None:
    evidence = _evidence()
    evidence["evidence_id"] = 99
    envelope, manifest, run_json = _write_evidence_closure_run(
        tmp_path,
        evidence=[("evidence-1", evidence), ("evidence-2", dict(evidence))],
        refs=[],
    )
    report = _validate(
        envelope,
        repo=envelope["repo"],
        registry=_closure_registry(envelope["repo"]),
        manifest=manifest,
        run_json=run_json,
    )
    assert (
        len(
            [
                v
                for v in report.violations
                if v.path.endswith(":/evidence_id")
                and v.message == "evidence schema validation failed (type)"
            ]
        )
        == 2
    )
    # Invalid IDs must not enter the closure's duplicate-ID collection.
    assert not any("duplicate evidence_id" in v.message for v in report.violations)


def test_self_smoke_partial_fixtures_skip_missing_files(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    """Fixture dir exists but omits valid_run.json and invalid case files."""
    schema_dir = tmp_path / "schemas"
    schema_dir.mkdir()
    for name in set(vrc.INGEST_SCHEMA_FILES.values()) | {
        "run-contract-v1.schema.json",
        "artifact-manifest-v1.schema.json",
    }:
        (schema_dir / name).write_text(
            json.dumps(
                {
                    "$schema": "https://json-schema.org/draft/2020-12/schema",
                    "type": "object",
                }
            ),
            encoding="utf-8",
        )
    # _self_smoke resolves fixtures via Path(__file__).parent.parent / tests/...
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    fx = tmp_path / "tests" / "fixtures" / "backplane"
    fx.mkdir(parents=True)
    (fx / "README.md").write_text("placeholder\n", encoding="utf-8")
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(_registry()), encoding="utf-8")
    monkeypatch.setattr(vrc, "__file__", str(scripts_dir / "validate_run_contract.py"))
    assert vrc._self_smoke(schema_dir, registry_path) == 0
    out = capsys.readouterr().out
    assert "PASS schema loads + valid Draft202012" in out
    assert "valid_run.json" not in out


def test_self_smoke_runs_only_present_invalid_fixtures(tmp_path: Path, capsys, monkeypatch) -> None:
    """When valid_run.json is absent, only on-disk invalid fixtures are exercised."""
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    fx = tmp_path / "tests" / "fixtures" / "backplane"
    fx.mkdir(parents=True)
    # Only one invalid fixture exists; others and valid_run.json are missing.
    (fx / "missing_cost.json").write_text("{}", encoding="utf-8")
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(
        json.dumps(_registry(_participant("stranske/Pension-Data", required_sections=["cost"]))),
        encoding="utf-8",
    )
    monkeypatch.setattr(vrc, "__file__", str(scripts_dir / "validate_run_contract.py"))
    rc = vrc._self_smoke(SCHEMA_DIR, registry_path)
    out = capsys.readouterr().out
    assert "missing_cost.json" in out
    assert "unsafe_rows_inline.json" not in out
    # The self-smoke succeeds only when validation rejects this invalid fixture.
    assert rc == 0
    assert "PASS fixture missing_cost.json: expected reject, got reject" in out


@pytest.mark.parametrize(
    ("published_at", "canonical_id", "registry_ids", "valid"),
    [
        ("not-a-timestamp", "manager:crd_123", {"crd": "123"}, False),
        ("2026-12-12T00:00:00Z", "manager:crd_999", {"crd": "123"}, False),
        ("2026-12-12T00:00:00Z", "manager:crd_123", {"crd": "123"}, True),
        (
            "2026-12-12T00:00:00Z",
            "manager:cik_0000000123",
            {"cik": "0000000123", "crd": "456"},
            True,
        ),
        ("2026-12-12T00:00:00Z", "manager:unknown", {}, False),
        ("2026-12-12T00:00:00Z", "manager:unresolved_example", {}, True),
    ],
)
def test_identity_map_checks_timestamp_and_manager_id(
    tmp_path: Path, published_at: str, canonical_id: str, registry_ids: dict, valid: bool
) -> None:
    path = tmp_path / "identity.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": "identity-map/v1",
                "entity_type": "manager",
                "publisher": "stranske/Ready",
                "published_at": published_at,
                "entries": [
                    {
                        "canonical_id": canonical_id,
                        "aliases": ["Example"],
                        "native_keys": {},
                        "confidence": 1,
                        "registry_ids": registry_ids,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    report = vrc.validate_identity_maps(paths=[path], schema_dir=SCHEMA_DIR)
    assert (len(report.violations) == 0) is valid


# window_value validator coverage lives in tests/contracts (see acceptance
# criteria); thin delegates here so named tests resolve under this module path
# without importing contract tests at collection time (deliberate-break gate).


def test_window_value_without_return_basis_fails(tmp_path: Path) -> None:
    from tests.contracts import test_validate_run_contract as contract_vrc_tests

    contract_vrc_tests.test_window_value_without_return_basis_fails(tmp_path)


def test_annualised_window_under_one_year_fails(tmp_path: Path) -> None:
    from tests.contracts import test_validate_run_contract as contract_vrc_tests

    contract_vrc_tests.test_annualised_window_under_one_year_fails(tmp_path)


def test_one_year_window_with_basis_passes(tmp_path: Path) -> None:
    from tests.contracts import test_validate_run_contract as contract_vrc_tests

    contract_vrc_tests.test_one_year_window_with_basis_passes(tmp_path)


def test_drawdown_window_under_one_year_passes(tmp_path: Path) -> None:
    from tests.contracts import test_validate_run_contract as contract_vrc_tests

    contract_vrc_tests.test_drawdown_window_under_one_year_passes(tmp_path)
