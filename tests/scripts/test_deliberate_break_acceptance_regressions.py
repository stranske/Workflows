import subprocess
import sys

from scripts.check_deliberate_break import (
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
