import subprocess
import sys
from pathlib import Path

import pytest
from scripts.check_deliberate_break import (
    _assertion_diff_lines,
    _changed_assertions,
    _git,
    _pytest_test_was_skipped,
    parse_deliberate_break_spec,
)


def test_skip_status_matches_the_selected_parameter(tmp_path):
    (tmp_path / "test_app.py").write_text(
        "import pytest\n\n"
        "@pytest.mark.parametrize('mode', ['supported', 'macos'])\n"
        "def test_value(mode):\n"
        "    if mode == 'macos':\n"
        "        pytest.skip('requires the macOS sandbox')\n"
        "    assert mode == 'supported'\n",
        encoding="utf-8",
    )
    run = subprocess.run(
        (sys.executable, "-m", "pytest", "-v", "test_app.py::test_value"),
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )

    assert _pytest_test_was_skipped(run, "test_app.py::test_value[macos]")
    assert not _pytest_test_was_skipped(run, "test_app.py::test_value[supported]")


def test_break_file_inference_continues_into_scope_after_external_paths():
    spec = parse_deliberate_break_spec(
        "## Scope\n"
        "The implementation lives in `src/example.py`.\n"
        "## Acceptance Criteria\n"
        "- [ ] Named test: `tests/test_example.py::test_example`.\n"
        "- [ ] Deliberate-break: remove the exception for `/dev/null` and `../outside.py`.\n"
    )

    assert spec is not None
    assert spec.break_file == "src/example.py"


@pytest.mark.parametrize("nested", [False, True], ids=["distinct", "same-line-in-helper"])
def test_deliberate_break_exemption_checks_all_mapped_sources(tmp_path: Path, nested: bool) -> None:
    _git(["init", "-q"], tmp_path)
    _git(["config", "user.name", "Test User"], tmp_path)
    _git(["config", "user.email", "test@example.com"], tmp_path)
    test_file = tmp_path / "test_app.py"
    copied_line = "        assert copied"
    lost_line = copied_line if nested else "        assert unrelated"
    source = "    def helper():\n" if nested else "    if enabled:\n"
    test_file.write_text(
        f"def test_replaced():\n    if enabled:\n{copied_line}\n        cleanup()\n\n\n"
        f"def test_other():\n{source}{lost_line}\n        cleanup_other()\n",
        encoding="utf-8",
    )
    _git(["add", test_file.name], tmp_path)
    _git(["commit", "-qm", "add original checks"], tmp_path)
    test_file.write_text(
        "def test_replaced():\n    if enabled:\n        assert replacement\n        cleanup()\n\n\n"
        f"def test_other():\n{source}        cleanup_other()\n\n\n"
        f"def test_break():\n    if enabled:\n{copied_line}\n",
        encoding="utf-8",
    )
    _git(["commit", "-qam", "add proof and revise source checks"], tmp_path)
    diff = _git(["diff", "--unified=0", "HEAD^...HEAD", "--", test_file.name], tmp_path)

    assert list(_assertion_diff_lines(diff.stdout)) == [f"-{copied_line}", f"-{lost_line}"]
    diagnostics = _changed_assertions(
        "HEAD^", "HEAD", test_file.name, tmp_path, deliberate_test_name="test_break"
    )
    assert set(diagnostics) == {f"-{lost_line}"}


@pytest.mark.parametrize(
    "named_test",
    [
        "Named Test: `tests/test_config.py::test_extras[unknown]`.",
        "NAMED TEST: `test_extras[unknown]` in `tests/test_config.py`.",
    ],
    ids=["node-id", "separate-file"],
)
def test_deliberate_break_named_test_with_cited_ignore_extras_target(named_test: str) -> None:
    body = (
        "## Scope\n"
        "Update `.github/workflows/check.yml` and `pa_core/config.py:42`.\n"
        "## Acceptance Criteria\n"
        f"- [ ] {named_test}\n"
        "- [ ] Deliberate break: IGNORE EXTRAS during validation.\n"
    )
    spec = parse_deliberate_break_spec(body)

    assert spec is not None
    assert spec.test_file == "tests/test_config.py"
    assert spec.test_id == spec.command[3] == "tests/test_config.py::test_extras[unknown]"
    assert spec.break_file == "pa_core/config.py"

    without_citation = parse_deliberate_break_spec(body.replace(" and `pa_core/config.py:42`", ""))
    assert without_citation is not None
    assert without_citation.break_file == ".github/workflows/check.yml"


def test_pytest_skip_with_exit_code_zero_is_detected_without_hollow_verdict(tmp_path):
    """Exit code 0 alone must not count as a passing base run when the test was skipped."""
    (tmp_path / "test_app.py").write_text(
        "import pytest\n\n"
        "@pytest.mark.parametrize('mode', ['supported', 'macos'])\n"
        "def test_value(mode):\n"
        "    if mode == 'macos':\n"
        "        pytest.skip('requires the macOS sandbox')\n"
        "    assert mode == 'supported'\n",
        encoding="utf-8",
    )
    run = subprocess.run(
        (sys.executable, "-m", "pytest", "-qq", "test_app.py::test_value[macos]"),
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0
    assert _pytest_test_was_skipped(run, "test_app.py::test_value[macos]")
