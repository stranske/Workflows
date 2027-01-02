#!/usr/bin/env python3
"""Opt-in execution check for deliberate-break acceptance criteria."""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from importlib import import_module, metadata
from io import BytesIO
from pathlib import Path, PurePosixPath

_OSERROR_UNICODE_INDEX_ERRORS = (OSError, UnicodeError, IndexError)
_SUBPROCESS_IMPORT_OS_ERRORS = (
    subprocess.TimeoutExpired,
    subprocess.CalledProcessError,
    ImportError,
    OSError,
)


VERDICT_PASS = "PASS"
VERDICT_HOLLOW = "FAIL_HOLLOW"
VERDICT_BROKEN = "FAIL_BROKEN"
VERDICT_SKIPPED = "SKIPPED"

MARKER_HINT_TEMPLATE = "deliberate-break: test=... test-file=... break-file=..."
MARKER_RE = re.compile(
    r"(?:<!--\s*)?deliberate-break:\s*(?P<body>.*?)(?:\s*-->)?$",
    re.IGNORECASE,
)
MARKER_KEY_ASSIGNMENT_RE = re.compile(
    r"(?:^|\s)(?:test-id|test-file|break-file|revert-file|command|test|file)\s*=",
    re.IGNORECASE,
)
SECTION_HEADER_RE = re.compile(r"^#{2,6}\s+(.+?)\s*$", re.MULTILINE)
ASSERTION_DIFF_RE = re.compile(
    r"\b(assert|expect\(|pytest\.raises\(|assert\.)\b",
)
DEFAULT_TIMEOUT_SECONDS = 120
# Compatible installed versions may exceed this Workflows-owned bootstrap floor;
# automatic repair remains reproducibly pinned by PYTEST_RUNTIME_DEPENDENCIES.
PYYAML_VERSION = "6.0.3"
PYTEST_RUNTIME_DEPENDENCIES = (f"pyyaml=={PYYAML_VERSION}",)
PYYAML_PROBE_SENTINEL = "__gate_pyyaml_import_ok__"
PYYAML_PROBE_CODE = f"import yaml; print({PYYAML_PROBE_SENTINEL!r})"


@dataclass(frozen=True)
class DeliberateBreakSpec:
    test_id: str
    test_file: str
    break_file: str
    command: tuple[str, ...]


class RuntimeDependencyError(Exception):
    """Wrap failures raised specifically while repairing runtime dependencies."""

    def __init__(self, error: Exception) -> None:
        super().__init__(str(error))
        self.error = error


class CommandUnavailableError(Exception):
    """Wrap OS failures raised while launching the deliberate-break command."""

    def __init__(self, error: OSError) -> None:
        super().__init__(str(error))
        self.error = error


def _json_result(verdict: str, **fields: object) -> dict[str, object]:
    return {"verdict": verdict, **fields}


def _format_marker_hint(spec: DeliberateBreakSpec) -> str:
    """Return a copy-paste explicit deliberate-break marker line for PR descriptions."""

    marker = (
        f"deliberate-break: test={shlex.quote(spec.test_id)} "
        f"test-file={shlex.quote(spec.test_file)} break-file={shlex.quote(spec.break_file)}"
    )
    if list(spec.command) != list(_pytest_command(spec.test_id)):
        marker += f" command={shlex.quote(shlex.join(spec.command))}"
    return marker if marker.isprintable() else MARKER_HINT_TEMPLATE


def _subprocess_output_text(value: str | bytes | None) -> str | None:
    """Normalize captured subprocess output for JSON result payloads."""
    if isinstance(value, bytes):
        return value.decode(errors="replace")
    return value


def _write_github_output(**fields: str) -> None:
    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        return
    with Path(output_path).open("a", encoding="utf-8") as handle:
        handle.writelines(f"{key}={value}\n" for key, value in fields.items())


_AUTO_STATUS_SUMMARY_END = "<!-- auto-status-summary:end -->"


def _acceptance_criteria(markdown: str) -> str:
    headers = list(SECTION_HEADER_RE.finditer(markdown))
    for index, match in enumerate(headers):
        if match.group(1).strip().lower() != "acceptance criteria":
            continue
        start = match.end()
        end = headers[index + 1].start() if index + 1 < len(headers) else len(markdown)
        section = markdown[start:end].strip()
        boundary = section.find(_AUTO_STATUS_SUMMARY_END)
        if boundary != -1:
            section = section[:boundary].strip()
        return section
    return markdown


def _is_placeholder_marker_field(value: str) -> bool:
    """Return whether a marker field is the documentation ellipsis, not a real path."""

    text = value.strip()
    if not text.startswith("..."):
        return False
    suffix = text[3:].strip("`'\"").strip()
    return suffix in {"", ".", "`."}


def _is_documentation_marker_template(
    test_id: str | None, test_file: str | None, break_file: str | None
) -> bool:
    """Ignore copy-paste placeholder lines like deliberate-break: test=... test-file=...."""

    if not test_id or not test_file or not break_file:
        return False
    return all(_is_placeholder_marker_field(field) for field in (test_id, test_file, break_file))


def _parse_key_values(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        tokens = shlex.split(text)
    except ValueError as exc:
        if MARKER_KEY_ASSIGNMENT_RE.search(text.replace("_", "-")):
            raise ValueError(
                f"deliberate-break marker has unbalanced quote ({exc}); line: {text!r}"
            ) from exc
        return {}
    for token in tokens:
        if "=" not in token:
            continue
        key, value = token.split("=", 1)
        values[key.strip().replace("_", "-").lower()] = value.strip()
    return values


def _explicit_marker(section: str) -> DeliberateBreakSpec | None:
    for line in section.splitlines():
        match = MARKER_RE.search(line.strip())
        if not match:
            continue
        values = _parse_key_values(match.group("body"))
        test_id = values.get("test") or values.get("test-id")
        test_file = values.get("test-file") or values.get("file")
        break_file = values.get("break-file") or values.get("revert-file")
        command_text = values.get("command")
        if _is_documentation_marker_template(test_id, test_file, break_file):
            continue
        if not test_id or not test_file or not break_file:
            # Checklist prose like "Deliberate-break: revert the X branch" matches
            # MARKER_RE but is not a key=value marker; skip and keep searching.
            if not any(
                key in values
                for key in (
                    "test",
                    "test-id",
                    "test-file",
                    "file",
                    "break-file",
                    "revert-file",
                    "command",
                )
            ):
                continue
            raise ValueError("deliberate-break marker requires test, test-file, and break-file")
        command = tuple(shlex.split(command_text)) if command_text else _pytest_command(test_id)
        return DeliberateBreakSpec(test_id, test_file, break_file, command)
    return None


_PYTEST_NODE_IN_BACKTICKS_RE = re.compile(
    r"`((?:[^`]*(?:test|tests)[^`]*/)?[^`]+\.py)::(test_[A-Za-z_][A-Za-z0-9_]*)`"
)


def _parse_pytest_node_from_named_line(named_line: str) -> tuple[str, str] | None:
    """Return (test_file, test_name) when acceptance prose cites a full pytest node id."""

    match = _PYTEST_NODE_IN_BACKTICKS_RE.search(named_line)
    if not match:
        return None
    return match.group(1), match.group(2)


def _extract_fallback_test_name(named_line: str) -> str | None:
    """Extract a pytest test name from acceptance-criteria prose."""

    node = _parse_pytest_node_from_named_line(named_line)
    if node:
        return node[1]

    named_test_id = re.search(r"\bnamed test:\s*`([^`]+)`", named_line, re.IGNORECASE)
    if named_test_id:
        token = named_test_id.group(1).strip()
        if "::" in token:
            file_part, _, name_part = token.partition("::")
            if file_part.endswith(".py"):
                return name_part
        if token.startswith("test_"):
            return token

    quoted_with = re.search(r"\bwith\s+`([^`]+)`", named_line)
    if quoted_with:
        return quoted_with.group(1).strip()

    quoted_test = re.search(r"\btest\s+`([^`]+)`", named_line)
    if quoted_test:
        return quoted_test.group(1).strip()

    backtick_test = re.search(r"`(test_[A-Za-z_][A-Za-z0-9_]*)`", named_line)
    if backtick_test:
        return backtick_test.group(1)

    unquoted = re.search(r"\bwith\s+(test_[A-Za-z_][A-Za-z0-9_]*)", named_line)
    if unquoted:
        name = unquoted.group(1)
        tail = named_line[unquoted.end() :]
        if not tail or not (tail[0].isascii() and (tail[0].isalnum() or tail[0] == "_")):
            return name
    return None


def _parse_pytest_node_id_in_backticks(text: str) -> tuple[str, str] | None:
    """Return (test_file, test_name) when prose quotes a full pytest node id."""

    match = re.search(r"`([^`]+\.py::test_[^`]+)`", text)
    if not match:
        return None
    file_part, _, name_part = match.group(1).partition("::")
    if not file_part or not name_part:
        return None
    return file_part, name_part


_FAILURE_EXPECTATION_RE = re.compile(r"\b(?:fail|fails|failing|refused|raises)\b", re.IGNORECASE)
_PASSING_CONTROL_RE = re.compile(r"\b(?:still\s+passes|passes)\b", re.IGNORECASE)


def _break_line_failing_tests(break_line: str) -> list[str]:
    """Return break-line test names tied to a failure expectation, not a passing control."""

    matches = list(re.finditer(r"`(test_[A-Za-z_][A-Za-z0-9_]*)`", break_line))
    failing: list[str] = []
    for index, match in enumerate(matches):
        stop = matches[index + 1].start() if index + 1 < len(matches) else len(break_line)
        following = break_line[match.end() : stop]
        if _PASSING_CONTROL_RE.search(following):
            continue
        if _FAILURE_EXPECTATION_RE.search(following) and match.group(1) not in failing:
            failing.append(match.group(1))
    return failing


def _break_line_passing_controls(break_line: str) -> list[str]:
    """Return break-line test names tied to a passing expectation."""

    matches = list(re.finditer(r"`(test_[A-Za-z_][A-Za-z0-9_]*)`", break_line))
    passing: list[str] = []
    for index, match in enumerate(matches):
        stop = matches[index + 1].start() if index + 1 < len(matches) else len(break_line)
        following = break_line[match.end() : stop]
        if _PASSING_CONTROL_RE.search(following) and match.group(1) not in passing:
            passing.append(match.group(1))
    return passing


def _named_line_is_passing_control(line: str, control_names: set[str]) -> bool:
    if not control_names or "passes" not in line.lower():
        return False
    return any(re.search(rf"\b{re.escape(name)}\b", line) for name in control_names)


def _fallback_named_test_line(section: str, break_line: str) -> str:
    """Pick the acceptance line for the deliberate-break named test."""

    named_lines = [line for line in section.splitlines() if "named test:" in line.lower()]
    if not named_lines:
        return ""

    break_tests = [
        match.group(1) for match in re.finditer(r"`(test_[A-Za-z_][A-Za-z0-9_]*)`", break_line)
    ]
    if not break_tests:
        return named_lines[0]
    failing = _break_line_failing_tests(break_line)
    controls = _break_line_passing_controls(break_line)
    candidates = failing or [name for name in break_tests if name not in controls]
    picked: list[str] = []
    for test_name in candidates:
        pattern = re.compile(rf"\b{re.escape(test_name)}\b")
        for line in named_lines:
            if pattern.search(line) and line not in picked:
                picked.append(line)
                break
    if not picked:
        control_set = set(controls)
        for line in named_lines:
            if _named_line_is_passing_control(line, control_set):
                continue
            return line
        return named_lines[0]
    # Several candidates are all expected to fail: any of them proves the break, so run the
    # first rather than returning nothing (which would skip verification silently).
    return picked[0]


def _fallback_marker(section: str, markdown: str = "") -> DeliberateBreakSpec | None:
    break_line = next(
        (
            line
            for line in section.splitlines()
            if "deliberate-break" in line.lower() or "deliberate break" in line.lower()
        ),
        "",
    )
    named_line = _fallback_named_test_line(section, break_line)
    if not named_line or not break_line:
        return None

    break_file = _infer_break_file(break_line, named_line, markdown)
    node = _parse_pytest_node_from_named_line(named_line)
    if node:
        test_file, test_name = node
    else:
        named_node = re.search(
            r"\bnamed test:\s*`([^`]*\.py::test_[^`]+)`",
            named_line,
            re.IGNORECASE,
        )
        if named_node:
            test_file, test_name = named_node.group(1).split("::", 1)
        else:
            node_id = _parse_pytest_node_id_in_backticks(named_line)
            if node_id:
                test_file, test_name = node_id
            else:
                test_file_match = re.search(r"`([^`]*(?:test|tests)[^`]*\.py)`", named_line)
                raw_fallback_name = _extract_fallback_test_name(named_line)
                fallback_name = raw_fallback_name.strip() if raw_fallback_name is not None else None
                if not test_file_match or not fallback_name:
                    return None
                test_file = test_file_match.group(1)
                test_name = fallback_name
    test_name = test_name.strip()
    if not break_file or test_name == ":" or test_name.endswith("::"):
        return None
    test_id = f"{test_file}::{test_name}"
    return DeliberateBreakSpec(test_id, test_file, break_file, _pytest_command(test_id))


def _infer_break_file(break_line: str, named_line: str, markdown: str) -> str | None:
    """Pick a revert target from acceptance wording, skipping label-like backticks."""

    test_dir_names = frozenset({"test", "tests", "__tests__"})
    test_file_suffixes = (
        "_test.py",
        "_test.js",
        "_test.ts",
        "_test.tsx",
        ".test.js",
        ".test.ts",
        ".test.tsx",
        ".spec.js",
        ".spec.ts",
        ".spec.tsx",
    )
    implementation_suffixes = (".py", ".js", ".ts", ".tsx", ".mjs", ".cjs", ".sh")

    def _is_test_path(path: str) -> bool:
        parts = [part.lower() for part in path.strip("/").split("/") if part and part != "."]
        if not parts:
            return False
        if any(part in test_dir_names for part in parts[:-1]):
            return True
        name = parts[-1]
        if name in test_dir_names or name == "conftest.py":
            return True
        return name.startswith("test_") or name.endswith(test_file_suffixes)

    def _has_file_extension(path: str) -> bool:
        if path.endswith("/"):
            return False
        name = path.rsplit("/", 1)[-1]
        stem, sep, ext = name.rpartition(".")
        return bool(sep and stem and ext)

    def _is_repo_relative_path(path: str) -> bool:
        candidate = PurePosixPath(path.replace("\\", "/"))
        return not candidate.is_absolute() and ".." not in candidate.parts

    def _candidate_paths(text: str) -> list[str]:
        paths: list[str] = []
        for path in re.findall(r"`([^`]+)`", text):
            normalized = path.strip().rstrip(":")
            if not normalized:
                continue
            if re.fullmatch(r"[A-Za-z][\w-]*:\s*.+", normalized):
                continue
            if re.search(r"\s", normalized):
                continue
            path_only = normalized.split(":", 1)[0]
            if not _is_repo_relative_path(path_only):
                continue
            if "/" in path_only or path_only.endswith((".py", ".yml", ".yaml", ".js")):
                paths.append(path_only)
        return paths

    # Prefer the file explicitly described as being reverted. A deliberate-break
    # line may name the test command before its actual mutation target.
    for revert_match in re.finditer(
        r"\brevert(?:ing|ed)?\b[^`]{0,120}`([^`]+)`", break_line, re.IGNORECASE
    ):
        revert_paths = _candidate_paths(f"`{revert_match.group(1)}`")
        if revert_paths:
            return revert_paths[0]

    # The deliberate-break line is the explicit experiment target. Only fall
    # back to other acceptance prose when it does not name a path itself.
    break_paths = _candidate_paths(break_line)
    if break_paths:
        return break_paths[0]

    if re.search(r"ignore\s+extras", break_line, re.IGNORECASE):
        mutation_targets: list[str] = []
        for match in re.finditer(
            r"mutation\s+target[^`\n]{0,120}`([^`]+)`",
            markdown,
            re.IGNORECASE,
        ):
            path = match.group(1).strip().split(":", 1)[0]
            if path:
                mutation_targets.append(path)
        for path in mutation_targets:
            if path != "pa_core/config.py":
                return path
        for match in re.finditer(
            r"`(pa_core/config\.py)(?::\d+)?`",
            markdown,
            re.IGNORECASE,
        ):
            return match.group(1)

    if re.search(r"\bcontract\b", break_line, re.IGNORECASE):
        for path in _candidate_paths(named_line):
            if path.lower().endswith(".md"):
                return path

    text_mutation = re.search(
        r"\b(?:drop|remove|omit)\s+`[^`]+`\s+from\s+the\s+text\b", break_line, re.IGNORECASE
    )
    if text_mutation:
        source_paths: list[str] = [
            path
            for path in _candidate_paths(markdown)
            if path.startswith("src/") and path.endswith(".py")
        ]
        metric_paths = [path for path in source_paths if "metric_facts" in path]
        if metric_paths:
            return metric_paths[0]
        if source_paths:
            return source_paths[0]

    ordered_paths: list[str] = []
    for text in (named_line, markdown):
        ordered_paths.extend(_candidate_paths(text))

    snippet_break = (
        "result.error" in break_line.lower() or "comparison_verdict" in break_line.lower()
    )
    if snippet_break and "pr_verifier" in named_line:
        for path in ordered_paths:
            if path.startswith("scripts/") and path.endswith(".py") and "pr_verifier" in path:
                return path

    github_workflow_paths = [
        path for path in ordered_paths if ".github/workflows/" in path and not path.endswith("/")
    ]
    if github_workflow_paths:
        return github_workflow_paths[0]

    yaml_paths = [path for path in ordered_paths if path.endswith((".yml", ".yaml"))]
    if yaml_paths:
        return yaml_paths[0]

    implementation_paths = [
        path
        for path in ordered_paths
        if not path.endswith("/")
        and not _is_test_path(path)
        and path.lower().endswith(implementation_suffixes)
    ]
    if implementation_paths:
        return implementation_paths[0]

    non_test_file_paths = [
        path for path in ordered_paths if not _is_test_path(path) and _has_file_extension(path)
    ]
    if non_test_file_paths:
        return non_test_file_paths[0]

    return ordered_paths[0] if ordered_paths else None


def parse_deliberate_break_spec(markdown: str) -> DeliberateBreakSpec | None:
    section = _acceptance_criteria(markdown)
    # Prefer an explicit marker anywhere in the PR body so auto-status
    # rewrites of the Acceptance Criteria section cannot drop it.
    return (
        _explicit_marker(markdown)
        or _explicit_marker(section)
        or _fallback_marker(section, markdown)
    )


def _pytest_command(test_id: str) -> tuple[str, ...]:
    # This is a named-test proof, not a whole-suite coverage or plugin invocation.
    # Clear addopts and enable verbose reporting so skipped cases carry a node ID.
    return (sys.executable, "-m", "pytest", test_id, "-o", "addopts=", "-v")


def _supported_pyyaml_version(installed_version: str | None) -> bool:
    """Return whether an installed PyYAML version satisfies the bootstrap floor."""
    if installed_version is None:
        return False
    installed_match = re.fullmatch(
        r"(\d+(?:\.\d+)*)(?P<pre>(?:a|b|rc)\d+)?" r"(?:\.post\d+)?(?P<dev>\.dev\d+)?(?:\+[\w.-]+)?",
        installed_version,
    )
    floor_match = re.fullmatch(r"(\d+(?:\.\d+)*)", PYYAML_VERSION)
    if installed_match is None or floor_match is None:
        return False
    installed_release = tuple(int(part) for part in installed_match.group(1).split("."))
    floor_release = tuple(int(part) for part in floor_match.group(1).split("."))
    width = max(len(installed_release), len(floor_release))
    normalized_installed = installed_release + (0,) * (width - len(installed_release))
    normalized_floor = floor_release + (0,) * (width - len(floor_release))
    if normalized_installed != normalized_floor:
        return normalized_installed > normalized_floor
    return installed_match.group("pre") is None and installed_match.group("dev") is None


def _ensure_pytest_runtime_deps() -> None:
    """Install lightweight dependencies that Gate test-quality may not preinstall.

    Gate's test-quality job installs only ``pytest``. Deliberate-break may still
    collect tests that import PyYAML (for example via ``sync_manifest_compiler``).
    Installing here avoids editing ``pr-00-gate.yml``, which forces an
    Actions ``action_required`` approval wait on workflow-touching PRs.
    """
    try:
        installed_version = metadata.version("PyYAML")
    except metadata.PackageNotFoundError:
        installed_version = None
    import_error: Exception | None = None
    if _supported_pyyaml_version(installed_version):
        try:
            import_module("yaml")
        except Exception as exc:
            # Any ordinary import-time failure means the installed distribution
            # is unusable. Reinstall the locked wheel before collecting tests.
            import_error = exc
        else:
            return
    if not _supported_pyyaml_version(installed_version) or import_error is not None:
        # Local and custom environments are user-owned; dependency repair may
        # mutate the active interpreter only in GitHub Actions.
        if os.environ.get("GITHUB_ACTIONS") != "true":
            error = ImportError(
                f"PyYAML >= {PYYAML_VERSION} is required; install "
                f"'PyYAML>={PYYAML_VERSION}' in the active environment"
            )
            raise error from import_error
        command = [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--upgrade",
        ]
        if import_error is not None:
            command.append("--force-reinstall")
        command.extend(PYTEST_RUNTIME_DEPENDENCIES)
        subprocess.run(
            command,
            check=True,
            text=True,
            capture_output=True,
            timeout=DEFAULT_TIMEOUT_SECONDS,
        )
        try:
            import_module("yaml")
        except Exception as retry_error:
            error = ImportError(f"PyYAML remained unimportable after reinstall: {retry_error}")
            raise error from (import_error or retry_error)


def _pyyaml_runtime_needs_repair() -> bool:
    """Return whether the active PyYAML runtime is missing, stale, or unusable."""
    try:
        installed_version = metadata.version("PyYAML")
    except metadata.PackageNotFoundError:
        return True
    if not _supported_pyyaml_version(installed_version):
        return True
    try:
        import_module("yaml")
    except Exception:
        return True
    return False


def _uses_pytest_runtime(command: tuple[str, ...]) -> bool:
    """Return whether a command runs pytest in the active Python environment."""
    if not command:
        return False
    if Path(command[0]).name == "pytest":
        pytest_path = shutil.which(command[0])
        if not pytest_path:
            return False
        launcher = _python_shebang_launcher(Path(pytest_path), shutil.which)
        if launcher is None:
            return False
        launcher_probe = (
            launcher[0],
            *_drop_interactive_python_flags(launcher[1:]),
            "-c",
            PYYAML_PROBE_CODE,
        )
        return Path(launcher[0]).resolve() == Path(
            sys.executable
        ).resolve() and not _python_probe_changes_import_context(launcher_probe)
    executable = shutil.which(command[0]) or command[0]
    probe = _python_module_pytest_probe(command, 0)
    return (
        Path(executable).resolve() == Path(sys.executable).resolve()
        and probe is not None
        and not _python_probe_changes_import_context(probe)
    )


def _run(
    command: tuple[str, ...],
    cwd: Path,
    *,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    pythonpath = str(cwd)
    if env.get("PYTHONPATH"):
        pythonpath = pythonpath + os.pathsep + env["PYTHONPATH"]
    env["PYTHONPATH"] = pythonpath
    return subprocess.run(
        list(command),
        cwd=cwd,
        text=True,
        capture_output=True,
        env=env,
        timeout=timeout,
    )


UV_RUN_VALUE_OPTIONS = frozenset(
    {
        "-C",
        "-P",
        "-f",
        "-i",
        "-p",
        "-w",
        "--allow-insecure-host",
        "--cache-dir",
        "--color",
        "--config-file",
        "--config-setting",
        "--config-settings-package",
        "--default-index",
        "--directory",
        "--env-file",
        "--exclude-newer",
        "--exclude-newer-package",
        "--extra",
        "--extra-index-url",
        "--find-links",
        "--fork-strategy",
        "--group",
        "--index",
        "--index-strategy",
        "--index-url",
        "--keyring-provider",
        "--link-mode",
        "--no-binary-package",
        "--no-build-isolation-package",
        "--no-build-package",
        "--no-extra",
        "--no-group",
        "--no-sources-package",
        "--only-group",
        "--package",
        "--prerelease",
        "--project",
        "--python",
        "--python-platform",
        "--refresh-package",
        "--reinstall-package",
        "--resolution",
        "--upgrade-package",
        "--with",
        "--with-editable",
        "--with-requirements",
    }
)


def _uv_run_pytest_prefix(command: tuple[str, ...]) -> tuple[str, ...] | None:
    """Return ``uv run`` plus options when its command operand is pytest."""
    if len(command) < 3 or Path(command[0]).name != "uv" or command[1] != "run":
        return None
    index = 2
    while index < len(command) and command[index].startswith("-"):
        option = command[index]
        if option == "--":
            index += 1
            break
        index += 2 if option in UV_RUN_VALUE_OPTIONS else 1
    if index >= len(command) or Path(command[index]).name != "pytest":
        return None
    return command[:index]


def _uv_module_pytest_prefix(command: tuple[str, ...]) -> tuple[str, ...] | None:
    """Return uv options preceding ``-m pytest`` or ``--module pytest``."""
    if len(command) < 4 or Path(command[0]).name != "uv" or command[1] != "run":
        return None
    index = 2
    while index < len(command) and command[index].startswith("-"):
        option = command[index]
        if option in {"-m", "--module"}:
            if index + 1 < len(command) and command[index + 1] == "pytest":
                return command[:index]
            return None
        if option == "--":
            return None
        index += 2 if option in UV_RUN_VALUE_OPTIONS else 1
    return None


PYTHON_VALUE_OPTIONS = frozenset({"-W", "-X", "--check-hash-based-pycs"})
PYTHON_TERMINATING_OPTIONS = frozenset({"-", "--", "-?", "-V", "-VV", "-h", "--help", "--version"})
PYTHON_COMPACT_FLAGS = frozenset("bBdEIiOPqRstuvx")
PYTHON_IMPORT_CONTEXT_FLAGS = frozenset("EIPsS")


def _python_probe_changes_import_context(probe: tuple[str, ...]) -> bool:
    """Return whether a probe uses flags that can change module visibility."""
    for option in probe[1:]:
        if option == "-c":
            break
        if not option.startswith("-") or option.startswith("--"):
            continue
        for character in option[1:]:
            if character in PYTHON_IMPORT_CONTEXT_FLAGS:
                return True
            if character in {"W", "X"}:
                break
    return False


def _drop_interactive_python_flags(options: tuple[str, ...]) -> tuple[str, ...]:
    """Omit lowercase ``-i`` from probe argv.

    Interactive mode forces a prompt after ``-c`` scripts. An import-time
    traceback followed by EOF then exits 0, so PyYAML probe return codes
    become unreliable when ``i`` is preserved from the original launcher.
    Uppercase ``-I`` (isolated mode) is kept.
    """
    cleaned: list[str] = []
    for option in options:
        if option == "-i":
            continue
        if option.startswith("-") and not option.startswith("--") and len(option) > 1:
            body = option[1:]
            kept: list[str] = []
            for position, character in enumerate(body):
                if character == "i":
                    continue
                kept.append(character)
                if character in {"W", "X"}:
                    kept.append(body[position + 1 :])
                    break
            cleaned_body = "".join(kept)
            if not cleaned_body:
                continue
            cleaned.append(f"-{cleaned_body}")
            continue
        cleaned.append(option)
    return tuple(cleaned)


def _python_module_pytest_probe(
    command: tuple[str, ...],
    python_index: int,
) -> tuple[str, ...] | None:
    """Replace Python's program selector only when it is exactly ``-m pytest``."""
    index = python_index + 1
    while index < len(command):
        option = command[index]
        if option == "-m":
            if index + 1 < len(command) and command[index + 1] == "pytest":
                return (
                    *command[: python_index + 1],
                    *_drop_interactive_python_flags(command[python_index + 1 : index]),
                    "-c",
                    PYYAML_PROBE_CODE,
                )
            return None
        if (
            option == "-c"
            or option in PYTHON_TERMINATING_OPTIONS
            or option.startswith("--help-")
            or not option.startswith("-")
        ):
            return None
        if option in PYTHON_VALUE_OPTIONS:
            if option == "--check-hash-based-pycs" and (
                index + 1 >= len(command)
                or command[index + 1] not in {"always", "default", "never"}
            ):
                return None
            index += 2
            continue
        if option.startswith("--"):
            return None
        if option.startswith("-") and not option.startswith("--"):
            compact = option[1:]
            for position, character in enumerate(compact):
                if character in PYTHON_COMPACT_FLAGS:
                    continue
                if character in {"V", "h", "?"}:
                    return None
                if character in {"W", "X"}:
                    index += 2 if position + 1 == len(compact) else 1
                    break
                if character in {"c", "m"}:
                    selector_value = compact[position + 1 :]
                    if character == "m" and (
                        selector_value == "pytest"
                        or (
                            not selector_value
                            and index + 1 < len(command)
                            and command[index + 1] == "pytest"
                        )
                    ):
                        prefix = compact[:position].replace("i", "")
                        preserved = (f"-{prefix}",) if prefix else ()
                        return (
                            *command[: python_index + 1],
                            *_drop_interactive_python_flags(command[python_index + 1 : index]),
                            *preserved,
                            "-c",
                            PYYAML_PROBE_CODE,
                        )
                    return None
                return None
            else:
                index += 1
            continue
        index += 1
    return None


def _uv_python_module_probe(command: tuple[str, ...]) -> tuple[str, ...] | None:
    """Build a probe for ``uv run [options] python [flags] -m pytest``."""
    if len(command) < 4 or Path(command[0]).name != "uv" or command[1] != "run":
        return None
    index = 2
    while index < len(command) and command[index].startswith("-"):
        option = command[index]
        if option in {"-m", "--module"}:
            return None
        if option == "--":
            index += 1
            break
        index += 2 if option in UV_RUN_VALUE_OPTIONS else 1
    if index >= len(command) or not re.fullmatch(
        r"python(?:\d+(?:\.\d+)*)?", Path(command[index]).name
    ):
        return None
    return _python_module_pytest_probe(command, index)


def _is_pytest_command(command: tuple[str, ...]) -> bool:
    """Classify pytest execution independently of who owns its environment."""
    return bool(
        command
        and (
            Path(command[0]).name == "pytest"
            or (
                re.fullmatch(r"python(?:\d+(?:\.\d+)*)?", Path(command[0]).name)
                and _python_module_pytest_probe(command, 0) is not None
            )
            or _uv_run_pytest_prefix(command) is not None
            or _uv_module_pytest_prefix(command) is not None
            or _uv_python_module_probe(command) is not None
        )
    )


def _python_shebang_launcher(
    executable: Path,
    resolve_name: Callable[[str], str | None],
) -> tuple[str, ...] | None:
    """Return a verified Python shebang launcher, preserving interpreter flags."""
    try:
        shebang = executable.read_text(encoding="utf-8").splitlines()[0]
    except _OSERROR_UNICODE_INDEX_ERRORS:
        return None
    if not shebang.startswith("#!"):
        return None
    try:
        launcher = shlex.split(shebang[2:].strip())
    except ValueError:
        return None
    if not launcher:
        return None
    if Path(launcher[0]).name == "env":
        env_args = launcher[1:]
        if env_args[:1] == ["-S"]:
            env_args = env_args[1:]
        if not env_args or not re.fullmatch(r"python(?:\d+(?:\.\d+)*)?", Path(env_args[0]).name):
            return None
        resolved = resolve_name(env_args[0])
        if not resolved:
            return None
        return (resolved, *env_args[1:])
    if re.fullmatch(r"python(?:\d+(?:\.\d+)*)?", Path(launcher[0]).name):
        return tuple(launcher)
    return None


def _uv_pytest_python_launcher(uv_run_prefix: tuple[str, ...], cwd: Path) -> tuple[str, ...] | None:
    """Resolve the Python shebang launcher used by ``uv run pytest``."""
    located = _run((*uv_run_prefix, "which", "pytest"), cwd)
    if located.returncode != 0 or not located.stdout.strip():
        return None

    def resolve_name(name: str) -> str | None:
        resolved = _run((*uv_run_prefix, "which", name), cwd)
        if resolved.returncode != 0 or not resolved.stdout.strip():
            return None
        return resolved.stdout.strip().splitlines()[-1]

    pytest_path = Path(located.stdout.strip().splitlines()[-1])
    return _python_shebang_launcher(pytest_path, resolve_name)


def _pyyaml_probe_command(command: tuple[str, ...], cwd: Path) -> tuple[str, ...] | None:
    """Return a read-only PyYAML import probe for the pytest launcher's runtime."""
    if uv_prefix := _uv_module_pytest_prefix(command):
        return (*uv_prefix, "python", "-c", PYYAML_PROBE_CODE)
    if probe := _uv_python_module_probe(command):
        return probe
    if command and re.fullmatch(r"python(?:\d+(?:\.\d+)*)?", Path(command[0]).name):
        return _python_module_pytest_probe(command, 0)
    if (uv_prefix := _uv_run_pytest_prefix(command)) and (
        launcher := _uv_pytest_python_launcher(uv_prefix, cwd)
    ):
        return (
            launcher[0],
            *_drop_interactive_python_flags(launcher[1:]),
            "-c",
            PYYAML_PROBE_CODE,
        )
    if command and Path(command[0]).name == "pytest":
        pytest_path = shutil.which(command[0])
        if pytest_path and (launcher := _python_shebang_launcher(Path(pytest_path), shutil.which)):
            return (
                launcher[0],
                *_drop_interactive_python_flags(launcher[1:]),
                "-c",
                PYYAML_PROBE_CODE,
            )
    return None


def _pyyaml_probe_succeeds(command: tuple[str, ...], cwd: Path) -> bool:
    """Check PyYAML in the same subprocess context as the pytest command."""
    probe_command = _pyyaml_probe_command(command, cwd)
    if probe_command is None:
        return False
    probe = _run(probe_command, cwd)
    return probe.returncode == 0 and PYYAML_PROBE_SENTINEL in probe.stdout


def _run_with_runtime_deps(
    command: tuple[str, ...],
    cwd: Path,
) -> subprocess.CompletedProcess[str]:
    """Run the check, repairing PyYAML only after a YAML-triggered failure."""
    managed_runtime = _uses_pytest_runtime(command)
    try:
        completed = _run(command, cwd)
    except OSError as exc:
        raise CommandUnavailableError(exc) from exc
    if completed.returncode == 0:
        return completed

    output = f"{completed.stdout}\n{completed.stderr}".lower()
    missing_pyyaml = any(
        marker in output
        for marker in (
            "no module named 'yaml'",
            'no module named "yaml"',
            "modulenotfounderror: yaml",
            "importerror: yaml",
        )
    )
    yaml_traceback = bool(re.search(r"(?:^|[/\\])yaml[/\\][^\n]*", output, re.MULTILINE))
    if yaml_traceback and not missing_pyyaml:
        if managed_runtime:
            try:
                missing_pyyaml = _pyyaml_runtime_needs_repair() or not _pyyaml_probe_succeeds(
                    command, cwd
                )
            except OSError as exc:
                raise CommandUnavailableError(exc) from exc
        elif probe_command := _pyyaml_probe_command(command, cwd):
            try:
                probe = _run(probe_command, cwd)
            except OSError as exc:
                raise CommandUnavailableError(exc) from exc
            missing_pyyaml = probe.returncode != 0 or PYYAML_PROBE_SENTINEL not in probe.stdout
    if not missing_pyyaml:
        return completed

    if not managed_runtime:
        error = ImportError(
            "PyYAML failed inside a wrapped or custom deliberate-break command; "
            "automatic repair is disabled because the wrapper may use a different "
            "Python environment"
        )
        raise RuntimeDependencyError(error) from error

    try:
        _ensure_pytest_runtime_deps()
    except _SUBPROCESS_IMPORT_OS_ERRORS as exc:
        raise RuntimeDependencyError(exc) from exc
    try:
        probe_succeeded = _pyyaml_probe_succeeds(command, cwd)
    except OSError as exc:
        raise CommandUnavailableError(exc) from exc
    if not probe_succeeded:
        error = ImportError("PyYAML remained unavailable in the managed pytest command environment")
        raise RuntimeDependencyError(error) from error
    try:
        return _run(command, cwd)
    except OSError as exc:
        raise CommandUnavailableError(exc) from exc


_MISSING_MODULE_RE = re.compile(r"ModuleNotFoundError: No module named ['\"]([^'\"]+)['\"]")
# A ModuleNotFoundError only means "the test never ran" when pytest raised it while COLLECTING.
# The same exception from inside a test body is an ordinary failure of a test that did run, and
# reporting that as not-importable would hide a real acceptance failure behind an environment
# excuse. Require pytest's own collection diagnostics as corroboration.
_COLLECTION_ERROR_RE = re.compile(
    r"ImportError while importing test module|ERROR collecting|errors during collection",
    re.IGNORECASE,
)


_TEST_RESULT_RE = re.compile(r"""(?mx)
    ^(?:(?P<summary_status>PASSED|FAILED|SKIPPED)\s+(?P<summary_tail>.+)
      |(?P<verbose_node>.+)\s+
       (?P<verbose_status>PASSED|FAILED|SKIPPED)(?:\ \(.*\))?(?:\s+\[\s*\d+%\])?\s*)$
    """)


def _pytest_node_id_matches_selected(selected: str, executed: str) -> bool:
    """Return whether an executed pytest node is the selected test identity.

    A base-function selector runs all of that function's parametrized cases, so
    ``test_case`` legitimately selects ``test_case[param]``.  An explicitly
    selected parametrized node remains exact: another parameter, function, or
    file cannot establish deliberate-break proof.
    """
    return executed == selected or ("[" not in selected and executed.startswith(f"{selected}["))


def _pytest_summary_node(summary_tail: str) -> str | None:
    """Extract a node ID from pytest's ``FAILED node - detail`` summary record."""
    separator = summary_tail.find("::")
    if separator < 0:
        return None
    parameter_start = summary_tail.find("[", separator + 2)
    if parameter_start < 0:
        detail = summary_tail.find(" - ", separator + 2)
        return summary_tail if detail < 0 else summary_tail[:detail]
    boundary = None
    index = summary_tail.find(" - ", parameter_start)
    saw_separator = index >= 0
    while index >= 0:
        if summary_tail[index - 1] == "]":
            if boundary is not None:
                return None
            boundary = index
        index = summary_tail.find(" - ", index + 3)
    if summary_tail.endswith("]"):
        return summary_tail if boundary is None else None
    if not saw_separator:
        return summary_tail
    return summary_tail[:boundary] if boundary is not None else None


def _pytest_results_from_output(*streams: str | None) -> list[tuple[str, str]]:
    """Return pytest result status and node ID pairs from its terminal output."""
    joined = "\n".join(stream for stream in streams if stream)
    results = []
    for match in _TEST_RESULT_RE.finditer(joined):
        status = match["summary_status"] or match["verbose_status"]
        node = (
            _pytest_summary_node(match["summary_tail"])
            if match["summary_status"]
            else match["verbose_node"]
        )
        if node is not None and "::" in node:
            results.append((status, node))
    return results


def _pytest_selected_nodes(
    run: subprocess.CompletedProcess[str], selected: str, status: str
) -> set[str]:
    """Return the selected pytest nodes that reported ``status``."""
    return {
        node
        for node_status, node in _pytest_results_from_output(run.stdout, run.stderr)
        if node_status == status and _pytest_node_id_matches_selected(selected, node)
    }


def _pytest_test_was_skipped(run: subprocess.CompletedProcess[str], selected: str) -> bool:
    """Return whether the selected test was skipped and none of its cases passed or failed."""
    if _pytest_results_from_output(run.stdout, run.stderr):
        return bool(_pytest_selected_nodes(run, selected, "SKIPPED")) and not (
            _pytest_selected_nodes(run, selected, "PASSED")
            or _pytest_selected_nodes(run, selected, "FAILED")
        )
    # Quiet commands can omit node IDs and, with -qq, the final summary.
    output = (run.stdout or "").strip()
    summary = output.rpartition("\n")[2].strip("= ")
    return run.returncode == 0 and bool(
        re.fullmatch(r"\d+ skipped(?:, \d+ (?:deselected|warnings?))* in \d+(?:\.\d+)?s", summary)
        or re.fullmatch(r"s+\s+\[100%\]", output)
    )


def _pytest_reported_no_collectors_for_selected(
    *streams: str | None, selected_test_id: str
) -> bool:
    """Return whether pytest could not collect the selected node (Gate run 51989353264)."""

    joined = "\n".join(stream for stream in streams if stream)
    if not joined or "found no collectors" not in joined.casefold():
        return False
    if any(
        _pytest_node_id_matches_selected(selected_test_id, node)
        for _, node in _pytest_results_from_output(joined)
    ):
        return False
    file_part, sep, name_part = selected_test_id.partition("::")
    normalized = joined.replace("\\", "/")
    if sep and name_part and f"{file_part}{sep}{name_part}" in normalized:
        return True
    if (
        sep
        and name_part
        and f"::{name_part}" in normalized
        and file_part.split("/")[-1] in normalized
    ):
        return True
    return file_part in normalized


def _missing_module_is_break_file(missing: str, break_file: str) -> bool:
    """Return whether a collection-time missing module is the declared new break-file module.

    Any dotted suffix of the break file's path counts (``src/pkg/mod.py`` may be imported as
    ``pkg.mod``), as does a missing parent package of that path when the package itself is new.
    """
    path = PurePosixPath(break_file.replace("\\", "/"))
    if path.suffix != ".py":
        return False
    parts = [*path.parent.parts, path.stem]
    if parts[-1] == "__init__":
        parts = parts[:-1]
    parts = [part for part in parts if part not in ("", ".")]
    if not parts:
        return False
    for start in range(len(parts)):
        candidate = parts[start:]
        dotted = ".".join(candidate)
        if missing == dotted or (len(candidate) > 1 and dotted.startswith(f"{missing}.")):
            return True
    return False


def _missing_module_from_pytest_output(
    *streams: str | None, executed_test_id: str | None = None
) -> str | None:
    """Return the module missing at COLLECTION time, or None if that is not the failure.

    Collection-time ImportErrors surface inside pytest's captured output rather than as an
    exception this script can catch, which is why they previously landed in the generic
    head-test-failed branch.
    """
    joined = "\n".join(stream for stream in streams if stream)
    if not joined or not _COLLECTION_ERROR_RE.search(joined):
        return None
    if executed_test_id is not None and any(
        _pytest_node_id_matches_selected(executed_test_id, node)
        for _, node in _pytest_results_from_output(joined)
    ):
        return None
    match = _MISSING_MODULE_RE.search(joined)
    return match.group(1) if match else None


def _runtime_dependency_error_result(error: Exception) -> dict[str, object]:
    """Map dependency-repair failures consistently for head and base runs."""
    if isinstance(error, subprocess.TimeoutExpired):
        return _json_result(
            VERDICT_BROKEN,
            reason="dependency-install-timeout",
            command=list(error.cmd) if isinstance(error.cmd, (tuple, list)) else str(error.cmd),
            timeout=error.timeout,
        )
    if isinstance(error, subprocess.CalledProcessError):
        return _json_result(
            VERDICT_BROKEN,
            reason="dependency-install-failed",
            command=list(error.cmd) if isinstance(error.cmd, (tuple, list)) else str(error.cmd),
            returncode=error.returncode,
            stdout=_subprocess_output_text(error.stdout),
            stderr=_subprocess_output_text(error.stderr),
        )
    if isinstance(error, ImportError):
        return _json_result(
            VERDICT_BROKEN,
            reason="dependency-import-failed",
            detail=str(error),
            cause=str(error.__cause__) if error.__cause__ is not None else None,
        )
    return _json_result(
        VERDICT_BROKEN,
        reason="dependency-install-unavailable",
        detail=str(error),
    )


def _git(
    args: list[str],
    cwd: Path,
    *,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        text=True,
        capture_output=True,
        timeout=timeout,
    )


def _assertion_diff_lines(diff_text: str) -> Iterator[str]:
    """Yield removed assertion lines; adding a new assertion is valid test growth."""
    for line in diff_text.splitlines():
        if line.startswith("-") and not line.startswith("---") and ASSERTION_DIFF_RE.search(line):
            yield line[:240]


def _git_show_file(ref: str, test_file: str, cwd: Path) -> str | None:
    """Return ``test_file`` as stored at ``ref``, or None when it does not exist there."""

    try:
        return _git(["show", f"{ref}:{test_file}"], cwd).stdout
    except subprocess.CalledProcessError:
        return None


def _git_path_exists(ref: str, path: str, cwd: Path) -> bool:
    """Return whether ``path`` exists at ``ref`` without reading (or decoding) its blob.

    ``git cat-file -e`` exits non-zero for a missing path; timeouts and an unavailable git
    propagate so the caller can report them as a structured BROKEN verdict.
    """

    try:
        _git(["cat-file", "-e", f"{ref}:{path}"], cwd)
    except subprocess.CalledProcessError:
        return False
    return True


def _is_assertion_check(node: ast.AST) -> bool:
    if isinstance(node, ast.Assert):
        return True
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "raises":
            return True
        if isinstance(func, ast.Name) and func.id == "raises":
            return True
    return False


def _count_direct_body_assertions(node: ast.AST) -> int:
    """Count assert/raises in a test body, excluding nested functions and lambdas."""

    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return 0
    count = 0
    pending: list[ast.AST] = list(node.body)
    while pending:
        child = pending.pop()
        # A nested function may never run, wherever it is defined.
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        count += _is_assertion_check(child)
        pending.extend(ast.iter_child_nodes(child))
    return count


def _test_function_checks(source: str | None) -> dict[str, int] | None:
    """Map each top-level (and class-level) test function to its assert/raises count."""

    if source is None:
        return {}
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    functions: dict[str, int] = {}

    def _record(name: str, node: ast.AST) -> None:
        functions[name] = _count_direct_body_assertions(node)

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _record(node.name, node)
        elif isinstance(node, ast.ClassDef):
            for member in node.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    _record(f"{node.name}.{member.name}", member)
    return functions


def _diff_base(base: str, head: str, cwd: Path) -> str:
    """Return the merge base that ``git diff base...head`` compares against."""

    try:
        return _git(["merge-base", base, head], cwd).stdout.strip() or base
    except subprocess.CalledProcessError:
        return base


def _test_function_added(base: str, head: str, test_file: str, test_name: str, cwd: Path) -> bool:
    """Return True when top-level ``test_name`` is absent at base and present at HEAD."""

    function_name = test_name.split("[", 1)[0]
    if not function_name:
        return False
    base_functions = _test_function_checks(
        _git_show_file(_diff_base(base, head, cwd), test_file, cwd)
    )
    head_functions = _test_function_checks(_git_show_file(head, test_file, cwd))
    if base_functions is None or head_functions is None:
        return False
    return function_name not in base_functions and function_name in head_functions


def _existing_tests_keep_checks(base: str, head: str, test_file: str, cwd: Path) -> bool:
    """Return True when every test function present at base keeps its assert/raises count."""

    base_functions = _test_function_checks(
        _git_show_file(_diff_base(base, head, cwd), test_file, cwd)
    )
    head_functions = _test_function_checks(_git_show_file(head, test_file, cwd))
    if base_functions is None or head_functions is None:
        return False
    return all(head_functions.get(name, 0) >= count for name, count in base_functions.items())


def _removed_assertion_base_lineno(diff_text: str) -> list[tuple[str, int]]:
    """Return removed assertion diff lines with their 1-based base line numbers."""

    removed_with_lineno: list[tuple[str, int]] = []
    base_line = 0
    for line in diff_text.splitlines():
        if line.startswith("@@"):
            match = re.match(r"@@ -(\d+)(?:,\d+)? \+", line)
            if match:
                base_line = int(match.group(1))
            continue
        if line.startswith("-") and not line.startswith("---"):
            if ASSERTION_DIFF_RE.search(line):
                removed_with_lineno.append((line[:240], base_line))
            base_line += 1
            continue
        if line.startswith("+") and not line.startswith("+++"):
            continue
        if line.startswith(" "):
            base_line += 1
    return removed_with_lineno


def _test_function_line_ranges(source: str | None) -> dict[str, tuple[int, int]]:
    """Map tracked test functions to inclusive (start, end) line ranges of their direct body."""

    if source is None:
        return {}
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}

    ranges: dict[str, tuple[int, int]] = {}

    def _record(name: str, node: ast.AST) -> None:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return
        # Get the direct body range, excluding nested functions
        # start is the first line of the body
        start = node.body[0].lineno if node.body else node.lineno
        # end is the last line of the direct body (before any nested defs or the function end)
        # We need to find the last line that's not inside a nested def
        end = node.end_lineno or node.lineno
        # For now, just use the whole function range
        # The nested def check will be done separately in the exemption logic
        ranges[name] = (start, end)

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _record(node.name, node)
        elif isinstance(node, ast.ClassDef):
            for member in node.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    _record(f"{node.name}.{member.name}", member)
    return ranges


def _lineno_in_nested_def(lineno: int, source: str | None) -> bool:
    """Check if a line number falls inside any nested function definition."""
    if source is None:
        return False
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False

    for node in ast.walk(tree):
        # A nested function has a parent that is also a function or class.
        if isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef)
        ) and not _is_top_level_or_class_member(node, tree):
            start = node.lineno
            end = node.end_lineno or node.lineno
            if start <= lineno <= end:
                return True
    return False


def _is_top_level_or_class_member(node: ast.AST, tree: ast.AST) -> bool:
    """Check if a node is at module level or a direct member of a class."""
    # Walk from the node up to the root, checking if we hit a FunctionDef/AsyncFunctionDef
    # before hitting the root or a ClassDef
    parent = None

    # Try to find the parent by walking the tree
    for potential_parent in ast.walk(tree):
        if (
            isinstance(potential_parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and node in potential_parent.body
        ):
            parent = potential_parent
            break

    # Module-level nodes and class members are top level; a node nested inside
    # another function is not.
    return not isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef))


def _lineno_in_test_function(lineno: int, ranges: dict[str, tuple[int, int]]) -> bool:
    return any(start <= lineno <= end for start, end in ranges.values())


def _changed_assertions(
    base: str,
    head: str,
    test_file: str,
    cwd: Path,
    pr_body: str | None = None,
    *,
    deliberate_test_name: str | None = None,
) -> list[str]:
    """Keep the legacy body argument without letting PR text waive tamper checks.

    Removed assertion lines are reported unless the deliberate-break test function is new
    on HEAD and every existing test function in ``test_file`` keeps at least as many
    assert/raises checks as it had at base (a one-for-one expectation update).
    """
    del pr_body  # Legacy argument: PR text never waives a tamper check.
    status = _git(["diff", "--name-status", f"{base}...{head}", "--", test_file], cwd)
    if any(line.split("\t", 1)[0] == "A" for line in status.stdout.splitlines()):
        return []
    completed = _git(
        ["diff", "--no-ext-diff", "--unified=0", f"{base}...{head}", "--", test_file],
        cwd,
    )
    removed = list(_assertion_diff_lines(completed.stdout))
    if (
        removed
        and deliberate_test_name
        and _test_function_added(base, head, test_file, deliberate_test_name, cwd)
        and _existing_tests_keep_checks(base, head, test_file, cwd)
    ):
        base_source = _git_show_file(_diff_base(base, head, cwd), test_file, cwd)
        ranges = _test_function_line_ranges(base_source)
        removed_with_lineno = _removed_assertion_base_lineno(completed.stdout)
        # Build a mapping from line to list of line numbers (handles duplicates)
        lineno_map: dict[str, list[int]] = {}
        for line, lineno in removed_with_lineno:
            if line not in lineno_map:
                lineno_map[line] = []
            lineno_map[line].append(lineno)

        def _can_exempt(line: str) -> bool:
            """Check if a removed assertion line can be exempted from tamper reporting."""
            linenos = lineno_map.get(line)
            if not linenos:
                return False
            for ln in linenos:
                # Module-level or in nested def: must be reported, cannot exempt
                if not _lineno_in_test_function(ln, ranges):
                    return False
                # In test function but also in nested def: must be reported
                if _lineno_in_nested_def(ln, base_source):
                    return False
            # All occurrences are in test function direct bodies
            return True

        return [line for line in removed if not _can_exempt(line)]
    return removed


def _archive_ref(base: str, target: Path, cwd: Path) -> None:
    archive = subprocess.run(
        ["git", "archive", "--format=tar", base],
        cwd=cwd,
        check=True,
        capture_output=True,
        timeout=DEFAULT_TIMEOUT_SECONDS,
    )
    target_root = target.resolve()
    with tarfile.open(fileobj=BytesIO(archive.stdout), mode="r:") as tar:
        for member in tar:
            member_path = target_root / member.name
            resolved = member_path.resolve()
            if not resolved.is_relative_to(target_root):
                raise ValueError(f"unsafe archive path: {member.name}")
            if member.isdir():
                resolved.mkdir(parents=True, exist_ok=True)
                continue
            if not member.isfile():
                continue
            resolved.parent.mkdir(parents=True, exist_ok=True)
            source = tar.extractfile(member)
            if source is None:
                continue
            with source, resolved.open("wb") as destination:
                shutil.copyfileobj(source, destination)
            resolved.chmod(member.mode & 0o777)


def verify_spec(
    spec: DeliberateBreakSpec,
    *,
    base: str,
    head: str = "HEAD",
    cwd: Path | None = None,
    enforce_tamper: bool = True,
    pr_body: str | None = None,
) -> dict[str, object]:
    result = _verify_spec(
        spec, base=base, head=head, cwd=cwd, enforce_tamper=enforce_tamper, pr_body=pr_body
    )
    if result["verdict"] != VERDICT_PASS:
        result["marker_hint"] = _format_marker_hint(spec)
    return result


def _verify_spec(
    spec: DeliberateBreakSpec,
    *,
    base: str,
    head: str,
    cwd: Path | None,
    enforce_tamper: bool,
    pr_body: str | None,
) -> dict[str, object]:
    repo = cwd or Path.cwd()
    test_path = repo / spec.test_file
    if not test_path.is_file():
        return _json_result(
            VERDICT_BROKEN,
            reason="test-file-missing",
            test_file=spec.test_file,
        )

    try:
        if enforce_tamper:
            deliberate_test_name = (
                spec.test_id.split("[", 1)[0].partition("::")[2].replace("::", ".") or None
            )
            tampered = _changed_assertions(
                base,
                head,
                spec.test_file,
                repo,
                pr_body,
                deliberate_test_name=deliberate_test_name,
            )
            if tampered:
                return _json_result(
                    VERDICT_BROKEN,
                    reason="test-assertion-tamper",
                    test_file=spec.test_file,
                    changed_assertions=tampered,
                )

    except subprocess.TimeoutExpired as exc:
        return _json_result(
            VERDICT_BROKEN,
            reason="tamper-check-timeout",
            command=list(exc.cmd) if isinstance(exc.cmd, (tuple, list)) else str(exc.cmd),
            timeout=exc.timeout,
        )
    except subprocess.CalledProcessError as exc:
        return _json_result(
            VERDICT_BROKEN,
            reason="tamper-check-failed",
            command=list(exc.cmd) if isinstance(exc.cmd, (tuple, list)) else str(exc.cmd),
            returncode=exc.returncode,
            stdout=exc.stdout,
            stderr=exc.stderr,
        )
    except OSError as exc:
        return _json_result(
            VERDICT_BROKEN,
            reason="tamper-check-unavailable",
            detail=str(exc),
        )

    try:
        head_run = _run_with_runtime_deps(spec.command, repo)
    except subprocess.TimeoutExpired as exc:
        return _json_result(
            VERDICT_BROKEN,
            reason="command-timeout",
            command=list(exc.cmd) if isinstance(exc.cmd, (tuple, list)) else str(exc.cmd),
            timeout=exc.timeout,
        )
    except RuntimeDependencyError as wrapped:
        return _runtime_dependency_error_result(wrapped.error)
    except CommandUnavailableError as wrapped:
        return _json_result(
            VERDICT_BROKEN,
            reason="command-unavailable",
            command=list(spec.command),
            detail=str(wrapped.error),
        )

    is_pytest = _is_pytest_command(spec.command)
    if is_pytest and _pytest_test_was_skipped(head_run, spec.test_id):
        return _json_result(
            VERDICT_BROKEN,
            reason="test-skipped-on-this-runner",
            phase="head",
            test_id=spec.test_id,
            stdout=head_run.stdout,
            stderr=head_run.stderr,
        )
    if head_run.returncode != 0:
        # "The test could not be collected" and "the test ran and failed" are different facts,
        # and reporting them under one reason made the gate unactionable: Deliverable-Render #20
        # spent five autofix attempts on a missing runtime dependency while its own declaration
        # was correct, because `head-test-failed` reads as an acceptance failure. Name the
        # environment case so the next reader fixes the environment, not the PR.
        missing = (
            _missing_module_from_pytest_output(
                head_run.stdout, head_run.stderr, executed_test_id=spec.test_id
            )
            if is_pytest
            else None
        )
        if missing is not None:
            return _json_result(
                VERDICT_BROKEN,
                reason="head-test-not-importable",
                test_id=spec.test_id,
                command=list(spec.command),
                missing_module=missing,
                detail=(
                    f"The named test could not be imported: no module named {missing!r}. "
                    "This is an environment defect, not a failed deliberate break -- the test "
                    "never ran. Install the project and its dependencies before this check."
                ),
                stdout=head_run.stdout,
                stderr=head_run.stderr,
            )
        return _json_result(
            VERDICT_BROKEN,
            reason="head-test-failed",
            test_id=spec.test_id,
            command=list(spec.command),
            stdout=head_run.stdout,
            stderr=head_run.stderr,
        )

    # When both the named test file and the break target are absent at the base ref, the
    # base-archive replay cannot import the code under test. The replay still runs so a hollow
    # test (one that passes without the new code) is reported HOLLOW; only a collection-time
    # missing module is then accepted as the expected red-on-base for a new module.
    try:
        targets_new_on_head = not _git_path_exists(
            base, spec.test_file, repo
        ) and not _git_path_exists(base, spec.break_file, repo)
    except subprocess.TimeoutExpired as exc:
        return _json_result(
            VERDICT_BROKEN,
            reason="base-existence-check-timeout",
            command=list(exc.cmd) if isinstance(exc.cmd, (tuple, list)) else str(exc.cmd),
            timeout=exc.timeout,
        )
    except OSError as exc:
        return _json_result(
            VERDICT_BROKEN,
            reason="base-existence-check-unavailable",
            detail=str(exc),
        )

    try:
        with tempfile.TemporaryDirectory(prefix="deliberate-break-base-") as tmp:
            base_dir = Path(tmp)
            _archive_ref(base, base_dir, repo)
            base_test = base_dir / spec.test_file
            base_test.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(test_path, base_test)
            base_run = _run_with_runtime_deps(spec.command, base_dir)
    except subprocess.TimeoutExpired as exc:
        return _json_result(
            VERDICT_BROKEN,
            reason="command-timeout",
            command=list(exc.cmd) if isinstance(exc.cmd, (tuple, list)) else str(exc.cmd),
            timeout=exc.timeout,
        )
    except ValueError as exc:
        return _json_result(
            VERDICT_BROKEN,
            reason="archive-extract-failed",
            detail=str(exc),
        )
    except RuntimeDependencyError as wrapped:
        return _runtime_dependency_error_result(wrapped.error)
    except CommandUnavailableError as wrapped:
        return _json_result(
            VERDICT_BROKEN,
            reason="command-unavailable",
            command=list(spec.command),
            detail=str(wrapped.error),
        )
    except subprocess.CalledProcessError as exc:
        return _json_result(
            VERDICT_BROKEN,
            reason="archive-command-failed",
            command=list(exc.cmd) if isinstance(exc.cmd, (tuple, list)) else str(exc.cmd),
            returncode=exc.returncode,
            stdout=_subprocess_output_text(exc.stdout),
            stderr=_subprocess_output_text(exc.stderr),
        )
    except OSError as exc:
        return _json_result(
            VERDICT_BROKEN,
            reason="base-setup-failed",
            detail=str(exc),
        )

    # A parametrized test may skip some cases. The proof then needs a case that failed on base
    # and passed on head; no other combination of cases shows sensitivity to the change.
    skipped_phase = None
    if is_pytest:
        base_failed = _pytest_selected_nodes(base_run, spec.test_id, "FAILED")
        base_skipped = _pytest_selected_nodes(base_run, spec.test_id, "SKIPPED")
        head_skipped = _pytest_selected_nodes(head_run, spec.test_id, "SKIPPED")
        head_passed = _pytest_selected_nodes(head_run, spec.test_id, "PASSED")
        if _pytest_test_was_skipped(base_run, spec.test_id) or (base_skipped and not base_failed):
            skipped_phase = "base"
        elif base_failed and (base_skipped or head_skipped) and not base_failed & head_passed:
            skipped_phase = "head"
    if skipped_phase is not None:
        return _json_result(
            VERDICT_BROKEN,
            reason="test-skipped-on-this-runner",
            phase=skipped_phase,
            test_id=spec.test_id,
            base_stdout=base_run.stdout,
            base_stderr=base_run.stderr,
        )
    if base_run.returncode == 0:
        return _json_result(
            VERDICT_HOLLOW,
            reason="test-passed-on-base-with-candidate-test",
            test_id=spec.test_id,
            test_file=spec.test_file,
            break_file=spec.break_file,
            command=list(spec.command),
            stdout=base_run.stdout,
            stderr=base_run.stderr,
        )

    # A test that never collected cannot establish sensitivity to the base behavior.
    base_output = "\n".join(stream for stream in (base_run.stdout, base_run.stderr) if stream)
    missing = (
        _missing_module_from_pytest_output(
            base_run.stdout, base_run.stderr, executed_test_id=spec.test_id
        )
        if is_pytest
        else None
    )
    new_head_pass_fields = {
        "test_id": spec.test_id,
        "test_file": spec.test_file,
        "break_file": spec.break_file,
        "command": list(spec.command),
    }
    if (
        missing is not None
        and targets_new_on_head
        and _missing_module_is_break_file(missing, spec.break_file)
    ):
        return _json_result(
            VERDICT_PASS,
            reason="head-passed-new-test-file-on-base",
            missing_module=missing,
            **new_head_pass_fields,
        )
    if missing is not None:
        return _json_result(
            VERDICT_BROKEN,
            reason="base-test-not-importable",
            test_id=spec.test_id,
            command=list(spec.command),
            missing_module=missing,
            detail=(
                f"The named base test could not be imported: no module named {missing!r}. "
                "The test never ran, so this is not proof of a deliberate break."
            ),
            base_stdout=base_run.stdout,
            base_stderr=base_run.stderr,
        )
    # Pytest reserves 1 for failed tests; 2/3/4/5 denote interrupted execution,
    # internal/usage errors, or no collection. Custom commands keep their contract.
    # With --continue-on-collection-errors, exit 1 also covers collection errors.
    # Collection diagnostics require evidence that the selected test actually ran;
    # collection-like text printed inside a selected FAILED test remains behavioral RED.
    unexecuted_collection = _COLLECTION_ERROR_RE.search(base_output) and not any(
        status == "FAILED" and _pytest_node_id_matches_selected(spec.test_id, node)
        for status, node in _pytest_results_from_output(base_output)
    )
    if is_pytest and (base_run.returncode != 1 or unexecuted_collection):
        return _json_result(
            VERDICT_BROKEN,
            reason="base-test-did-not-run",
            test_id=spec.test_id,
            command=list(spec.command),
            returncode=base_run.returncode,
            base_stdout=base_run.stdout,
            base_stderr=base_run.stderr,
        )

    return _json_result(
        VERDICT_PASS,
        reason="head-passed-base-failed",
        test_id=spec.test_id,
        test_file=spec.test_file,
        break_file=spec.break_file,
        command=list(spec.command),
        base_stdout=base_run.stdout,
        base_stderr=base_run.stderr,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--pr-body-file")
    parser.add_argument("--pr-body-env", default="PR_BODY")
    parser.add_argument("--no-tamper-check", action="store_true")
    parser.add_argument(
        "--artifact-out", type=Path, help="Write gate-deliberate-break/v1 JSON for the verifier"
    )
    parser.add_argument("--pull-number", type=int)
    parser.add_argument("--head-sha")
    args = parser.parse_args(argv)

    try:
        if args.pr_body_file:
            body = Path(args.pr_body_file).read_text(encoding="utf-8")
        else:
            body = os.environ.get(args.pr_body_env, "")
        spec = parse_deliberate_break_spec(body)
    except (OSError, UnicodeError) as exc:
        result = _json_result(VERDICT_BROKEN, reason="pr-body-unreadable", detail=str(exc))
    except ValueError:
        result = _json_result(VERDICT_BROKEN, reason="invalid-marker")
    else:
        if spec is None:
            _write_github_output(has_marker="false", verdict=VERDICT_SKIPPED)
            print(json.dumps(_json_result(VERDICT_SKIPPED, reason="no deliberate-break marker")))
            print("skipped: no deliberate-break marker")
            return 0

        _write_github_output(has_marker="true")
        result = verify_spec(
            spec,
            base=args.base,
            head=args.head,
            enforce_tamper=not args.no_tamper_check,
            pr_body=body,
        )
    passed = result["verdict"] == VERDICT_PASS
    if not passed:
        marker_hint = result.setdefault("marker_hint", MARKER_HINT_TEMPLATE)
        print(
            "Add or update the explicit marker in the PR description with the intended "
            "test and source file.",
            file=sys.stderr,
        )
        print(marker_hint, file=sys.stderr)
    _write_github_output(verdict=str(result["verdict"]))
    if args.artifact_out is not None and result.get("verdict") != VERDICT_SKIPPED:
        helper_path = (
            Path(__file__).resolve().parent / "verifier" / "gate_deliberate_break_evidence.py"
        )
        helper_spec = importlib.util.spec_from_file_location(
            "gate_deliberate_break_evidence", helper_path
        )
        if helper_spec is None or helper_spec.loader is None:
            raise ImportError(f"unable to load gate deliberate-break helper from {helper_path}")
        helper = importlib.util.module_from_spec(helper_spec)
        helper_spec.loader.exec_module(helper)
        build_gate_artifact_document = helper.build_gate_artifact_document

        pull_number = args.pull_number
        if pull_number is None:
            raw_pull = os.environ.get("GATE_PR_NUMBER") or os.environ.get("PR_NUMBER")
            if raw_pull and str(raw_pull).isdigit():
                pull_number = int(raw_pull)
        head_sha = args.head_sha or os.environ.get("GATE_HEAD_SHA") or args.head
        payload = build_gate_artifact_document(result, pull_number=pull_number, head_sha=head_sha)
        args.artifact_out.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
