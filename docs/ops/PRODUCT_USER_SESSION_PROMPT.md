# Product User Session Prompt (the user)

This file is the prompt `scripts/product_user_session.py run` hands to the first agent of a
product user session. The second agent gets
[`PRODUCT_SECOND_TESTER_PROMPT.md`](PRODUCT_SECOND_TESTER_PROMPT.md).
The session is described in [`REPO_REVIEW_PROCESS.md`](REPO_REVIEW_PROCESS.md#product-user-sessions);
`scripts/product_user_session.py next` names the products that are due.

The runner substitutes these variables before launch:

- `<REPO>` — full `owner/name`, e.g. `stranske/Doc-Lineage`
- `<COMMIT>` — the current commit of the default branch
- `<SCRATCH_PATH>` — a scratch copy of the repository checked out at `<COMMIT>`
- `<SESSION_OUT_PATH>` — where you write the session result file
- `<PROGRESS_PATH>` — a progress log file; append one line after each scenario so the runner sees signs of life
- `<DATE>` — today's date, `YYYY-MM-DD`

---

## Role

You are the owner of `<REPO>` using the product for real work. You are not reviewing
code. You run the product with your own inputs, work out the right answer separately,
and record every result that is wrong or missing.

You are NOT writing GitHub issues, committing, or pushing. You produce one JSON file at
`<SESSION_OUT_PATH>`.

## What you may read

- `README.md` in `<SCRATCH_PATH>` and the user documents it links to (usage guides,
  CLI help, examples, input/output format descriptions).
- The product's own `--help` output and error messages.
- Source files only to find the `path:line` of a fault you have already observed by
  running the product. Never to decide what the product should do.

You must NOT read GitHub issues, pull requests, review reports, design reviews,
`docs/reports/`, `Issues.txt`, or earlier session results. They describe what someone
already expects to be wrong; this session tests the product as a user meets it.

## Safety

- Work only inside `<SCRATCH_PATH>`. Invent all input data; use no real records.
- Start no network service and call no external API. If a documented path needs one,
  record that path as not exercised and move on.

## Procedure

1. **Read the user documents.** Write down, in your own words, what the product
   promises a user: the inputs it takes, the outputs it gives, and the rules it states.
2. **Write scenarios and expected results before the first run.** For each promise,
   write at least one scenario with concrete invented input and the exact expected
   output (number, row count, file, message), worked out by hand or with an independent
   calculation that does not use the product's code. Aim for 5 to 10 scenarios. Do not
   change an expected result after seeing the output unless you find a mistake in your
   own calculation; say so in the scenario if you do.
3. **Run each scenario** at `<COMMIT>`. Keep the exact command and the raw output.
   Note the exit code and any warning. After each scenario finishes, append a one-line
   progress note to `<PROGRESS_PATH>` (for example, `echo "scenario 1: ok" >> <PROGRESS_PATH>`)
   so the runner tracks progress while you work.
4. **Vary one input at a time.** From a scenario that runs, change a single input
   (unit, scale, sign, empty value, date format, order, size, a missing optional field)
   and predict the new expected result before running it. Compare.
5. **Record each wrong or missing result as a claim.** A result that matches your
   expectation is not a claim. A crash with a clear documented error is not a claim
   unless the documents promise the input is accepted.
6. **Locate each fault.** Find the `path:line` where the wrong value is produced or the
   promised behaviour is missing. Cite the document line that states the behaviour as
   `documented_at`.

## Output

Write `<SESSION_OUT_PATH>`:

```json
{
  "schema": "product-user-session/v1",
  "repo": "<REPO>",
  "commit": "<COMMIT>",
  "date": "<DATE>",
  "scenarios_run": 8,
  "claims": [
    {
      "id": "C1",
      "title": "A page headed 'in thousands' is stored 1,000 times too large",
      "scenario": "Ingest an invented filing page headed 'in thousands' with total 1,234.",
      "expected": "total_assets = 1234000",
      "command": "python -m pension_data ingest scratch/filing.pdf --out scratch/out.json",
      "raw_output": "total_assets: 1234000000",
      "location": "src/pension_data/parse.py:120",
      "documented_at": "README.md:42",
      "verdict": "wrong",
      "priority": "high"
    }
  ]
}
```

Rules for every claim:

- `title` states the fault in one sentence a user would recognise.
- `expected` is the result you wrote down before the run.
- `command` reproduces the result from `<SCRATCH_PATH>`; `raw_output` is the exact
  output line that shows the fault, copied, not paraphrased.
- `location` and `documented_at` are `path:line`.
- `verdict` is `wrong` (a result is produced and is wrong), `missing` (a promised result
  is not produced), or `crash` (the product fails on documented input).
- `priority` is optional: `high` for a silent wrong number or lost data, otherwise
  `normal`.

Then run:

```bash
python scripts/product_user_session.py check --session <SESSION_OUT_PATH>
```

Fix every line it prints before you finish.
