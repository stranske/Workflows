<!-- bootstrap for cursor on issue #6671 run:52646801184-1 -->

## Deliberate-break transcript (task 3, keepalive)

**Target:** remove `sync:delivery-staging` row from `docs/LABELS.md` Consumer Sync Labels table.

**Baseline (pass):**

```text
$ python -m pytest tests/docs/test_operating_facts_match_code.py::test_core_labels_are_documented -q
1 passed
```

**After removing the `sync:delivery-staging` table row (fail):**

```text
$ python -m pytest tests/docs/test_operating_facts_match_code.py::test_core_labels_are_documented -q
FAILED ... AssertionError: Core labels missing an entry in docs/LABELS.md: ['sync:delivery-staging']
1 failed
```

**After restoring the row (pass again):**

```text
$ python -m pytest tests/docs/test_operating_facts_match_code.py::test_core_labels_are_documented -q
1 passed
```

**Related gates (pass after doc fixes on this branch):**

```text
$ python -m pytest tests/docs/test_operator_doc_links.py -q -m "not slow"
4 passed
```