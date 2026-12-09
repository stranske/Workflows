"""Audit test imports against project declarations or a non-package lock.

Package projects use pyproject.toml dependencies/extras and may update the dev
extra. Repositories without [project] may declare installed dependencies through
canonical requirements.lock pins; the auditor never rewrites that lock or turns
such a repository into a package.
"""

from __future__ import annotations

import argparse
import ast
import configparser
import re
import shlex
import sys
import tomllib
from pathlib import Path
from typing import Any, cast

_OSERROR_UNICODE_DECODE_ERRORS = (OSError, UnicodeDecodeError)
_OSERROR_UNICODE_ERRORS = (OSError, UnicodeError)
_OSERROR_TOML_ERRORS = (OSError, tomllib.TOMLDecodeError)
_SYNTAX_UNICODE_ERRORS = (SyntaxError, UnicodeDecodeError)
_CONFIG_READ_ERRORS = (configparser.Error, OSError, UnicodeDecodeError)


REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_PATH = REPO_ROOT / "src"
LOCAL_MODULES_FILE = REPO_ROOT / ".project_modules.txt"
if SRC_PATH.exists():
    sys.path.insert(0, str(SRC_PATH))


TOMLKIT_ERROR: ImportError | None
try:
    import tomlkit
except ImportError as exc:  # pragma: no cover - exercised via CLI messaging.
    TOMLKIT_ERROR = exc
else:
    TOMLKIT_ERROR = None

type PytestIniConfig = tuple[Path, tuple[str, ...]]
PYPROJECT_FILE = Path("pyproject.toml")
PYTEST_TOML_FILES = (
    Path("pytest.toml"),
    Path(".pytest.toml"),
)
PYTEST_INI_CONFIGS: tuple[PytestIniConfig, ...] = (
    (Path("pytest.ini"), ("pytest",)),
    (Path(".pytest.ini"), ("pytest",)),
)
PYTEST_FALLBACK_INI_CONFIGS: tuple[PytestIniConfig, ...] = (
    (Path("tox.ini"), ("pytest",)),
    (Path("setup.cfg"), ("tool:pytest", "pytest")),
)
DEV_EXTRA = "dev"

# Stdlib modules that don't need to be installed. Prefer Python's runtime
# inventory and keep a fallback for older runtimes/consumer scripts.
_FALLBACK_STDLIB_MODULES = {
    "abc",
    "argparse",
    "ast",
    "asyncio",
    "base64",
    "builtins",
    "collections",
    "contextlib",
    "configparser",
    "copy",
    "csv",
    "datetime",
    "decimal",
    "fractions",
    "fnmatch",
    "functools",
    "gc",
    "glob",
    "hashlib",
    "html",
    "http",
    "importlib",
    "inspect",
    "io",
    "itertools",
    "json",
    "logging",
    "math",
    "multiprocessing",
    "os",
    "pathlib",
    "pkgutil",
    "pickle",
    "platform",
    "random",
    "re",
    "runpy",
    "email",
    "shlex",
    "shutil",
    "secrets",
    "signal",
    "sitecustomize",
    "socket",
    "sqlite3",
    "stat",
    "string",
    "struct",
    "subprocess",
    "sys",
    "tempfile",
    "textwrap",
    "threading",
    "time",
    "tomllib",
    "typing",
    "unittest",
    "urllib",
    "uuid",
    "venv",
    "warnings",
    "weakref",
    "xml",
    "zipfile",
    "zlib",
    "__future__",
    "dataclasses",
    "enum",
    "types",
    "traceback",
    "pprint",
}
STDLIB_MODULES = set(getattr(sys, "stdlib_module_names", ())) | _FALLBACK_STDLIB_MODULES

# Known test framework modules
TEST_FRAMEWORK_MODULES = {
    "pytest",
    "hypothesis",
    "_pytest",
    "pluggy",
}

# Base project modules (installed via ``pip install -e .``)
# Retired package names must stay absent from this canonical consumer set.
# Additional modules are detected dynamically from src/ directory
_BASE_PROJECT_MODULES = {
    "analysis",
    "cli",
    "trend_analysis",
    "streamlit_app",
    "trend",
    "src",
    "data",
    "backtest",
    "app",
    "tools",
    "scripts",
    "tests",
    "utils",
    "_autofix_diag",
    "gate_summary",
    "restore_branch_snapshots",
    "test_test_dependencies",
    "decode_raw_input",
    "fallback_split",
    "parse_chatgpt_topics",
    "health_summarize",
}


def _detect_local_project_modules() -> set[str]:
    """Dynamically detect first-party modules from src/ and other common dirs.

    Scans for packages (directories with __init__.py) and standalone modules
    in standard source locations to prevent false positives on first-party imports.
    """
    detected: set[str] = set()
    source_dirs = [Path("src"), Path(".")]

    for source_dir in source_dirs:
        if not source_dir.is_dir():
            continue

        for item in source_dir.iterdir():
            # Skip hidden dirs, test dirs, common non-module dirs
            if item.name.startswith(".") or item.name in (
                "__pycache__",
                "tests",
                "test",
                ".git",
                "venv",
                ".venv",
                "node_modules",
            ):
                continue

            # Check for packages (directories with __init__.py)
            if item.is_dir() and (item / "__init__.py").exists():
                detected.add(item.name)
            # Check for standalone .py modules, including root-level modules
            # such as adapter.py in small consumer repos.
            elif item.suffix == ".py":
                detected.add(item.stem)

    tests_dir = Path("tests")
    if tests_dir.is_dir():
        tests_is_package = (tests_dir / "__init__.py").exists()
        tests_on_pythonpath = _tests_dir_on_pythonpath() if tests_is_package else False
        for item in tests_dir.iterdir():
            if item.name.startswith(".") or item.name == "__pycache__":
                continue
            if tests_is_package:
                if item.name == "conftest.py":
                    detected.add("conftest")
                elif tests_on_pythonpath and item.is_dir() and (item / "__init__.py").exists():
                    detected.add(item.name)
                elif (
                    tests_on_pythonpath
                    and item.suffix == ".py"
                    and not item.name.startswith("test_")
                    and item.name != "__init__.py"
                ):
                    detected.add(item.stem)
                continue
            if item.is_dir() and (item / "__init__.py").exists():
                detected.add(item.name)
            elif item.suffix == ".py":
                if item.name == "conftest.py":
                    detected.add("conftest")
                elif item.name != "__init__.py":
                    detected.add(item.stem)

    return detected


def _pythonpath_has_tests(pythonpath: Any) -> bool:
    if isinstance(pythonpath, str):
        try:
            entries = shlex.split(pythonpath, posix=False)
        except ValueError:
            entries = pythonpath.split()
    elif isinstance(pythonpath, list):
        entries = [str(entry) for entry in pythonpath]
    else:
        entries = []

    return any(_pythonpath_entry_is_tests_dir(entry) for entry in entries)


def _pythonpath_entry_is_tests_dir(entry: str) -> bool:
    normalized = entry.strip().strip('"').strip("'").replace("\\", "/").rstrip("/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized == "tests" or normalized.endswith("/tests")


def _config_root() -> Path:
    return PYPROJECT_FILE.parent if PYPROJECT_FILE.is_absolute() else Path(".")


def _resolve_config_path(path: Path) -> Path:
    return path if path.is_absolute() else _config_root() / path


def _tests_dir_on_pytest_toml_pythonpath(config_file: Path) -> bool:
    try:
        with config_file.open("rb") as fh:
            data = tomllib.load(fh)
    except _OSERROR_TOML_ERRORS:
        return False

    if not isinstance(data, dict):
        return False
    pytest_options = data.get("pytest")
    if not isinstance(pytest_options, dict):
        return False

    return _pythonpath_has_tests(pytest_options.get("pythonpath", []))


def _tests_dir_on_pyproject_pythonpath(config_file: Path) -> bool | None:
    """Return None when pyproject has no usable pytest table or cannot be read."""
    try:
        with config_file.open("rb") as fh:
            data = tomllib.load(fh)
    except _OSERROR_TOML_ERRORS:
        return None

    if not isinstance(data, dict):
        return None
    tool = data.get("tool")
    if not isinstance(tool, dict):
        return None
    pytest_config = tool.get("pytest")
    if not isinstance(pytest_config, dict):
        return None
    if _pythonpath_has_tests(pytest_config.get("pythonpath", [])):
        return True
    pytest_options = pytest_config.get("ini_options")
    if isinstance(pytest_options, dict):
        return _pythonpath_has_tests(pytest_options.get("pythonpath", []))

    return False


def _tests_dir_on_ini_pythonpath(config_file: Path, section_names: tuple[str, ...]) -> bool:
    config = configparser.ConfigParser(interpolation=None)
    try:
        read_files = config.read(config_file, encoding="utf-8")
    except _CONFIG_READ_ERRORS:
        return False
    if not read_files:
        return False

    for section_name in section_names:
        if not config.has_option(section_name, "pythonpath"):
            continue
        try:
            pythonpath = config.get(section_name, "pythonpath", raw=True)
        except configparser.Error:
            continue
        if _pythonpath_has_tests(pythonpath):
            return True

    return False


def _tests_dir_on_pythonpath() -> bool:
    for config_file in PYTEST_TOML_FILES:
        pytest_toml = _resolve_config_path(config_file)
        if pytest_toml.exists():
            return _tests_dir_on_pytest_toml_pythonpath(pytest_toml)

    for config_file, section_names in PYTEST_INI_CONFIGS:
        resolved_config = _resolve_config_path(config_file)
        if resolved_config.exists():
            return _tests_dir_on_ini_pythonpath(resolved_config, section_names)

    pyproject = _resolve_config_path(PYPROJECT_FILE)
    pyproject_exists = pyproject.exists()
    if pyproject_exists:
        pyproject_result = _tests_dir_on_pyproject_pythonpath(pyproject)
        if pyproject_result is not None:
            return pyproject_result

    for config_file, section_names in PYTEST_FALLBACK_INI_CONFIGS:
        resolved_config = _resolve_config_path(config_file)
        if resolved_config.exists():
            return _tests_dir_on_ini_pythonpath(resolved_config, section_names)

    return False


def _read_local_modules() -> set[str]:
    """Read repo-specific module names from .project_modules.txt if it exists.

    This allows consumer repos to specify additional first-party modules
    (like standalone .py files in root) without modifying this script.
    One module name per line, comments start with #.
    """
    if not LOCAL_MODULES_FILE.exists():
        return set()
    modules: set[str] = set()
    try:
        content = LOCAL_MODULES_FILE.read_text(encoding="utf-8")
    except _OSERROR_UNICODE_DECODE_ERRORS as exc:
        print(
            f"Warning: could not read {LOCAL_MODULES_FILE}: {exc}",
            file=sys.stderr,
        )
        return set()
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if not line.isidentifier():
            print(
                f"Warning: ignoring invalid module name in {LOCAL_MODULES_FILE}: {line!r}",
                file=sys.stderr,
            )
            continue
        modules.add(line)
    return modules


def get_project_modules() -> set[str]:
    """Return the full set of project modules (static + dynamically detected + local)."""
    return _BASE_PROJECT_MODULES | _detect_local_project_modules() | _read_local_modules()


# For backward compatibility - will be populated on first use
PROJECT_MODULES: set[str] = set()

# Module name to package name mappings for known exceptions
MODULE_TO_PACKAGE = {
    "jwt": "PyJWT",
    "yaml": "PyYAML",
    "PIL": "Pillow",
    "docx": "python-docx",
    "sklearn": "scikit-learn",
    "cv2": "opencv-python",
    "pre_commit": "pre-commit",
    "pptx": "python-pptx",
}


def _normalize_module_name(module: str) -> str:
    return module.replace("-", "_").lower()


def _normalise_package_name(package: str) -> str:
    """Normalise package identifiers for set comparisons."""

    return _normalize_module_name(package)


_SPECIFIER_PATTERN = re.compile(r"[!=<>~]")


def _extract_requirement_name(entry: str) -> str | None:
    """Return the canonical package name for a requirement entry."""

    cleaned = entry.split(";")[0].strip().strip(",")
    if not cleaned:
        return None

    token = cleaned.split()[0]
    if not token:
        return None

    token = token.split("[", maxsplit=1)[0]
    token = _SPECIFIER_PATTERN.split(token, maxsplit=1)[0]

    return token or None


def extract_imports_from_file(file_path: Path) -> set[str]:
    """Extract all top-level import names from a Python file."""
    try:
        with open(file_path, encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=str(file_path))
    except _SYNTAX_UNICODE_ERRORS:
        return set()

    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                module = alias.name.split(".")[0]
                imports.add(module)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            module = node.module.split(".")[0]
            imports.add(module)

    return imports


def get_all_test_imports() -> set[str]:
    """Get all imports used across all test files."""
    test_dir = Path("tests")
    if not test_dir.exists():
        return set()

    all_imports = set()
    for test_file in test_dir.rglob("*.py"):
        if "__pycache__" in str(test_file):
            continue
        imports = extract_imports_from_file(test_file)
        all_imports.update(imports)

    return all_imports


class LockDeclarationError(ValueError):
    """A non-package lock is unreadable or outside the supported pin format."""


def _locked_nonpackage_dependencies() -> tuple[set[str], dict[str, list[str]]]:
    """Read only canonical unconditional pins, never pip directives/includes."""
    lock = _config_root() / "requirements.lock"
    if not lock.exists():
        return set(), {}
    # packaging is already a declared dev dependency and pytest dependency.
    # Import lazily so the ordinary project declaration path stays unchanged.
    from packaging.requirements import InvalidRequirement, Requirement
    from packaging.version import InvalidVersion, Version

    requirement_parse_errors = (InvalidRequirement, InvalidVersion, ValueError)

    try:
        lines = lock.read_text(encoding="utf-8").splitlines()
    except _OSERROR_UNICODE_ERRORS as exc:
        raise LockDeclarationError(f"{lock}: cannot read canonical lock") from exc
    declared: set[str] = set()
    pins: list[str] = []
    for number, line in enumerate(lines, start=1):
        pin = line.strip()
        if not pin or pin.startswith("#"):
            continue
        try:
            requirement = Requirement(pin)
            specs = list(requirement.specifier)
            if (
                requirement.url is not None
                or requirement.marker is not None
                or requirement.extras
                or len(specs) != 1
                or specs[0].operator != "=="
                or "*" in specs[0].version
            ):
                raise ValueError("expected one unconditional exact pin")
            Version(specs[0].version)
        except requirement_parse_errors as exc:
            raise LockDeclarationError(
                f"{lock}:{number}: unsupported declaration; expected name==version "
                "without includes, URLs, options, extras or markers"
            ) from exc
        declared.add(_normalise_package_name(requirement.name))
        pins.append(pin)
    return declared, {"requirements.lock": pins}


def get_declared_dependencies() -> tuple[set[str], dict[str, list[str]]]:
    """Use project declarations, or canonical lock pins only for non-packages."""
    data = (
        tomllib.loads(PYPROJECT_FILE.read_text(encoding="utf-8")) if PYPROJECT_FILE.exists() else {}
    )
    if "project" not in data:
        return _locked_nonpackage_dependencies()
    project = data["project"]

    declared: set[str] = set()
    groups: dict[str, list[str]] = {}

    for entry in project.get("dependencies", []):
        package = entry.split(";")[0].strip().strip(",")
        if package:
            groups.setdefault("dependencies", []).append(package)
            name = _extract_requirement_name(package)
            if name:
                declared.add(_normalise_package_name(name))

    for group, entries in project.get("optional-dependencies", {}).items():
        groups[group] = list(entries)
        for entry in entries:
            name = _extract_requirement_name(entry)
            if name:
                declared.add(_normalise_package_name(name))

    return declared, groups


def find_missing_dependencies() -> set[str]:
    """Find imports that are not declared as dependencies."""
    declared, _ = get_declared_dependencies()
    all_imports = get_all_test_imports()

    # Use dynamic project module detection
    project_modules = get_project_modules()
    potential = all_imports - STDLIB_MODULES - TEST_FRAMEWORK_MODULES - project_modules

    missing: set[str] = set()
    for import_name in potential:
        package_name = MODULE_TO_PACKAGE.get(import_name, import_name)
        normalised = _normalise_package_name(package_name)
        if normalised not in declared:
            missing.add(package_name)

    return missing


def add_dependencies_to_pyproject(missing: set[str], fix: bool = False) -> bool:
    """Add missing dependencies to the dev extra inside pyproject.toml."""
    if not missing or not fix:
        return False

    data = (
        tomllib.loads(PYPROJECT_FILE.read_text(encoding="utf-8")) if PYPROJECT_FILE.exists() else {}
    )
    if "project" not in data:
        raise SystemExit(
            "Cannot --fix a non-package repository: declare dependencies through "
            "its requirements.lock maintenance process; no pyproject project table "
            "or lock pins were changed."
        )

    if TOMLKIT_ERROR is not None:
        raise SystemExit(
            "tomlkit is required to update pyproject.toml automatically. "
            "Install the dev dependencies (pip install -e .[dev]) and retry."
        ) from TOMLKIT_ERROR

    document = tomlkit.parse(PYPROJECT_FILE.read_text(encoding="utf-8"))

    project = cast(Any, document["project"])
    optional = project.setdefault("optional-dependencies", tomlkit.table())
    dev_group = optional.get(DEV_EXTRA)
    if dev_group is None:
        dev_group = tomlkit.array()
        dev_group.multiline(True)
        optional[DEV_EXTRA] = dev_group

    existing_normalised = {_normalise_package_name(str(item).split("[")[0]) for item in dev_group}

    added = False
    for package in sorted(missing):
        normalised = _normalise_package_name(package)
        if normalised in existing_normalised:
            continue
        dev_group.append(package)
        existing_normalised.add(normalised)
        added = True

    if added:
        PYPROJECT_FILE.write_text(tomlkit.dumps(document), encoding="utf-8")

    return added


def main(argv: list[str] | None = None) -> int:
    """Main entry point."""
    parser = argparse.ArgumentParser(description="Sync test dependencies to pyproject.toml")
    parser.add_argument(
        "--fix",
        action="store_true",
        help="Update the dev extra in pyproject.toml with missing dependencies",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Exit with code 1 if changes are needed (for CI)",
    )
    args = parser.parse_args(argv)

    try:
        missing = find_missing_dependencies()
    except LockDeclarationError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 2

    if not missing:
        print("✅ All test dependencies are declared in the configured dependency declarations")
        return 0

    print(f"⚠️  Found {len(missing)} undeclared dependencies:")
    for dep in sorted(missing):
        print(f"  - {dep}")

    if args.fix:
        added = add_dependencies_to_pyproject(missing, fix=True)
        if added:
            print("\n✅ Added dependencies to [project.optional-dependencies.dev]")
            print("Please run: make lock")
        else:
            print("\nℹ️  Dependencies already declared in dev extra")
        return 0

    data = (
        tomllib.loads(PYPROJECT_FILE.read_text(encoding="utf-8")) if PYPROJECT_FILE.exists() else {}
    )
    if "project" not in data:
        print(
            "\nDeclare the missing dependencies through the repository's reviewed "
            "requirements.lock maintenance process. Then run: "
            "python -m pip install -r requirements.lock; rerun tests and this audit."
        )
        return 1 if args.verify else 0

    if args.verify:
        print("\n❌ Run: python scripts/sync_test_dependencies.py --fix")
        return 1

    print("\nTo fix, run: python scripts/sync_test_dependencies.py --fix")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    sys.exit(main())
