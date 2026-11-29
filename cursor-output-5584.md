## Task reconciliation (keepalive)

Repository and `permission-*` scoping was already present on all issue-scope mint steps; this round verified acceptance locally and reconciled prompt checkboxes.

### Tasks marked complete (verified)

- [x] `with.repositories` on every flagged mint (`${{ github.event.repository.name }}` or explicit `Workflows` cross-repo list).
- [x] Minimum `permission-*` inputs on every flagged mint (guarded by parametrized tests + `config/workflows_app_installation_permissions.json` fit).
- [x] No blanket `zizmor.yml` disable and no inline `zizmor: ignore[github-app]` in scope reusables.

### Acceptance criteria (local)

| Check | Command | Result |
|-------|---------|--------|
| zizmor/github-app errors in `reusable-*` | `env -u GH_TOKEN -u GITHUB_TOKEN -u ZIZMOR_GITHUB_TOKEN pipx run zizmor --offline --config .github/zizmor.yml --format sarif .github/workflows templates/consumer-repo/.github/workflows templates/integration-repo/.github/workflows \| jq '[.runs[0].results[]\|select(.ruleId=="zizmor/github-app" and .level=="error" and (.locations[0].physicalLocation.artifactLocation.uri\|test("^\\.github/workflows/reusable-")))]\|length'` | `0` |
| deliberate-break | `pytest tests/workflows/test_reusable_github_app_token_scoping.py::test_deliberate_break_unscoped_ci_python_mint_triggers_zizmor_github_app_errors -q` | pass |
| actionlint | `bash` Health 42 allowlist wrapper + `.github/workflows/*.yml` + consumer templates (Maint 52 / local download v1.7.12) | exit `0` with allowlist (same as CI) |
| template drift | `python scripts/check_template_drift.py` | exit `0` |
| regression suite | `pytest tests/workflows/test_reusable_github_app_token_scoping.py -m "not slow" -q` | 45 passed |

Post-merge: `gh api` code-scanning alert count for open `zizmor/github-app` / `reusable-*` remains owner-verified after Health 51 re-scan.