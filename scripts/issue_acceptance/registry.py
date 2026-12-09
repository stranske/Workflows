"""Registry of canonical acceptance blocks for linked GitHub issues."""

from __future__ import annotations

from scripts.issue_acceptance import workflows_5830

CANONICAL_ACCEPTANCE_BY_ISSUE: dict[int, str] = {
    5830: workflows_5830.ISSUE_5830_ACCEPTANCE_CRITERIA.strip(),
}
