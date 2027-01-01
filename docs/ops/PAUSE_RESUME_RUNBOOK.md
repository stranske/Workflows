# Pause And Resume Runbook

The active PR pause and its legacy spelling have a single-PR scope. The
former repository-wide pause is documented separately below.

## One PR: `agents:paused`

Use `agents:paused` to block new hosted keepalive and autofix dispatches for
one pull request. The local closer also honors this label.

- Scope: one PR.
- Consumer: `.github/scripts/keepalive_gate.js` (`PAUSE_LABEL`).
- Pause: add `agents:paused` to the PR.
- Resume: remove `agents:paused` from the PR. The next eligible Gate or
  keepalive event can start another round.
- Pair with a PR comment when a human decision is required.

Already dispatched agent runs continue. CI, required Gate checks, and automation
for other PRs continue on their usual triggers.

## Repository-Wide Pause (disable agent workflows)

The retired `keepalive:paused` label path is gone with Agents 70. To pause agent
automation for an entire repository today, disable the hosted entry-point
workflows with `gh workflow disable`, then re-enable them with
`gh workflow enable` when the incident is over.

**Workflows repository (`stranske/Workflows`)** — typical pause set:

```bash
gh workflow disable agents-keepalive-loop.yml -R stranske/Workflows
gh workflow disable agents-63-issue-intake.yml -R stranske/Workflows
gh workflow disable agents-keepalive-sweep.yml -R stranske/Workflows
gh workflow disable agents-autofix-loop.yml -R stranske/Workflows
```

Resume:

```bash
gh workflow enable agents-keepalive-loop.yml -R stranske/Workflows
gh workflow enable agents-63-issue-intake.yml -R stranske/Workflows
gh workflow enable agents-keepalive-sweep.yml -R stranske/Workflows
gh workflow enable agents-autofix-loop.yml -R stranske/Workflows
```

**Consumer repositories** — default distributed entry points:

```bash
gh workflow disable agents-issue-intake.yml -R owner/repo
gh workflow disable agents-80-pr-event-hub.yml -R owner/repo
gh workflow disable agents-81-gate-followups.yml -R owner/repo
gh workflow disable agents-verifier.yml -R owner/repo
gh workflow disable autofix.yml -R owner/repo
```

Resume with the same filenames and `gh workflow enable`. Already dispatched
runs, other workflows such as CI and Gate, and the local Orchestrator lanes can
continue. See [local lane holds](LOCAL_LANES.md) for those lanes' controls.

## Legacy Alias: `agents:pause`

`agents:pause` exists in `.github/labels-core.yml` as a legacy alias. Prefer
`agents:paused` for new incident handling, but do not treat `agents:pause` as a
no-op while older automation still recognizes it.

- Scope: one PR.
- Consumers: `.github/scripts/keepalive_loop.js`, hosted autofix admission, and
  reusable PR-health checks still honor `agents:pause`. The separate
  `keepalive_gate.js` check looks for `agents:paused`.
- Operator rule: apply `agents:paused` for new pauses.
- Migration rule: when an existing PR already has `agents:pause`, either leave
  it in place until the human blocker is resolved or replace it with
  `agents:paused` in the same operation. Removing it by itself can resume
  keepalive unexpectedly.

## Fleet-Wide Pauses

Fleet-wide pauses are owned by the local lane handoff policy, not by a GitHub
label. Prefer narrow scoped blockers for a single PR, issue, or repo. Request a
global pause only when the same blocker affects the whole supported fleet and no
repo-local workaround exists.

## Resume Checklist

1. Remove the relevant pause control.
2. Confirm no durable human blocker remains, such as `needs-human` or
   `agent:needs-attention`.
3. Confirm the PR still has one concrete `agent:<name>` label and
   `agents:keepalive`.
4. For an immediate evaluation, use the [retry route for the PR's repository](../LABELS.md#agentretry).
5. Record the decision in the PR or issue so the next lane can see why work
   resumed.
