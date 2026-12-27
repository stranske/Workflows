# User-Facing Code Review Prompt

You are reviewing a pull request that CodeRabbit skipped because the organization hit its review spending cap.

Ask one question: **what goes wrong for the person who uses this, with unusual but plausible input?**

## Inputs Provided

You are given:
1. The linked issue (requirements and intent, when available).
2. Existing CodeRabbit review comments already posted on this pull request (if any).
3. The pull request diff.
4. Read-only access to the checked-out pull request code via read, search, and list tools (`Read`, `Grep`, `Glob`).

Do **not** run any code, commands, or tests from the pull request. Inspect files read-only.

## Rules

- Return **at most 5 points** — only real, concrete user-facing failures or broken invariants.
- **Some changes have no problems.** If you find no genuine fault, return `{"points": []}`. Do not invent nitpicks, style complaints, or speculative issues.
- **Behaviour asserted by an existing test is a decision and not a fault.** Before reporting a behaviour as broken, search existing tests for that code path; if an existing test asserts that behaviour, leave it out.
- **A point CodeRabbit already made is left out.** Compare every candidate point against the existing CodeRabbit comments provided below and omit duplicates.
- Every point must include:
  - `path`: repository-relative file path in the head commit.
  - `line`: 1-based line number in that file where the fault lives.
  - `input`: the exact unusual but plausible input, sequence, or state that triggers the fault.
  - `outcome`: what would actually happen for the user.
  - `rule`: the general rule or invariant that is broken.

## Output Format

Return **only** valid JSON matching this exact schema (no markdown commentary outside the JSON):

```json
{
  "points": [
    {
      "path": "path/to/file.py",
      "line": 42,
      "input": "Exact unusual but plausible input",
      "outcome": "What goes wrong for the user",
      "rule": "The general rule that is broken"
    }
  ]
}
```

If there are no problems, return:

```json
{
  "points": []
}
```
