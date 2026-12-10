"""Tests for scripts/interop_identity.py."""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path

from scripts import interop_identity as ii

ROOT = Path(__file__).resolve().parents[2]
VECTORS_PATH = ROOT / "docs" / "contracts" / "identity-name-vectors.json"
MODULE_PATH = ROOT / "scripts" / "interop_identity.py"
READERS_PATH = ROOT / "config" / "interop_readers.json"


def test_vectors_give_expected_keys() -> None:
    payload = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
    for vector in payload["vectors"]:
        assert ii.normalize_name(vector["input"]) == vector["key"]


def test_module_uses_standard_library_only() -> None:
    tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= set(sys.stdlib_module_names)


def test_interop_readers_config_lists_pension_data_last() -> None:
    data = json.loads(READERS_PATH.read_text(encoding="utf-8"))
    readers = data["readers"]
    assert "stranske/Pension-Data" in readers
    assert readers[:2] == ["stranske/Manager-Mosaic", "stranske/Deliverable-Render"]
    assert readers.count("stranske/Pension-Data") == 1
    assert "stranske/Manager-Mosaic" in readers
    assert "stranske/Deliverable-Render" in readers
    assert readers.index("stranske/Manager-Mosaic") < readers.index("stranske/Deliverable-Render")
    assert "stranske/Trend_Model_Project" in readers
    assert readers.index("stranske/Pension-Data") < readers.index("stranske/Trend_Model_Project")
    assert len(readers) == 4
    assert len(readers) == len(set(readers))


_SUFFIX_STRIP_LOOP = (
    "    while len(tokens) > 1 and tokens[-1] in _LEGAL_SUFFIXES:\n        tokens.pop()\n"
)


def test_deliberate_break_trailing_suffix_strip_fails_first_vector(tmp_path: Path) -> None:
    """Acceptance: dropping trailing legal-form tokens is required for vector keys."""
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert _SUFFIX_STRIP_LOOP in source
    broken_path = tmp_path / "interop_identity_broken.py"
    broken_path.write_text(source.replace(_SUFFIX_STRIP_LOOP, ""), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("interop_identity_broken", broken_path)
    assert spec is not None and spec.loader is not None
    broken = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(broken)
    first = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))["vectors"][0]
    assert broken.normalize_name(first["input"]) != first["key"]
