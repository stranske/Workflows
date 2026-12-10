"""Tests for scripts/interop_identity.py."""

from __future__ import annotations

import ast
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
    assert data["readers"][-1] == "stranske/Pension-Data"
