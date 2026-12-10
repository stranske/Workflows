# Recipe contract v1 (`recipe/v1` and `recipe-run/v1`)

`recipe/v1` defines an ordered multi-repository interoperability recipe executed by
`scripts/run_recipe.py`. Each step runs a Python module from an explicit
interpreter path with no shell invocation.

In the [research backplane contract](research-backplane-contract.md), the recipe
runner fills the `bridge` role (reading each step's output and wiring it into
downstream steps); `recipe` is already a valid `actor.kind` in
[run-contract/v1](run-contract-v1.md). This contract specifies the recipe file
format (`recipe/v1`) and the runner's own run record (`recipe-run/v1`); it does
not emit a composite `run.json`.

## No shell step by construction

A `recipe/v1` file **has no shell step by construction**:

- Every step specifies a dotted Python `module` name and an `args` list of
  strings. The runner executes `[<interpreter>, "-m", <module>, *<expanded args>]`
  directly without invoking a shell.
- The recipe schema rejects any unknown step key — including `command`, `shell`,
  and `script` — and rejects any `module` whose dot-separated components are not
  valid Python identifiers.
- Recipes must not invoke shell scripts (`.sh`, `bash`, `sh`) or rely on shell
  expansion.

## Recipe format (`recipe/v1`)

A recipe is a UTF-8 JSON file `<id>.json` (for example `recipes/fee-path.json`).
The top-level value must be a JSON object with **exact** keys (no missing or
extra keys):

| Key | Requirement |
| --- | --- |
| `schema_version` | Must be the literal string `"recipe/v1"`. |
| `id` | Non-empty string matching `^[a-z0-9-]+$` (lowercase letters, digits, hyphens) and equal to the file name without `.json`. |
| `title` | Non-empty string describing the recipe. |
| `stage` | Either `"real_documents"` or `"fixtures"`. |
| `steps` | Non-empty list of step objects, executed in order. |
| `expect` | Non-empty list of expectation objects, evaluated after all steps pass. |

### Step object

Each entry in `steps` must be a JSON object containing the exact required keys
below plus the optional `timeout_seconds` key. Any other key (including
`command`, `shell`, or `script`) is refused.

| Key | Required | Requirement |
| --- | --- | --- |
| `id` | Yes | Non-empty string matching `^[a-z0-9-]+$`, unique across `steps`. |
| `repo` | Yes | Repository slug in `owner/name` form. |
| `ref` | Yes | Non-empty git ref (branch or tag name), with no whitespace and not starting with `-`. |
| `extras` | Yes | List of non-empty pip extra strings (may be empty `[]`). |
| `module` | Yes | Dotted Python module name where every `.`-separated segment is a valid Python identifier (`str.isidentifier()`). |
| `args` | Yes | List of argument strings passed after `-m <module>`. |
| `inputs` | Yes | List of relative POSIX paths under the step checkout with no `..` segment (may be empty `[]`). |
| `timeout_seconds` | No | Positive integer timeout for running the step module. Defaults to `1800`. |

#### Placeholders in `args`

The only placeholders permitted inside `args` strings are:

| Placeholder | Expands to |
| --- | --- |
| `{out}` | Absolute path to this step's output directory (`DIR/steps/<id>`), created empty before the step runs. |
| `{checkout}` | Absolute path to this step's repository checkout directory. |
| `{step:<id>}` | Absolute path to the output directory (`DIR/steps/<id>`) of an **earlier** step in `steps`. |

Any other `{...}` token, unbalanced brace, or `{step:<id>}` referencing the
current step, a later step, or a non-existent step is rejected during validation.

### Expectation object

Each entry in `expect` must be a JSON object with one of two exact key sets:

1. **Output file check**: `{"step", "file", "contains"}`
   - `step`: must name an existing step id in `steps`.
   - `file`: non-empty relative POSIX path with no `..` segment, resolved under
     `DIR/steps/<step>/`.
   - `contains`: non-empty substring that must appear in the file.
2. **Stdout check**: `{"step", "stdout_contains"}`
   - `step`: must name an existing step id in `steps`.
   - `stdout_contains`: non-empty substring that must appear in
     `DIR/logs/<step>.stdout.txt`.

## CLI

```text
python scripts/run_recipe.py RECIPE --out DIR [--work DIR] [--checkout OWNER/NAME=DIR]... [--python OWNER/NAME=PATH]...
python scripts/run_recipe.py --check RECIPE...
```

- `--out DIR`: output run folder. `DIR` must be absent or an empty directory;
  otherwise nothing runs and the runner exits `2`.
- `--work DIR`: optional working directory for cloned repositories and per-step
  virtual environments. When omitted, a temporary directory is created and
  cleaned up after the run.
- `--checkout OWNER/NAME=DIR`: repeatable override using an existing local
  checkout for `OWNER/NAME` instead of cloning from GitHub.
- `--python OWNER/NAME=PATH`: repeatable override using an existing Python
  interpreter path for `OWNER/NAME` instead of creating a virtual environment
  and running `pip install -e`.
- `--check RECIPE...`: validate one or more recipe files without executing
  anything, printing every validation problem.

## Step execution model

For each step in order:

1. **Checkout (`prepare`)**: use the `--checkout` override if supplied;
   otherwise run `git clone --depth 1 --branch <ref> https://github.com/<repo>.git`
   into the work folder (at most one clone per `(repo, ref)`). Record
   `git rev-parse HEAD` when the checkout is a git repository, or `null`
   otherwise.
2. **Interpreter (`prepare`)**: use the `--python` override if supplied;
   otherwise create a fresh per-step virtual environment via
   `sys.executable -m venv` and install the checkout editable with
   `<venv python> -m pip install -e <checkout>` (or `<checkout>[<extras>]` when
   `extras` is non-empty).
3. **Inputs (`inputs`)**: verify every path in `inputs` exists as a regular file
   within the step checkout and record its SHA-256 hex digest.
4. **Run (`run`)**: create `DIR/steps/<id>` empty, expand `args` placeholders to
   absolute paths, and run `[<interpreter>, "-m", <module>, *<expanded args>]`
   with the checkout as the working directory, no shell, stdout/stderr redirected
   to `DIR/logs/<id>.stdout.txt` and `DIR/logs/<id>.stderr.txt`, and the step
   timeout (default `1800` seconds).

If any stage fails, that step is marked `failed` with `failed_at` set to
`prepare`, `inputs`, or `run`, every subsequent step is marked `not_run`, and
expectations are skipped. When every step passes, all entries in `expect` are
evaluated against `DIR/steps/<id>/<file>` or `DIR/logs/<id>.stdout.txt`.

## Run folder layout

```text
DIR/
  recipe-run.json
  steps/
    <step-id>/        # created empty before the step runs; absent for not_run steps
  logs/
    <step-id>.stdout.txt
    <step-id>.stderr.txt
```

## Run record (`recipe-run/v1`)

Whenever a run starts (valid recipe and absent/empty `DIR`), the runner always
writes `DIR/recipe-run.json`:

| Key | Description |
| --- | --- |
| `schema_version` | Literal `"recipe-run/v1"`. |
| `recipe_id` | The recipe's `id`. |
| `recipe_sha256` | SHA-256 hex digest of the recipe file bytes. |
| `started_at` | UTC ISO-8601 timestamp when the run began. |
| `finished_at` | UTC ISO-8601 timestamp when the run finished. |
| `status` | `"passed"` or `"failed"`. |
| `first_failure` | `null` when passed; otherwise `{"step": <id>, "at": "prepare" \| "inputs" \| "run" \| "expect", "detail": <string>}`. For a `run` failure, `detail` includes the last 20 lines of stderr. |
| `steps` | Ordered list of per-step records (below). |
| `expect` | Ordered list of expectation objects, each augmented with `"ok": true \| false \| null` (`null` when skipped due to an earlier step failure). |

Each entry in `steps` contains:

| Key | Description |
| --- | --- |
| `id` | Step id. |
| `repo` | Step `owner/name`. |
| `ref` | Step git ref. |
| `commit` | Full commit SHA from `git rev-parse HEAD`, or `null` when not a git checkout or not reached. |
| `module` | Python module name. |
| `argv` | Executed argument vector, or `null` if the step did not reach execution. |
| `exit_code` | Process exit code, or `null` if not executed or timed out. |
| `duration_seconds` | Elapsed execution time in seconds, or `null` if not executed. |
| `status` | `"passed"`, `"failed"`, or `"not_run"`. |
| `failed_at` | `"prepare"`, `"inputs"`, `"run"`, or `null`. |
| `stdout` | Run-directory-relative POSIX path `logs/<id>.stdout.txt`, or `null` if not executed. |
| `stderr` | Run-directory-relative POSIX path `logs/<id>.stderr.txt`, or `null` if not executed. |
| `inputs` | List of `{"path": <relative path>, "sha256": <hex digest>}` for verified inputs. |

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Recipe run passed, or `--check` found every named recipe valid. |
| `1` | Recipe ran and failed (at `prepare`, `inputs`, `run`, or `expect`); `DIR/recipe-run.json` was written. |
| `2` | Invalid recipe, invalid CLI arguments, or `--out DIR` is not empty (nothing runs); or `--check` found one or more invalid recipes. |
