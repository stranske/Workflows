<!-- bootstrap for cursor on issue #6764 -->

## Live verification (#6764) — 2026-12-31T06:10Z

### T1 / A1 — Maint 68 success after 2026-12-30T15:04:33Z (PAEM)

Command:

```bash
gh run list -R stranske/Workflows -w maint-68-sync-consumer-repos.yml --limit 5 \
  --json databaseId,conclusion,headSha,createdAt,displayTitle
```

Retained row (Portable-Alpha-Extension-Model, `success`, after cutoff):

| databaseId | conclusion | createdAt | headSha |
| --- | --- | --- | --- |
| 52911805173 | success | 2026-12-31T05:54:11Z | 9a4210f14c20b79e2d4e3dac5fc36d7b40f355d3 |

Run: https://github.com/stranske/Workflows/actions/runs/52911805173

### T2 — PAEM default-branch blob + saved file

```bash
gh api repos/stranske/Portable-Alpha-Extension-Model/contents/scripts/check_deliberate_break.py --jq '.sha'
```

Output:

```
c46ed79c87bbac1e70eb029a5fc0dbfc00ee5ab9
```

Saved with `gh api ... -H "Accept: application/vnd.github.raw"` to a local path for detect (see T3).

### T3 — detect on default-branch file (A2 command)

```bash
/opt/anaconda3/bin/python3 scripts/consumer_sync/detect_product_edits.py detect \
  --workflows . --source scripts/check_deliberate_break.py --target <saved_paem_file>
```

Output (Workflows checkout at `origin/main`):

```json
{"base_blob": "875c1166b814449637f4851a73dd27eb3e88992b", "reason": "content was never a Workflows version", "status": "edited", "versions_checked": 94}
```

### A2 status

- Default-branch blob is still `c46ed79c…` (not updated).
- `detect` on main file is `"status": "edited"`, not `not_edited`.

Maint 68 run **52911805173** opened [Portable-Alpha-Extension-Model#2701](https://github.com/stranske/Portable-Alpha-Extension-Model/pull/2701) with product-edit replace recorded on [Workflows#6775](https://github.com/stranske/Workflows/issues/6775). PR head blob is `875c1166b814449637f4851a73dd27eb3e88992b`; detect on that head file returns `"status": "not_edited"`. Delivery to **main** is pending Maint 71 seal/merge (PR in `sync:delivery-staging`, Gate: `delivery_not_sealed:staging`).