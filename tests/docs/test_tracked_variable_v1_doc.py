"""Tests for docs/contracts/tracked-variable-v1.md documentation.

These tests verify that the tracked-variable-v1 documentation correctly
references the Workflows repository for schema and dictionary files, uses
the WORKFLOWS_ROOT variable in validation commands, and scopes consumer
`fact-set/v1` conformance validation to the hosted reusable workflow's
separate Workflows checkout.

Issue: https://github.com/stranske/Workflows/issues/5655
"""

from pathlib import Path

import pytest

# The documentation file to test
DOC_PATH = Path(__file__).resolve().parents[2] / "docs" / "contracts" / "tracked-variable-v1.md"

FACT_SET_SCHEMA_URL = (
    "https://github.com/stranske/Workflows/blob/main/docs/contracts/schemas/fact-set-v1.schema.json"
)
TRACKED_VARIABLE_SCHEMA_URL = (
    "https://github.com/stranske/Workflows/blob/main/docs/contracts/schemas/"
    "tracked-variable-v1.schema.json"
)
EVIDENCE_OBJECT_SCHEMA_URL = (
    "https://github.com/stranske/Workflows/blob/main/docs/contracts/schemas/"
    "evidence-object-v1.schema.json"
)
DICTIONARY_URL = (
    "https://github.com/stranske/Workflows/blob/main/docs/contracts/dictionary/terms.json"
)
CONFORMANCE_WORKFLOW_URL = (
    "https://github.com/stranske/Workflows/blob/main/.github/workflows/"
    "reusable-backplane-conformance.yml"
)

# Broken patterns that should NOT be present (relative links or unscoped local commands)
BROKEN_PATTERNS = [
    "](./schemas/fact-set-v1.schema.json",
    "](./schemas/tracked-variable-v1.schema.json",
    "](./schemas/evidence-object-v1.schema.json",
    "](./dictionary/terms.json",
    "(./dictionary/terms.json",
    "(docs/contracts/dictionary/terms.json",
    "--dictionary docs/contracts/dictionary/terms.json",
    "python scripts/validate_run_contract.py",
    'python "scripts/validate_run_contract.py"',
    "When a registry entry declares `ingests: [fact-set/v1]`, the consumer",
]

# Correct patterns that SHOULD be present (absolute URLs or WORKFLOWS_ROOT)
CORRECT_PATTERNS = [
    FACT_SET_SCHEMA_URL,
    TRACKED_VARIABLE_SCHEMA_URL,
    EVIDENCE_OBJECT_SCHEMA_URL,
    DICTIONARY_URL,
    CONFORMANCE_WORKFLOW_URL,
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
    """Test that tracked-variable-v1.md uses canonical Workflows URLs and WORKFLOWS_ROOT."""

    def test_no_broken_relative_links(self, doc_content):
        """Verify that broken relative links and unscoped local commands are absent."""
        found_broken = [pattern for pattern in BROKEN_PATTERNS if pattern in doc_content]
        assert found_broken == [], (
            f"Broken relative link or unscoped local command found: {found_broken!r}\n"
            "These references fail in consumer repos. "
            "Use canonical Workflows URLs or WORKFLOWS_ROOT instead."
        )

    def test_has_correct_absolute_urls(self, doc_content):
        """Verify that canonical Workflows URLs and WORKFLOWS_ROOT references are present."""
        missing_patterns = [pattern for pattern in CORRECT_PATTERNS if pattern not in doc_content]
        assert missing_patterns == [], (
            f"Missing canonical reference: {missing_patterns!r}\n"
            "Documentation should use absolute URLs to Workflows repository "
            "or WORKFLOWS_ROOT variable for local validation."
        )

    def test_fact_set_schema_url_is_absolute(self, doc_content):
        """Specifically test that fact-set-v1.schema.json is referenced with absolute URL."""
        assert doc_content.count(FACT_SET_SCHEMA_URL) >= 1
        assert doc_content.count("./schemas/fact-set-v1.schema.json") == 0

    def test_dictionary_url_is_absolute(self, doc_content):
        """Specifically test that terms.json is referenced with absolute URL."""
        assert doc_content.count(DICTIONARY_URL) >= 1
        assert doc_content.count("./dictionary/terms.json") == 0

    def test_tracked_variable_schema_url_is_absolute(self, doc_content):
        """Specifically test that tracked-variable-v1.schema.json uses absolute URL."""
        assert doc_content.count(TRACKED_VARIABLE_SCHEMA_URL) >= 1
        assert doc_content.count("./schemas/tracked-variable-v1.schema.json") == 0

    def test_evidence_object_schema_url_is_absolute(self, doc_content):
        """Specifically test that evidence-object-v1.schema.json uses absolute URL."""
        assert doc_content.count(EVIDENCE_OBJECT_SCHEMA_URL) >= 1
        assert doc_content.count("./schemas/evidence-object-v1.schema.json") == 0

    def test_validation_commands_use_workflows_root(self, doc_content):
        """Verify that validation commands use WORKFLOWS_ROOT variable."""
        assert doc_content.count('python "$WORKFLOWS_ROOT/scripts/validate_run_contract.py"') >= 1
        assert doc_content.count('"$WORKFLOWS_ROOT/docs/contracts/schemas"') >= 1
        assert doc_content.count('"$WORKFLOWS_ROOT/docs/contracts/dictionary/terms.json"') >= 1

    def test_consumer_fact_set_conformance_points_to_hosted_workflows_checkout(self, doc_content):
        """Verify consumer fact-set/v1 conformance is scoped to the hosted Workflows checkout."""
        assert doc_content.count(CONFORMANCE_WORKFLOW_URL) >= 1
        assert doc_content.count("`ingests: [fact-set/v1]`") >= 1
        assert doc_content.count("`contract_ref`") >= 1
