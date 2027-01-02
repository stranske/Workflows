"""Named-test selection helpers that consumer tests import from the synced helper.

Deliverable-Render's ``tests/test_deliberate_break_helper.py`` imports
``_fallback_named_test_line`` and ``_parse_pytest_node_id_in_backticks`` from
``scripts/check_deliberate_break.py``. ``template_sync: exact`` overwrote the consumer
copy with one that lacked them, so its ``python ci`` job failed on import
(stranske/Deliverable-Render#260 / #261). Both delivered copies must keep them.
"""

from __future__ import annotations

import runpy
from pathlib import Path

import pytest
import scripts.check_deliberate_break as check_deliberate_break

_ROOT = Path(__file__).resolve().parents[2]
_COPIES = ["", "templates/consumer-repo/"]


def _helper(prefix: str) -> dict[str, object]:
    if not prefix:
        return vars(check_deliberate_break)
    return runpy.run_path(str(_ROOT / prefix / "scripts/check_deliberate_break.py"))


@pytest.mark.parametrize("prefix", _COPIES)
def test_consumer_imported_helpers_exist(prefix: str) -> None:
    helper = _helper(prefix)
    for name in (
        "_assertion_diff_lines",
        "_fallback_marker",
        "_fallback_named_test_line",
        "_parse_pytest_node_id_in_backticks",
        "parse_deliberate_break_spec",
    ):
        assert callable(helper.get(name)), name


@pytest.mark.parametrize("prefix", _COPIES)
def test_fallback_named_test_line_prefers_confirm_named_test(prefix: str) -> None:
    pick = _helper(prefix)["_fallback_named_test_line"]
    section = (
        "- Named test: `tests/store/test_docs.py::test_every_page_linked` passes.\n"
        "- Named test: a new `tests/store/test_facts.py::test_text_names_basis`.\n"
    )
    break_line = (
        "Deliberate-break: drop the basis. Confirm `test_text_names_basis` fails, then revert."
    )
    picked = pick(section, break_line)
    assert "test_text_names_basis" in picked
    assert "test_every_page_linked" not in picked


@pytest.mark.parametrize("prefix", _COPIES)
def test_fallback_named_test_line_ignores_passing_control_when_break_line_names_only_that(
    prefix: str,
) -> None:
    pick = _helper(prefix)["_fallback_named_test_line"]
    section = (
        "- Named test: `tests/store/test_docs.py::test_every_page_linked` passes.\n"
        "- Named test: a new `tests/store/test_facts.py::test_text_names_basis`.\n"
    )
    break_line = "Deliberate-break: confirm `test_every_page_linked` still passes."
    picked = pick(section, break_line)
    assert "test_text_names_basis" in picked
    assert "test_every_page_linked" not in picked


@pytest.mark.parametrize("prefix", _COPIES)
def test_fallback_named_test_line_skips_passing_control_listed_first(prefix: str) -> None:
    pick = _helper(prefix)["_fallback_named_test_line"]
    section = (
        "- Named test: `tests/store/test_facts.py::test_text_names_basis`.\n"
        "- Named test: `tests/store/test_docs.py::test_every_page_linked` passes.\n"
    )
    break_line = (
        "Deliberate-break: drop the basis. Confirm `test_every_page_linked` still passes "
        "and `test_text_names_basis` fails."
    )
    picked = pick(section, break_line)
    assert "test_text_names_basis" in picked
    assert "test_every_page_linked" not in picked


@pytest.mark.parametrize("prefix", _COPIES)
def test_fallback_named_test_line_matches_exact_identifier(prefix: str) -> None:
    pick = _helper(prefix)["_fallback_named_test_line"]
    section = (
        "- Named test: `tests/a_test.py::test_alpha_extra`.\n"
        "- Named test: `tests/a_test.py::test_alpha`.\n"
    )
    picked = pick(section, "Deliberate-break: confirm `test_alpha` fails.")
    assert picked.endswith("`tests/a_test.py::test_alpha`.")


@pytest.mark.parametrize("prefix", _COPIES)
def test_parse_deliberate_break_spec_uses_confirm_test_name(prefix: str) -> None:
    parse = _helper(prefix)["parse_deliberate_break_spec"]
    body = """\
## Acceptance criteria
- [ ] Named test: `tests/store/test_join_trend_metrics_real_documents.py::test_real_document_metrics_link_every_return_page` passes.
- [ ] Named test: a new `tests/store/test_metric_facts.py::test_metric_text_names_basis_currency_and_window`.
- [ ] Deliberate-break → revert: drop `return_basis` from the text. Confirm `test_metric_text_names_basis_currency_and_window` fails, then revert.

`src/deliverable_render/store/metric_facts.py:224-235`: build the text.
"""
    spec = parse(body)
    assert spec is not None
    assert spec.test_id == (
        "tests/store/test_metric_facts.py::test_metric_text_names_basis_currency_and_window"
    )
    assert spec.break_file == "src/deliverable_render/store/metric_facts.py"


def test_prose_deliberate_break_preserves_the_selected_pytest_parameter() -> None:
    parse = _helper("")["parse_deliberate_break_spec"]
    node = "tests/test_app.py::test_value[empty input, case-1]"
    spec = parse(
        "## Acceptance Criteria\n"
        f"- [ ] Named test: `{node}`.\n"
        "- [ ] Deliberate break: revert `scripts/app.py`; the named test fails.\n"
    )

    assert spec is not None
    assert spec.test_id == node
    assert spec.test_file == "tests/test_app.py"
    assert spec.break_file == "scripts/app.py"
    assert node in spec.command


@pytest.mark.parametrize("prefix", _COPIES, ids=["root", "template"])
@pytest.mark.parametrize(
    ("named_line", "blank_span"),
    [
        pytest.param(
            "- [ ] Named test: run `tests/test_example.py` with `   `.",
            "`   `",
            id="run-with-spaces",
        ),
        pytest.param(
            "- [ ] Named test: run `tests/test_example.py` test `   `.",
            "`   `",
            id="run-test-spaces",
        ),
        pytest.param(
            "- [ ] Named test: `tests/test_example.py` with `   `.",
            "`   `",
            id="direct-with-spaces",
        ),
        pytest.param(
            "- [ ] Named test: run `tests/test_example.py` with ` \t `.",
            "` \t `",
            id="run-with-tab",
        ),
    ],
)
def test_fallback_marker_returns_none_for_whitespace_only_test_name(
    prefix: str, named_line: str, blank_span: str
) -> None:
    helper = _helper(prefix)
    fallback_marker = helper["_fallback_marker"]
    parse_spec = helper["parse_deliberate_break_spec"]
    section = f"{named_line}\n- [ ] Deliberate-break: revert `scripts/example.py`.\n"
    assert fallback_marker(section) is None
    assert parse_spec(f"## Acceptance Criteria\n{section}") is None

    # Replacing only the blank span with a real name resolves the expected spec,
    # proving the break file is resolvable and only the empty name is rejected.
    valid_section = section.replace(blank_span, "`test_example`", 1)
    valid = fallback_marker(valid_section)
    assert valid is not None
    assert valid.test_file == "tests/test_example.py"
    assert valid.test_id == "tests/test_example.py::test_example"
    assert valid.break_file == "scripts/example.py"
    assert parse_spec(f"## Acceptance Criteria\n{valid_section}") == valid


@pytest.mark.parametrize("prefix", _COPIES, ids=["root", "template"])
@pytest.mark.parametrize(
    ("named_line", "expected_test_id"),
    [
        pytest.param(
            "- [ ] Named test: `tests/test_example.py::test_example`.",
            "tests/test_example.py::test_example",
            id="direct-node-id",
        ),
        pytest.param(
            "- [ ] Named test: run `tests/test_example.py::test_example` and confirm it fails.",
            "tests/test_example.py::test_example",
            id="prose-prefixed-node-id",
        ),
        pytest.param(
            "- [ ] Named test: `tests/test_example.py::test_example[case-1]`.",
            "tests/test_example.py::test_example[case-1]",
            id="direct-parametrized-node-id",
        ),
        pytest.param(
            "- [ ] Named test: run `tests/test_example.py::test_example[case-1]`.",
            "tests/test_example.py::test_example[case-1]",
            id="prose-prefixed-parametrized-node-id",
        ),
    ],
)
def test_fallback_marker_parses_full_node_id_in_single_backtick_span(
    prefix: str, named_line: str, expected_test_id: str
) -> None:
    helper = _helper(prefix)
    fallback_marker = helper["_fallback_marker"]
    parse_spec = helper["parse_deliberate_break_spec"]
    section = f"{named_line}\n- [ ] Deliberate-break: revert `scripts/example.py`.\n"
    spec = fallback_marker(section)
    assert spec is not None
    assert spec.test_file == "tests/test_example.py"
    assert spec.test_id == expected_test_id
    assert spec.break_file == "scripts/example.py"
    assert expected_test_id in spec.command
    assert not spec.test_id.endswith("::")
    assert parse_spec(f"## Acceptance Criteria\n{section}") == spec


@pytest.mark.parametrize("prefix", _COPIES, ids=["root", "template"])
@pytest.mark.parametrize(
    "named_line",
    [
        pytest.param(
            "- [ ] Named test: run `tests/test_example.py` with `test_example`.",
            id="run-file-with-name",
        ),
        pytest.param(
            "- [ ] Named test: `tests/test_example.py` with `test_example`.",
            id="direct-file-with-name",
        ),
        pytest.param(
            "- [ ] Named test: run `tests/test_example.py` test `test_example`.",
            id="run-file-test-name",
        ),
        pytest.param(
            "- [ ] Named test: `test_example` in `tests/test_example.py`.",
            id="name-in-file",
        ),
    ],
)
def test_fallback_marker_parses_separate_file_and_name_backtick_spans(
    prefix: str, named_line: str
) -> None:
    helper = _helper(prefix)
    fallback_marker = helper["_fallback_marker"]
    parse_spec = helper["parse_deliberate_break_spec"]
    section = f"{named_line}\n- [ ] Deliberate-break: revert `scripts/example.py`.\n"
    spec = fallback_marker(section)
    assert spec is not None
    assert spec.test_file == "tests/test_example.py"
    assert spec.test_id == "tests/test_example.py::test_example"
    assert spec.break_file == "scripts/example.py"
    assert spec.test_id in spec.command
    assert not spec.test_id.endswith("::")
    assert parse_spec(f"## Acceptance Criteria\n{section}") == spec


@pytest.mark.parametrize("prefix", _COPIES, ids=["root", "template"])
@pytest.mark.parametrize(
    "extracted_name",
    [None, "", "   ", "\t\n "],
    ids=["none", "empty", "spaces", "tab-newline"],
)
def test_fallback_marker_strips_whitespace_only_extracted_name(
    prefix: str, extracted_name: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    helper = _helper(prefix)
    fallback_marker = helper["_fallback_marker"]
    monkeypatch.setitem(
        fallback_marker.__globals__,
        "_extract_fallback_test_name",
        lambda _line: extracted_name,
    )
    section = (
        "- [ ] Named test: run `tests/test_example.py` with `test_example`.\n"
        "- [ ] Deliberate-break: revert `scripts/example.py`.\n"
    )
    assert fallback_marker(section) is None


@pytest.mark.parametrize("prefix", _COPIES)
@pytest.mark.parametrize(
    "named_line",
    [
        "- [ ] Named test: `tests/test_example.py::test_example::`.",
        "- [ ] Named test: `tests/test_example.py::test_example::   `.",
        "- [ ] Named test: run `tests/test_example.py::test_example::`.",
        "- [ ] Named test: run `tests/test_example.py` with `TestClass::`.",
        "- [ ] Named test: run `tests/test_example.py` with `::`.",
        "- [ ] Named test: run `tests/test_example.py` with `:`.",
        "- [ ] Named test: `tests/test_example.py::   ` in `tests/test_example.py`.",
    ],
)
def test_fallback_marker_never_returns_test_id_ending_in_double_colon(
    prefix: str, named_line: str
) -> None:
    fallback_marker = _helper(prefix)["_fallback_marker"]
    section = f"{named_line}\n- [ ] Deliberate-break: revert `scripts/example.py`.\n"
    spec = fallback_marker(section)
    assert spec is None or not spec.test_id.endswith("::")
    assert spec is None
