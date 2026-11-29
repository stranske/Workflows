## Task reconciliation (keepalive)

Verified at head after `c2f82c87` workflow/test commits; this round adds `scripts/check_template_drift.py` for acceptance CLI path.

### Tasks marked complete (verified)

- [x] On each flagged `actions/create-github-app-token` step in issue-scope `reusable-*.yml`, set `with.repositories` to `${{ github.event.repository.name }}` or explicit cross-repo list (`Workflows` where checkout targets `stranske/Workflows`).
- [x] On each flagged step, add minimum `permission-*` inputs derived from job token use (`tests/workflows/test_reusable_github_app_token_scoping.py` parametrized mint inventory + installation grant fit).
- [x] Do not suppress via blanket `zizmor.yml` disable or inline ignore (guarded by `test_issue_scope_reusables_do_not_inline_suppress_github_app` and `test_zizmor_config_does_not_disable_github_app_rule`).

### Acceptance criteria (local)

| Check | Command | Result |
|-------|---------|--------|
| zizmor/github-app errors in `reusable-*` | `env -u GH_TOKEN -u GITHUB_TOKEN -u ZIZMOR_GITHUB_TOKEN pipx run zizmor --offline --config .github/zizmor.yml --format sarif .github/workflows templates/consumer-repo/.github/workflows templates/integration-repo/.github/workflows \| jq '[.runs[0].results[]\|select(.ruleId=="zizmor/github-app" and .level=="error" and (.locations[0].physicalLocation.artifactLocation.uri\|test("^\\.github/workflows/reusable-")))]\|length'` | `0` |
| deliberate-break | `pytest tests/workflows/test_reusable_github_app_token_scoping.py::test_deliberate_break_unscoped_ci_python_mint_triggers_zizmor_github_app_errors -q` | pass |
| actionlint | `./actionlint .github/workflows/*.yml templates/consumer-repo/.github/workflows/*.yml` | exit `0` |
| template drift | `python scripts/check_template_drift.py` | exit `0` |
| regression suite | `pytest tests/workflows/test_reusable_github_app_token_scoping.py -m "not slow" -q` | 44 passed |

Post-merge code-scanning alert count (`gh api …`) remains owner-verified after Health 51 re-scan.