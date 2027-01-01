#!/usr/bin/env bash
# Merge the base branch without committing so a conflict-resolution round sees the conflicts.
# Shared by every reusable-*-run.yml "Surface merge conflicts" step (stranske/Workflows#6144);
# run from the target checkout root. Reads WORKFLOW_BASE_REF, PR_NUMBER, GH_TOKEN, GITHUB_REPOSITORY.
set -euo pipefail
git config user.name "github-actions[bot]"
git config user.email "github-actions[bot]@users.noreply.github.com"

base_branch="${GITHUB_BASE_REF:-}"
if [ -z "$base_branch" ] && [ -n "${WORKFLOW_BASE_REF:-}" ]; then
  base_branch="$WORKFLOW_BASE_REF"
fi
# A workflow_dispatch round has no GITHUB_BASE_REF, keepalive callers other than
# Codex pass no base_ref, and actions/checkout creates no origin/HEAD. A target PR's
# own base is the only right answer for it: stop rather than merge another branch.
# Without a target PR, use the remote's default branch.
if [ -z "$base_branch" ] && [ -n "${PR_NUMBER:-}" ]; then
  base_branch="$(gh pr view "$PR_NUMBER" --repo "$GITHUB_REPOSITORY" \
    --json baseRefName --jq '.baseRefName' 2>/dev/null || true)"
  if [ -z "$base_branch" ]; then
    echo "Error: could not read the base branch of PR #${PR_NUMBER}." >&2
    exit 1
  fi
fi
if [ -z "$base_branch" ]; then
  base_branch="$({
    git ls-remote --symref origin HEAD 2>/dev/null |
      sed -n 's@^ref: refs/heads/\(.*\)[[:space:]]HEAD$@\1@p'
  } || true)"
fi
if [ -z "$base_branch" ]; then
  base_branch="$({
    git symbolic-ref refs/remotes/origin/HEAD 2>/dev/null |
      sed 's@^refs/remotes/origin/@@'
  } || true)"
fi
if [ -z "$base_branch" ]; then
  echo "Error: could not determine base branch automatically." >&2
  exit 1
fi

echo "Using base branch '$base_branch' to surface merge conflicts."
git fetch origin "$base_branch"
merge_exit=0
git merge --no-commit --no-ff "origin/$base_branch" || merge_exit=$?
if [ $merge_exit -ne 0 ]; then
  echo "Merge conflicts detected (expected for conflict resolution)"
  git status
else
  echo "No merge conflicts - merge succeeded automatically"
fi
