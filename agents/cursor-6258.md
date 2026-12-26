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