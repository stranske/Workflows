# Agent Issue Format Guide

This document defines the canonical structure for issues that supply tasks and acceptance criteria to coding agents. Follow this format when creating issues for automated agent processing.

## Quick Reference Template

```markdown
## Why

<!-- Brief explanation of the problem or opportunity -->

## Scope

<!-- What this issue covers and its boundaries -->

## Non-Goals

<!-- What is explicitly out of scope -->

## Tasks

- [ ] First task description
- [ ] Second task description
- [ ] Third task description

## Acceptance Criteria

- [ ] First verifiable criterion
- [ ] Second verifiable criterion

## Implementation Notes

<!-- Optional: Technical details, file paths, constraints -->
```

---

## Section Details

### Required Sections

| Section | Purpose | Aliases |
|---------|---------|---------|
| **Tasks** | Work items with checkboxes | `Task List`, `Implementation` |
| **Acceptance Criteria** | Verifiable completion conditions | `Acceptance`, `Definition of Done` |

### Recommended Sections

| Section | Purpose | Aliases |
|---------|---------|---------|
| **Why** | Context and rationale | `Goals`, `Summary`, `Motivation` |
| **Scope** | What the issue covers | `Background`, `Context`, `Overview` |
| **Non-Goals** | Explicit exclusions | `Out of Scope`, `Constraints` |
| **Implementation Notes** | Technical guidance | — |

---

## Writing Good Tasks

Each task should be:
- **Specific** — Clear enough to verify completion
- **Small** — Completable in one iteration
- **Actionable** — Starts with a verb

✅ Good:
```markdown
- [ ] Add input validation for email field in UserForm component
- [ ] Write unit tests for calculateDiscount function
- [ ] Update README with new API endpoints
```

❌ Bad:
```markdown
- [ ] Fix bugs
- [ ] Improve code
- [ ] Update things
```

---

## Writing Good Acceptance Criteria

Criteria should be:
- **Verifiable** — Can be objectively checked
- **Specific** — No ambiguity about pass/fail
- **Independent** — Each criterion stands alone

✅ Good:
```markdown
- [ ] All unit tests pass
- [ ] API returns 400 status for invalid input
- [ ] Documentation includes usage examples
```

❌ Bad:
```markdown
- [ ] Code is good
- [ ] Works correctly
- [ ] Meets requirements
```

---

## Definition of Ready / Quality Bar

The tips above ("be specific") set the *average*. This section sets the *floor*:
the bar an issue must clear on the **first pass** so it does not bounce back for a
second round. An issue is **Ready** only when every item below holds. If a
candidate cannot meet it, it is not ready to file — send it back to the
generator, not to a human.

These rules are stricter than "be specific" because vague tasks and
unfalsifiable acceptance criteria are the exact failure that forces a second
pass.

### 1. Tasks must name a real, verified file / function / path

Every task must reference at least one concrete artifact — a file path, a
function or symbol name, a config key, a workflow job, or a command — **that the
author has confirmed exists in the current checkout** (or, for a create task,
the exact path that will be created and where it will be wired in). A task that
names no artifact is not actionable.

**Banned vague verbs (with no named target):** "fix bugs", "improve X",
"update things", "clean up", "refactor", "make it better", "handle errors",
"optimize", "polish", "enhance" — rejected unless paired with a named artifact
**and** an observable outcome.

If a cited file no longer matches current `main` (the gap was already fixed in
an unpulled PR), that is a defect, not a task: record `INSUFFICIENT_EVIDENCE`
and route to deeper review rather than fabricating.

| | Example |
|---|---|
| ❌ **Bad** | `- [ ] Fix the verifier so it handles the worst-case policy correctly` |
| ❌ **Bad** | `- [ ] Improve CI coverage for the langchain scripts` |
| ✅ **Good** | `- [ ] In docs/ci/WORKFLOWS.md, pair the consumer agents-81-gate-followups.yml link with the Actions name defined at line 1 of that template.` |
| ✅ **Good** | `- [ ] Run test_catalog_links_each_actions_name_in_its_own_repository_scope with the consumer title misspelled. Capture the named missing title and path, restore the title, then run the same test again.` |

Rule of thumb: a reviewer who has never seen the repo should be able to open the
named file and see exactly where the change goes.

### 2. Acceptance Criteria must include at least one named, observable test gate

At least **one** acceptance criterion MUST be a **concrete, named** failing
test, smoke test, or documented live-verification gate tied to **observable
behavior** — not a restatement of the task and not a subjective adjective.

A qualifying criterion names one of:

- a specific test path / test id (e.g.
  `tests/langchain/test_verdict_policy.py::test_select_verdict_worst_case_policy`), **or**
- a specific runnable command written in normal Acceptance Criteria prose (not
  inside a Markdown fenced code block) and its expected observable result (e.g.
  `python -m pytest -q tests/docs/test_workflow_catalog_consumer_defaults.py::test_catalog_links_each_actions_name_in_its_own_repository_scope` → one selected catalog test passes), **or**
- a documented live-verification step tied to behavior a human or agent can
  observe (e.g. "POST /api/register with a malformed email returns HTTP 400 and
  body `{"error":"invalid email"}`", captured in the PR).

**Banned acceptance criteria:** "code is good", "works correctly", "meets
requirements", "tests pass" *with no named test*, "looks clean", "is
performant". Subjective adjectives (clean / nice / good / fast / better /
intuitive / polished) are rejected — replace with a measurable check.

> **Enforcement note:** the generator pipeline now rejects an issue body whose
> Acceptance Criteria block references **no** test, smoke test, or verification
> gate at all (a conservative string check for a test path/id, a runner command
> like `pytest` / `gh workflow run` / `npm test` / `curl`, or a `smoke` /
> `verif` token). The qualifying gate must appear in normal Acceptance Criteria
> prose, not inside a Markdown fenced code block. An acceptance section of pure
> adjectives will not pass.

#### The deliberate-break pattern (recommended worked form)

To prove an acceptance criterion is *falsifiable* — that the named test would
actually catch the regression the issue is about — express at least one
criterion as a **deliberate break → named test must fail → revert** loop. This
is the single most effective guard against scaffold-only "green but tests
nothing" completions.

The three moving parts that make it Ready:

1. **The break is named and surgical** — an exact file, line range, and the
   exact mutation, not "flip a severity mapping somewhere."
2. **The failing test is named** — exact test id and the assertion it makes, so
   anyone can confirm the break actually trips *that* test.
3. **The revert is explicit** — the issue does not leave a deliberate break in
   the tree.

If the issue is not test-shaped (docs-only or a live-service change), substitute
a **documented live-verification gate**: the exact command/request, the exact
observable response, and where the evidence is captured. The bar is "observable
and falsifiable," not "must be a pytest."

### 3. Why must cite current evidence (file:line) and the specific missing behavior

The Why section must ground the issue in **current** evidence: at least one
`path:line` reference the author verified, plus an explicit statement of **what
behavior is missing or wrong**. "It would be nice to have X" is not evidence.
Distinguish **latent fragility** from a **current break**, and say which it is
(verified). Don't imply a fire when there isn't one.

### 4. Non-Goals must forbid scaffold-only / partial-completion-claimed-as-done

Non-Goals must include an explicit clause that **scaffold-only or partial
completion does not count as done**, phrased against the specific issue. This is
the clause that stops an agent from landing a green-but-empty change and
declaring victory.

✅ Good (issue-specific):

> Scaffold-only completion does NOT count. The catalog test must fail for the
> misspelled consumer title and pass after the correct title is restored.

❌ Bad (generic, unenforceable): "Don't cut corners."

Non-Goals should also fence out adjacent work the agent might wander into.

---

## Pre-submit CHECKLIST (Definition of Ready)

Run this before an issue is accepted — by the human author **or** by the
generator/agent producing the body. If any box fails, the issue is not Ready;
fix the body (do not file it).

```text
DEFINITION OF READY — run before filing / accepting an issue

Tasks
[ ] Every task names a real file / function / path / command.
[ ] Every cited path:line was verified against the CURRENT checkout
    (or is an explicit create-path with its wire-in point named). Three or more
    non-create paths that resolve nowhere in this repository are rejected;
    a path is create-only only when it is the direct object of an explicit
    file-creation phrase. "Add validation to path" is a modification and the
    cited path must already resolve. One creation phrase may govern a
    comma/conjunction-separated list of new paths until the task switches to a
    different action.
    quoted and unquoted task paths both count, while absolute and parent-relative
    paths never count as repository evidence.
[ ] Ignore paths preserved inside the formatter's archived
    `<summary>Original Issue</summary>` provenance block. Only the visible issue
    body is live work-order evidence; malformed or unclosed archives remain
    visible and fail closed.
[ ] No banned vague verb stands alone ("fix bugs", "improve X",
    "update things", "clean up", "refactor", "optimize", "polish").
[ ] Each task is atomic — one checkbox = one discrete, verifiable change.

Acceptance Criteria
[ ] At least ONE criterion names a specific test / smoke test / command
    OR a documented live-verification gate tied to observable behavior.
[ ] At least ONE criterion uses the deliberate-break -> named-test-must-fail
    -> revert pattern (or, for non-test work, an explicit observable
    live-verification gate with captured evidence).
[ ] No subjective adjectives (clean/nice/good/fast/better/intuitive/polished).
[ ] No "tests pass" without naming WHICH test.

Why
[ ] Cites at least one verified path:line of current evidence.
[ ] States the design/readiness goal AND the specific missing/wrong behavior.
[ ] Says whether this is latent fragility or a current break (verified).

Non-Goals
[ ] Explicitly forbids scaffold-only / partial completion claimed as done,
    phrased against THIS issue.
[ ] Fences out adjacent surfaces the agent should not touch.

Structure
[ ] Contains the required sections: ## Tasks and ## Acceptance Criteria.
[ ] Contains the recommended sections: ## Why, ## Scope, ## Non-Goals,
    ## Implementation Notes.
[ ] Implementation Notes give a confirmed-green local reproduction command
    where applicable.
```

---

## Worked Examples That Meet the Bar

The two examples below are the target depth: every task names a verified
`file:line`, the acceptance criteria name concrete gates, and each uses the
deliberate-break pattern (Example A as a unit test, Example B as a live smoke
request).

### Worked Example A — CI / contract-test gap (test-shaped)

This exercise uses the Workflows repository as its example. In a scratch copy,
give the consumer Gate Followups row in `docs/ci/WORKFLOWS.md` the title
`Wrong receiver title`, keeping its link. Record the failure before drafting
the issue. The unmodified catalog already passes this check.

```markdown
## Why

In the exercise copy, searching the catalog for the installed workflow’s Actions
title does not find the correct row. The source at
`templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml:1`
declares `Agents Gate Followups`. The catalog test reports that exact title and
consumer path as missing from the same line.

## Scope

Correct the consumer entry in the Workflows catalog. Its operator should be
able to find the correct wrapper by Actions title and read its purpose.

## Non-Goals

The receiver YAML and the naming convention already agree. Scaffold-only
completion, such as adding an empty test or skipping the consumer scope,
leaves the lookup broken.

## Tasks

- [ ] Locate the consumer Gate Followups row in `docs/ci/WORKFLOWS.md`.
- [ ] Restore its exact Actions title and check that the link opens the consumer
  wrapper and the purpose describes its Gate follow-up work.

## Acceptance Criteria

- [ ] Run `python -m pytest -q tests/docs/test_workflow_catalog_consumer_defaults.py::test_catalog_links_each_actions_name_in_its_own_repository_scope`.
  With the wrong title in place the named test fails and identifies
  `Agents Gate Followups` and the consumer YAML path. With the title restored
  the same test reports one pass.
- [ ] Open the corrected link from the catalog. The title at the top of the
  YAML matches the row and the target is in the consumer template tree.
```

### Worked Example B — application behavior gap (live-verification-shaped)

This shows the bar met when the deliberate-break gate targets **runtime
behavior** rather than a unit test, and the "test" is a smoke request.

```markdown
## Why

The registration endpoint accepts malformed email addresses, writing invalid
rows and breaking downstream notification sends. Verified: `src/api/register.ts:42`
calls `createUser(body)` with no email check, and `src/utils/validation.ts`
exports `isValidEmail` (line 11) that is **not imported anywhere in the API
layer** (`grep -rn isValidEmail src/api` returns no hits). The design contract
in `docs/api/registration.md:18` states "reject malformed emails with a 400."
Missing behavior: server-side rejection. This is a **current break** — a smoke
POST with `"not-an-email"` returns HTTP 201 today.

## Scope

Add server-side email validation to `POST /api/register` using the existing
`isValidEmail` util. Client-side and the email-verification flow are out of scope.

## Non-Goals

- Do NOT change the downstream email-verification flow or add new registration
  fields.
- Do NOT add a new validation library — reuse `src/utils/validation.ts`.
- Scaffold-only completion does NOT count: adding `isValidEmail` import without
  wiring it into the request path, or adding a test that does not actually
  exercise the 400 path, is a failure of this issue. The live-verification gate
  below must be demonstrated with captured request/response.

## Tasks

- [ ] In `src/api/register.ts` (before the `createUser(body)` call at line 42),
  call `isValidEmail(body.email)` from `src/utils/validation.ts:11` and return
  HTTP 400 `{"error":"invalid email"}` when it is false.
- [ ] Add a unit test `src/api/__tests__/register.test.ts` (`rejects malformed
  email`) asserting a 400 + the error body for input `"not-an-email"`.

## Acceptance Criteria

- [ ] Named test: `src/api/__tests__/register.test.ts` (`rejects malformed
  email`) passes, asserting HTTP 400 and body `{"error":"invalid email"}`.
- [ ] **Deliberate-break gate (live + test):** temporarily revert the guard in
  `src/api/register.ts` (delete the `isValidEmail` check). The named test above
  **must FAIL**, AND the smoke request `curl -i -X POST /api/register -d
  '{"email":"not-an-email"}'` must return `201` (the bug). Restore the guard;
  the test passes and the same smoke request returns `400`. Capture both
  request/response pairs in the PR.
- [ ] A valid email (`user@example.com`) still returns `201` and creates the
  user (smoke request captured in PR).

## Implementation Notes

- Reuse the existing util at `src/utils/validation.ts:11`; do not reimplement.
- Confirmed current behavior before change: `curl -i -X POST /api/register -d
  '{"email":"not-an-email"}'` → `HTTP/1.1 201 Created` (this is the break).
```

---

## Tips for LLMs Creating Issues

1. **Be specific about file paths** — Include exact paths in Implementation Notes
2. **Keep tasks atomic** — One checkbox = one discrete change
3. **Make criteria testable** — If you can't write a test for it, rephrase it
4. **Include context** — The Why section helps agents understand intent
5. **Set boundaries** — Non-Goals prevent scope creep

---

## Using the GitHub Issue Form

This repository includes an issue template at `.github/ISSUE_TEMPLATE/agent_task.yml` that enforces this structure. When creating issues through GitHub's UI, use the "Agent Task" template for proper formatting.

For programmatic issue creation, follow this format directly in the issue body.
