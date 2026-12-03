"""Tests for docs/contracts/tracked-variable-v1.md documentation.

These tests verify that the tracked-variable-v1 documentation correctly
references the Workflows repository for schema and dictionary files, and uses
the WORKFLOWS_ROOT variable in validation commands, so that consumers can
validate their facts with a Workflows checkout.

Issue: https://github.com/stranske/Workflows/issues/5655
"""

from pathlib import Path

import pytest

# The documentation file to test
DOC_PATH = Path(__file__).resolve().parents[2] / "docs" / "contracts" / "tracked-variable-v1.md"


# Broken patterns that should NOT be present (relative links)
# Note: We check for patterns that indicate relative paths without WORKFLOWS_ROOT
BROKEN_PATTERNS = [
    "](./schemas/fact-set-v1.schema.json",
    "](./schemas/tracked-variable-v1.schema.json",
    "](./schemas/evidence-object-v1.schema.json",
    "](./dictionary/terms.json",
    "(./dictionary/terms.json",
    "(docs/contracts/dictionary/terms.json",
    "--dictionary docs/contracts/dictionary/terms.json",
    "python scripts/validate_run_contract.py",  # relative path without WORKFLOWS_ROOT
    'python "scripts/validate_run_contract.py"',  # relative path without WORKFLOWS_ROOT
]

# Correct patterns that SHOULD be present (absolute URLs or WORKFLOWS_ROOT)
CORRECT_PATTERNS = [
    "https://github.com/stranske/Workflows/blob/main/docs/contracts/schemas/fact-set-v1.schema.json",
    "https://github.com/stranske/Workflows/blob/main/docs/contracts/schemas/tracked-variable-v1.schema.json",
    "https://github.com/stranske/Workflows/blob/main/docs/contracts/schemas/evidence-object-v1.schema.json",
    "https://github.com/stranske/Workflows/blob/main/docs/contracts/dictionary/terms.json",
    '"$WORKFLOWS_ROOT/scripts/validate_run_contract.py"',
    '"$WORKFLOWS_ROOT/docs/contracts/schemas"',
    '"$WORKFLOWS_ROOT/docs/contracts/dictionary/terms.json"',
]


@pytest.fixture
def doc_content():
    """Load the documentation file content."""
    assert DOC_PATH.exists(), f"Documentation file not found: {DOC_PATH}"
    return DOC_PATH.read_text()


class TestTrackedVariableV1DocLinks:
    """Test that tracked-variable-v1.md uses correct absolute URLs and WORKFLOWS_ROOT."""

    def test_no_broken_relative_links(self, doc_content):
        """Verify that broken relative links are not present in the documentation."""
        for pattern in BROKEN_PATTERNS:
            assert pattern not in doc_content, (
                f"Broken relative link found: {pattern!r}\n"
                f"This link will not work in consumer repos. "
                f"Use absolute URLs to Workflows repository instead."
            )

    def test_has_correct_absolute_urls(self, doc_content):
        """Verify that correct absolute URLs to Workflows repository are present."""
        for pattern in CORRECT_PATTERNS:
            assert pattern in doc_content, (
                f"Missing correct link: {pattern!r}\n"
                f"Documentation should use absolute URLs to Workflows repository "
                f"or WORKFLOWS_ROOT variable for local validation."
            )

    def test_fact_set_schema_url_is_absolute(self, doc_content):
        """Specifically test that fact-set-v1.schema.json is referenced with absolute URL."""
        # Should have absolute URL
        assert (
            "https://github.com/stranske/Workflows/blob/main/docs/contracts/schemas/fact-set-v1.schema.json"
            in doc_content
        )
        # Should NOT have relative link
        assert "./schemas/fact-set-v1.schema.json" not in doc_content

    def test_dictionary_url_is_absolute(self, doc_content):
        """Specifically test that terms.json is referenced with absolute URL."""
        # Should have absolute URL
        assert (
            "https://github.com/stranske/Workflows/blob/main/docs/contracts/dictionary/terms.json"
            in doc_content
        )
        # Should NOT have relative link
        assert "./dictionary/terms.json" not in doc_content

    def test_tracked_variable_schema_url_is_absolute(self, doc_content):
        """Specifically test that tracked-variable-v1.schema.json is referenced with absolute URL."""
        # Should have absolute URL
        assert (
            "https://github.com/stranske/Workflows/blob/main/docs/contracts/schemas/tracked-variable-v1.schema.json"
            in doc_content
        )
        # Should NOT have relative link
        assert "./schemas/tracked-variable-v1.schema.json" not in doc_content

    def test_evidence_object_schema_url_is_absolute(self, doc_content):
        """Specifically test that evidence-object-v1.schema.json is referenced with absolute URL."""
        # Should have absolute URL
        assert (
            "https://github.com/stranske/Workflows/blob/main/docs/contracts/schemas/evidence-object-v1.schema.json"
            in doc_content
        )
        # Should NOT have relative link
        assert "./schemas/evidence-object-v1.schema.json" not in doc_content

    def test_validation_commands_use_workflows_root(self, doc_content):
        """Verify that validation commands use WORKFLOWS_ROOT variable."""
        # Should use WORKFLOWS_ROOT in validation commands
        assert 'python "$WORKFLOWS_ROOT/scripts/validate_run_contract.py"' in doc_content
        assert '"$WORKFLOWS_ROOT/docs/contracts/schemas"' in doc_content
        assert '"$WORKFLOWS_ROOT/docs/contracts/dictionary/terms.json"' in doc_content

    def test_documentation_file_extension(self):
        """Verify the documentation file has the correct extension."""
        assert DOC_PATH.suffix == ".md"
