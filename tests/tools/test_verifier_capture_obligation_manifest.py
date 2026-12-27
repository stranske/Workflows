"""Tests for capture obligation manifest derivation."""

from __future__ import annotations

import copy
import hashlib
import json

import pytest
from tools.verifier_capture_obligation_manifest import (
    SCHEMA,
    build_capture_obligation_manifest,
    parse_context_source_coverage,
)


def _context_block(coverage: dict) -> str:
    return (
        "## Context source coverage\n\n```json\n"
        + json.dumps(coverage)
        + "\n```\n\n## CI Information\n"
    )


def test_parse_context_source_coverage_extracts_json_block() -> None:
    coverage = {"schema": "verifier-context-source-coverage/v1", "changed_code_sources": []}
    text = _context_block(coverage)
    assert parse_context_source_coverage(text) == coverage


def test_manifest_marks_truncated_changed_code_insufficient() -> None:
    coverage = {
        "schema": "verifier-context-source-coverage/v1",
        "stage": "generated-context",
        "acceptance_sources": [
            {"source": "issue:3820", "status": "included", "included_chars": 12, "total_chars": 12}
        ],
        "changed_code_sources": [
            {
                "source": "src/a.py",
                "status": "truncated",
                "included_chars": 10,
                "total_chars": 100,
            }
        ],
        "acceptance_evidence_sources": [],
        "full_diff_artifact": {
            "source": "verifier-pr-diff.patch",
            "chars": 100,
            "status": "included",
        },
    }
    manifest = build_capture_obligation_manifest(_context_block(coverage))
    assert manifest["schema"] == SCHEMA
    assert manifest["sufficient"] is False
    assert "changed_code:src/a.py:truncated" in manifest["gaps"]


def _verified_truncated_patch_coverage() -> tuple[dict, bytes]:
    patch = (
        "diff --git a/src/a.py b/src/a.py\n"
        "--- a/src/a.py\n"
        "+++ b/src/a.py\n"
        "@@ -0,0 +1 @@\n"
        "+complete 😀 changed code\n"
    )
    raw_patch = patch.encode("utf-8")
    canonical_patch = patch[:-1]
    coverage = _complete_coverage()
    coverage["changed_code_sources"] = [
        {
            "source": "src/a.py",
            "from_path": "src/a.py",
            "status": "truncated",
            "included_chars": 20,
            "total_chars": len(canonical_patch),
            "start": 0,
            "end": len(canonical_patch.encode("utf-8")),
            "sha256": hashlib.sha256(canonical_patch.encode("utf-8")).hexdigest(),
        }
    ]
    coverage["full_diff_artifact"] = {
        "source": "verifier-pr-diff.patch",
        "status": "included",
        "chars": len(canonical_patch),
        "bytes": len(raw_patch),
        "sha256": hashlib.sha256(raw_patch).hexdigest(),
        "encoding": "utf-8",
    }
    return coverage, raw_patch


def test_verified_raw_full_patch_satisfies_truncated_changed_code() -> None:
    coverage, raw_patch = _verified_truncated_patch_coverage()
    manifest = build_capture_obligation_manifest(
        _context_block(coverage), full_diff_bytes=raw_patch
    )
    assert manifest["sufficient"] is True
    assert manifest["gaps"] == []
    assert manifest["obligations"][0]["status"] == "truncated"


@pytest.mark.parametrize("damage", ["raw", "artifact_hash", "span_hash", "span_range"])
def test_truncated_changed_code_needs_exact_raw_patch_span_binding(damage: str) -> None:
    coverage, raw_patch = _verified_truncated_patch_coverage()
    candidate = raw_patch
    if damage == "raw":
        candidate = raw_patch.replace(b"complete", b"tamperd!")
    elif damage == "artifact_hash":
        coverage["full_diff_artifact"]["sha256"] = "0" * 64
    elif damage == "span_hash":
        coverage["changed_code_sources"][0]["sha256"] = "0" * 64
    else:
        coverage["changed_code_sources"][0]["end"] = len(raw_patch)
    manifest = build_capture_obligation_manifest(
        _context_block(coverage), full_diff_bytes=candidate
    )
    assert manifest["sufficient"] is False
    assert any(
        gap.startswith(("full_diff_artifact:", "changed_code:src/a.py:"))
        for gap in manifest["gaps"]
    )
    assert "changed_code:src/a.py:truncated" in manifest["gaps"]


def test_recovery_rejects_malformed_changed_code_record_without_crashing() -> None:
    coverage, raw_patch = _verified_truncated_patch_coverage()
    coverage["changed_code_sources"].append([])
    manifest = build_capture_obligation_manifest(
        _context_block(coverage), full_diff_bytes=raw_patch
    )
    assert manifest["sufficient"] is False
    assert "changed_code:full_patch_record_count_mismatch" in manifest["gaps"]


def test_full_patch_recovery_requires_every_exact_file_identity_once() -> None:
    first = (
        "diff --git a/src/a.py b/src/a.py\n--- a/src/a.py\n+++ b/src/a.py\n" "@@ -0,0 +1 @@\n+one\n"
    )
    second = (
        "diff --git a/src/b.py b/src/b.py\n--- a/src/b.py\n+++ b/src/b.py\n" "@@ -0,0 +1 @@\n+two\n"
    )
    patch = first + second
    raw_patch = patch.encode("utf-8")
    canonical_patch = patch[:-1]
    coverage = _complete_coverage()
    coverage["changed_code_sources"] = [
        {
            "source": "src/a.py",
            "from_path": "src/a.py",
            "status": "truncated",
            "included_chars": 1,
            "total_chars": len(first),
            "start": 0,
            "end": len(first.encode("utf-8")),
            "sha256": hashlib.sha256(first.encode("utf-8")).hexdigest(),
        },
        {
            "source": "src/b.py",
            "from_path": "src/b.py",
            "status": "omitted",
            "included_chars": 0,
            "total_chars": len(second),
            "start": len(first.encode("utf-8")),
            "end": len(canonical_patch.encode("utf-8")),
            "sha256": hashlib.sha256(second[:-1].encode("utf-8")).hexdigest(),
        },
    ]
    coverage["full_diff_artifact"] = {
        "source": "verifier-pr-diff.patch",
        "status": "included",
        "chars": len(canonical_patch),
        "bytes": len(raw_patch),
        "sha256": hashlib.sha256(raw_patch).hexdigest(),
        "encoding": "utf-8",
    }
    assert build_capture_obligation_manifest(_context_block(coverage), full_diff_bytes=raw_patch)[
        "sufficient"
    ]
    for mutation in ("header_only", "absent_source", "duplicate_span", "missing_file"):
        candidate = copy.deepcopy(coverage)
        records = candidate["changed_code_sources"]
        if mutation == "header_only":
            records[0]["end"] = len(b"diff --git ")
            records[0]["sha256"] = hashlib.sha256(b"diff --git ").hexdigest()
        elif mutation == "absent_source":
            records[0]["source"] = "src/not-in-patch.py"
        elif mutation == "duplicate_span":
            records[1] = copy.deepcopy(records[0])
            records[1]["source"] = "src/b.py"
            records[1]["from_path"] = "src/b.py"
        else:
            records.pop()
        manifest = build_capture_obligation_manifest(
            _context_block(candidate), full_diff_bytes=raw_patch
        )
        assert manifest["sufficient"] is False, mutation
        assert any("full_patch_" in gap for gap in manifest["gaps"]), mutation


def test_full_patch_recovery_rejects_header_only_section_even_with_matching_record() -> None:
    from tools.verifier_capture_obligation_manifest import _full_patch_file_records

    header = b"diff --git a/a.py b/a.py\n"
    assert _full_patch_file_records(header) is None
    assert _full_patch_file_records(header + b"index 123..456 100644\n") is None
    assert _full_patch_file_records(header + b"@@ -1 +1 @@\n") is None
    assert (
        _full_patch_file_records(header + b"--- a/a.py\n+++ b/a.py\n@@ -1,3 +1,3 @@\n-old\n+new\n")
        is None
    )
    assert (
        _full_patch_file_records(header + b"--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-old\n+new\n")
        is not None
    )
    assert (
        _full_patch_file_records(
            b"diff --git a/empty b/empty\nnew file mode 100644\nindex 0000000..e69de29\n"
        )
        is not None
    )
    assert _full_patch_file_records(header + b"old mode 100644\nnew mode 100755\n") is not None
    assert (
        _full_patch_file_records(
            b"diff --git a/a.py b/b.py\nsimilarity index 100%\nrename from a.py\nrename to b.py\n"
        )
        is not None
    )


def test_full_patch_recovery_rejects_metadata_identity_not_in_diff_header() -> None:
    from tools.verifier_capture_obligation_manifest import _full_patch_file_records

    forged = (
        b"diff --git a/src/actual.py b/src/actual.py\n"
        b"--- a/src/forged.py\n+++ b/src/forged.py\n@@ -0,0 +1 @@\n+proof\n"
    )
    assert _full_patch_file_records(forged) is None


def test_manifest_passes_when_all_required_sources_included() -> None:
    coverage = {
        "schema": "verifier-context-source-coverage/v1",
        "stage": "generated-context",
        "acceptance_sources": [
            {"source": "issue:3820", "status": "included", "included_chars": 12, "total_chars": 12}
        ],
        "acceptance_source_discovery": {"required": True, "status": "included"},
        "changed_code_sources": [
            {"source": "src/a.py", "status": "included", "included_chars": 100, "total_chars": 100}
        ],
        "acceptance_evidence_sources": [
            {"source": "comments", "status": "included", "included_chars": 50, "total_chars": 50}
        ],
        "full_diff_artifact": {
            "source": "verifier-pr-diff.patch",
            "chars": 100,
            "status": "included",
        },
    }
    manifest = build_capture_obligation_manifest(_context_block(coverage))
    assert manifest["sufficient"] is True
    assert manifest["gaps"] == []


def _complete_coverage() -> dict:
    return {
        "schema": "verifier-context-source-coverage/v1",
        "stage": "generated-context",
        "acceptance_source_discovery": {"required": False, "status": "included"},
        "changed_code_sources": [
            {"source": "a.py", "status": "included", "included_chars": 10, "total_chars": 10}
        ],
        "acceptance_sources": [
            {"source": "issue:3820", "status": "included", "included_chars": 10, "total_chars": 10}
        ],
        "acceptance_evidence_sources": [],
        "full_diff_artifact": {
            "source": "verifier-pr-diff.patch",
            "chars": 10,
            "status": "included",
        },
    }


def test_real_builder_prose_is_parsed() -> None:
    coverage = _complete_coverage()
    text = _context_block(coverage).replace(
        "## Context source coverage\n\n",
        "## Context source coverage\n\nComputed before model invocation. Status and character counts describe sources retained in this generated context.\n\n",
    )
    assert parse_context_source_coverage(text) == coverage
    assert build_capture_obligation_manifest(text)["sufficient"] is True


@pytest.mark.parametrize("prefix", ["## CI Information\n", "#", "quoted: "])
def test_untrusted_or_unanchored_inventory_is_rejected(prefix: str) -> None:
    text = prefix + _context_block(_complete_coverage())
    assert parse_context_source_coverage(text) is None
    assert build_capture_obligation_manifest(text)["sufficient"] is False


@pytest.mark.parametrize(
    "field",
    [
        "schema",
        "stage",
        "changed_code_sources",
        "acceptance_sources",
        "acceptance_evidence_sources",
        "full_diff_artifact",
    ],
)
def test_missing_required_inventory_field_is_insufficient(field: str) -> None:
    coverage = _complete_coverage()
    del coverage[field]
    assert build_capture_obligation_manifest(_context_block(coverage))["sufficient"] is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema", "future/v2"),
        ("stage", "post-model"),
        ("changed_code_sources", []),
        ("acceptance_sources", []),
        ("acceptance_evidence_sources", {}),
        ("full_diff_artifact", {}),
    ],
)
def test_invalid_inventory_is_insufficient(field: str, value: object) -> None:
    coverage = _complete_coverage()
    coverage[field] = value
    assert build_capture_obligation_manifest(_context_block(coverage))["sufficient"] is False


@pytest.mark.parametrize(
    "kind", ["changed_code_sources", "acceptance_sources", "acceptance_evidence_sources"]
)
@pytest.mark.parametrize(
    "change",
    [
        {"source": ""},
        {"source": None},
        {"status": "error"},
        {"status": []},
        {"included_chars": 1},
        {"included_chars": -1},
        {"included_chars": True},
        {"included_chars": "10"},
        {"total_chars": None},
        {"total_chars": False},
    ],
)
def test_invalid_record_cannot_authorize_capture(kind: str, change: dict) -> None:
    coverage = _complete_coverage()
    record = copy.deepcopy(coverage["changed_code_sources"][0])
    record.update(change)
    coverage[kind] = [record]
    assert build_capture_obligation_manifest(_context_block(coverage))["sufficient"] is False


def test_required_acceptance_source_gap_is_retained() -> None:
    coverage = _complete_coverage()
    coverage["acceptance_sources"][0]["status"] = "unavailable"
    manifest = build_capture_obligation_manifest(_context_block(coverage))
    assert manifest["sufficient"] is False
    assert "acceptance_source:issue:3820:unavailable" in manifest["gaps"]


def test_unknown_total_and_aggregate_unavailability_remain_gaps() -> None:
    coverage = _complete_coverage()
    coverage["acceptance_evidence_sources"] = [
        {"source": "artifact:1", "status": "truncated", "included_chars": 10, "total_chars": None},
        {"source": "artifacts", "status": "unavailable", "reason": "extraction_incomplete"},
    ]
    manifest = build_capture_obligation_manifest(_context_block(coverage))
    assert manifest["sufficient"] is False
    assert len(manifest["obligations"]) == 5
    assert "acceptance_evidence:artifact:1:truncated" in manifest["gaps"]
    assert "acceptance_evidence:artifacts:unavailable" in manifest["gaps"]


def test_duplicate_json_keys_and_duplicate_inventories_are_rejected() -> None:
    text = _context_block(_complete_coverage())
    assert parse_context_source_coverage(text + text) is not None  # second is after CI boundary
    assert (
        parse_context_source_coverage(text.replace('"stage":', '"schema":"wrong", "stage":'))
        is None
    )
    preamble = text.split("## CI Information")[0]
    assert parse_context_source_coverage(preamble + preamble) is None


def test_duplicate_source_identity_is_insufficient() -> None:
    coverage = _complete_coverage()
    coverage["changed_code_sources"] *= 2
    assert build_capture_obligation_manifest(_context_block(coverage))["sufficient"] is False


def test_missing_trust_boundary_is_insufficient() -> None:
    text = _context_block(_complete_coverage()).split("## CI Information")[0]
    assert parse_context_source_coverage(text) is None
    assert build_capture_obligation_manifest(text)["sufficient"] is False


def test_loaded_diff_change_is_rejected_without_snapshot_rebinding(tmp_path):
    from tools.verifier_capture_obligation_manifest import record_capture_obligations

    context = tmp_path / "context.md"
    context.write_text("context")
    diff = tmp_path / "diff.patch"
    diff.write_text("changed after load")
    with pytest.raises(ValueError, match="loaded diff changed"):
        record_capture_obligations(
            context, context_text="context", diff_path=diff, diff_text="original loaded view"
        )
    assert not (tmp_path / "verifier-capture-obligation-manifest.json").exists()


def test_normalized_equivalent_line_endings_are_not_the_same_capture(tmp_path):
    from tools.verifier_capture_obligation_manifest import record_capture_obligations

    context = tmp_path / "context.md"
    diff = tmp_path / "diff.patch"
    context.write_bytes(b"context\r\n")
    diff.write_bytes(b"diff\r\n")
    with pytest.raises(ValueError, match="loaded context changed"):
        record_capture_obligations(
            context, context_text="context\n", diff_path=diff, diff_text="diff\r\n"
        )
    with pytest.raises(ValueError, match="loaded diff changed"):
        record_capture_obligations(
            context, context_text="context\r\n", diff_path=diff, diff_text="diff\n"
        )
    assert not (tmp_path / "verifier-capture-obligation-manifest.json").exists()


@pytest.mark.parametrize("size", [0, 1, 65535, 65536, 65537, 131079])
def test_raw_byte_inventory_reassembles_every_byte(size):
    from tools.verifier_capture_obligation_manifest import build_capture_byte_inventory

    # Slice through UTF-8 code points and retain CRLF/whitespace exactly.
    raw = ("é\r\n ".encode() * (size + 1))[:size]
    inventory = build_capture_byte_inventory({"context": raw, "diff": b"diff\r\n"})
    assert inventory["schema"] == "workflows-verifier-capture-byte-inventory/v1"
    for item in inventory["inputs"]:
        original = {"context": raw, "diff": b"diff\r\n"}[item["input"]]
        chunks = [original[r["start"] : r["end"]] for r in item["ranges"]]
        assert b"".join(chunks) == original
        assert all(len(chunk) <= 65536 for chunk in chunks)
        assert item["bytes"] == len(original)
        assert len({r["id"] for r in item["ranges"]}) == len(chunks)
    assert inventory == build_capture_byte_inventory({"diff": b"diff\r\n", "context": raw})


@pytest.mark.parametrize("damage", ["drop", "duplicate", "hash", "offset", "identity", "unknown"])
def test_byte_inventory_rejects_incomplete_or_conflicting_ranges(damage):
    from tools.verifier_capture_obligation_manifest import (
        build_capture_byte_inventory,
        validate_capture_byte_inventory,
    )

    inputs = {"context": b"first\r\n" + b"x" * 70000, "diff": b"late proof"}
    inventory = build_capture_byte_inventory(inputs)
    validate_capture_byte_inventory(inventory, inputs)
    ranges = inventory["inputs"][0]["ranges"]
    if damage == "drop":
        ranges.pop()
    elif damage == "duplicate":
        ranges.append(copy.deepcopy(ranges[0]))
    elif damage == "hash":
        ranges[0]["sha256"] = "0" * 64
    elif damage == "offset":
        ranges[0]["start"] = 1
    elif damage == "identity":
        ranges[0]["id"] = "substituted"
    else:
        inventory["schema"] = "unknown"
    with pytest.raises(ValueError, match="byte inventory"):
        validate_capture_byte_inventory(inventory, inputs)


def test_record_admits_truncated_changed_code_only_from_verified_full_patch(tmp_path) -> None:
    from tools.verifier_capture_obligation_manifest import record_capture_obligations

    coverage, raw_patch = _verified_truncated_patch_coverage()
    context = tmp_path / "verifier-context.md"
    context.write_text(_context_block(coverage), encoding="utf-8")
    diff = tmp_path / "verifier-pr-diff.patch"
    diff.write_bytes(raw_patch)
    manifest = record_capture_obligations(context, diff_path=diff)
    inventory = json.loads((tmp_path / "verifier-capture-byte-inventory.json").read_text())
    diff_item = next(item for item in inventory["inputs"] if item["input"] == "diff")
    assert manifest["sufficient"] is True
    assert manifest["gaps"] == []
    assert diff_item["bytes"] == len(raw_patch)
    assert diff_item["sha256"] == hashlib.sha256(raw_patch).hexdigest()


def test_record_binds_raw_ranges_and_rejects_tampered_snapshot(tmp_path):
    import hashlib

    from tools.verifier_capture_obligation_manifest import record_capture_obligations

    raw = _context_block(_complete_coverage()).replace("\n", "\r\n").encode()
    context = tmp_path / "context.md"
    context.write_bytes(raw)
    diff = tmp_path / "diff.patch"
    diff.write_bytes(b"proof\r\n")
    snapshot_path = tmp_path / "verifier-input-manifest.json"
    snapshot_path.write_text(
        json.dumps(
            {
                "schema": "workflows-verifier-input-snapshot/v1",
                "context_sha256": hashlib.sha256(raw).hexdigest(),
                "diff_sha256": hashlib.sha256(diff.read_bytes()).hexdigest(),
            }
        )
    )
    record_capture_obligations(context, diff_path=diff)
    snapshot = json.loads(snapshot_path.read_text())
    assert (
        snapshot["capture_byte_inventory"]["inputs"][0]["sha256"] == hashlib.sha256(raw).hexdigest()
    )
    snapshot["capture_byte_inventory"]["inputs"][1]["ranges"].clear()
    snapshot_path.write_text(json.dumps(snapshot))
    before = snapshot_path.read_bytes()
    with pytest.raises(ValueError, match="byte inventory"):
        record_capture_obligations(context, diff_path=diff)
    assert snapshot_path.read_bytes() == before
    assert context.read_bytes() == raw
    assert diff.read_bytes() == b"proof\r\n"


def test_incomplete_evidence_remains_insufficient_with_complete_raw_ranges(tmp_path):
    from tools.verifier_capture_obligation_manifest import record_capture_obligations

    coverage = _complete_coverage()
    coverage["acceptance_evidence_sources"] = [{"source": "late-proof", "status": "unavailable"}]
    context = tmp_path / "context.md"
    context.write_text(_context_block(coverage))
    result = record_capture_obligations(context)
    assert result["sufficient"] is False
    assert "acceptance_evidence:late-proof:unavailable" in result["gaps"]
    byte_inventory = json.loads((tmp_path / "verifier-capture-byte-inventory.json").read_text())
    assert byte_inventory["inputs"][0]["bytes"] == len(context.read_bytes())


def test_recorded_contract_binds_all_obligations_gaps_and_raw_ranges(tmp_path):
    from tools.verifier_capture_obligation_manifest import record_capture_obligations

    coverage = _complete_coverage()
    coverage["acceptance_evidence_sources"] = [
        {
            "source": "original-proof",
            "status": "truncated",
            "included_chars": 7,
            "total_chars": None,
        },
        {"source": "artifacts", "status": "unavailable", "reason": "archive_entry_limit"},
    ]
    context = tmp_path / "context.md"
    raw = _context_block(coverage).replace("\n", "\r\n").encode() + b"x" * 70000
    context.write_bytes(raw)
    diff = tmp_path / "diff.patch"
    diff.write_bytes("diff proof \u03bb\r\n".encode())
    manifest = record_capture_obligations(context, diff_path=diff)
    contract_path = tmp_path / "verifier-capture-reassembly-contract.json"
    contract = json.loads(contract_path.read_text())
    inventory = json.loads((tmp_path / "verifier-capture-byte-inventory.json").read_text())
    expected_ranges = [r["id"] for item in inventory["inputs"] for r in item["ranges"]]
    assert contract["dependency_policy"] == "all-captured-inputs"
    assert contract["required_range_ids"] == expected_ranges
    assert contract["sufficient"] is False
    assert [entry["value"] for entry in contract["obligations"]] == manifest["obligations"]
    assert [entry["value"] for entry in contract["gaps"]] == manifest["gaps"]
    identities = [entry["id"] for field in ("obligations", "gaps") for entry in contract[field]]
    assert len(identities) == len(set(identities))
    record_capture_obligations(context, diff_path=diff)
    assert json.loads(contract_path.read_text()) == contract
    assert context.read_bytes() == raw
    assert diff.read_bytes() == "diff proof \u03bb\r\n".encode()


@pytest.mark.parametrize(
    "change", ["gap", "obligation", "range", "capture", "sufficient", "identity"]
)
def test_conflicting_reassembly_contract_is_never_rewritten(tmp_path, change):
    import hashlib

    from tools.verifier_capture_obligation_manifest import record_capture_obligations

    context = tmp_path / "context.md"
    context.write_text(_context_block(_complete_coverage()))
    snapshot = tmp_path / "verifier-input-manifest.json"
    snapshot.write_text(
        json.dumps(
            {
                "schema": "workflows-verifier-input-snapshot/v1",
                "context_sha256": hashlib.sha256(context.read_bytes()).hexdigest(),
            }
        )
    )
    record_capture_obligations(context)
    payload = json.loads(snapshot.read_text())
    contract = payload["capture_reassembly_contract"]
    if change == "gap":
        contract["gaps"].append({"id": "invented", "value": "invented"})
    elif change == "obligation":
        contract["obligations"].pop()
    elif change == "range":
        contract["required_range_ids"].clear()
    elif change == "capture":
        contract["byte_inventory_sha256"] = "0" * 64
    elif change == "sufficient":
        contract["sufficient"] = 1  # JSON bool/int must remain distinct.
    else:
        contract["obligations"][0]["id"] = "stale"
    snapshot.write_text(json.dumps(payload))
    paths = [
        snapshot,
        context,
        tmp_path / "verifier-capture-reassembly-contract.json",
        tmp_path / "verifier-capture-byte-inventory.json",
        tmp_path / "verifier-capture-obligation-manifest.json",
    ]
    before = {path: path.read_bytes() for path in paths}
    with pytest.raises(ValueError, match="reassembly contract"):
        record_capture_obligations(context)
    assert {path: path.read_bytes() for path in paths} == before


def test_reassembly_identity_changes_for_any_capture_or_gap_revision():
    from tools.verifier_capture_obligation_manifest import (
        build_capture_byte_inventory,
        build_capture_reassembly_contract,
    )

    manifest = build_capture_obligation_manifest(_context_block(_complete_coverage()))
    inventory = build_capture_byte_inventory({"context": b"governing source", "diff": b"code"})
    original = build_capture_reassembly_contract(manifest, inventory)
    changed_inputs = build_capture_byte_inventory({"context": b"governing source", "diff": b"Code"})
    changed_manifest = copy.deepcopy(manifest)
    changed_manifest["gaps"].append("acceptance_evidence:original-proof:unavailable")
    changed_manifest["sufficient"] = False
    for candidate in (
        build_capture_reassembly_contract(manifest, changed_inputs),
        build_capture_reassembly_contract(changed_manifest, inventory),
    ):
        assert candidate["id"] != original["id"]
        assert {entry["id"] for entry in candidate["obligations"]}.isdisjoint(
            entry["id"] for entry in original["obligations"]
        )


@pytest.mark.parametrize(
    "discovery",
    [
        None,
        {},
        False,
        [],
        {"required": False},
        {"required": True},
        {"required": 0, "status": "included"},
        {"required": "false", "status": "included"},
        {"required": False, "status": "unavailable"},
        {"required": False, "status": "truncated"},
        {"required": False, "status": "future"},
    ],
)
def test_missing_or_invalid_discovery_cannot_establish_complete_capture(discovery):
    coverage = _complete_coverage()
    if discovery is None:
        del coverage["acceptance_source_discovery"]
    else:
        coverage["acceptance_source_discovery"] = discovery
    manifest = build_capture_obligation_manifest(_context_block(coverage))
    assert manifest["sufficient"] is False
    assert any("acceptance_source_discovery" in gap for gap in manifest["gaps"])


@pytest.mark.parametrize("required", [False, True])
def test_explicit_complete_discovery_retains_valid_capture(required):
    coverage = _complete_coverage()
    coverage["acceptance_source_discovery"] = {"required": required, "status": "included"}
    assert build_capture_obligation_manifest(_context_block(coverage))["sufficient"] is True


def _coverage_for_raw_file_records(raw_patch: bytes) -> dict:
    from tools.verifier_capture_obligation_manifest import _full_patch_file_records

    records = _full_patch_file_records(raw_patch)
    assert records is not None
    canonical = raw_patch[:-1] if raw_patch.endswith(b"\n") else raw_patch
    coverage = _complete_coverage()
    coverage["changed_code_sources"] = [
        {
            "source": record["source"],
            "from_path": record["from_path"],
            "status": "truncated",
            "included_chars": 0,
            "total_chars": len(canonical),
            "start": record["start"],
            "end": record["end"],
            "sha256": record["sha256"],
        }
        for record in records
    ]
    coverage["full_diff_artifact"] = {
        "source": "verifier-pr-diff.patch",
        "status": "included",
        "chars": len(canonical.decode("utf-8")),
        "bytes": len(raw_patch),
        "sha256": hashlib.sha256(raw_patch).hexdigest(),
        "encoding": "utf-8",
    }
    return coverage


def test_full_patch_recovery_accepts_git_quoted_and_spaced_mode_only_paths() -> None:
    from tools.verifier_capture_obligation_manifest import _full_patch_file_records

    quoted_hunk = (
        b'diff --git "a/space name.py" "b/space name.py"\n'
        b'--- "a/space name.py"\n+++ "b/space name.py"\n'
        b"@@ -1 +1 @@\n-old\n+new\n"
    )
    mode_only = (
        b'diff --git "a/mode only name" "b/mode only name"\n' b"old mode 100644\nnew mode 100755\n"
    )
    assert _full_patch_file_records(quoted_hunk)[0]["source"] == "space name.py"
    assert _full_patch_file_records(mode_only)[0]["source"] == "mode only name"
    assert _full_patch_file_records(mode_only)[0]["from_path"] == "mode only name"
    assert (
        build_capture_obligation_manifest(
            _context_block(_coverage_for_raw_file_records(quoted_hunk)), full_diff_bytes=quoted_hunk
        )["sufficient"]
        is True
    )


def test_raw_binary_patch_never_waives_truncated_changed_code(tmp_path) -> None:
    import subprocess

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "config", "user.email", "capture@example.test"], cwd=tmp_path, check=True
    )
    subprocess.run(["git", "config", "user.name", "Capture"], cwd=tmp_path, check=True)
    binary = tmp_path / "evidence.bin"
    binary.write_bytes(b"\x00before\xff")
    subprocess.run(["git", "add", "evidence.bin"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=tmp_path, check=True)
    binary.write_bytes(b"\x00after\xfe")
    raw_patch = subprocess.run(
        ["git", "diff", "--binary"], cwd=tmp_path, check=True, capture_output=True
    ).stdout
    coverage = _coverage_for_raw_file_records(raw_patch)
    manifest = build_capture_obligation_manifest(
        _context_block(coverage), full_diff_bytes=raw_patch
    )
    assert manifest["sufficient"] is False
    assert "changed_code:full_patch_binary_unavailable" in manifest["gaps"]
    assert "changed_code:evidence.bin:truncated" in manifest["gaps"]
    coverage["changed_code_sources"][0]["status"] = "included"
    coverage["changed_code_sources"][0]["included_chars"] = coverage["changed_code_sources"][0][
        "total_chars"
    ]
    included_manifest = build_capture_obligation_manifest(
        _context_block(coverage), full_diff_bytes=raw_patch
    )
    assert included_manifest["sufficient"] is False
    assert "changed_code:full_patch_binary_unavailable" in included_manifest["gaps"]


def test_raw_binary_marker_blocks_even_malformed_binary_payload() -> None:
    raw_patch = b"diff --git a/evidence.bin b/evidence.bin\nBinary files a/evidence.bin and b/evidence.bin differ\n"
    canonical = raw_patch[:-1]
    coverage = _complete_coverage()
    coverage["changed_code_sources"] = [
        {
            "source": "evidence.bin",
            "status": "included",
            "included_chars": 1,
            "total_chars": 1,
        }
    ]
    coverage["full_diff_artifact"] = {
        "source": "verifier-pr-diff.patch",
        "status": "included",
        "chars": len(canonical.decode("utf-8")),
        "bytes": len(raw_patch),
        "sha256": hashlib.sha256(raw_patch).hexdigest(),
        "encoding": "utf-8",
    }
    manifest = build_capture_obligation_manifest(
        _context_block(coverage), full_diff_bytes=raw_patch
    )
    assert manifest["sufficient"] is False
    assert "changed_code:full_patch_binary_unavailable" in manifest["gaps"]


def test_full_patch_recovery_binds_all_rename_copy_metadata_to_header_identity() -> None:
    from tools.verifier_capture_obligation_manifest import _full_patch_file_records

    forged_rename = (
        b"diff --git a/actual b/actual\n"
        b"similarity index 100%\nrename from hidden\nrename to secret\n"
    )
    forged_copy = (
        b"diff --git a/actual b/actual\n"
        b"similarity index 100%\ncopy from hidden\ncopy to secret\n"
    )
    assert _full_patch_file_records(forged_rename) is None
    assert _full_patch_file_records(forged_copy) is None


def test_full_patch_recovery_uses_consistent_metadata_to_resolve_ambiguous_header() -> None:
    from tools.verifier_capture_obligation_manifest import _full_patch_file_records

    # Git accepts this unquoted header; only the rename pair identifies the
    # intended split among its three ` b/` candidate boundaries.
    raw_patch = (
        b"diff --git a/docs/foo b/bar b/docs/new b/name\n"
        b"similarity index 100%\n"
        b"rename from docs/foo b/bar\n"
        b"rename to docs/new b/name\n"
    )
    records = _full_patch_file_records(raw_patch)
    assert records is not None
    assert records[0]["from_path"] == "docs/foo b/bar"
    assert records[0]["source"] == "docs/new b/name"
    conflicting = raw_patch + b"copy from docs/foo b/bar\ncopy to other\n"
    assert _full_patch_file_records(conflicting) is None


# --- Coverage of validation and error branches -------------------------------


def _manifest_module():
    import tools.verifier_capture_obligation_manifest as module

    return module


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        (
            {"source": "proof", "status": "truncated", "failure_kinds": ["decode"]},
            "acceptance_evidence:proof:integrity_failure_or_unknown_kind",
        ),
        (
            {"source": "proof", "status": "truncated", "included_chars": 9, "total_chars": 3},
            "acceptance_evidence:proof:included_exceeds_total",
        ),
    ],
)
def test_record_gaps_reports_integrity_and_overflow(record: dict, expected: str) -> None:
    gaps = _manifest_module()._record_gaps("acceptance_evidence", record)
    assert gaps == [expected]


def test_record_gaps_accepts_typed_availability_failure() -> None:
    record = {"source": "proof", "status": "unavailable", "failure_kinds": ["transport"]}
    assert _manifest_module()._record_gaps("acceptance_evidence", record) == []


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (b"plain", None),
        (b'"abc"', (b"abc", b"")),
        (b'"a\\tb" rest', (b"a\tb", b" rest")),
        (b'"\\a\\b\\f\\n\\r\\v\\\\\\""', (b'\a\b\f\n\r\v\\"', b"")),
        (b'"caf\\303\\251"', ("café".encode(), b"")),
        (b'"\\377"', None),
        (b'"abc\\', None),
        (b'"\\38x"', None),
        (b'"\\1"', None),
        (b'"\\q"', None),
        (b'"unterminated', None),
    ],
)
def test_decode_git_quoted_path_grammar(raw: bytes, expected) -> None:
    assert _manifest_module()._decode_git_quoted_path(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (b"", None),
        (b"a/x.py", b"a/x.py"),
        (b'a/"x.py', None),
        (b'"a/x.py"', b"a/x.py"),
        (b'"a/x.py"   ', b"a/x.py"),
        (b'"a/x.py" trailing', None),
        (b'"a/\\q"', None),
    ],
)
def test_parse_git_path_accepts_exactly_one_path(raw: bytes, expected) -> None:
    assert _manifest_module()._parse_git_path(raw) == expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (b"--- a/x.py", None),
        (b'diff --git "a/x.py""b/x.py"', None),
        (b'diff --git "a/x.py" "c/x.py"', None),
        (b'diff --git "x.py" "b/x.py"', None),
        (b'diff --git "a/x.py" "b/x.py"', [(b"x.py", b"x.py")]),
        (b"diff --git c/x.py b/x.py", None),
        (b'diff --git a/"q b/x.py', None),
        (b"diff --git a/x b/y", [(b"x", b"y")]),
        (b"diff --git a/x y b/x y", [(b"x y", b"x y")]),
        (
            b"diff --git a/p b/q b/r",
            [(b"p", b"q b/r"), (b"p b/q", b"r")],
        ),
        (b'diff --git a/x "b/x"', [(b"x", b"x")]),
    ],
)
def test_parse_git_diff_header_candidates(line: bytes, expected) -> None:
    assert _manifest_module()._parse_git_diff_header_candidates(line) == expected


@pytest.mark.parametrize(
    ("candidates", "metadata", "expected"),
    [
        ([(b"a", b"a")], [(b"a", b"a"), (b"a", b"b")], None),
        ([(b"a", b"b"), (b"c", b"d")], [(b"a", b"b")], (b"a", b"b")),
        ([(b"a", b"b"), (b"c", b"d")], [(b"x", b"y")], None),
        ([(b"a", b"b"), (b"c", b"c")], [], (b"c", b"c")),
        ([(b"a", b"b"), (b"c", b"d")], [], None),
        ([(b"a", b"b")], [], (b"a", b"b")),
    ],
)
def test_resolve_git_header_identity(candidates, metadata, expected) -> None:
    assert _manifest_module()._resolve_git_header_identity(candidates, metadata) == expected


def test_full_patch_records_require_diff_header() -> None:
    assert _manifest_module()._full_patch_file_records(b"--- a/x\n+++ b/x\n") is None


@pytest.mark.parametrize(
    "error", [OSError("no git"), __import__("subprocess").TimeoutExpired("git", 5)]
)
def test_full_patch_records_fail_closed_when_git_unavailable(monkeypatch, error) -> None:
    module = _manifest_module()

    def boom(*args, **kwargs):
        raise error

    monkeypatch.setattr(module.subprocess, "run", boom)
    raw = b"diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-old\n+new\n"
    assert module._full_patch_file_records(raw) is None


def test_full_patch_records_maps_dev_null_to_created_and_deleted_paths() -> None:
    module = _manifest_module()
    created = (
        b"diff --git a/new.py b/new.py\nnew file mode 100644\nindex 0000000..2e65efe\n"
        b"--- /dev/null\n+++ b/new.py\n@@ -0,0 +1 @@\n+a\n"
    )
    deleted = (
        b"diff --git a/old.py b/old.py\ndeleted file mode 100644\nindex 2e65efe..0000000\n"
        b"--- a/old.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-a\n"
    )
    records = module._full_patch_file_records(created + deleted)
    assert records is not None
    assert [(r["from_path"], r["source"]) for r in records] == [
        ("new.py", "new.py"),
        ("old.py", "old.py"),
    ]
    assert records[1]["start"] == len(created)
    assert records[0]["binary"] is False


class _AcceptingGit:
    returncode = 0


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param(b"diff --git garbage\n@@ -1 +1 @@\n-a\n+b\n", id="header_unparseable"),
        pytest.param(b"diff --git a/a b/a\n--- a/a\n@@ -1 +1 @@\n-a\n+b\n", id="from_without_to"),
        pytest.param(
            b'diff --git a/a b/a\n--- a/a\n+++ "b/\\q"\n@@ -1 +1 @@\n-a\n+b\n',
            id="metadata_path_malformed",
        ),
        pytest.param(
            b"diff --git a/a b/b\nrename from a\nrename to b\nrename to c\n",
            id="rename_unbalanced",
        ),
        pytest.param(
            b"diff --git a/a b/b\ncopy from a\ncopy to b\ncopy from c\n", id="copy_unbalanced"
        ),
        pytest.param(
            b'diff --git "a/\\377" "b/\\377"\nold mode 100644\nnew mode 100755\n',
            id="non_utf8_quoted_path",
        ),
        pytest.param(
            b"diff --git a/\xff b/\xff\nold mode 100644\nnew mode 100755\n",
            id="non_utf8_unquoted_path",
        ),
        pytest.param(b"diff --git a/ b/\nold mode 100644\nnew mode 100755\n", id="empty_path"),
    ],
)
def test_full_patch_records_reject_ambiguous_spans(monkeypatch, raw: bytes) -> None:
    module = _manifest_module()
    monkeypatch.setattr(module.subprocess, "run", lambda *a, **k: _AcceptingGit())
    assert module._full_patch_file_records(raw) is None


def test_full_patch_records_accept_quoted_header_when_git_accepts(monkeypatch) -> None:
    module = _manifest_module()
    monkeypatch.setattr(module.subprocess, "run", lambda *a, **k: _AcceptingGit())
    raw = b"diff --git a/a b/a\nold mode 100644\nnew mode 100755\n"
    records = module._full_patch_file_records(raw)
    assert records is not None and records[0]["source"] == "a"


_ONE_FILE_PATCH = b"diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-old\n+new\n"


def _artifact_for(raw: bytes) -> dict:
    canonical = raw[:-1] if raw.endswith(b"\n") else raw
    return {
        "source": "verifier-pr-diff.patch",
        "status": "included",
        "encoding": "utf-8",
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "chars": len(canonical.decode("utf-8", errors="replace")),
    }


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"status": "truncated"}, "full_diff_artifact:truncated"),
        ({"source": "other.patch"}, "full_diff_artifact:source_unrecognized"),
        ({"encoding": "latin-1"}, "full_diff_artifact:encoding_unrecognized"),
        ({"bytes": 1}, "full_diff_artifact:byte_count_mismatch"),
        ({"sha256": "not-a-digest"}, "full_diff_artifact:sha256_mismatch"),
        ({"chars": 3}, "full_diff_artifact:character_count_mismatch"),
    ],
)
def test_verified_full_diff_rejects_artifact_metadata(change: dict, expected: str) -> None:
    artifact = _artifact_for(_ONE_FILE_PATCH) | change
    assert _manifest_module()._verified_full_diff_changed_code(artifact, [], _ONE_FILE_PATCH) == (
        False,
        [expected],
    )


def test_verified_full_diff_requires_raw_bytes() -> None:
    assert _manifest_module()._verified_full_diff_changed_code({}, [], None) == (
        False,
        ["full_diff_artifact:raw_bytes_unavailable"],
    )


def test_verified_full_diff_rejects_non_utf8_bytes() -> None:
    raw = b"diff --git a/a b/a\n\xff\n"
    assert _manifest_module()._verified_full_diff_changed_code(_artifact_for(raw), [], raw) == (
        False,
        ["full_diff_artifact:utf8_decode_failed"],
    )


def test_verified_full_diff_rejects_empty_canonical_text() -> None:
    raw = b"\n"
    artifact = _artifact_for(raw) | {"chars": 0}
    assert _manifest_module()._verified_full_diff_changed_code(artifact, [], raw) == (
        False,
        ["full_diff_artifact:character_count_mismatch"],
    )


def test_verified_full_diff_rejects_unparseable_inventory() -> None:
    raw = b"not a patch\n"
    assert _manifest_module()._verified_full_diff_changed_code(_artifact_for(raw), [], raw) == (
        False,
        ["full_diff_artifact:file_inventory_malformed"],
    )


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        ([], "changed_code:record_malformed"),
        (
            {"source": "a.py", "start": "0", "end": 10},
            "changed_code:a.py:full_patch_span_malformed",
        ),
        ({"start": True, "end": 10}, "changed_code:changed_code:full_patch_span_malformed"),
    ],
)
def test_verified_full_diff_rejects_malformed_span_records(record, expected: str) -> None:
    ok, gaps = _manifest_module()._verified_full_diff_changed_code(
        _artifact_for(_ONE_FILE_PATCH), [record], _ONE_FILE_PATCH
    )
    assert ok is False
    assert gaps == [expected, "changed_code:full_patch_record_coverage_mismatch"]


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        ({"status": "truncated"}, True),
        ({"status": "omitted"}, True),
        ({"status": "truncated", "reason": "budget"}, False),
        ({"status": "unavailable"}, False),
        ({"status": "unavailable", "failure_kinds": ["transport", "expired"]}, True),
        ({"status": "unavailable", "failure_kinds": []}, False),
        ({"status": "unavailable", "failure_kinds": "transport"}, False),
        ({"status": "unavailable", "failure_kinds": ["transport", "decode"]}, False),
        ({"status": "unavailable", "failure_kinds": [7]}, False),
    ],
)
def test_evidence_availability_only_requires_typed_kinds(record: dict, expected: bool) -> None:
    assert _manifest_module()._evidence_availability_only(record) is expected


def test_unknown_optional_evidence_channel_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown optional evidence channel"):
        build_capture_obligation_manifest(
            _context_block(_complete_coverage()), optional_evidence_channels=frozenset({"logs"})
        )


def test_optional_channel_availability_gap_is_useful_not_blocking() -> None:
    coverage = _complete_coverage()
    coverage["acceptance_evidence_sources"] = [
        {
            "source": "pr-comments",
            "status": "unavailable",
            "channel": "comments",
            "failure_kinds": ["transport"],
        },
        {
            "source": "required-log",
            "status": "unavailable",
            "channel": "artifacts",
            "required_material": True,
            "failure_kinds": ["transport"],
        },
    ]
    manifest = build_capture_obligation_manifest(
        _context_block(coverage), optional_evidence_channels=frozenset({"comments", "artifacts"})
    )
    assert manifest["gaps"] == ["acceptance_evidence:required-log:unavailable"]
    assert manifest["sufficient"] is False
    assert manifest["capture_complete"] is False
    assert manifest["screening_policy"] == "action-minimum-evaluate/v1"
    assert manifest["capture_gaps"] == [
        "acceptance_evidence:required-log:unavailable",
        "acceptance_evidence:pr-comments:unavailable",
    ]
    assert manifest["optional_evidence"] == [
        {
            "source": "pr-comments",
            "channel": "comments",
            "necessity": "useful",
            "status": "unavailable",
        }
    ]


def test_recovered_artifact_capture_waives_truncated_evidence(monkeypatch) -> None:
    module = _manifest_module()
    coverage = _complete_coverage()
    coverage["acceptance_evidence_sources"] = [
        {"source": "artifact:logs", "status": "truncated", "included_chars": 1, "total_chars": 9}
    ]
    calls = []

    def fake_load(cov, directory):
        calls.append(directory)
        return {}, {"artifact:logs"}

    monkeypatch.setattr(module, "load_artifact_capture", fake_load)
    monkeypatch.setenv("VERIFIER_EVIDENCE_CAPTURE_DIR", "/captured")
    monkeypatch.setenv("VERIFIER_SEMANTIC_MODE", "1")
    manifest = build_capture_obligation_manifest(_context_block(coverage))
    assert calls == [module.Path("/captured")]
    assert manifest["sufficient"] is True
    monkeypatch.setenv("VERIFIER_SEMANTIC_MODE", "0")
    manifest = build_capture_obligation_manifest(_context_block(coverage))
    assert manifest["gaps"] == ["acceptance_evidence:artifact:logs:truncated"]


def test_artifact_capture_failure_is_a_gap(monkeypatch) -> None:
    module = _manifest_module()

    def fake_load(cov, directory):
        raise ValueError("retained artifact capture is malformed")

    monkeypatch.setattr(module, "load_artifact_capture", fake_load)
    monkeypatch.setenv("VERIFIER_EVIDENCE_CAPTURE_DIR", "/captured")
    monkeypatch.setenv("VERIFIER_SEMANTIC_MODE", "1")
    manifest = build_capture_obligation_manifest(_context_block(_complete_coverage()))
    assert manifest["sufficient"] is False
    assert manifest["gaps"] == ["artifact_raw_capture:retained artifact capture is malformed"]


def _git_binary_patch(tmp_path, name: str) -> bytes:
    import subprocess

    def git(*args: str) -> bytes:
        return subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True).stdout

    git("init", "-q")
    git("config", "user.email", "capture@example.test")
    git("config", "user.name", "Capture")
    target = tmp_path / name
    target.write_bytes(b"\x1f\x8bbefore\x00")
    git("add", name)
    git("commit", "-qm", "base")
    target.write_bytes(b"\x1f\x8bafter\x00\xff")
    return git("diff", "--binary")


def test_gzip_asset_views_waive_binary_changed_code(tmp_path, monkeypatch) -> None:
    import tools.verifier_gzip_assets as gzip_assets

    raw_patch = _git_binary_patch(tmp_path, "evidence.gz")
    coverage = _coverage_for_raw_file_records(raw_patch)
    coverage["gzip_asset_sources"] = [{"source": "evidence.gz"}]
    monkeypatch.setattr(
        gzip_assets, "review_assets", lambda cov, raw, context: {"evidence.gz": {"text": "x"}}
    )
    manifest = build_capture_obligation_manifest(
        _context_block(coverage), full_diff_bytes=raw_patch
    )
    assert manifest["gaps"] == []
    assert manifest["sufficient"] is True
    assert manifest["binary_evidence_representations"] == ["evidence.gz"]
    assert manifest["obligations"][0]["status"] == "truncated"
    monkeypatch.setattr(gzip_assets, "review_assets", lambda cov, raw, context: {})
    unrepresented = build_capture_obligation_manifest(
        _context_block(coverage), full_diff_bytes=raw_patch
    )
    assert unrepresented["gaps"] == [
        "changed_code:full_patch_binary_unavailable",
        "changed_code:evidence.gz:truncated",
    ]


def test_gzip_asset_review_failure_is_a_gap(monkeypatch) -> None:
    import tools.verifier_gzip_assets as gzip_assets

    def boom(cov, raw, context):
        raise ValueError("gzip asset is malformed")

    coverage = _complete_coverage()
    coverage["gzip_asset_sources"] = [{"source": "evidence.gz"}]
    monkeypatch.setattr(gzip_assets, "review_assets", boom)
    manifest = build_capture_obligation_manifest(
        _context_block(coverage), full_diff_bytes=b"proof\n"
    )
    assert manifest["gaps"] == ["gzip_asset_capture:gzip asset is malformed"]
    assert "binary_evidence_representations" not in manifest


def test_truncated_changed_code_without_artifact_record_is_a_gap() -> None:
    coverage = _complete_coverage()
    coverage["changed_code_sources"][0]["status"] = "truncated"
    coverage["full_diff_artifact"] = "verifier-pr-diff.patch"
    manifest = build_capture_obligation_manifest(_context_block(coverage))
    assert manifest["gaps"].count("full_diff_artifact_missing_or_malformed") == 2
    assert "changed_code:a.py:truncated" in manifest["gaps"]


@pytest.mark.parametrize(
    "inputs",
    [{"": b"x"}, {"context": "text"}, {1: b"x"}],
)
def test_byte_inventory_rejects_malformed_inputs(inputs) -> None:
    with pytest.raises(ValueError, match="capture byte inventory input is malformed"):
        _manifest_module().build_capture_byte_inventory(inputs)


def test_record_includes_artifact_capture_bytes(tmp_path, monkeypatch) -> None:
    module = _manifest_module()
    monkeypatch.setattr(
        module, "load_artifact_capture", lambda cov, d: ({"artifact:logs": b"log"}, set())
    )
    monkeypatch.setenv("VERIFIER_EVIDENCE_CAPTURE_DIR", str(tmp_path / "capture"))
    monkeypatch.delenv("VERIFIER_SEMANTIC_MODE", raising=False)
    context = tmp_path / "context.md"
    context.write_text(_context_block(_complete_coverage()))
    manifest = module.record_capture_obligations(context)
    assert manifest["sufficient"] is True
    inventory = json.loads((tmp_path / "verifier-capture-byte-inventory.json").read_text())
    assert [item["input"] for item in inventory["inputs"]] == ["artifact:logs", "context"]
    assert inventory["inputs"][0]["sha256"] == hashlib.sha256(b"log").hexdigest()


@pytest.mark.parametrize("semantic_mode", ["0", "1"])
def test_record_artifact_capture_failure_marks_insufficient(
    tmp_path, monkeypatch, semantic_mode: str
) -> None:
    module = _manifest_module()

    def boom(cov, directory):
        raise OSError("capture dir unreadable")

    monkeypatch.setattr(module, "load_artifact_capture", boom)
    monkeypatch.setenv("VERIFIER_EVIDENCE_CAPTURE_DIR", str(tmp_path / "capture"))
    monkeypatch.setenv("VERIFIER_SEMANTIC_MODE", semantic_mode)
    context = tmp_path / "context.md"
    context.write_text(_context_block(_complete_coverage()))
    manifest = module.record_capture_obligations(context)
    # Exactly one gap whether or not the semantic-mode build already recorded it.
    assert manifest["gaps"] == ["artifact_raw_capture:capture dir unreadable"]
    assert manifest["sufficient"] is False
    written = json.loads((tmp_path / "verifier-capture-obligation-manifest.json").read_text())
    assert written == manifest


def test_record_gzip_capture_failure_marks_insufficient(tmp_path, monkeypatch) -> None:
    import tools.verifier_gzip_assets as gzip_assets

    def boom(*args, **kwargs):
        raise TypeError("gzip record malformed")

    monkeypatch.delenv("VERIFIER_EVIDENCE_CAPTURE_DIR", raising=False)
    monkeypatch.setattr(gzip_assets, "captured_inputs", boom)
    context = tmp_path / "context.md"
    context.write_text(_context_block(_complete_coverage()))
    diff = tmp_path / "diff.patch"
    diff.write_bytes(b"proof\n")
    manifest = _manifest_module().record_capture_obligations(context, diff_path=diff)
    assert manifest["gaps"] == ["gzip_asset_capture:gzip record malformed"]
    assert manifest["sufficient"] is False


def _snapshot_case(tmp_path):
    context = tmp_path / "context.md"
    context.write_text(_context_block(_complete_coverage()))
    diff = tmp_path / "diff.patch"
    diff.write_bytes(b"proof\n")
    snapshot = {
        "schema": "workflows-verifier-input-snapshot/v1",
        "context_sha256": hashlib.sha256(context.read_bytes()).hexdigest(),
        "diff_sha256": hashlib.sha256(b"proof\n").hexdigest(),
    }
    return context, diff, snapshot


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"schema": "other/v1"}, "context does not match the verifier input snapshot"),
        ({"context_sha256": "0" * 64}, "context does not match the verifier input snapshot"),
        ({"diff_sha256": "0" * 64}, "diff does not match the verifier input snapshot"),
        (
            {"capture_obligations": {"sufficient": True}},
            "capture obligations do not match the verifier input snapshot",
        ),
    ],
)
def test_record_rejects_mismatched_snapshot(tmp_path, monkeypatch, change, message) -> None:
    monkeypatch.delenv("VERIFIER_EVIDENCE_CAPTURE_DIR", raising=False)
    context, diff, snapshot = _snapshot_case(tmp_path)
    snapshot_path = tmp_path / "verifier-input-manifest.json"
    snapshot_path.write_text(json.dumps(snapshot | change))
    before = snapshot_path.read_bytes()
    with pytest.raises(ValueError, match=message):
        _manifest_module().record_capture_obligations(context, diff_path=diff)
    assert snapshot_path.read_bytes() == before
    assert not (tmp_path / "verifier-capture-obligation-manifest.json").exists()


def test_record_rejects_non_object_snapshot(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("VERIFIER_EVIDENCE_CAPTURE_DIR", raising=False)
    context, _, _ = _snapshot_case(tmp_path)
    (tmp_path / "verifier-input-manifest.json").write_text("[]")
    with pytest.raises(ValueError, match="context does not match the verifier input snapshot"):
        _manifest_module().record_capture_obligations(context)
