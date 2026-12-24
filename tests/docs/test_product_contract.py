"""Validate docs/PRODUCT_CONTRACT.md against the repository tree.

Every core function row in docs/PRODUCT_CONTRACT.md must name a verification
command or run and reference only existing repository files in its owning-files
column.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "docs/PRODUCT_CONTRACT.md"

EXPECTED_HEADERS = (
    "Function",
    "User",
    "Observable result",
    "Command or run",
    "Owning files",
)

PLACEHOLDER_VALUES = {"", "-", "--", "n/a", "na", "tbd", "todo", "none"}

_BACKTICK_RE = re.compile(r"`([^`]+)`")
_MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


@dataclass(frozen=True)
class ContractRow:
    function: str
    user: str
    observable_result: str
    command_or_run: str
    owning_files_raw: str

    @property
    def owning_files(self) -> tuple[str, ...]:
        paths: list[str] = []
        for match in _BACKTICK_RE.findall(self.owning_files_raw):
            candidate = match.strip()
            if candidate and candidate not in paths:
                paths.append(candidate)
        if not paths:
            for match in _MD_LINK_RE.findall(self.owning_files_raw):
                candidate = match.strip().split("#", 1)[0]
                if candidate and candidate not in paths:
                    paths.append(candidate)
        return tuple(paths)


def _split_markdown_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def parse_contract_rows(markdown_text: str) -> list[ContractRow]:
    """Parse the Core functions table from PRODUCT_CONTRACT.md text."""
    marker = "## Core functions"
    assert marker in markdown_text, f"Missing '{marker}' section in {CONTRACT}"
    section = markdown_text.split(marker, 1)[1]
    if "\n## " in section:
        section = section.split("\n## ", 1)[0]

    table_lines = [line.strip() for line in section.splitlines() if line.strip().startswith("|")]
    assert len(table_lines) >= 3, "Core functions table must have header, separator, and rows"

    headers = tuple(_split_markdown_row(table_lines[0]))
    assert (
        headers == EXPECTED_HEADERS
    ), f"Unexpected contract table headers: {headers!r}; expected {EXPECTED_HEADERS!r}"

    rows: list[ContractRow] = []
    for line in table_lines[2:]:
        cells = _split_markdown_row(line)
        assert len(cells) == len(EXPECTED_HEADERS), (
            f"Malformed contract table row ({len(cells)} cells, expected {len(EXPECTED_HEADERS)}): "
            f"{line}"
        )
        rows.append(
            ContractRow(
                function=cells[0],
                user=cells[1],
                observable_result=cells[2],
                command_or_run=cells[3],
                owning_files_raw=cells[4],
            )
        )
    return rows


def find_contract_violations(rows: list[ContractRow], repo_root: Path = ROOT) -> list[str]:
    """Return human-readable validation errors across all contract rows."""
    violations: list[str] = []
    root_resolved = repo_root.resolve()

    for row in rows:
        if row.function.strip().lower() in PLACEHOLDER_VALUES:
            violations.append("Contract row is missing a function name")
        if row.user.strip().lower() in PLACEHOLDER_VALUES:
            violations.append(f"{row.function!r}: missing user")
        if row.observable_result.strip().lower() in PLACEHOLDER_VALUES:
            violations.append(f"{row.function!r}: missing observable result")
        if row.command_or_run.strip().lower() in PLACEHOLDER_VALUES:
            violations.append(f"{row.function!r}: missing command or run")

        owning_files = row.owning_files
        if not owning_files:
            violations.append(f"{row.function!r}: owning-files column names no file paths")
            continue

        for rel_path in owning_files:
            if rel_path.startswith(("http://", "https://", "/")):
                violations.append(
                    f"{row.function!r}: owning path must be repo-relative, got {rel_path!r}"
                )
                continue
            target = (repo_root / rel_path).resolve()
            if not target.is_relative_to(root_resolved):
                violations.append(
                    f"{row.function!r}: owning path escapes repository root: {rel_path!r}"
                )
                continue
            if not target.exists():
                violations.append(f"{row.function!r}: owning file does not exist: {rel_path!r}")

    return violations


def test_contract_rows_name_existing_files() -> None:
    assert CONTRACT.is_file(), f"Missing product contract: {CONTRACT}"
    rows = parse_contract_rows(CONTRACT.read_text(encoding="utf-8"))
    assert len(rows) >= 11, f"Expected at least 11 core function rows, found {len(rows)}"
    violations = find_contract_violations(rows, repo_root=ROOT)
    assert violations == [], "Product contract validation failed:\n- " + "\n- ".join(violations)


def test_readme_and_docs_index_link_product_contract() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    docs_index = (ROOT / "docs/README.md").read_text(encoding="utf-8")
    assert "docs/PRODUCT_CONTRACT.md" in readme
    assert "PRODUCT_CONTRACT.md" in docs_index


def test_validator_rejects_missing_file_and_missing_command() -> None:
    rows = [
        ContractRow(
            function="Broken function",
            user="Maintainer",
            observable_result="Expected output",
            command_or_run="",
            owning_files_raw="`scripts/does_not_exist_for_test.py`",
        )
    ]
    violations = find_contract_violations(rows, repo_root=ROOT)
    assert any("missing command or run" in msg for msg in violations)
    assert any("scripts/does_not_exist_for_test.py" in msg for msg in violations)
