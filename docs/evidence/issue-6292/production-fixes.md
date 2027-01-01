# Issue #6292 — production fixes (merged in #6295)

Commit `55c6f255` on `main` (`Cursor bootstrap for #6292 (#6295)`). This note documents the production repairs that tests added in that merge required, with break-and-revert runs captured on that tree.

## 1. `scripts/check_docs_drift.py` — escaped `\n.github/workflows/…` tokens

**Bug:** Inventory text may contain a backslash-escaped newline immediately before a root workflow path (literal `\n.github/workflows/foo.yml`). The workflow filename regex captures `n.github/workflows/retired.yml` as the token `n.retired.yml` (leading `n.` from the escape). Without unwrapping, `_is_root_workflow_path` never matches and documented-but-missing workflows are missed.

**Fix (in `_mentioned_workflow_filenames`):** When the captured token starts with `n.` and the character before the match is `\`, strip the leading `n` so the path is parsed as `.github/workflows/retired.yml`.

**Test:** `tests/scripts/test_check_docs_drift.py::test_check_workflow_inventory_detects_root_path_after_escaped_newline`

**Break (one-line revert):** delete the unwrap block at the top of the token loop (reverts to pre-#6295 behavior).

**Commands and output:**

```text
$ python -m pytest tests/scripts/test_check_docs_drift.py::test_check_workflow_inventory_detects_root_path_after_escaped_newline -q
F                                                                        [100%]
FAILED tests/scripts/test_check_docs_drift.py::test_check_workflow_inventory_detects_root_path_after_escaped_newline
1 failed in 0.30s

$ python -m pytest tests/scripts/test_check_docs_drift.py::test_check_workflow_inventory_detects_root_path_after_escaped_newline -q  # restored
.                                                                        [100%]
1 passed in 0.27s
```

## 2. `scripts/check_docs_drift.py` — `_numbered_list_block_bounds` blank-line / list boundaries

**Bug:** In consumer `AGENTS.md` **Source Of Truth** sections, `_is_explicit_upstream_reference` uses `_numbered_list_block_bounds` to decide whether an inline path is Workflows-owned. Pre-#6295 upward walks treated blank lines as soft stops and could attach intro prose or the wrong numbered item to a path token.

**Fix:** On upward scan, a blank line returns `None` (no inherited qualification). If no numbered list ancestor is found for a continuation offset, return `None` (`else: return None` on the `while`). Forward scan still ends the block at blank lines and at the next `N.` item so continuation lines belong to their list item.

**Tests:**

- `tests/scripts/test_check_docs_drift.py::test_later_continuation_line_can_qualify_upstream_reference` — `stranske/Workflows` on a *later continuation line* qualifies `docs/upstream.md` on the numbered header line; `docs/local.md` on the next item stays a dangling local reference.
- Related: `test_upstream_qualification_stops_at_list_blank_and_section_boundaries`, `test_source_of_truth_intro_keeps_local_references`.

**Break (one-line revert for the continuation regression named in the issue):** after `block_start = line_start` for a `N.` header, immediately `return block_start, line_end` so continuation lines are not part of the block (upstream qualification disappears).

**Commands and output:**

```text
$ python -m pytest tests/scripts/test_check_docs_drift.py::test_later_continuation_line_can_qualify_upstream_reference -q
F                                                                        [100%]
FAILED tests/scripts/test_check_docs_drift.py::test_later_continuation_line_can_qualify_upstream_reference
1 failed in 0.32s

$ python -m pytest tests/scripts/test_check_docs_drift.py::test_later_continuation_line_can_qualify_upstream_reference -q  # restored
.                                                                        [100%]
1 passed in 0.26s
```

## 3. `scripts/docs_drift_fix_agent.py` — `apply_issues` marker cache

**Bug:** `apply_issues` may process multiple batches sharing the same legacy or batch marker. Without caching, each batch repeats `gh issue list` (even on cacheable misses) and a batch created earlier in the same run is invisible to the next batch (second duplicate issue).

**Fix:**

- `existing_by_marker: dict[str, list[Any]]` — at most one `gh issue list` per marker per run; store misses as `[]` as well as hits.
- After a successful `gh issue create`, append `{body, url}` for each marker on the new issue so a later batch in the same plan reuses it without another search.

**Tests:**

- `tests/scripts/test_docs_drift_fix_agent.py::test_apply_issues_reuses_issue_created_after_search_miss` — duplicate batch after search miss.
- `tests/scripts/test_docs_drift_fix_agent.py::test_apply_issues_legacy_semantic_marker_covers_only_original_representative[first-batch-matches]` (parametrized legacy marker) — asserts exactly one `gh` search for a shared legacy marker across batches.

### 3a. Post-create cache append

**Break (one-line revert):** remove the `existing_by_marker.setdefault(...).append(...)` loop after create.

```text
$ python -m pytest tests/scripts/test_docs_drift_fix_agent.py::test_apply_issues_reuses_issue_created_after_search_miss -q
F                                                                        [100%]
FAILED tests/scripts/test_docs_drift_fix_agent.py::test_apply_issues_reuses_issue_created_after_search_miss
1 failed in 0.30s

$ python -m pytest tests/scripts/test_docs_drift_fix_agent.py::test_apply_issues_reuses_issue_created_after_search_miss -q  # restored
.                                                                        [100%]
1 passed in 0.25s
```

### 3b. Single `gh issue list` per marker (search cache)

**Break (one-line revert):** `if marker not in existing_by_marker:` → `if True:` (always search).

```text
$ python -m pytest tests/scripts/test_docs_drift_fix_agent.py::test_apply_issues_legacy_semantic_marker_covers_only_original_representative[first-batch-matches] -q
F                                                                        [100%]
FAILED tests/scripts/test_docs_drift_fix_agent.py::test_apply_issues_legacy_semantic_marker_covers_only_original_representative[first-batch-matches]
1 failed in 0.30s

$ python -m pytest tests/scripts/test_docs_drift_fix_agent.py::test_apply_issues_legacy_semantic_marker_covers_only_original_representative[first-batch-matches] -q  # restored
.                                                                        [100%]
1 passed in 0.26s
```

## Acceptance (closer repair)

```text
$ python -m pytest tests/scripts/test_check_docs_drift.py::test_check_workflow_inventory_detects_root_path_after_escaped_newline tests/scripts/test_docs_drift_fix_agent.py::test_apply_issues_reuses_issue_created_after_search_miss -q
..                                                                       [100%]
2 passed in 0.25s
```