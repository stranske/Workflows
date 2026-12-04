# Render store v1

`render-store/v1` is the store that `stranske/Manager-Mosaic`'s importer writes
and `stranske/Deliverable-Render` reads. Validate against
[render-store-v1.schema.json](schemas/render-store-v1.schema.json) with a
Draft 2020-12 validator whose registry also holds
[evidence-object-v1.schema.json](schemas/evidence-object-v1.schema.json), or run:

```bash
python scripts/validate_run_contract.py --render-store path/to/render-store.json
```

Unknown additive fields are allowed for v1 extensions.

## Required top-level fields

| Field | Requirement |
| --- | --- |
| `schema_version` | Must be the literal `render-store/v1`. |
| `fund` | Object describing the fund the store covers. |
| `periods` | Array of periods; each has a non-empty `id`. |
| `entries` | Array of entries; each has a non-empty `id` and optional `mentions[]`. |
| `themes` | Array of themes; each has a non-empty `id` and optional `periods[]` of period ids. |
| `documents` | Array of documents; each has a non-empty `stable_id` or `name`. |
| `gaps` | Array of gap objects (possibly empty). |

A store without `schema_version` is not a `render-store/v1` store. The reader
treats it with an older rule (a native pointer's `fact_ref` must equal its store
location), which refuses the importer's store because its `fact_ref` values are
the producers' `var:` ids.

## Mentions

Each `entries[].mentions[]` item requires a non-empty `q`, the id of the period it
belongs to. `entry_id`, `text` and `src` (a pointer, below) are optional. Four
further fields are optional:

| Field | Requirement |
| --- | --- |
| `value` | Number. A rate is a ratio, so `0.0175` means 1.75%. |
| `unit` | Non-empty string, for example `ratio_per_year`, where `0.0175` means 1.75% a year. |
| `producer` | Non-empty string naming the producing repository, for example `stranske/Doc-Lineage`. |
| `step` | Integer from `0`, ordering the steps of one stated value (for example a rate that changes after the Commitment Period). |

## Pointers

A mention's `src`, and an entry's `pub.src`, is one of two pointer shapes:

- **Native pointer.** An object whose `schema_version` is `evidence-object/v1` is
  a full [`evidence-object/v1`](schemas/evidence-object-v1.schema.json) object.
  Its `locator.page` is zero-based, and its `fact_ref` is the producer's
  `variable_id` (a `var:` id), not the pointer's location in the store.
- **Legacy pointer.** Any other pointer needs `source_id` or `stable_id`, a
  `method`, and an `excerpt` or `quote` key. Its `page` (and `locator.page`) is
  one-based.

## Document paths

`document-paths.json` lives beside the store. It maps each document `source_id`
to a path relative to the folder that holds `document-paths.json`, for example
`source/<source_id>.pdf`. A path is never absolute (`/`, `\`, or a drive letter
such as `C:`) and never contains a `..` segment. The schema checks this shape as
`#/$defs/DocumentPaths`. The reader resolves each value against its
`--document-root` and refuses one that leaves that root.

## Reader checks beyond the schema

Deliverable-Render also checks rules that JSON Schema cannot express. These are
the reader's checks; `validate_run_contract.py` does not perform them:

- ids are unique;
- every mention's `q` and every theme period names a `periods[].id`;
- every pointer's `source_id` names a document;
- at least one entry is renderable;
- no currency remnant survives in rendered text.
