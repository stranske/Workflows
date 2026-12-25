"""Validate docs/PRODUCT_CONTRACT.md against the repository tree.

Every core function row in docs/PRODUCT_CONTRACT.md must name a verification
command or run and reference only existing repository files in its owning-files
column.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "docs/PRODUCT_CONTRACT.md"

EXPECTED_HEADERS = (
    "Function",
    "User",
    "Observable result",
    "Command or run",
    "Owning files",
)

PLACEHOLDER_VALUES = {"", "-", "--", "–", "—", "n/a", "na", "tbd", "todo", "none"}

_BACKTICK_RE = re.compile(r"`([^`]+)`")
_MD_LINK_RE = re.compile(r"(?<!!)\[[^\]\n]+\]\(([^)\n]+)\)")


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
        for entry in self.owning_files_raw.split(","):
            entry = entry.strip()
            if not entry:
                continue
            if match := _BACKTICK_RE.fullmatch(entry):
                entry = match[1].strip()
            elif match := _MD_LINK_RE.fullmatch(entry):
                entry = match[1].split("#", 1)[0].strip()
            paths.append(entry)
        return tuple(dict.fromkeys(paths))


def _split_markdown_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith(r"\|"):
        stripped = stripped[:-1]

    cells: list[str] = []
    current: list[str] = []
    in_code = False
    idx = 0
    while idx < len(stripped):
        ch = stripped[idx]
        if ch == "\\" and idx + 1 < len(stripped) and stripped[idx + 1] == "|":
            current.append("|")
            idx += 2
            continue
        if ch == "`":
            in_code = not in_code
            current.append(ch)
            idx += 1
            continue
        if ch == "|" and not in_code:
            cells.append("".join(current).strip())
            current = []
            idx += 1
            continue
        current.append(ch)
        idx += 1
    cells.append("".join(current).strip())
    return cells


def parse_contract_rows(markdown_text: str) -> list[ContractRow]:
    """Parse the Core functions table from PRODUCT_CONTRACT.md text."""
    marker = "## Core functions"
    assert marker in markdown_text, f"Missing '{marker}' section in {CONTRACT}"
    section = markdown_text.split(marker, 1)[1]
    if "\n## " in section:
        section = section.split("\n## ", 1)[0]

    lines = iter(section.splitlines())
    header = next((line for line in lines if "|" in line), "")
    headers = tuple(_split_markdown_row(header))
    assert (
        headers == EXPECTED_HEADERS
    ), f"Unexpected contract table headers: {headers!r}; expected {EXPECTED_HEADERS!r}"

    separator = _split_markdown_row(next(lines, ""))
    assert len(separator) == len(headers) and all(
        re.fullmatch(r":?-+:?", cell) for cell in separator
    ), "Core functions table has an invalid separator"

    rows: list[ContractRow] = []
    for line in lines:
        if not line.strip():
            break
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
    assert rows, "Core functions table must have at least one row"
    return rows


def find_contract_violations(rows: list[ContractRow], repo_root: Path = ROOT) -> list[str]:
    """Return human-readable validation errors across all contract rows."""
    violations: list[str] = []
    root_resolved = repo_root.resolve()
    seen_functions: set[str] = set()

    for row in rows:
        function_key = row.function.strip().lower()
        if function_key in PLACEHOLDER_VALUES:
            violations.append("Contract row is missing a function name")
        elif function_key in seen_functions:
            violations.append(f"{row.function!r}: duplicate function row")
        else:
            seen_functions.add(function_key)
        if row.user.strip().lower() in PLACEHOLDER_VALUES:
            violations.append(f"{row.function!r}: missing user")
        if row.observable_result.strip().lower() in PLACEHOLDER_VALUES:
            violations.append(f"{row.function!r}: missing observable result")
        command_or_run = row.command_or_run.strip()
        if match := _BACKTICK_RE.fullmatch(command_or_run):
            command_or_run = match[1].strip()
        if command_or_run.lower() in PLACEHOLDER_VALUES:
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
            if target.is_file():
                continue
            if target.exists():
                violations.append(f"{row.function!r}: owning path must name a file: {rel_path!r}")
            else:
                violations.append(f"{row.function!r}: owning file does not exist: {rel_path!r}")

    return violations


def test_contract_rows_name_existing_files() -> None:
    assert CONTRACT.is_file(), f"Missing product contract: {CONTRACT}"
    rows = parse_contract_rows(CONTRACT.read_text(encoding="utf-8"))
    assert len(rows) >= 11, f"Expected at least 11 core function rows, found {len(rows)}"
    violations = find_contract_violations(rows, repo_root=ROOT)
    assert violations == [], "Product contract validation failed:\n- " + "\n- ".join(violations)


def test_product_contract_deliberate_break_and_revert(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Acceptance gate: break one owning path, named check fails, revert restores pass."""
    original = CONTRACT.read_text(encoding="utf-8")
    contract_copy = tmp_path / CONTRACT.name
    monkeypatch.setitem(globals(), "CONTRACT", contract_copy)

    missing_file = "scripts/__product_contract_gate_deliberate_break__.py"
    owning_files = parse_contract_rows(original)[0].owning_files_raw
    broken, replacements = re.subn(
        rf"(\|[ \t]*){re.escape(owning_files)}([ \t]*\|?[ \t]*)$",
        rf"\g<1>`{missing_file}`\g<2>",
        original,
        count=1,
        flags=re.MULTILINE,
    )
    assert replacements == 1, "Could not replace the contract row's owning-files cell"
    contract_copy.write_text(broken, encoding="utf-8")
    diagnostic = f"owning file does not exist: {missing_file!r}"
    with pytest.raises(AssertionError, match=re.escape(diagnostic)):
        test_contract_rows_name_existing_files()

    contract_copy.write_text(original, encoding="utf-8")
    test_contract_rows_name_existing_files()


@pytest.mark.parametrize("separator", ["", "| --- | --- | --- | --- |"])
def test_parse_contract_rejects_missing_or_malformed_separator(separator: str) -> None:
    markdown = "\n".join(
        [
            "## Core functions",
            "| Function | User | Observable result | Command or run | Owning files |",
            separator,
            "| Compile | Maintainer | Plan | `compile` | `scripts/compiler.py` |",
            "| Validate | Producer | Verdict | `validate` | `scripts/validator.py` |",
        ]
    )

    with pytest.raises(AssertionError, match="Core functions table has an invalid separator"):
        parse_contract_rows(markdown)


def test_parse_contract_includes_rows_without_outer_pipes() -> None:
    markdown = "\n".join(
        [
            "## Core functions",
            "| Function | User | Observable result | Command or run | Owning files |",
            "| --- | --- | --- | --- | --- |",
            "| Compile | Maintainer | Plan | `compile` | `scripts/compiler.py` |",
            "Validate | Producer | Verdict | | `scripts/missing.py`",
        ]
    )

    assert [row.function for row in parse_contract_rows(markdown)] == ["Compile", "Validate"]


@pytest.mark.parametrize("index_path", ["README.md", "docs/README.md"])
def test_readme_and_docs_index_link_product_contract(index_path: str) -> None:
    index = ROOT / index_path
    destination = CONTRACT.relative_to(index.parent).as_posix()
    links = _MD_LINK_RE.findall(index.read_text(encoding="utf-8"))
    assert destination in links, f"{index_path} needs a Markdown link to {destination}"


@pytest.mark.parametrize("command_or_run", ["", "TBD", "` TBD `", "`n/a`"])
def test_validator_rejects_missing_file_and_missing_command(command_or_run: str) -> None:
    rows = [
        ContractRow(
            function="Broken function",
            user="Maintainer",
            observable_result="Expected output",
            command_or_run=command_or_run,
            owning_files_raw="`scripts/does_not_exist_for_test.py`",
        )
    ]
    violations = find_contract_violations(rows, repo_root=ROOT)
    assert any("missing command or run" in msg for msg in violations)
    assert any("scripts/does_not_exist_for_test.py" in msg for msg in violations)


def test_validator_checks_each_owning_path(tmp_path: Path) -> None:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "compiler.py").touch()
    (scripts / "validator.py").touch()
    row = ContractRow(
        function="Compile the sync manifest",
        user="Maintainer",
        observable_result="Deterministic plan",
        command_or_run="`python scripts/compiler.py`",
        owning_files_raw=(
            "`scripts/compiler.py`, [validator](scripts/validator.py#entry), "
            "scripts/missing.py, `scripts/`"
        ),
    )

    assert find_contract_violations([row], repo_root=tmp_path) == [
        "'Compile the sync manifest': owning file does not exist: 'scripts/missing.py'",
        "'Compile the sync manifest': owning path must name a file: 'scripts/'",
    ]


@pytest.mark.parametrize(
    ("command", "owning_file", "diagnostic"),
    [
        ("", "`README.md`", "missing command or run"),
        ("—", "`README.md`", "missing command or run"),
        ("`–`", "`README.md`", "missing command or run"),
        (
            "`check`",
            "`scripts/does_not_exist_sync_manifest_compiler.py`",
            "owning file does not exist: 'scripts/does_not_exist_sync_manifest_compiler.py'",
        ),
    ],
    ids=["missing-command", "em-dash-command", "en-dash-command", "missing-owning-file"],
)
def test_named_contract_check_rejects_invalid_last_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str, owning_file: str, diagnostic: str
) -> None:
    contract = tmp_path / CONTRACT.name
    monkeypatch.setitem(globals(), "CONTRACT", contract)
    document = (
        "## Core functions\n\n"
        "| Function | User | Observable result | Command or run | Owning files |\n"
        "| --- | --- | --- | --- | --- |\n"
    )
    document += "".join(
        f"| Function {index} | Maintainer | Report | `check` | `README.md` |\n"
        for index in range(1, 11)
    )
    contract.write_text(
        document + f"| Last function | Maintainer | Report | {command} | {owning_file} |\n",
        encoding="utf-8",
    )

    with pytest.raises(AssertionError, match=re.escape(diagnostic)):
        test_contract_rows_name_existing_files()

    contract.write_text(
        document + "| Last function | Maintainer | Report | `check` | `README.md` |\n",
        encoding="utf-8",
    )
    test_contract_rows_name_existing_files()


def test_validator_rejects_repo_root_and_duplicate_functions() -> None:
    rows = [
        ContractRow(
            function="Compile the sync manifest",
            user="Maintainer",
            observable_result="Deterministic plan",
            command_or_run="`python scripts/sync_manifest_compiler.py`",
            owning_files_raw="`.`",
        ),
        ContractRow(
            function="compile the sync manifest",
            user="Maintainer",
            observable_result="Deterministic plan",
            command_or_run="`python scripts/sync_manifest_compiler.py`",
            owning_files_raw="`scripts/sync_manifest_compiler.py`",
        ),
    ]
    violations = find_contract_violations(rows, repo_root=ROOT)
    assert any("must name a file" in msg for msg in violations)
    assert any("duplicate function row" in msg for msg in violations)


def test_split_markdown_row_preserves_pipes_in_code_and_escapes() -> None:
    row = (
        "| Run check | Maintainer | Exit 0 | "
        r"`cmd --flag | grep ok` or `a \| b` | `scripts/sync_manifest_compiler.py` |"
    )
    cells = _split_markdown_row(row)
    assert len(cells) == len(EXPECTED_HEADERS)
    assert cells[3] == "`cmd --flag | grep ok` or `a | b`"
