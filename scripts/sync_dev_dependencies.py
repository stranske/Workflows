#!/usr/bin/env python3
"""Sync dev tool version pins from autofix-versions.env to dependency surfaces.

This script updates the [project.optional-dependencies] dev section in pyproject.toml,
supported requirements lockfiles, quoted dev-tool installs in
.github/workflows/pages-wasm-demo.yml when that file exists, and (when explicitly
requested) managed .pre-commit-config.yaml hook revisions
to use the pinned versions from the central autofix-versions.env file.

It handles both exact pins (==) and minimum version pins (>=) in pyproject.toml,
converting them to exact pins for reproducibility.

If no dev dependencies section exists, it can create one with --create-if-missing.

Usage:
    python sync_dev_dependencies.py --check           # Verify versions match
    python sync_dev_dependencies.py --apply           # Update pyproject.toml
    python sync_dev_dependencies.py --apply --create-if-missing  # Create dev deps if missing
    python sync_dev_dependencies.py --apply  # Syncs supported requirements lockfiles when present
    python sync_dev_dependencies.py --apply --pre-commit  # Include managed hook revisions
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path
from urllib.parse import urlparse

# Default paths (can be overridden for testing)
PIN_FILE = Path(".github/workflows/autofix-versions.env")
PYPROJECT_FILE = Path("pyproject.toml")
# Direct requirement files can be installed by CI independently of pyproject.
# Keep every supported dev-tool surface aligned with the canonical pin file.
LOCKFILE_FILES = (
    Path("requirements.lock"),
    Path("requirements-dev.lock"),
    Path("requirements-dev.txt"),
)
PRE_COMMIT_FILE = Path(".pre-commit-config.yaml")
# Consumer-owned, but it hardcodes the same dev-tool pins this script publishes.
# Align it when present so a dependency wave cannot leave WASM contract tests
# on the previous pytest. Other consumer workflows stay untouched.
QUOTED_PIN_WORKFLOWS = (Path(".github/workflows/pages-wasm-demo.yml"),)

# The ONE dev-tool package map: autofix-versions.env key -> PyPI package name.
# Every other dev-tool list (update_versions_from_pypi.py, sync_tool_versions.py,
# maint_tool_version_check.py, the Renovate fleet preset's disabled rule) is derived from
# the keys present in autofix-versions.env through this map, and a parity test
# (tests/scripts/test_dev_tool_single_source.py) fails when any of them drifts.
# HYPOTHESIS_VERSION is mapped so a consumer that pins it locally stays aligned; the
# canonical env file deliberately does not pin it.
DEV_TOOL_PACKAGES: dict[str, str] = {
    "RUFF_VERSION": "ruff",
    "BLACK_VERSION": "black",
    "ISORT_VERSION": "isort",
    "MYPY_VERSION": "mypy",
    "PYTEST_VERSION": "pytest",
    "PYTEST_COV_VERSION": "pytest-cov",
    "PYTEST_XDIST_VERSION": "pytest-xdist",
    "COVERAGE_VERSION": "coverage",
    "DOCFORMATTER_VERSION": "docformatter",
    "HYPOTHESIS_VERSION": "hypothesis",
}

# Format: ENV_KEY -> (package_name, optional_alternative_names)
TOOL_MAPPING: dict[str, tuple[str, ...]] = {
    key: (package,) for key, package in DEV_TOOL_PACKAGES.items()
}


def pinned_dev_tools(pins: dict[str, str]) -> dict[str, str]:
    """Return env key -> package for every ``*_VERSION`` key in a parsed pin file.

    Raises ``ValueError`` for a pinned key the package map does not know, so adding a
    tool to autofix-versions.env without naming its package fails loudly instead of
    silently leaving it out of every derived list.
    """
    keys = [key for key in pins if key.endswith("_VERSION")]
    unknown = [key for key in keys if key not in DEV_TOOL_PACKAGES]
    if unknown:
        raise ValueError(
            "autofix-versions.env pins keys with no package in DEV_TOOL_PACKAGES: "
            + ", ".join(sorted(unknown))
        )
    return {key: DEV_TOOL_PACKAGES[key] for key in keys}


# Lock refresh age limit (stranske/Workflows#6136). Renovate's minimumReleaseAge can
# never clear on a whole-lock refresh, so the fleet preset drops it for pip-compile
# lockFileMaintenance and uv enforces the same age while resolving instead. This value
# MUST equal the preset's top-level minimumReleaseAge; tests/workflows/
# test_renovate_fleet_policy.py::test_lock_refresh_age_limit_lives_in_uv ties the two.
UV_EXCLUDE_NEWER = "3 days"
# Dev tools are pinned by autofix-versions.env and may be newer than the limit.
UV_EXCLUDE_NEWER_EXEMPT: tuple[str, ...] = tuple(
    dict.fromkeys(name for names in TOOL_MAPPING.values() for name in names)
)
_UV_TABLE_HEADER = re.compile(r"^\[tool\.uv\][ \t]*(?:#.*)?$", re.MULTILINE)
_UV_SUBTABLE_HEADER = re.compile(r"^\[tool\.uv\.[^\]]+\][ \t]*(?:#.*)?$", re.MULTILINE)
_TABLE_HEADER = re.compile(r"^[ \t]*\[", re.MULTILINE)
_EXCLUDE_NEWER_LINE = re.compile(r"^exclude-newer[ \t]*=.*$", re.MULTILINE)
_CONSTRAINT_LINE = re.compile(
    r"^constraint-dependencies[ \t]*=[ \t]*\[[^\]\n]*\][^\n]*\n?", re.MULTILINE
)
_EXCLUDE_NEWER_PACKAGE_LINE = re.compile(r"^exclude-newer-package[ \t]*=.*$", re.MULTILINE)


def _toml_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return json.dumps(str(value))


def _render_exclude_newer_package(existing: dict[str, object]) -> str:
    merged: dict[str, object] = dict(existing)
    for name in UV_EXCLUDE_NEWER_EXEMPT:
        merged[name] = False
    # Keys are quoted so any package name is a valid TOML key.
    entries = ", ".join(f"{json.dumps(k)} = {_toml_value(v)}" for k, v in merged.items())
    return f"exclude-newer-package = {{ {entries} }}"


def uv_age_limit_block(existing_exempt: dict[str, object] | None = None) -> str:
    """Return the ``[tool.uv]`` table this script appends when a pyproject has none."""
    return (
        "[tool.uv]\n"
        "# Managed by stranske/Workflows (scripts/sync_dev_dependencies.py): lock refreshes\n"
        "# take no release younger than this; Workflows-pinned dev tools are exempt.\n"
        f"exclude-newer = {json.dumps(UV_EXCLUDE_NEWER)}\n"
        f"{_render_exclude_newer_package(existing_exempt or {})}\n"
    )


def sync_uv_age_limit(pyproject_path: Path, apply: bool = False) -> tuple[list[str], list[str]]:
    """Ensure ``[tool.uv]`` carries the fleet lock-refresh age limit.

    Writes ``exclude-newer = UV_EXCLUDE_NEWER`` and an ``exclude-newer-package`` inline
    table exempting every Workflows-pinned dev tool. Consumer-owned exemptions in that
    table are preserved. Returns (changes, errors).
    """
    if not pyproject_path.exists():
        return [], []
    content = pyproject_path.read_text(encoding="utf-8")
    try:
        data = tomllib.loads(content)
    except tomllib.TOMLDecodeError as exc:
        return [], [f"{pyproject_path}: cannot parse TOML ({exc})"]

    uv = data.get("tool", {}).get("uv", {})
    current_limit = uv.get("exclude-newer")
    current_exempt = uv.get("exclude-newer-package", {})
    if not isinstance(current_exempt, dict):
        return [], [f"{pyproject_path}: [tool.uv] exclude-newer-package is not a table"]
    missing = [name for name in UV_EXCLUDE_NEWER_EXEMPT if current_exempt.get(name) is not False]
    if current_limit == UV_EXCLUDE_NEWER and not missing:
        return [], []

    limit_line = f"exclude-newer = {json.dumps(UV_EXCLUDE_NEWER)}"
    package_line = _render_exclude_newer_package(current_exempt)
    header = _UV_TABLE_HEADER.search(content)
    if header is None:
        # ``[tool.uv.pip]`` alone makes ``tool.uv`` non-empty without a ``[tool.uv]`` header. TOML
        # lets the parent table follow its subtables, so the block can still be appended.
        only_subtables = _UV_SUBTABLE_HEADER.search(content) and all(
            isinstance(value, dict) for value in uv.values()
        )
        if uv and not only_subtables:
            return [], [
                f"{pyproject_path}: [tool.uv] is not a plain table header; add "
                f"{limit_line!r} by hand"
            ]
        new_content = content.rstrip("\n") + "\n\n" + uv_age_limit_block(current_exempt)
    else:
        body_start = header.end()
        next_header = _TABLE_HEADER.search(content, body_start)
        body_end = next_header.start() if next_header else len(content)
        body = content[body_start:body_end]
        if "exclude-newer-package" in uv and not _EXCLUDE_NEWER_PACKAGE_LINE.search(body):
            return [], [
                f"{pyproject_path}: [tool.uv] exclude-newer-package is not a one-line "
                "inline table; edit it by hand"
            ]
        if _EXCLUDE_NEWER_LINE.search(body):
            body = _EXCLUDE_NEWER_LINE.sub(limit_line, body, count=1)
        else:
            body = "\n" + limit_line + body
        if _EXCLUDE_NEWER_PACKAGE_LINE.search(body):
            body = _EXCLUDE_NEWER_PACKAGE_LINE.sub(lambda _m: package_line, body, count=1)
        else:
            body = body.replace(limit_line, f"{limit_line}\n{package_line}", 1)
        new_content = content[:body_start] + body + content[body_end:]

    try:
        written = tomllib.loads(new_content).get("tool", {}).get("uv", {})
    except tomllib.TOMLDecodeError as exc:
        return [], [f"{pyproject_path}: [tool.uv] edit would not parse ({exc}); edit it by hand"]
    if written.get("exclude-newer") != UV_EXCLUDE_NEWER or any(
        written.get("exclude-newer-package", {}).get(name) is not False
        for name in UV_EXCLUDE_NEWER_EXEMPT
    ):
        return [], [f"{pyproject_path}: [tool.uv] edit did not take; edit it by hand"]

    if apply:
        pyproject_path.write_text(new_content, encoding="utf-8")
    changes = [f"[tool.uv] exclude-newer: {current_limit or '(unset)'} -> {UV_EXCLUDE_NEWER}"]
    if missing:
        changes.append("[tool.uv] exclude-newer-package: exempt " + ", ".join(missing))
    return changes, []


def _requirement_name(requirement: str) -> str:
    match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", requirement)
    return _normalized_package_name(match.group(1)) if match else ""


def sync_uv_tool_constraints(
    pyproject_path: Path, pins: dict[str, str], apply: bool = False
) -> tuple[list[str], list[str]]:
    """Hold managed tools that are locked but not pinned in pyproject to the fleet version.

    A whole-lock refresh otherwise moves such a tool to its newest release (``coverage``, which
    arrives through pytest-cov, went to 7.18.1), and CI then cannot install the lock beside its
    own pinned tools. uv applies ``constraint-dependencies`` to ``uv pip compile`` and ``uv lock``.
    Consumer-owned constraints are preserved. Returns (changes, errors).
    """
    if not pyproject_path.exists():
        return [], []
    content = pyproject_path.read_text(encoding="utf-8")
    try:
        data = tomllib.loads(content)
    except tomllib.TOMLDecodeError as exc:
        return [], [f"{pyproject_path}: cannot parse TOML ({exc})"]
    if "project" not in data:  # a tool-only pyproject resolves nothing
        return [], []
    project = data["project"]
    declared = list(project.get("dependencies", []))
    for extra in project.get("optional-dependencies", {}).values():
        declared.extend(extra)
    for group in data.get("dependency-groups", {}).values():
        declared.extend(entry for entry in group if isinstance(entry, str))
    pinned = {_requirement_name(entry) for entry in declared if "==" in entry}

    locked: set[str] = set()
    for lock in (Path("requirements.lock"), Path("requirements-dev.lock")):
        if lock.exists():
            locked.update(
                _requirement_name(line)
                for line in lock.read_text(encoding="utf-8").splitlines()
                if line[:1].isalnum()
            )
    if Path("uv.lock").exists():
        packages = tomllib.loads(Path("uv.lock").read_text(encoding="utf-8")).get("package", [])
        locked.update(_normalized_package_name(package["name"]) for package in packages)

    managed = {
        _normalized_package_name(name): pins[key]
        for key, names in TOOL_MAPPING.items()
        if pins.get(key)
        for name in names
    }
    wanted = [
        f"{name}=={version}"
        for name, version in managed.items()
        if name in locked and name not in pinned
    ]
    current = data.get("tool", {}).get("uv", {}).get("constraint-dependencies", [])
    kept = [entry for entry in current if _requirement_name(entry) not in managed]
    updated = [*kept, *wanted]
    if updated == current:
        return [], []

    line = f"constraint-dependencies = {json.dumps(updated)}\n" if updated else ""
    header = _UV_TABLE_HEADER.search(content)
    existing = _CONSTRAINT_LINE.search(content)
    if current and existing is None:
        return [], [
            f"{pyproject_path}: [tool.uv] constraint-dependencies is not a one-line array; "
            "edit it by hand"
        ]
    if existing is not None:
        new_content = content[: existing.start()] + line + content[existing.end() :]
    elif header is not None:
        # After the header line, so the entry cannot land in a following table.
        at = content.find("\n", header.start()) + 1 or len(content)
        prefix = "" if content[:at].endswith("\n") else "\n"
        new_content = content[:at] + prefix + line + content[at:]
    elif apply:
        return [], [f"{pyproject_path}: no [tool.uv] table to hold constraint-dependencies"]
    else:
        new_content = ""
    if apply:
        written = tomllib.loads(new_content).get("tool", {}).get("uv", {})
        if written.get("constraint-dependencies", []) != updated:
            return [], [f"{pyproject_path}: constraint-dependencies edit did not take"]
        pyproject_path.write_text(new_content, encoding="utf-8")
    return [f"[tool.uv] constraint-dependencies: {current} -> {updated}"], []


# Only version pins for tools already governed by autofix-versions.env are managed.
# The rest of a consumer's pre-commit configuration remains consumer-owned.
PRE_COMMIT_REPO_MAPPING = {
    "psf/black": "BLACK_VERSION",
    "astral-sh/ruff-pre-commit": "RUFF_VERSION",
    "charliermarsh/ruff-pre-commit": "RUFF_VERSION",
    "pre-commit/mirrors-mypy": "MYPY_VERSION",
    "pycqa/isort": "ISORT_VERSION",
    "pycqa/docformatter": "DOCFORMATTER_VERSION",
}

# Core dev tools to include when creating a new dev section
# (subset of TOOL_MAPPING - only the most essential ones)
CORE_DEV_TOOLS = [
    "RUFF_VERSION",
    "MYPY_VERSION",
    "PYTEST_VERSION",
    "PYTEST_COV_VERSION",
]

LOCKFILE_PATTERN = re.compile(
    r"^(?P<lead>\s*)(?P<name>[A-Za-z0-9_.-]+)(?P<extras>\[[^]]+\])?"
    r"(?P<specifier>(?:===|==|!=|<=|>=|~=|<|>)[^\s;#]+)?"
    r"(?P<marker>\s*;[^#]+?)?(?P<trail>\s*(?:#.*)?)$"
)


def parse_env_file(path: Path) -> dict[str, str]:
    """Parse the autofix-versions.env file into a dict of key=value pairs."""
    if not path.exists():
        print(f"Warning: Pin file '{path}' not found, skipping version sync")
        return {}

    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()

    return values


def find_dev_dependencies_section(content: str) -> tuple[int, int, str] | None:
    """Find the dev dependencies section in pyproject.toml.

    Returns (start_index, end_index, section_content) or None if not found.
    """
    # Look for [project.optional-dependencies] section with dev = [...]
    # Handle both inline and multi-line formats

    # Pattern for multi-line dev dependencies
    pattern = re.compile(r"^dev\s*=\s*\[\s*\n(.*?)\n\s*\]", re.MULTILINE | re.DOTALL)

    match = pattern.search(content)
    if match:
        return match.start(), match.end(), match.group(0)

    # Try inline format: dev = ["pkg1", "pkg2"]
    # An extras bracket belongs to its quoted requirement, not the array end.
    inline_pattern = re.compile(
        r"""^dev\s*=\s*\[(?:[^\]\n"']|"(?:\\.|[^"\\])*"|'[^']*')*\]""",
        re.MULTILINE,
    )
    match = inline_pattern.search(content)
    if match:
        return match.start(), match.end(), match.group(0)

    return None


def find_optional_dependencies_section(content: str) -> int | None:
    """Find the [project.optional-dependencies] section header.

    Returns the index after the section header, or None if not found.
    """
    pattern = re.compile(r"^\[project\.optional-dependencies\]\s*$", re.MULTILINE)
    match = pattern.search(content)
    if match:
        return match.end()
    return None


def find_project_section_end(content: str) -> int | None:
    """Find a good place to insert [project.optional-dependencies].

    Returns the index after the [project] section ends (before next section).
    """
    # Find [project] section
    project_match = re.search(r"^\[project\]\s*$", content, re.MULTILINE)
    if not project_match:
        return None

    # Find the next section header after [project]
    next_section = re.search(r"^\[", content[project_match.end() :], re.MULTILINE)
    if next_section:
        return project_match.end() + next_section.start()

    # No next section, return end of content
    return len(content)


def create_dev_dependencies_section(pins: dict[str, str], use_exact_pins: bool = True) -> str:
    """Create a new dev dependencies section with core tools."""
    op = "==" if use_exact_pins else ">="
    deps = []

    for env_key in CORE_DEV_TOOLS:
        if env_key in pins:
            pkg_name = TOOL_MAPPING[env_key][0]
            version = pins[env_key]
            deps.append(f'    "{pkg_name}{op}{version}",')

    if not deps:
        return ""

    return "dev = [\n" + "\n".join(deps) + "\n]"


def extract_dependencies(section: str) -> list[tuple[str, str, str]]:
    """Extract dependencies from a dev section.

    Returns list of (package_name, operator, version) tuples.
    """
    deps = []
    # Match patterns like "package>=1.0.0" or "package==1.0.0" or just "package"
    # Be precise: package name followed by optional version specifier
    pattern = re.compile(
        r'"([a-zA-Z0-9_.-]+)(?:\[[^\]]+\])?(?:(>=|==|~=|<=|!=|>|<)([^";]+))?(?:;[^\"]*)?"'
    )

    for match in pattern.finditer(section):
        package = match.group(1)
        operator = match.group(2) or ""
        version = (match.group(3) or "").strip()
        deps.append((package, operator, version))

    return deps


def update_dependency_in_section(
    section: str, package: str, new_version: str, use_exact_pin: bool = True
) -> tuple[str, bool]:
    """Update a single dependency version within a section.

    IMPORTANT: This only updates exact package name matches, not partial matches.
    For example, "pytest" will NOT match "pytest-cov" or "pytest-xdist".

    Returns (new_section, was_changed).
    """
    # Pattern to match EXACT package name with any version specifier
    # The key is using word boundaries and ensuring we match the exact package
    # Pattern: "package" or "package>=version" or "package[extras]>=version"
    # We need to be careful not to match "pytest" when looking at "pytest-cov"

    # Match: "package" + optional version spec, NOT followed by more pkg name chars
    # The negative lookahead (?!-) ensures we don't match "pytest" in "pytest-cov"
    pattern = re.compile(
        rf'"({re.escape(package)})(?![-\w])(\[[^\]]+\])?(?:(>=|==|~=|<=|!=|>|<)([^";]+))?(;[^\"]*)?"',
        re.IGNORECASE,
    )

    def replacer(m: re.Match) -> str:
        pkg_name = m.group(1)
        extras = m.group(2) or ""
        marker = m.group(5) or ""
        op = "==" if use_exact_pin else ">="
        return f'"{pkg_name}{extras}{op}{new_version}{marker}"'

    new_section, count = pattern.subn(replacer, section)
    return new_section, count > 0


def sync_pyproject(
    pyproject_path: Path,
    pins: dict[str, str],
    apply: bool = False,
    use_exact_pins: bool = True,
    create_if_missing: bool = False,
) -> tuple[list[str], list[str]]:
    """Sync versions from pin file to pyproject.toml.

    Returns (changes_made, errors).
    """
    changes: list[str] = []
    errors: list[str] = []

    # Read pyproject.toml
    if not pyproject_path.exists():
        return [], [f"pyproject.toml not found at {pyproject_path}"]

    content = pyproject_path.read_text(encoding="utf-8")
    original_content = content

    # Find dev section
    section_info = find_dev_dependencies_section(content)

    if not section_info:
        if not create_if_missing:
            return [], ["No dev dependencies section found in pyproject.toml"]

        # Create new dev dependencies section
        new_section = create_dev_dependencies_section(pins, use_exact_pins)
        if not new_section:
            return [], ["Could not create dev dependencies section - no pins available"]

        # Find where to insert
        opt_deps_pos = find_optional_dependencies_section(content)
        if opt_deps_pos is not None:
            # Add after [project.optional-dependencies] header
            content = content[:opt_deps_pos] + "\n" + new_section + "\n" + content[opt_deps_pos:]
        else:
            # Need to add [project.optional-dependencies] section
            insert_pos = find_project_section_end(content)
            if insert_pos is None:
                # A tool-only pyproject does not declare an installable project.
                # Creating project.optional-dependencies would turn it into a
                # package contract and can break consumers' editable CI install.
                legacy_package_file = any(
                    (pyproject_path.parent / name).exists() for name in ("setup.py", "setup.cfg")
                )
                if not legacy_package_file and not re.search(
                    r"^\[(?:build-system|tool\.poetry)(?:\]|\.)",
                    content,
                    re.MULTILINE,
                ):
                    print("Skipping package dev section in tool-only pyproject.toml")
                    return [], []
                return [], ["Could not find [project] section to add optional-dependencies"]

            section_to_add = "\n[project.optional-dependencies]\n" + new_section + "\n"
            content = content[:insert_pos] + section_to_add + content[insert_pos:]

        op = "==" if use_exact_pins else ">="
        for env_key in CORE_DEV_TOOLS:
            if env_key in pins:
                pkg_name = TOOL_MAPPING[env_key][0]
                changes.append(f"{pkg_name}: (new) -> {op}{pins[env_key]}")

        if apply:
            pyproject_path.write_text(content, encoding="utf-8")

        return changes, errors

    # Extract the section boundaries and content
    section_start, section_end, section = section_info

    # Extract current dependencies from the section
    current_deps = extract_dependencies(section)
    current_packages: dict[str, list[tuple[str, str, str]]] = {}
    for pkg, op, ver in current_deps:
        current_packages.setdefault(pkg.lower(), []).append((pkg, op, ver))

    # Work on a copy of just the section
    new_section = section

    # Check each pinned tool
    for env_key, package_names in TOOL_MAPPING.items():
        if env_key not in pins:
            continue

        target_version = pins[env_key]

        # Find if any of the package names exist in current deps
        for pkg_name in package_names:
            pkg_lower = pkg_name.lower()
            if pkg_lower in current_packages:
                occurrences = current_packages[pkg_lower]
                mismatches = [
                    item
                    for item in occurrences
                    if item[2] != target_version or (use_exact_pins and item[1] != "==")
                ]

                # Normalize both the version and the operator. A dependency that
                # already has the target version but still uses ">=" is not in
                # sync with the reproducible, exact-pin contract.
                if mismatches:
                    actual_pkg, current_op, current_ver = mismatches[0]
                    new_section, changed = update_dependency_in_section(
                        new_section, actual_pkg, target_version, use_exact_pins
                    )
                    if changed:
                        op = "==" if use_exact_pins else ">="
                        changes.append(
                            f"{actual_pkg}: {current_op}{current_ver} -> {op}{target_version}"
                        )
                break

    # Replace the section in the full content
    if new_section != section:
        content = content[:section_start] + new_section + content[section_end:]

    # Apply changes if requested
    if apply and content != original_content:
        pyproject_path.write_text(content, encoding="utf-8")

    return changes, errors


def _normalized_package_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _build_lockfile_targets(pins: dict[str, str]) -> dict[str, str]:
    targets: dict[str, str] = {}
    for env_key, package_names in TOOL_MAPPING.items():
        if env_key not in pins:
            continue
        for name in package_names:
            targets[_normalized_package_name(name)] = pins[env_key]
    return targets


def align_quoted_tool_pins(text: str, pins: dict[str, str]) -> tuple[str, list[str]]:
    """Rewrite quoted exact dev-tool pins to the canonical autofix versions.

    The reported WASM install step pins tools as quoted ``name==version`` tokens.
    Longer names are updated first, and ``pytest`` does not match ``pytest-xdist``
    or ``pytest-cov``. Unquoted text and specifiers other than ``==`` stay as they
    are. This simulates the install line a regenerated candidate would need; it
    does not edit workflow files on its own.
    """
    targets = _build_lockfile_targets(pins)
    changes: list[str] = []
    updated = text
    for name in sorted(targets, key=len, reverse=True):
        version = targets[name]
        pattern = re.compile(
            rf"(?P<quote>[\"'])(?P<pkg>{re.escape(name)})(?![-.\w])"
            rf"(?P<extras>\[[^\]]+\])?==(?P<ver>[^\"'\s]+)(?P=quote)",
            re.IGNORECASE,
        )

        def replacer(
            match: re.Match[str],
            *,
            target: str = version,
        ) -> str:
            current = match.group("ver")
            if current == target:
                return match.group(0)
            extras = match.group("extras") or ""
            pkg = match.group("pkg")
            quote = match.group("quote")
            changes.append(f"{pkg}{extras}: =={current} -> =={target}")
            return f"{quote}{pkg}{extras}=={target}{quote}"

        updated = pattern.sub(replacer, updated)
    return updated, changes


def workflow_pin_paths(explicit: Path | None = None) -> list[Path]:
    """Return workflow files whose quoted dev-tool pins must match the pin file.

    The WASM demo workflow is included when it exists, which is how Maint 52
    publishes the development pytest pin without an extra flag. An explicit
    ``--workflow-runs`` path is added as well. A missing explicit path is kept
    so the caller can report it; a missing default path is skipped.
    """
    selected: list[Path] = []
    seen: set[Path] = set()

    def add(path: Path, *, required: bool) -> None:
        key = path.resolve()
        if key in seen:
            return
        if not required and not path.exists():
            return
        seen.add(key)
        selected.append(path)

    for path in QUOTED_PIN_WORKFLOWS:
        add(path, required=False)
    if explicit is not None:
        add(explicit, required=True)
    return selected


def sync_workflow_run_pins(
    workflow_path: Path, pins: dict[str, str], apply: bool = False
) -> tuple[list[str], list[str]]:
    """Align quoted dev-tool pins in one workflow file."""
    if not workflow_path.exists():
        return [], [f"workflow file not found at {workflow_path}"]

    content = workflow_path.read_text(encoding="utf-8")
    updated, changes = align_quoted_tool_pins(content, pins)
    changes = [f"{workflow_path.name}:{change}" for change in changes]
    if apply and updated != content:
        root = Path.cwd().resolve()
        if not workflow_path.resolve().is_relative_to(root):
            return [], [f"write destination must remain repository-local: {workflow_path}"]
        workflow_path.write_text(updated, encoding="utf-8")
    return changes, []


def _lockfile_source(lockfile_path: Path) -> tuple[str, str]:
    """Validate unprovenanced lock scope before any pin can be rewritten."""
    content = lockfile_path.read_text(encoding="utf-8")
    command = next(
        (
            line[1:].strip()
            for line in content.splitlines()
            if line.startswith("#") and line[1:].strip().startswith("uv pip compile ")
        ),
        "",
    )
    # requirements-dev.txt may be a manually authored direct requirement list.
    if not command and lockfile_path.suffix == ".txt":
        return content, command
    # A runtime-only hand-maintained lock has no dev-tool payload to resolve.
    # Keep it byte-identical rather than inventing an extras/platform scope.
    if not command:
        managed = {
            _normalized_package_name(name) for names in TOOL_MAPPING.values() for name in names
        }
        entries = [
            LOCKFILE_PATTERN.fullmatch(line)
            for line in content.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        if all(
            match is not None and _normalized_package_name(match.group("name")) not in managed
            for match in entries
        ):
            return content, command
        raise ValueError("missing supported uv compile provenance")
    return content, command


def regenerate_lockfile(lockfile_path: Path, pins: dict[str, str]) -> tuple[list[str], list[str]]:
    """Resolve a generated lock using its recorded inputs, never shell replay.

    Direct pin rewriting is not sufficient when a tool adds or tightens a
    transitive requirement. Preserve the consumer's extras/platform choices
    and existing output preferences, permitting managed tools to upgrade.
    Unsupported provenance fails closed instead of guessing a lock scope.
    """
    if not lockfile_path.exists():
        return [], []
    try:
        content, command = _lockfile_source(lockfile_path)
        if not command:
            return [], []
        tokens = shlex.split(command)
        if tokens[:3] != ["uv", "pip", "compile"]:
            raise ValueError("missing supported uv compile provenance")
        value_flags = {
            "--extra",
            "--group",
            "--python-version",
            "--python-platform",
            "--no-emit-package",
            "--constraints",
            "-c",
            "--overrides",
            "--resolution",
            "--exclude-newer",
            "--output-file",
            "-o",
            "--upgrade-package",
            "-P",
        }
        bool_flags = {
            "--universal",
            "--all-extras",
            "--generate-hashes",
            "--no-strip-extras",
            "--no-strip-markers",
            "--no-annotate",
            "--emit-index-url",
            "--emit-find-links",
        }
        output = None
        sources = []
        canonical = _build_lockfile_targets(pins)
        # uv copies these arguments into the lock header, and Renovate's pip-compile manager
        # rejects a header that separates an option from its value with a space: it then never
        # refreshes that lock. Always rebuild with ``--option=value``.
        long_flags = {"-o": "--output-file", "-c": "--constraints", "-P": "--upgrade-package"}
        joined: list[str] = []
        upgrade_names = set()
        i = 3
        while i < len(tokens):
            token = tokens[i]
            flag, separator, value = token.partition("=")
            if flag in value_flags:
                if not separator:
                    i += 1
                    if i >= len(tokens):
                        raise ValueError("missing compile option value")
                    value = tokens[i]
                if not value or value.startswith("-"):
                    raise ValueError("invalid compile option value")
                if flag in {"--output-file", "-o"}:
                    if output is not None:
                        raise ValueError("duplicate output destination")
                    output = value
                if flag in {"--constraints", "-c", "--overrides"}:
                    sources.append(value)
                if flag == "--group":
                    group_path, qualified, group_name = value.rpartition(":")
                    if qualified and (not group_path or not group_name):
                        raise ValueError("invalid explicit group input")
                    sources.append(group_path if qualified else "pyproject.toml")
                if flag in {"--upgrade-package", "-P"}:
                    package = re.match(r"[A-Za-z0-9_.-]+", value)
                    if package is None:
                        raise ValueError("invalid package upgrade")
                    name = package.group().lower()
                    if name in canonical:
                        # Replaced below by the canonical pin.
                        upgrade_names.add(name)
                        i += 1
                        continue
                joined.append(f"{long_flags.get(flag, flag)}={value}")
            elif token in bool_flags:
                joined.append(token)
            elif token == "pyproject.toml" or token.endswith((".in", ".txt")):
                sources.append(token)
                joined.append(token)
            else:
                raise ValueError("unsupported compile argument")
            i += 1
        if output != str(lockfile_path) or not sources:
            raise ValueError("compile output or inputs do not match this lock")
        root = Path.cwd().resolve()
        if lockfile_path.is_absolute() or not lockfile_path.resolve().is_relative_to(root):
            raise ValueError("compile output must remain repository-local")
        for source in sources:
            path = Path(source)
            if path.is_absolute() or not path.resolve().is_relative_to(root) or not path.is_file():
                raise ValueError("compile input must be an existing repository-local file")
        present = {
            match.group("name").lower()
            for line in content.splitlines()
            if (match := LOCKFILE_PATTERN.match(line.rstrip().removesuffix("\\").rstrip()))
        }
        tokens = [*tokens[:3], *joined]
        for name, version in canonical.items():
            if name in present or name in upgrade_names:
                tokens.extend(["--upgrade-package", f"{name}=={version}"])
        subprocess.run(tokens, check=True)
        if lockfile_path.read_text(encoding="utf-8") == content:
            return [], []
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        return [], [f"{lockfile_path}: transitive lock regeneration failed ({exc})"]
    return [f"{lockfile_path}: regenerated transitive dependencies"], []


def sync_lockfile(
    lockfile_path: Path, pins: dict[str, str], apply: bool = False
) -> tuple[list[str], list[str]]:
    """Sync direct tool pins in one supported requirements lockfile."""
    if not lockfile_path.exists():
        return [], []

    content = lockfile_path.read_text(encoding="utf-8")
    lines = content.splitlines()
    targets = _build_lockfile_targets(pins)
    changes: list[str] = []
    updated_lines: list[str] = []

    for line in lines:
        match = LOCKFILE_PATTERN.match(line)
        if not match:
            updated_lines.append(line)
            continue

        name = match.group("name")
        target_version = targets.get(_normalized_package_name(name))
        current_requirement = f"{match.group('specifier') or ''}{match.group('marker') or ''}"
        target_requirement = f"=={target_version}{match.group('marker') or ''}"
        if target_version and current_requirement != target_requirement:
            current_version = match.group("specifier") or "(unversioned)"
            if current_version.startswith("=="):
                current_version = current_version[2:]
            changes.append(f"{lockfile_path.name}:{name}: {current_version} -> =={target_version}")
            if apply:
                updated_lines.append(
                    f"{match.group('lead')}{name}{match.group('extras') or ''}"
                    f"=={target_version}{match.group('marker') or ''}{match.group('trail')}"
                )
            else:
                updated_lines.append(line)
        else:
            updated_lines.append(line)

    if apply:
        new_content = "\n".join(updated_lines)
        if content.endswith("\n"):
            new_content += "\n"
        if new_content != content:
            lockfile_path.write_text(new_content, encoding="utf-8")

    return changes, []


def _pre_commit_repo_name(line: str) -> str | None:
    """Return the normalized repository name from a pre-commit ``repo:`` line."""
    match = re.match(r"^\s*-\s*repo:\s*(?P<repo>[^\s#]+)", line)
    if not match:
        return None

    repo = match.group("repo").strip().strip("\"'")
    if "://" in repo:
        parsed = urlparse(repo)
        if parsed.hostname and parsed.hostname.lower() == "github.com":
            repo = parsed.path.lstrip("/")
    repo = repo.rstrip("/").removesuffix(".git")
    host, separator, path = repo.partition("/")
    if separator and host.lower() == "github.com":
        repo = path
    return repo.lower()


def sync_pre_commit_config(
    pre_commit_path: Path, pins: dict[str, str], apply: bool = False
) -> tuple[list[str], list[str]]:
    """Sync managed pre-commit hook revisions while preserving all other text.

    Pre-commit configuration is intentionally not copied wholesale to consumers.
    This only changes a recognized remote hook's ``rev:`` value and preserves that
    hook's existing ``v`` prefix convention.
    """
    if not pre_commit_path.exists():
        return [], []

    with pre_commit_path.open(encoding="utf-8", newline="") as pre_commit_file:
        content = pre_commit_file.read()
    lines = content.splitlines(keepends=True)
    changes: list[str] = []
    current_env_key: str | None = None
    current_repo_name: str | None = None

    for index, line in enumerate(lines):
        repo_name = _pre_commit_repo_name(line)
        if repo_name is not None:
            current_env_key = PRE_COMMIT_REPO_MAPPING.get(repo_name)
            current_repo_name = repo_name if current_env_key is not None else None
            continue

        if current_env_key is None or current_env_key not in pins:
            continue

        line_ending = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
        revision_line = line[: -len(line_ending)] if line_ending else line
        rev_match = re.match(
            r"^(?P<prefix>\s*rev:\s*)(?P<quote>['\"]?)(?P<value>[^\s#'\"]+)"
            r"(?P=quote)(?P<suffix>.*)$",
            revision_line,
        )
        if not rev_match:
            continue

        current_value = rev_match.group("value")
        target_value = pins[current_env_key]
        if current_value.startswith("v"):
            target_value = f"v{target_value}"
        if current_value == target_value:
            current_env_key = None
            current_repo_name = None
            continue

        changes.append(
            f"{pre_commit_path.name}:{current_repo_name}: {current_value} -> {target_value}"
        )
        if apply:
            lines[index] = (
                f"{rev_match.group('prefix')}{rev_match.group('quote')}{target_value}"
                f"{rev_match.group('quote')}{rev_match.group('suffix')}"
                f"{line_ending}"
            )
        current_env_key = None
        current_repo_name = None

    if apply:
        updated = "".join(lines)
        if updated != content:
            with pre_commit_path.open("w", encoding="utf-8", newline="") as pre_commit_file:
                pre_commit_file.write(updated)

    return changes, []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sync dev dependency versions from autofix-versions.env to pyproject.toml"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check if versions are in sync (exit 1 if not)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply version updates to pyproject.toml and supported requirements lockfiles",
    )
    parser.add_argument(
        "--resolve-locks",
        action="store_true",
        help="After applying pins, regenerate uv requirements locks with their recorded scope",
    )
    parser.add_argument(
        "--create-if-missing",
        action="store_true",
        help="Create dev dependencies section if it doesn't exist",
    )
    parser.add_argument(
        "--use-minimum-pins",
        action="store_true",
        help="Use >= instead of == for version pins",
    )
    parser.add_argument(
        "--lockfile",
        action="store_true",
        help="Compatibility flag; supported requirements lockfiles are always checked",
    )
    parser.add_argument(
        "--pre-commit",
        action="store_true",
        help=(
            "Include managed .pre-commit-config.yaml hook revisions; Maint 52 opts in "
            "after the canonical dependency wave is ready"
        ),
    )
    parser.add_argument(
        "--pin-file",
        type=Path,
        default=PIN_FILE,
        help="Path to the version pins file",
    )
    parser.add_argument(
        "--pyproject",
        type=Path,
        default=PYPROJECT_FILE,
        help="Path to pyproject.toml",
    )
    parser.add_argument(
        "--workflow-runs",
        type=Path,
        help=(
            "Additional workflow file whose quoted dev-tool install pins should match "
            "the pin file. pages-wasm-demo.yml is aligned automatically when present."
        ),
    )

    args = parser.parse_args(argv)

    if args.check and args.apply:
        parser.error("--check and --apply are mutually exclusive")
    if args.resolve_locks and not args.apply:
        parser.error("--resolve-locks requires --apply")

    if not args.check and not args.apply:
        args.check = True  # Default to check mode

    use_exact_pins = not args.use_minimum_pins

    pins = parse_env_file(args.pin_file)
    if not pins:
        print("Error: No pins found in env file", file=sys.stderr)
        return 2

    # Validate every potential output before the first direct write. A later
    # resolver guard cannot undo pyproject/lock edits through an escaped symlink.
    workflow_paths = workflow_pin_paths(args.workflow_runs)

    if args.apply:
        root = Path.cwd().resolve()
        outputs = [args.pyproject, *LOCKFILE_FILES]
        if args.pre_commit:
            outputs.append(PRE_COMMIT_FILE)
        outputs.extend(workflow_paths)
        for output in outputs:
            if not output.resolve().is_relative_to(root):
                print(
                    f"Error: write destination must remain repository-local: {output}",
                    file=sys.stderr,
                )
                return 2

    if args.resolve_locks:
        for lockfile_path in LOCKFILE_FILES:
            if lockfile_path.exists():
                try:
                    _lockfile_source(lockfile_path)
                except ValueError as exc:
                    print(
                        f"Error: {lockfile_path}: transitive lock regeneration failed ({exc})",
                        file=sys.stderr,
                    )
                    return 2

    changes, errors = sync_pyproject(
        args.pyproject,
        pins,
        apply=args.apply,
        use_exact_pins=use_exact_pins,
        create_if_missing=args.create_if_missing,
    )

    uv_changes, uv_errors = sync_uv_age_limit(args.pyproject, apply=args.apply)
    changes.extend(uv_changes)
    errors.extend(uv_errors)
    constraint_changes, constraint_errors = sync_uv_tool_constraints(
        args.pyproject, pins, apply=args.apply
    )
    changes.extend(constraint_changes)
    errors.extend(constraint_errors)

    for lockfile_path in LOCKFILE_FILES:
        lock_changes, lock_errors = sync_lockfile(lockfile_path, pins, apply=args.apply)
        changes.extend(lock_changes)
        errors.extend(lock_errors)

    if args.pre_commit:
        pre_commit_changes, pre_commit_errors = sync_pre_commit_config(
            PRE_COMMIT_FILE, pins, apply=args.apply
        )
        changes.extend(pre_commit_changes)
        errors.extend(pre_commit_errors)

    for workflow_path in workflow_paths:
        workflow_changes, workflow_errors = sync_workflow_run_pins(
            workflow_path, pins, apply=args.apply
        )
        changes.extend(workflow_changes)
        errors.extend(workflow_errors)

    if args.resolve_locks and not errors:
        for lockfile_path in LOCKFILE_FILES:
            lock_changes, lock_errors = regenerate_lockfile(lockfile_path, pins)
            changes.extend(lock_changes)
            errors.extend(lock_errors)

    if errors:
        for err in errors:
            print(f"Error: {err}", file=sys.stderr)
        return 2

    if changes:
        print(f"{'Applied' if args.apply else 'Found'} {len(changes)} version updates:")
        for change in changes:
            print(f"  - {change}")

        if args.check:
            print("\nRun with --apply to update dependency files")
            return 1
        else:
            print("\n✓ Dependency files updated")
            return 0
    else:
        print("✓ All dev dependency versions are in sync")
        return 0


if __name__ == "__main__":
    sys.exit(main())
