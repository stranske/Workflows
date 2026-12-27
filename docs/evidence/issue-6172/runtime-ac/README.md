# Runtime Acceptance Criteria - Issue #6172

This directory contains the runtime acceptance specification and closer receipt for issue #6172 (test reversal detection).

## Files

- `spec.json` - Runtime acceptance specification defining the acceptance criteria and commands
- `receipt.json` - Closer receipt recording the results of running the acceptance tests
- `manifest.json` - Manifest file listing all required files

## Issue Summary

Issue #6172 implements test reversal detection for user review threads. The feature detects when PR changes weaken existing Python test assertions between two commits and posts notices on marked review threads.

## Acceptance Commands

The following three named acceptance commands were verified on head `a97f8ecf2d5af86e6eb95a777abfdd71ec6bf3e8`:

1. `python3 -m pytest -p no:cov tests/scripts/test_check_test_reversal.py::test_altered_assertion_is_reported` - PASSED
2. `python3 -m pytest -p no:cov tests/scripts/test_check_test_reversal.py::test_ordinary_repairs_pass` - PASSED  
3. `python3 -m pytest -p no:cov tests/scripts/test_check_test_reversal.py::test_unreadable_file_is_not_a_pass` - PASSED

## Deliberate Break Test

AC4 deliberate count-only break/restore check: `test_deliberate_break_assertion_count_only_fails_altered_assertion_report` was verified to correctly fail when the comparison logic is broken and pass when restored.

## Merge Guard Status

All runtime acceptance criteria have been met. The merge guard's runtime AC gate should pass with these files present.

## Related Files Changed

- `scripts/check_test_reversal.py` - Main implementation
- `templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml` - Workflow integration
- `.github/sync-manifest.yml` - Sync manifest registration
- `renovate-presets/consumer-managed-paths.json` - Consumer-managed paths registration
- `docs/ci/WORKFLOWS.md` - Documentation
- `tests/scripts/test_check_test_reversal.py` - Test suite

## Publication

Published by: vibe (Devstral/Mistral)  
Lane: closer  
Worktree: stranske__Workflows__6308__closer  
Timestamp: 2026-12-26T19:00:00.000000+00:00
