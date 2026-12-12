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
- Verifier follow-up: `stranske/Pension-Data#1110` / `stranske/Pension-Data#1111`
- Reference run: `pension-data-one-pdf-reference`
- Emit-reference-run job: `https://github.com/stranske/Pension-Data/actions/runs/48988735958/job/150678141911`
- Backplane conformance job: `https://github.com/stranske/Pension-Data/actions/runs/48988735958/job/150678438630`
- Run artifact SHA256: `017ef4a765478534a8b2b56512edbb540624decf81047f047d8ec9584f035285`
- Manifest artifact SHA256: `0e9b1ecfe8aaad08e0602e69060efbba4b1c27f0419f8d0138ae56bd8c4fef2e`
