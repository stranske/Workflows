#!/usr/bin/env python3
"""Merge integration-template coverage omit patterns into a consumer pyproject.

``maint-69-sync-integration-repo`` pin-syncs ``pyproject.toml`` but does not
replace the file. Integration-Tests therefore keeps a consumer-owned
``[tool.coverage.run]`` table. Full-coverage jobs measure imported synced
``scripts/`` / ``tools/`` boilerplate and fail the reusable 70% floor unless
those paths stay omitted.

This helper merges omit entries from the integration template (source of truth)
into the consumer pyproject while preserving other keys such as ``branch``.

Stdlib-only (no tomlkit) so maint-69 can run it without installing extras.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python <3.11
    import tomli as tomllib  # type: ignore[no-redef]


DEFAULT_TEMPLATE = (
    Path(__file__).resolve().parents[2] / "templates" / "integration-repo" / "pyproject.toml"
)

_OMIT_KEY_RE = re.compile(r"""(?:omit|"omit"|'omit')[ \t]*=[ \t]*""")


def _skip_toml_string(content: str, start: int) -> int:
    """Return index immediately after the TOML string starting at ``start``."""
    length = len(content)
    if content.startswith('"""', start):
        idx = start + 3
        while idx < length:
            ch = content[idx]
            if ch == "\\":
                idx += 2
                continue
            if content.startswith('"""', idx):
                end = idx + 3
                while end < length and end < idx + 5 and content[end] == '"':
                    end += 1
                return end
            idx += 1
        return length

    if content.startswith("'''", start):
        idx = start + 3
        while idx < length:
            if content.startswith("'''", idx):
                end = idx + 3
                while end < length and end < idx + 5 and content[end] == "'":
                    end += 1
                return end
            idx += 1
        return length

    quote = content[start]
    idx = start + 1
    while idx < length:
        ch = content[idx]
        if quote == '"' and ch == "\\":
            if idx + 1 < length and content[idx + 1] in "\r\n":
                return idx + 1
            idx += 2
            continue
        if ch == quote:
            return idx + 1
        if ch in "\r\n":
            return idx
        idx += 1
    return length


def _line_end(content: str, start: int) -> int:
    """Return index of the next CR/LF or EOF starting from ``start``."""
    length = len(content)
    idx = start
    while idx < length and content[idx] not in "\r\n":
        idx += 1
    return idx


def _is_coverage_run_header(header_line: str) -> bool:
    """Return True iff ``header_line`` declares the ``[tool.coverage.run]`` table."""
    try:
        parsed = tomllib.loads(header_line)
    except tomllib.TOMLDecodeError:
        return False
    return parsed == {"tool": {"coverage": {"run": {}}}}


def _find_coverage_run_section(content: str) -> tuple[int, int] | None:
    """Return ``(header_end, section_end)`` for ``[tool.coverage.run]``, or ``None``.

    Tracks TOML lexical state across physical lines so lines starting with ``[``
    inside multiline strings, arrays, or inline tables are never mistaken for
    table headers.
    """
    length = len(content)
    idx = 0
    line_start = 0
    at_line_start = True
    bracket_depth = 0
    brace_depth = 0
    run_header_end: int | None = None

    while idx < length:
        ch = content[idx]
        if ch == "\n":
            idx += 1
            line_start = idx
            at_line_start = True
            continue
        if ch == "\r":
            idx += 1
            continue
        if at_line_start and ch in " \t":
            idx += 1
            continue
        if ch == "#":
            idx = _line_end(content, idx)
            at_line_start = False
            continue
        if ch in ('"', "'"):
            idx = _skip_toml_string(content, idx)
            at_line_start = False
            continue
        if at_line_start and bracket_depth == 0 and brace_depth == 0 and ch == "[":
            header_end = _line_end(content, idx)
            if run_header_end is not None:
                return (run_header_end, line_start)
            if _is_coverage_run_header(content[line_start:header_end]):
                run_header_end = header_end
            idx = header_end
            at_line_start = False
            continue

        at_line_start = False
        if ch == "[":
            bracket_depth += 1
        elif ch == "]":
            bracket_depth = max(0, bracket_depth - 1)
        elif ch == "{":
            brace_depth += 1
        elif ch == "}":
            brace_depth = max(0, brace_depth - 1)
        idx += 1

    if run_header_end is not None:
        return (run_header_end, length)
    return None


def _scan_toml_array_end(content: str, array_start: int, end: int) -> int | None:
    """Return index immediately after the closing ``]`` of the array at ``array_start``."""
    idx = array_start
    depth = 0
    while idx < end:
        ch = content[idx]
        if ch == "#":
            idx = min(end, _line_end(content, idx))
            continue
        if ch in ('"', "'"):
            idx = min(end, _skip_toml_string(content, idx))
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return idx + 1
        idx += 1
    return None


def _find_omit_array_span(content: str, start: int, end: int) -> tuple[int, int] | None:
    """Return ``(array_start, array_end)`` for top-level ``omit = [...]`` in ``content[start:end]``."""
    idx = start
    at_line_start = True
    bracket_depth = 0
    brace_depth = 0

    while idx < end:
        ch = content[idx]
        if ch == "\n":
            idx += 1
            at_line_start = True
            continue
        if ch == "\r":
            idx += 1
            continue
        if at_line_start and ch in " \t":
            idx += 1
            continue
        if ch == "#":
            idx = min(end, _line_end(content, idx))
            at_line_start = False
            continue
        if at_line_start and bracket_depth == 0 and brace_depth == 0:
            key_match = _OMIT_KEY_RE.match(content, idx, end)
            if key_match and key_match.end() < end and content[key_match.end()] == "[":
                array_start = key_match.end()
                array_end = _scan_toml_array_end(content, array_start, end)
                if array_end is not None:
                    return (array_start, array_end)
        if ch in ('"', "'"):
            idx = min(end, _skip_toml_string(content, idx))
            at_line_start = False
            continue

        at_line_start = False
        if ch == "[":
            bracket_depth += 1
        elif ch == "]":
            bracket_depth = max(0, bracket_depth - 1)
        elif ch == "{":
            brace_depth += 1
        elif ch == "}":
            brace_depth = max(0, brace_depth - 1)
        idx += 1

    return None


def _coverage_omit(document: dict[str, Any]) -> list[str]:
    tool = document.get("tool")
    if not isinstance(tool, dict):
        return []
    coverage = tool.get("coverage")
    if not isinstance(coverage, dict):
        return []
    run = coverage.get("run")
    if not isinstance(run, dict):
        return []
    omit = run.get("omit")
    if not isinstance(omit, list):
        return []
    return [str(item) for item in omit]


def required_omit_patterns(template_path: Path) -> list[str]:
    """Return omit patterns declared by the integration template."""
    data = tomllib.loads(template_path.read_text(encoding="utf-8"))
    patterns = _coverage_omit(data)
    if not patterns:
        raise SystemExit(f"template {template_path} has no [tool.coverage.run] omit entries")
    return patterns


def merge_omit_patterns(existing: list[str], required: list[str]) -> list[str]:
    """Union required patterns into existing, preserving order and uniqueness."""
    seen: set[str] = set()
    merged: list[str] = []
    for item in [*existing, *required]:
        if item in seen:
            continue
        seen.add(item)
        merged.append(item)
    return merged


def _format_omit_array(patterns: list[str]) -> str:
    # json.dumps yields a valid escaped TOML basic string (quotes, backslashes, controls).
    inner = ",\n".join(f"    {json.dumps(item, ensure_ascii=False)}" for item in patterns)
    return f"[\n{inner},\n]"


def _replace_or_insert_omit(content: str, patterns: list[str]) -> str:
    formatted = _format_omit_array(patterns)
    section = _find_coverage_run_section(content)
    if section is None:
        block = f"\n[tool.coverage.run]\nomit = {formatted}\n"
        return content.rstrip() + "\n" + block

    # Scope every search to the [tool.coverage.run] table so another table's omit
    # (e.g. [tool.coverage.report]) is never touched, whatever the table order.
    section_start, section_end = section
    span = _find_omit_array_span(content, section_start, section_end)
    if span is not None:
        array_start, array_end = span
        return content[:array_start] + formatted + content[array_end:]

    return content[:section_start] + f"\nomit = {formatted}" + content[section_start:]


def apply_coverage_omit(target_path: Path, required: list[str], *, apply: bool) -> list[str]:
    """Ensure ``required`` omit patterns exist in ``target_path``.

    Returns the list of patterns that were missing before the merge.
    """
    text = target_path.read_text(encoding="utf-8")
    data = tomllib.loads(text)
    existing = _coverage_omit(data)
    merged = merge_omit_patterns(existing, required)
    missing = [item for item in required if item not in existing]
    if not missing:
        return []

    if not apply:
        return missing

    updated = _replace_or_insert_omit(text, merged)
    # Validate round-trip before writing.
    parsed = tomllib.loads(updated)
    if _coverage_omit(parsed) != merged:
        raise SystemExit(f"failed to merge coverage omit into {target_path}")
    target_path.write_text(updated, encoding="utf-8")
    return missing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Merge integration-template coverage omit patterns into a pyproject.toml"
    )
    parser.add_argument(
        "--template",
        type=Path,
        default=DEFAULT_TEMPLATE,
        help="Path to templates/integration-repo/pyproject.toml",
    )
    parser.add_argument(
        "--pyproject",
        type=Path,
        required=True,
        help="Consumer pyproject.toml to update",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write merged omit patterns (default: report only)",
    )
    args = parser.parse_args(argv)

    if not args.template.is_file():
        print(f"template not found: {args.template}", file=sys.stderr)
        return 2
    if not args.pyproject.is_file():
        print(f"pyproject not found: {args.pyproject}", file=sys.stderr)
        return 2

    required = required_omit_patterns(args.template)
    missing = apply_coverage_omit(args.pyproject, required, apply=args.apply)
    if not missing:
        print(f"✅ Coverage omit already includes template patterns in {args.pyproject}")
        return 0

    action = "Applied" if args.apply else "Would apply"
    print(f"{action} coverage omit patterns to {args.pyproject}: {', '.join(missing)}")
    return 0 if args.apply else 1


if __name__ == "__main__":
    raise SystemExit(main())
