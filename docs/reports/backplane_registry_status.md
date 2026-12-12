# Backplane Registry Status

Generated from `config/backplane_participants.json` for stranske/Workflows#2743.

Regenerate: `python scripts/validate_backplane_registry.py --write-status docs/reports/backplane_registry_status.md`

| Repo | Lifecycle status | Reference state | Issue state |
| --- | --- | --- | --- |
| stranske/Pension-Data | conformant | valid | `stranske/Pension-Data#703` |
| stranske/Trend_Model_Project | planned | missing | deferred until 2027-03-01 |
| stranske/Counter_Risk | planned | missing | deferred until 2027-03-01 |
| stranske/Portable-Alpha-Extension-Model | planned | missing | deferred until 2027-03-01 |
| stranske/Manager-Database | emitting | missing | `stranske/Manager-Database#1849` |
| stranske/Inv-Man-Intake | emitting | missing | `stranske/Inv-Man-Intake#949` |
| stranske/learning-management-system | candidate | not-applicable | deferred until 2027-03-01 |

Pension-Data reference evidence:

- Source issue: `stranske/Pension-Data#703`
- Producer PR: `stranske/Pension-Data#704`
- Verifier follow-up: `stranske/Pension-Data#707` / `stranske/Pension-Data#708`
- Reference run: `pension-data-one-pdf-reference`
- Emit-reference-run job: `https://github.com/stranske/Pension-Data/actions/runs/29080121547/job/86320785773`
- Backplane conformance job: `https://github.com/stranske/Pension-Data/actions/runs/29080121547/job/86320867619`
- Run artifact SHA256: `e124f4cf2f8c0d6854d1bb66f1b159e0e87e7df495d54e2132381a7a36cc1c2f`
- Manifest artifact SHA256: `2ab5d767cee97ae0afc0a9cca82b9aa27c479e3582d1bf9e3da104fd92464005`
