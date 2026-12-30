#!/usr/bin/env bash
# Preserve unpushed agent work when target PR publication is blocked (#6555).
# Shared by hosted agent runners; run from the target checkout root.
set -euo pipefail

: "${START_SHA:?START_SHA is required}"
: "${RECOVERY_ARTIFACT:?RECOVERY_ARTIFACT is required}"
dir_name="${BLOCKED_DELIVERY_DIR:-blocked-delivery}"
out="${RUNNER_TEMP:-/tmp}/${dir_name}"
rm -rf "$out"
mkdir -p "$out"
commits=$(git rev-list --count "${START_SHA}..HEAD")
if [ "$commits" -gt 0 ]; then
  git bundle create "$out/commits.bundle" HEAD "^${START_SHA}"
fi
git diff --binary --cached > "$out/staged.patch"
git diff --binary > "$out/unstaged.patch"
git ls-files -z --others --exclude-standard > "$out/untracked.list"
untracked=$(tr -cd '\0' < "$out/untracked.list" | wc -c | tr -d '[:space:]')
if [ "$untracked" -gt 0 ]; then
  tar --null -czf "$out/untracked.tar.gz" -T "$out/untracked.list"
fi
{
  echo "artifact=${RECOVERY_ARTIFACT}"
  echo "start_sha=${START_SHA}"
  echo "head_sha=$(git rev-parse HEAD)"
  echo "unpushed_commits=${commits}"
  echo "untracked_files=${untracked}"
} > "$out/receipt.txt"
cat "$out/receipt.txt"
echo "artifact=${RECOVERY_ARTIFACT}" >> "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  {
    echo "### Blocked delivery preserved"
    echo ""
    echo '```'
    cat "$out/receipt.txt"
    echo '```'
  } >> "$GITHUB_STEP_SUMMARY"
fi