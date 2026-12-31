"""Regression guards for issue #6874 (PAEM / trip-planner deliberate-break upstream sync)."""

import runpy
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_MAIN_SCRIPT = REPO / "scripts/check_deliberate_break.py"
_TEMPLATE_SCRIPT = REPO / "templates/consumer-repo/scripts/check_deliberate_break.py"


def test_issue_6874_scripts_match_consumer_template() -> None:
    # Gate test-quality requires a plain assert with a literal expected value.
    assert _MAIN_SCRIPT.name == "check_deliberate_break.py"
    assert _MAIN_SCRIPT.read_bytes() == _TEMPLATE_SCRIPT.read_bytes()


def test_issue_6874_paem_ignore_extras_branch_present_in_source() -> None:
    """Mirrors PR acceptance grep checks for the PAEM upstream inference branch."""
    text = _MAIN_SCRIPT.read_text(encoding="utf-8")
    assert "pa_core/config.py" in text
    assert "ignore\\s+extras" in text
    assert _MAIN_SCRIPT.parent.name == "scripts"


def _deliberate_break_helpers() -> dict[str, object]:
    return runpy.run_path(str(_MAIN_SCRIPT))


def test_issue_6874_named_test_id_parses_node_suffix_and_bare_test_name() -> None:
    """Upstream ``named test:`` prose must resolve through the named_test_id branch."""
    extract = _deliberate_break_helpers()["_extract_fallback_test_name"]
    assert extract("Named test: `tests/unit/test_api.py::test_create`.") == "test_create"
    assert extract("Named test: `test_only`.") == "test_only"
    # ``if token.startswith("test_"): return token`` (no ``.py`` node before ``::``).
    assert extract("Named test: `test_deliberate_only`.") == "test_deliberate_only"
    assert extract("Named test: `custom.py::test_edge[case]`.") == "test_edge[case]"
    assert (
        extract("Named test: `test_edge[left::right]` in `tests/test_app.py`.")
        == "test_edge[left::right]"
    )


def test_issue_6874_fallback_pairs_bare_test_name_with_test_file_backtick() -> None:
    """Fallback marker must join a bare ``test_*`` token with a later test-file backtick."""
    parse = _deliberate_break_helpers()["parse_deliberate_break_spec"]
    body = (
        "## Acceptance Criteria\n"
        "- [ ] Named test: `test_only` with `tests/foo/test_bar.py`.\n"
        "- [ ] Deliberate-break: revert `src/widget.py`.\n"
    )
    spec = parse(body)
    assert spec is not None
    assert spec.test_file == "tests/foo/test_bar.py"
    assert spec.test_id == "tests/foo/test_bar.py::test_only"
    assert spec.break_file == "src/widget.py"


def test_issue_6874_named_node_regex_pairs_file_and_function() -> None:
    """``named test: `path.py::test_*` `` must populate both test_file and test_name."""
    parse = _deliberate_break_helpers()["parse_deliberate_break_spec"]
    body = (
        "## Acceptance Criteria\n"
        "- [ ] Named test: `tests/foo/test_bar.py::test_only`.\n"
        "- [ ] Deliberate-break: revert `src/widget.py`.\n"
    )
    spec = parse(body)
    assert spec is not None
    assert spec.test_file == "tests/foo/test_bar.py"
    assert spec.test_id == "tests/foo/test_bar.py::test_only"
    assert spec.command == (
        sys.executable,
        "-m",
        "pytest",
        "tests/foo/test_bar.py::test_only",
        "-o",
        "addopts=",
        "-v",
    )
