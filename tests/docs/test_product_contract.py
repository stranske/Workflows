"""Keep the product contract's owning files and commands real (#6037)."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACT = REPO_ROOT / "docs" / "PRODUCT_CONTRACT.md"
TABLE_HEADING = "## Core functions"
COMMAND_COLUMN = "Command or production run"
OWNING_COLUMN = "Owning files"


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _contract_rows(text: str) -> list[dict[str, str]]:
    section = text[text.index(TABLE_HEADING) :]
    lines = [line for line in section.splitlines()[1:] if line.startswith("|")]
    header = _cells(lines[0])
    rows = [dict(zip(header, _cells(line), strict=True)) for line in lines[2:]]
    return rows


def _owning_paths(cell: str) -> list[str]:
    return re.findall(r"`([^`]+)`", cell)


def _contract_problems(text: str, root: Path) -> list[str]:
    problems: list[str] = []
    rows = _contract_rows(text)
    if not rows:
        problems.append("contract table has no rows")
    for row in rows:
        function = row.get("Function", "<unnamed>")
        if not re.search(r"`[^`]+`", row.get(COMMAND_COLUMN, "")):
            problems.append(f"{function}: no command or production run")
        paths = _owning_paths(row.get(OWNING_COLUMN, ""))
        if not paths:
            problems.append(f"{function}: no owning files")
        for path in paths:
            if not (root / path).exists():
                problems.append(f"{function}: owning file {path} does not exist")
    return problems


def test_contract_rows_name_existing_files() -> None:
    text = CONTRACT.read_text(encoding="utf-8")
    rows = _contract_rows(text)
    assert len(rows) == 11, f"expected 11 core functions, found {len(rows)}"
    assert _contract_problems(text, REPO_ROOT) == []


def test_contract_check_reports_missing_file_and_missing_command() -> None:
    text = (
        f"{TABLE_HEADING}\n\n"
        f"| Function | User | Observable result | {COMMAND_COLUMN} | {OWNING_COLUMN} |\n"
        "|---|---|---|---|---|\n"
        "| Gone | Maintainer | Nothing | none | `scripts/does_not_exist.py` |\n"
    )
    assert _contract_problems(text, REPO_ROOT) == [
        "Gone: no command or production run",
        "Gone: owning file scripts/does_not_exist.py does not exist",
    ]


def test_contract_check_reports_empty_owning_files() -> None:
    text = (
        f"{TABLE_HEADING}\n\n"
        f"| Function | User | Observable result | {COMMAND_COLUMN} | {OWNING_COLUMN} |\n"
        "|---|---|---|---|---|\n"
        "| Orphan | Maintainer | Something | `make it` | |\n"
    )
    assert _contract_problems(text, REPO_ROOT) == ["Orphan: no owning files"]


def test_contract_is_linked_from_readmes() -> None:
    assert "docs/PRODUCT_CONTRACT.md" in (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "(PRODUCT_CONTRACT.md)" in (REPO_ROOT / "docs" / "README.md").read_text(encoding="utf-8")
