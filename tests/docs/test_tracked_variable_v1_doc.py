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

SCHEMA_URL = (
    "https://github.com/stranske/Workflows/blob/main/docs/contracts/schemas/fact-set-v1.schema.json"
)
DICTIONARY_URL = (
    "https://github.com/stranske/Workflows/blob/main/docs/contracts/dictionary/terms.json"
)

# Broken patterns that should NOT be present (relative links)
# Note: We check for patterns that indicate relative paths without WORKFLOWS_ROOT
BROKEN_PATTERNS = [
    "](./schemas/fact-set-v1.schema.json",
    "](./dictionary/terms.json",
    "(./dictionary/terms.json",
    "(docs/contracts/dictionary/terms.json",
    "--dictionary docs/contracts/dictionary/terms.json",
    "python scripts/validate_run_contract.py",  # relative path without WORKFLOWS_ROOT
    'python "scripts/validate_run_contract.py"',  # relative path without WORKFLOWS_ROOT
]

# Correct patterns that SHOULD be present (absolute URLs or WORKFLOWS_ROOT)
CORRECT_PATTERNS = [
    SCHEMA_URL,
    DICTIONARY_URL,
    '"$WORKFLOWS_ROOT/scripts/validate_run_contract.py"',
    '"$WORKFLOWS_ROOT/docs/contracts/schemas"',
    '"$WORKFLOWS_ROOT/docs/contracts/dictionary/terms.json"',
]


@pytest.fixture
def doc_content():
    """Load the documentation file content."""
    assert DOC_PATH.exists(), f"Documentation file not found: {DOC_PATH}"
    return DOC_PATH.read_text(encoding="utf-8")


class TestTrackedVariableV1DocLinks:
    """Test that tracked-variable-v1.md uses correct absolute URLs and WORKFLOWS_ROOT."""

    def test_no_broken_relative_links(self, doc_content):
        """Verify that broken relative links are not present in the documentation."""
        found_broken = [pattern for pattern in BROKEN_PATTERNS if pattern in doc_content]
        assert found_broken == [], (
            f"Broken relative links found: {found_broken!r}\n"
            "These links will not work in consumer repos. "
            "Use absolute URLs to Workflows repository instead."
        )

    def test_has_correct_absolute_urls(self, doc_content):
        """Verify that correct absolute URLs to Workflows repository are present."""
        missing_patterns = [pattern for pattern in CORRECT_PATTERNS if pattern not in doc_content]
        assert missing_patterns == [], (
            f"Missing correct links: {missing_patterns!r}\n"
            "Documentation should use absolute URLs to Workflows repository "
            "or WORKFLOWS_ROOT variable for local validation."
        )

    def test_fact_set_schema_url_is_absolute(self, doc_content):
        """Specifically test that fact-set-v1.schema.json is referenced with absolute URL."""
        # Should have absolute URL
        assert doc_content.count(SCHEMA_URL) >= 1
        # Should NOT have relative link
        assert doc_content.count("./schemas/fact-set-v1.schema.json") == 0

    def test_dictionary_url_is_absolute(self, doc_content):
        """Specifically test that terms.json is referenced with absolute URL."""
        # Should have absolute URL
        assert doc_content.count(DICTIONARY_URL) >= 1
        # Should NOT have relative link
        assert doc_content.count("./dictionary/terms.json") == 0

    def test_validation_commands_use_workflows_root(self, doc_content):
        """Verify that validation commands use WORKFLOWS_ROOT variable."""
        # Should use WORKFLOWS_ROOT in validation commands
        assert doc_content.count('python "$WORKFLOWS_ROOT/scripts/validate_run_contract.py"') >= 1
        assert doc_content.count('"$WORKFLOWS_ROOT/docs/contracts/schemas"') >= 1
        assert doc_content.count('"$WORKFLOWS_ROOT/docs/contracts/dictionary/terms.json"') >= 1
