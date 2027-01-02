<!-- bootstrap for claude on issue #7063 run:53294484047-1 -->

# Gate Evidence Record for Workflows PR #6986 (Issue #7063)

Recorded on `2027-01-02T12:59Z`. Implementation from PR #6986 is preserved unchanged.

## 1. Merge Commit Resolution and Ancestry

Command:

```bash
gh pr view 6986 --repo stranske/Workflows --json state,mergedAt,mergeCommit,headRefOid
```

Observed output:

- `state`: `MERGED`
- `mergedAt`: `2027-01-02T11:08:58Z`
- `mergeCommit.oid`: `bb14a58d255fd400cc1a7d0bd9dd4f8445e33663`
- `headRefOid` (pre-merge PR head): `7c34ec6c6f478df3f7fc920b0db6d69854741100`

Ancestry check against current `origin/main` (`2caee41a0d0f6cbc749ca6e4369c7118ba8f302f`, `chore(main): release 1.72.1 (#7061)`):

```bash
git merge-base --is-ancestor bb14a58d255fd400cc1a7d0bd9dd4f8445e33663 origin/main
# exit status: 0 (ancestor confirmed; origin/main is 1 commit ahead)
```

## 2. GitHub Actions, Checks, Artifacts, and PR Comment Audit

- **`gh run list --repo stranske/Workflows --commit bb14a58d255fd400cc1a7d0bd9dd4f8445e33663 --limit 200`** (167 runs):
  - `Selftest CI` (`push`, run `53288914568`, `https://github.com/stranske/Workflows/actions/runs/53288914568`, `conclusion: success`):
    - `JavaScript Tests` executed `setsid node --test --test-timeout=60000 .github/scripts/__tests__/*.test.js` (not literal) plus `node --test .github/scripts/__tests__/path-classifier-replay.test.js`.
    - `canonical Python suite / python 3.14` (`50375 passed, 36 skipped in 693.45s`) and `canonical Python suite / python 3.13` (`50370 passed, 41 skipped in 1101.04s`) executed pytest with `-n 4` and `-m "not quarantine and not slow and not requires_network"`, not the literal unfiltered `python3 -m pytest -q tests/`.
  - `PR 11 - Minimal invariant CI` (`push`, run `53288914466`, `conclusion: success`): YAML syntax and script imports only.
  - `Health 78 Backplane Contract Integrity` (`push`, run `53288914515`, `conclusion: success`).
- **`gh pr checks 6986 --repo stranske/Workflows`**:
  - `Gate` (run `53269814710`, `https://github.com/stranske/Workflows/actions/runs/53269814710`, `conclusion: success`) ran on pre-merge PR head `7c34ec6c6f478df3f7fc920b0db6d69854741100`, not merge SHA `bb14a58d255fd400cc1a7d0bd9dd4f8445e33663`.
  - `Agents Verifier` (run `53291672209`, `https://github.com/stranske/Workflows/actions/runs/53291672209`, `pull_request_target` on head `7c34ec6c6f478df3f7fc920b0db6d69854741100`) executed job `Prepare acceptance commands or required merge CI gate` (job `165038211893`, `https://github.com/stranske/Workflows/actions/runs/53291672209/job/165038211893`), which explicitly checked out the immutable merge commit `bb14a58d255fd400cc1a7d0bd9dd4f8445e33663` (`HEAD is now at bb14a58 fix(contracts): enforce sign and entity type on snapshot facts (#6986)`) and uploaded artifact `verifier-closure-results-53291672209` (artifact ID `18463403807`, `closure-results.json`).
- **PR #6986 comments** (`#issuecomment-8305948976`, `#issuecomment-8305949529`) and **Issue #6965 comments** confirm `evaluated_sha: bb14a58d255fd400cc1a7d0bd9dd4f8445e33663` and that no passing record existed for literal `python3 -m pytest -q tests/`.

## 3. Literal Gate 1 — `node --test .github/scripts/__tests__/*.test.js` (PASS — Exit 0)

**Retrievable log & artifact citation on exact merge SHA `bb14a58d255fd400cc1a7d0bd9dd4f8445e33663`:**

- Workflow run: `Agents Verifier` run `53291672209` (`https://github.com/stranske/Workflows/actions/runs/53291672209`)
- Job: `Prepare acceptance commands or required merge CI gate` (`https://github.com/stranske/Workflows/actions/runs/53291672209/job/165038211893`)
  - Step `Checkout immutable merge commit`: `git checkout --progress --force bb14a58d255fd400cc1a7d0bd9dd4f8445e33663` -> `HEAD is now at bb14a58 fix(contracts): enforce sign and entity type on snapshot facts (#6986)`
- Artifact: `verifier-closure-results-53291672209` (artifact ID `18463403807`, retrievable via `gh run download 53291672209 --repo stranske/Workflows -n verifier-closure-results-53291672209`), file `closure-results.json`:
  - `head_sha`: `bb14a58d255fd400cc1a7d0bd9dd4f8445e33663`
  - `command`: `node --test .github/scripts/__tests__/*.test.js`
  - `exit_code`: `0`
  - Recorded summary tail:
    ```text
    ℹ tests 4965
    ℹ suites 41
    ℹ pass 4962
    ℹ fail 0
    ℹ cancelled 0
    ℹ skipped 3
    ℹ todo 0
    ℹ duration_ms 78157.661572
    ```

Because this literal gate already had a verified passing record (`exit_code: 0`) on `bb14a58d255fd400cc1a7d0bd9dd4f8445e33663`, it was not re-executed.

## 4. Literal Gate 2 — `python3 -m pytest -q tests/` (FAIL — Exit 1, Unrelated Private-Repo Live API 404s)

Prior Actions artifact `verifier-closure-results-53291672209` recorded `exit_code: 124` (`Gate timed out.` at `[ 59%]`).

Re-executed from a detached worktree checked out at the exact PR #6986 merge SHA:

```text
UTC_START=2027-01-02T12:37:44Z
GIT_HEAD=bb14a58d255fd400cc1a7d0bd9dd4f8445e33663
PYTHON=/opt/hostedtoolcache/Python/3.14.11/x64/bin/python3 (Python 3.14.11)
COMMAND=python3 -m pytest -q tests/
...
FAILED tests/test_consumer_sync_ruff_naming.py::test_live_cr1309_named_gate_matches_acceptance_state - RuntimeError: GitHub API error 404: {'message': 'Not Found', 'documentation_url': 'https://docs.github.com/rest/pulls/pulls#get-a-pull-request', 'status': '404'}
FAILED tests/test_consumer_sync_ruff_naming.py::test_live_cr1309_sync_core_clearance_matches_named_gate - RuntimeError: GitHub API error 404: {'message': 'Not Found', 'documentation_url': 'https://docs.github.com/rest/pulls/pulls#get-a-pull-request', 'status': '404'}
FAILED tests/workflows/test_gate_pending_status.py::test_live_fleet_gate_workflows_publish_report_gate_commit_status - AssertionError: fleet Gate workflows without 'Report Gate commit status': ['stranske/Counter_Risk (unreadable: gh: Not Found (HTTP 404))']
3 failed, 50373 passed, 37 skipped, 5 subtests passed in 1185.20s (0:19:45)
EXIT_STATUS=1
UTC_END=2027-01-02T12:57:37Z
```

### Diagnosis of the 3 Failures

All 3 failures out of 50,413 collected tests are live GitHub API tests querying private consumer repository `stranske/Counter_Risk` that fail with HTTP 404 under the runner's repo-scoped GitHub token (and are deselected in `Selftest CI` via `-m "not quarantine and not slow and not requires_network"`):

1. `tests/test_consumer_sync_ruff_naming.py::test_live_cr1309_named_gate_matches_acceptance_state` (`@pytest.mark.slow`, `@pytest.mark.requires_network`): `GET https://api.github.com/repos/stranske/Counter_Risk/pulls/1309` -> HTTP 404.
2. `tests/test_consumer_sync_ruff_naming.py::test_live_cr1309_sync_core_clearance_matches_named_gate` (`@pytest.mark.slow`, `@pytest.mark.requires_network`): `GET https://api.github.com/repos/stranske/Counter_Risk/pulls/1309` -> HTTP 404.
3. `tests/workflows/test_gate_pending_status.py::test_live_fleet_gate_workflows_publish_report_gate_commit_status` (`@pytest.mark.slow`, guarded by `skipif` when `GH_TOKEN`/`GITHUB_TOKEN` is unset): `gh api repos/stranske/Counter_Risk/contents/.github/workflows/pr-00-gate.yml -f ref=main` -> HTTP 404.

All 50,373 other tests passed on `bb14a58d255fd400cc1a7d0bd9dd4f8445e33663`, including the PR #6986 contract and interop suites (`python3 -m pytest -q tests/contracts/test_validate_run_contract.py tests/contracts/test_backplane_schemas.py tests/scripts/test_interop_self_check.py` -> `456 passed in 19.67s`, exit `0`).

Per Issue #7063 implementation notes, because the literal `python3 -m pytest -q tests/` invocation exited `1` (not `0`), the second acceptance criterion remains unchecked (`- [ ]`) and PR #6986's implementation is preserved unchanged.
