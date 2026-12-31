<!-- bootstrap for cursor on issue #6874 run:53000512172-1 -->

## Cross-repo order

1. **Land first:** `stranske/Workflows` (this PR closing #6874). Consumers must not drop local
   `scripts/check_deliberate_break.py` hunks until this source copy is on `main`.
2. **Pin / consume:** After merge, PAEM and trip-planner take the script from the next Maint 68
   sync (or align manually to `stranske/Workflows@<merge-sha>` for
   `scripts/check_deliberate_break.py` and `templates/consumer-repo/scripts/check_deliberate_break.py`).
3. **Canary then fleet:** **Portable-Alpha-Extension-Model** first (exercises `ignore extras` →
   `pa_core/config.py` fallback). Green Gate there, then **trip-planner** (mechanical
   `_write_github_output` / `pr_body` hunks already match Workflows). Remaining consumers pick up
   the same file via routine sync—no extra product edits required.

## Verification (this branch)

```bash
diff -q scripts/check_deliberate_break.py templates/consumer-repo/scripts/check_deliberate_break.py
python3 -m pytest -q \
  tests/scripts/test_check_deliberate_break.py \
  tests/scripts/test_check_deliberate_break_named_test_selection.py \
  tests/scripts/test_check_deliberate_break_fallback_target_selection.py \
  tests/scripts/test_issue_6874_check_deliberate_break_upstream.py \
  -m "not slow"
grep -q 'ignore\\s+extras' scripts/check_deliberate_break.py
grep -q 'pa_core/config\.py' scripts/check_deliberate_break.py
```

Deliberate-break behavior for PAEM-style `ignore extras` prose is covered by
`test_ignore_extras_deliberate_break_selects_pa_core_config` in
`tests/scripts/test_check_deliberate_break_fallback_target_selection.py`.
