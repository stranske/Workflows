"""render-store/v1 schema: the importer's committed store validates; broken copies do not."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parent.parent.parent
SCHEMA_DIR = ROOT / "docs" / "contracts" / "schemas"
FIXTURES = ROOT / "tests" / "fixtures" / "backplane"
STORE = FIXTURES / "valid_render_store.json"
DOCUMENT_PATHS = FIXTURES / "valid_render_store_document_paths.json"
VALIDATOR = ROOT / "scripts" / "validate_run_contract.py"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _schema() -> dict:
    return _load(SCHEMA_DIR / "render-store-v1.schema.json")


def _registry() -> Registry:
    schema = _schema()
    evidence = _load(SCHEMA_DIR / "evidence-object-v1.schema.json")
    return Registry().with_resources(
        [
            (schema["$id"], Resource.from_contents(schema)),
            (evidence["$id"], Resource.from_contents(evidence)),
        ]
    )


def _errors(document: object, schema: dict | None = None) -> list[str]:
    validator = Draft202012Validator(schema or _schema(), registry=_registry())
    return [error.message for error in validator.iter_errors(document)]


def _first_mention(store: dict) -> dict:
    return store["entries"][0]["mentions"][0]


def _legacy_pointer(store: dict) -> dict:
    """Replace the first mention's native pointer with a valid legacy pointer."""
    pointer = {
        "source_id": "b709931830bf21859bb1819e9b0b8b13428a0971699e33ad73bc401e422bf18f",
        "method": "text",
        "excerpt": "1.75% of aggregate Capital Commitments",
        "page": 1,
    }
    _first_mention(store)["src"] = pointer
    return pointer


def _drop_method(store: dict) -> None:
    del _legacy_pointer(store)["method"]


def _page_zero(store: dict) -> None:
    _legacy_pointer(store)["page"] = 0


INVALID_COPIES: dict[str, Callable[[dict], None]] = {
    "schema_version_removed": lambda s: s.pop("schema_version"),
    "schema_version_v2": lambda s: s.__setitem__("schema_version", "render-store/v2"),
    "fund_removed": lambda s: s.pop("fund"),
    "native_page_negative": lambda s: _first_mention(s)["src"]["locator"].__setitem__("page", -1),
    "unit_empty": lambda s: _first_mention(s).__setitem__("unit", ""),
    "value_string": lambda s: _first_mention(s).__setitem__("value", "1.75%"),
    "step_negative": lambda s: _first_mention(s).__setitem__("step", -1),
    "legacy_method_removed": _drop_method,
    "legacy_page_zero": _page_zero,
}


def test_importer_render_store_fixture_validates() -> None:
    assert _errors(_load(STORE)) == []


def test_render_store_accepts_legacy_pointer() -> None:
    """Control for the legacy cases: the unbroken legacy pointer is valid."""
    store = _load(STORE)
    _legacy_pointer(store)
    assert _errors(store) == []


@pytest.mark.parametrize("mutate", INVALID_COPIES.values(), ids=INVALID_COPIES.keys())
def test_render_store_rejects_invalid_copies(mutate: Callable[[dict], None]) -> None:
    store = _load(STORE)
    mutate(store)
    assert len(_errors(store)) >= 1


def test_render_store_mention_fields_are_optional() -> None:
    store = _load(STORE)
    for entry in store["entries"]:
        for mention in entry.get("mentions", []):
            for field in ("value", "unit", "producer", "step"):
                mention.pop(field, None)
    assert _errors(store) == []


@pytest.mark.parametrize(
    "path",
    [
        "/tmp/x.pdf",
        "../x.pdf",
        "source/../../x.pdf",
        "C:\\x.pdf",
        "..\\outside.pdf",
        "source\\..\\..\\outside.pdf",
    ],
)
def test_document_paths_are_relative(path: str) -> None:
    schema = {"$ref": _schema()["$id"] + "#/$defs/DocumentPaths"}
    assert _errors(_load(DOCUMENT_PATHS), schema) == []
    assert len(_errors({"doc": path}, schema)) >= 1


def test_cli_render_store_mode(tmp_path: Path) -> None:
    ok = subprocess.run(
        [sys.executable, str(VALIDATOR), "--render-store", str(STORE)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok.returncode == 0, ok.stderr
    assert "render-store/v1: 1 file(s) conform to schema" in ok.stdout

    store = _load(STORE)
    del store["fund"]
    no_fund = tmp_path / "render-store.json"
    no_fund.write_text(json.dumps(store), encoding="utf-8")
    bad = subprocess.run(
        [sys.executable, str(VALIDATOR), "--render-store", str(no_fund)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 1
    assert "'fund' is a required property" in bad.stderr


def test_cli_render_store_mode_redacts_rejected_excerpts(tmp_path: Path) -> None:
    secret = "CONFIDENTIAL-" + "x" * 2100
    store = _load(STORE)
    _first_mention(store)["src"]["excerpt"] = secret
    bad_store = tmp_path / "render-store.json"
    bad_store.write_text(json.dumps(store), encoding="utf-8")
    report = tmp_path / "report.json"
    bad = subprocess.run(
        [
            sys.executable,
            str(VALIDATOR),
            "--render-store",
            str(bad_store),
            "--report-json",
            str(report),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 1
    assert "render-store schema validation failed" in bad.stderr
    assert "CONFIDENTIAL" not in bad.stdout + bad.stderr
    assert "CONFIDENTIAL" not in report.read_text(encoding="utf-8")
