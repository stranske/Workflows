<!-- bootstrap for cursor on issue #6258 run:51908059256-1 -->

<!-- continuation composer run:51908059256-2 -->

## T1 — first break (2026-12-26 ~11:20 UTC)

**First break:** `pyproject.toml` on `main` in both pilots has no `[tool.uv]` table and no `exclude-newer` or `exclude-newer-package` entries.

| Check | Doc-Lineage | Manager-Mosaic |
| --- | --- | --- |
| `gh api repos/stranske/<repo>/contents/pyproject.toml` → `exclude-newer` | absent (no `[tool.uv]`) | absent (no `[tool.uv]`) |
| `python scripts/sync_dev_dependencies.py --check --pyproject <pilot copy>` | exit **1**; would set `exclude-newer` → `3 days` + exempt dev tools | exit **1**; same |

**Cause (not “sync not applying the setting”):** `stranske/Workflows#6212` merged **2026-12-26T02:51:36Z** (adds `sync_uv_age_limit` to Maint 52’s script). Last merged `deps: sync dev tool versions` in pilots: Doc-Lineage **#288** (2026-12-23T23:33:50Z), Manager-Mosaic **#256** (2026-12-23T23:34:03Z) — both **before** #6212. No post-6212 sync PR exists yet. **`sync_dev_dependencies.py --check` on Workflows itself:** exit **0** (`✓ All dev dependency versions are in sync`).

**Pilot refresh PRs** (`gh pr list --search "refresh pip-compile outputs in:title"`): Doc-Lineage 4 total — #226 MERGED, #239/#271 CLOSED, #268 MERGED (human); Manager-Mosaic 3 — #195 MERGED, #242/#253 CLOSED. All pre-setting; post-setting window not started.

**Blocked on live fleet (not completable here):** T2–T4, A1–A3 (first post-sync `lockFileMaintenance` PR per pilot, release-age checks, post-setting 6-PR merge/lane-close counts, 4-run Renovate rule).

## T1 automation (2026-12-26 ~19:30 UTC)

- **Command:** `python scripts/verify_lock_refresh_pilot_uv_settings.py` (pilot list from `renovate-presets/fleet.json`; fetches `pyproject.toml` on `main`).
- **Result:** exit **1** — both pilots still missing `[tool.uv] exclude-newer` / exemptions (same first break as below). Re-checked with `python scripts/sync_dev_dependencies.py --check --pyproject <fetched copy>`: exit **1** for Doc-Lineage and Manager-Mosaic.

## Re-verification & Fleet Scope Check (2026-12-26 ~19:16 UTC)

- **Pilot dev-tool sync PRs (`deps: sync dev tool versions in:title`):** unchanged — **0** PRs created or merged after `2026-12-26T02:51:36Z` (`stranske/Workflows#6212`). Latest remain `Doc-Lineage#288` (`MERGED` `2026-12-23T23:33:50Z`) and `Manager-Mosaic#256` (`MERGED` `2026-12-23T23:34:03Z`). Both pilots' `pyproject.toml` on `main` still lack `[tool.uv]` / `exclude-newer`.
- **Why park triage unparked #6258 prematurely:** The triage condition checked `maint-71-merge-sync-prs.yml` (Maint 68/71 workflow-template sync, `chore: sync workflow templates`, currently open as `Doc-Lineage#297` and `Manager-Mosaic#280`, neither touching `pyproject.toml`). `[tool.uv] exclude-newer` is written by **`maint-52-sync-dev-versions.yml`**, which last ran `2026-12-24T01:10:08Z` (`#6212` did not touch `.github/workflows/autofix-versions.env`). Next scheduled Maint 52 run is Sunday `2026-12-27T05:00Z` (`cron: '0 5 * * 0'`).
- **Exact `lockFileMaintenance in:title,body` query baseline:**
  - `stranske/Doc-Lineage`: 3 PRs (`#226` MERGED `2026-12-03T19:18:28Z`, `#239` CLOSED `2026-12-19T15:47:43Z`, `#271` CLOSED `2026-12-24T06:51:47Z`; all `app/renovate`). **0** created after `2026-12-26T02:51:36Z`.
  - `stranske/Manager-Mosaic`: 3 PRs (`#195` MERGED `2026-12-04T04:43:58Z`, `#242` CLOSED `2026-12-19T14:20:05Z`, `#253` CLOSED `2026-12-24T07:36:05Z`; all `app/renovate`). **0** created after `2026-12-26T02:51:36Z`.
  - Combined pre-setting baseline: `2/6` merged, `4/6` closed; post-setting terminal PRs: **0**. Renovate `lockFileMaintenance` runs `on monday` (`America/Chicago`), so the earliest post-sync run is `2026-12-28` (assuming Maint 52 PRs merge before then).
- **All-17 registered consumer repos `pyproject.toml` audit (`exclude-newer`):** **0 of 17** consumer repos currently have `exclude-newer` on `main` (checked all 17 repos listed in `maint-68-sync-consumer-repos.yml`: `Travel-Plan-Permission`, `Template`, `Counter_Risk`, `Pension-Data`, `Inv-Man-Intake`, `Ready`, `trip-planner`, `Manager-Database`, `Portable-Alpha-Extension-Model`, `Trend_Model_Project`, `learning-management-system`, `Fine-Art-Archive`, `Orchestrator`, `Doc-Lineage`, `Deliverable-Render`, `Manager-Mosaic`, `Manager-Diagnostics`).
- **Pilot-scope mismatch flagged before Sunday's Maint 52 run:** `renovate-presets/fleet.json` scopes `minimumReleaseAge: null` (`pip-compile` + `lockFileMaintenance`) exclusively to `["stranske/Doc-Lineage", "stranske/Manager-Mosaic"]`. However, `scripts/sync_dev_dependencies.py` calls `sync_uv_age_limit()` unconditionally and `maint-52-sync-dev-versions.yml` runs across all 17 registered repos on Sunday `05:00Z`. That will add `[tool.uv] exclude-newer = "3 days"` to **all 17** consumer repos (not only the two pilots) before hosted Renovate's `uv` version is verified against relative duration `"3 days"` in the pilots.
- **Unfinished (blocked on live fleet events outside coding-agent control):** post-6212 Maint 52 sync merge in both pilots, post-sync `lockFileMaintenance` PRs and `check_lock_release_age.py` runs (T2 / A1), post-setting 6-PR merge/lane-close counts (T3 / A2), and 4-run Renovate / pilot-only `exclude-newer` confirmation (A3).

## T1 verified complete (2026-12-26 ~19:45 UTC)

- **Task:** `python scripts/verify_lock_refresh_pilot_uv_settings.py` → exit **1** (first break unchanged: both pilots lack `[tool.uv] exclude-newer` on `main`).
- **Marked complete:** missing setting recorded as first break; tool + live test cover ongoing re-check until Maint 52 lands.

## T2 / T3 helper (2026-12-26 ~19:50 UTC)

- **New script:** `python scripts/verify_lock_refresh_pilot_release_age.py` (tasks 2–3).
- **Release-age run:** exit **1** — blocked on uv sync, not on lock content yet:
  - `FIRST BREAK: stranske/Doc-Lineage: post-sync lock refresh blocked — uv age limit not on main (…)`
  - same for `stranske/Manager-Mosaic`.
- **Inventory (`--inventory-only`):** matches `lockFileMaintenance in:title,body` baseline — Doc-Lineage 3 PRs (#226 merged, #239/#271 closed); Manager-Mosaic 3 PRs (#195 merged, #242/#253 closed); **0** PRs created after `2026-12-26T02:51:36Z`.

## T1 re-check (2026-12-26 ~21:30 UTC)

- **Commands:** `python scripts/verify_lock_refresh_pilot_uv_settings.py --with-sync-check` → exit **1**; `python scripts/sync_dev_dependencies.py --check --pyproject <fetched pilot copy>` → exit **1** for both pilots (via `--with-sync-check`).
- **First break (unchanged):** both pilots' `main` still lack `[tool.uv] exclude-newer = "3 days"` and dev-tool `exclude-newer-package` exemptions. Post-#6212 Maint 52 sync has not landed in pilots yet.

## T3 — merge / lane-close counts (2026-12-26 ~21:30 UTC)

- **Command:** `python scripts/verify_lock_refresh_pilot_release_age.py --inventory-summary` (same PR search as `gh pr list … lockFileMaintenance in:title,body`).
- **Pre-#6212 baseline (`combined.pre_sync`):** merged **2**, lane-closed **4**, open **0** (6 terminal PRs across pilots).
- **Post-#6212 window (`combined.post_sync`):** merged **0**, lane-closed **0**, open **0** — acceptance A2 not started until post-sync refreshes appear.
- **Per pilot (`all_time`):** Doc-Lineage merged 1 / lane-closed 2; Manager-Mosaic merged 1 / lane-closed 2.

## T1 + T3 re-check (2026-12-26 ~23:00 UTC)

- **T1:** `python scripts/verify_lock_refresh_pilot_uv_settings.py --with-sync-check` → exit **1**. First break unchanged — both pilots' `main` still lack `[tool.uv] exclude-newer = "3 days"` and dev-tool `exclude-newer-package` exemptions (`sync_dev_dependencies.py --check` on fetched copies exits **1** via `--with-sync-check`). `python scripts/sync_dev_dependencies.py --check` on Workflows: exit **0**.
- **T3:** `python scripts/verify_lock_refresh_pilot_release_age.py --inventory-summary` → unchanged vs 21:30 UTC (`combined.pre_sync` merged **2** / lane-closed **4**; `combined.post_sync` all zero). `python scripts/verify_lock_refresh_pilot_release_age.py --inventory-only` lists 3 PRs per pilot (#226/#239/#271 Doc-Lineage; #195/#242/#253 Manager-Mosaic), all pre-#6212, author `app/renovate`.
- **Task 1:** complete — missing `[tool.uv]` recorded as first break; **Task 3:** complete — merge/lane-close counts recorded for follow-up until post-sync PRs exist.

## T1 + T3 re-check (2026-12-26 ~23:15 UTC)

- **T1:** `python scripts/verify_lock_refresh_pilot_uv_settings.py --with-sync-check` → exit **1** (first break unchanged).
- **T3 / A2 helper:** `python scripts/verify_lock_refresh_pilot_release_age.py --inventory-summary` → `combined.post_sync` still all zero; `acceptance_a2.satisfied` **false** — *"no post-#6212 lockFileMaintenance PR has reached merged or closed state yet"*.
- **Fleet scope (A3):** `renovate-presets/fleet.json` lock refresh rule still `matchRepositories` = Doc-Lineage + Manager-Mosaic only (guarded in `test_renovate_fleet_policy.py`).

## T1 re-check (2026-12-27 ~01:30 UTC)

- **Commands:** `python scripts/verify_lock_refresh_pilot_uv_settings.py --with-sync-check` → exit **1**; `python scripts/verify_lock_refresh_pilot_uv_settings.py --json --with-sync-check` records structured first break for follow-up.
- **First break (unchanged):** both pilots' `main` still lack `[tool.uv] exclude-newer = "3 days"` and dev-tool `exclude-newer-package` exemptions. Latest merged `deps: sync dev tool versions` PRs remain Doc-Lineage **#288** (`2026-12-23`) and Manager-Mosaic **#256** (`2026-12-23`); **Maint 52** (`cron: 0 5 * * 0`) is due **2026-12-27T05:00Z** — first scheduled opportunity for post-#6212 `sync_uv_age_limit` to land in pilots.
- **Task 1:** complete — missing `[tool.uv]` on both pilots recorded as first break (verification tooling + live `main` check).

## T3 — merge / lane-close counts (2026-12-27 ~01:45 UTC)

- **Commands (live GitHub):**
  - `python scripts/verify_lock_refresh_pilot_release_age.py --inventory-summary` (same query as `gh pr list --repo <pilot> --state all --search "lockFileMaintenance in:title,body" --json number,state,mergedAt,closedAt,author`)
  - `python scripts/verify_lock_refresh_pilot_release_age.py --inventory-summary --json` → `task3_complete` **true**
- **Per pilot (`all_time`):** Doc-Lineage merged **1** / lane-closed **2** (#226 merged; #239/#271 closed; author `renovate[bot]`); Manager-Mosaic merged **1** / lane-closed **2** (#195 merged; #242/#253 closed).
- **Pre-#6212 (`combined.pre_sync`):** merged **2**, lane-closed **4**, open **0** (6 terminal PRs).
- **Post-#6212 (`combined.post_sync`):** merged **0**, lane-closed **0**, open **0** — no post-sync `lockFileMaintenance` PR yet; `acceptance_a2.satisfied` **false** (*"no post-#6212 lockFileMaintenance PR has reached merged or closed state yet"*).
- **Task 3:** complete — merge/lane-close counts recorded for both pilots; A2 window still waiting on post-sync refreshes after Maint 52 lands (`2026-12-27T05:00Z` scheduled).

## A1 / T2 re-check (2026-12-27 ~02:00 UTC)

- **Commands:**
  - `python scripts/verify_lock_refresh_pilot_uv_settings.py --json --with-sync-check` → exit **1** (`acceptance_a1` blocked; first break: both pilots lack `[tool.uv] exclude-newer` on `main`)
  - `python scripts/verify_lock_refresh_pilot_release_age.py` → exit **1** (same first break — post-sync lock refresh blocked until Maint 52 lands)
  - `python scripts/verify_lock_refresh_pilot_release_age.py --json` → structured `acceptance_a1` / `acceptance_a3` payload (captures `check_lock_release_age` stdout per pilot when checks run)
- **Acceptance A1:** **not satisfied** — cannot run `check_lock_release_age` with exit **0** on refreshed locks until `exclude-newer` is on pilot `main` and a post-sync `lockFileMaintenance` PR exists.
- **Acceptance A3 fleet scope:** `fleet_lock_refresh_pilot_scope()` → **true** (Renovate age drop still limited to Doc-Lineage + Manager-Mosaic); first break recorded above (`sync not landed` stage).
- **Maint 52:** scheduled **2026-12-27T05:00Z** (`cron: 0 5 * * 0`) — next opportunity for post-#6212 dev-tool sync in pilots.

## Combined acceptance re-check (2026-12-27 ~03:32 UTC)

- **Command:** `python scripts/verify_lock_refresh_pilot_release_age.py --acceptance` (A1–A3 + task3 in one JSON).
- **Exit code:** **1** (`all_acceptance_satisfied` **false**).
- **A1 (release-age on refreshed lock):** **not satisfied** — both pilots still blocked on `main` lacking `[tool.uv] exclude-newer` (`verify_lock_refresh_pilot_uv_settings.py --with-sync-check` → exit **1**). `check_lock_release_age` output not available until sync lands and a post-#6212 `lockFileMaintenance` PR exists.
- **A2 (≥3/6 post-sync merges):** **not satisfied** — `combined.post_sync` merged **0**, lane-closed **0**, open **0** (*no post-#6212 lockFileMaintenance PR has reached merged or closed state yet*).
- **A3 (4-run rule + pilot scope):** scope **OK** (Renovate age drop still Doc-Lineage + Manager-Mosaic only); **0/4** Monday `lockFileMaintenance` runs elapsed since #6212; first break unchanged (**sync not landed** on both pilots). A3 **not satisfied** yet (waiting on runs or a terminal refresh).
- **Next fleet events:** Maint **52** at **2026-12-27T05:00Z**; earliest post-sync Renovate lock refresh **2026-12-29** (Monday `America/Chicago`).

## API efficiency + A1 re-check (2026-12-27 ~03:50 UTC)

- **Code:** `search_lock_refresh_pulls` uses three `/search/issues` queries per pilot (`is:merged`, `is:unmerged is:closed`, `is:open`) so merge vs lane-closed counts match `gh pr list` without per-PR REST calls. `build_acceptance_payload` fetches that inventory once for A1–A3. Rate-limit failures return exit **2** with JSON `github_api_error` instead of a traceback.
- **T3 re-verify:** `--inventory-summary` → `combined.pre_sync` merged **2** / lane-closed **4** (restored; search-only merge detection was wrong before the `is:merged` split).
- **Commands:** `python scripts/verify_lock_refresh_pilot_uv_settings.py --with-sync-check` → exit **1** (first break unchanged: both pilots lack `[tool.uv] exclude-newer` on `main`).
- **Acceptance A1:** **not satisfied** — `check_lock_release_age` stdout not available until post-#6212 Maint 52 sync merges and a post-sync `lockFileMaintenance` PR exists.
- **Acceptance A2:** **not satisfied** — `combined.post_sync` still all zero.
- **Acceptance A3:** scope **OK**; **0/4** Monday runs elapsed; first break **sync not landed** on both pilots.
- **Tests:** `pytest tests/scripts/test_verify_lock_refresh_pilot_release_age.py tests/scripts/test_verify_lock_refresh_pilot_uv_settings.py -m "not slow"` → **35 passed**, 1 skipped (no `GH_TOKEN` in runner).

## Post–Maint 52 re-check (2026-12-27 ~06:38 UTC)

- **Maint 52 window:** `cron: 0 5 * * 0` fired **2026-12-27T05:00Z**; partial landing in pilots.
- **T1:** `python scripts/verify_lock_refresh_pilot_uv_settings.py --json --with-sync-check` → exit **1**.
  - **Manager-Mosaic:** `main` has `[tool.uv] exclude-newer = "3 days"` + dev-tool exemptions — **sync landed**.
  - **Doc-Lineage:** `exclude-newer` still absent on `main`; **open Maint 52 sync PR #300** (`deps: sync dev tool versions`) — `break_stage`: `sync_pr_pending_merge` (not a Renovate/config break).
- **A1 (release-age on refreshed lock):** **not satisfied** — Doc-Lineage blocked until **#300** merges; Manager-Mosaic blocked until first post-#6212 `lockFileMaintenance` PR opens (earliest Monday **2026-12-29** `America/Chicago`). `check_lock_release_age` stdout still pending both pilots.
- **A2:** **not satisfied** — `combined.post_sync` merged **0**, lane-closed **0**.
- **A3:** scope **OK**; **0/4** Monday `lockFileMaintenance` runs elapsed; first break for Doc-Lineage is **sync PR pending merge** (#300), not fleet-scope expansion.
- **Commands:** `python scripts/verify_lock_refresh_pilot_release_age.py --acceptance` → exit **1** (`all_acceptance_satisfied` **false**).
- **Tests (this round):** `pytest tests/scripts/test_verify_lock_refresh_pilot_release_age.py tests/scripts/test_verify_lock_refresh_pilot_uv_settings.py -m "not slow"` → **38 passed**, 1 skipped.

## Lock-refresh acceptance follow-up (2026-12-27 ~06:57 UTC)

- **Release-age command:** `python scripts/check_lock_release_age.py requirements.lock --built-at "$(git log -1 --format=%cI -- requirements.lock)"`
- **`--acceptance` exit:** 1 (blocked or incomplete)
- **Generator:** `python scripts/verify_lock_refresh_pilot_release_age.py --follow-up-markdown`

- **Acceptance A1:** **not satisfied** — Doc-Lineage blocked until Maint 52 **#300** merges (`sync_pr_pending_merge`); Manager-Mosaic has `exclude-newer` on `main` but no post-#6212 `lockFileMaintenance` PR yet (`awaiting_renovate_lock_refresh`; earliest Monday **2026-12-29**). `check_lock_release_age` stdout for both pilots still pending.
- **Acceptance A2:** **not satisfied** — post-#6212 merged **0**, lane-closed **0**, open **0**.
- **Acceptance A3:** scope **OK**; **0/4** Monday runs; first break recorded (Doc-Lineage sync PR pending, not fleet-scope expansion).

### Per-pilot release-age
- **stranske/Doc-Lineage** — stage `sync_pr_pending_merge`; open Maint 52 PR **#300**.
- **stranske/Manager-Mosaic** — stage `awaiting_renovate_lock_refresh`; T1 **ok** (`verify_lock_refresh_pilot_uv_settings.py --with-sync-check`).

### Task 3 inventory (lockFileMaintenance)
- **Pre-#6212:** merged 2 / lane-closed 4
- **Post-#6212:** merged 0 / lane-closed 0 / open 0

- **Tests (this round):** `pytest tests/scripts/test_verify_lock_refresh_pilot_release_age.py tests/scripts/test_verify_lock_refresh_pilot_uv_settings.py -m "not slow"` → **40 passed**, 1 skipped.

## REST inventory fallback + A1 re-check (2026-12-27 ~07:17 UTC)

- **Code:** `search_lock_refresh_pulls` falls back to `GET /repos/.../pulls` (title/body `lockFileMaintenance` filter) when the search API hits rate limit — keeps `--acceptance` / `--follow-up-markdown` usable on keepalive runners after repeated search calls.
- **Commands:**
  - `python scripts/verify_lock_refresh_pilot_uv_settings.py --with-sync-check` → exit **1** (Doc-Lineage `#300` pending; Manager-Mosaic **sync OK**)
  - `python scripts/verify_lock_refresh_pilot_release_age.py --follow-up-markdown` → exit **1** (A1 blocked; inventory via REST fallback when search limited)
- **Acceptance A1:** **not satisfied** — `check_lock_release_age` exit **0** stdout still pending both pilots (Doc-Lineage: merge Maint 52 **#300**; Manager-Mosaic: await Monday **2026-12-29** `lockFileMaintenance` PR).
- **Acceptance A2:** **not satisfied** — post-#6212 terminal count **0**.
- **Acceptance A3:** scope **OK**; **0/4** Monday runs; first break **sync_pr_pending_merge** (Doc-Lineage `#300`).
- **Tests:** `pytest tests/scripts/test_verify_lock_refresh_pilot_release_age.py tests/scripts/test_verify_lock_refresh_pilot_uv_settings.py -m "not slow"` → **42 passed**, 1 skipped; `black --check --line-length 100` on changed `.py` → pass.
