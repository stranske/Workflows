#!/usr/bin/env python3
"""Push a hosted agent's commits without losing them to a workflow-permission refusal.

GitHub refuses a push from a GitHub App that creates or updates a file under
``.github/workflows/`` unless the App holds the ``workflows`` permission. The hosted runners
used to retry that push three times and exit 1, which dropped every file in the commit, not only
the refused ones (stranske/Workflows#6138). This script pushes once; on that refusal it does not
retry the rejected push. It saves the refused changes to a patch, restores those files to the
branch version, and pushes the remaining changes instead.

Subcommands:

``push``
    Push ``HEAD`` to the branch, retrying ordinary failures after a fetch/rebase. Used by the
    Claude, Cursor, Gemini and Muse runners.
``split``
    Given the log of a push that already failed, strip the refused workflow files when the log is
    a workflow-permission refusal. Used by the Codex runner, whose pinned publisher performs the
    push itself. Exit 0: remaining changes committed, push again. Exit 3: refused and nothing
    else remains. Exit 2: the log is not a workflow-permission refusal.
``comment``
    Create or edit the one pull request comment that carries the refused patch.

Outputs (appended to ``$GITHUB_OUTPUT`` when set): ``push-outcome`` (``pushed`` or
``workflow_file_refused``), ``refused-files`` (comma-separated), ``refused-patch`` and
``commit-sha``.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

WORKFLOW_DIR = ".github/workflows/"
PATCH_NAME = "refused-workflow-files.patch"
COMMENT_MARKER = "<!-- refused-workflow-files:v1 -->"
WORKFLOW_FILE_REFUSED = "workflow_file_refused"
# GitHub's wording: "refusing to allow a GitHub App to create or update workflow
# `.github/workflows/x.yml` without `workflows` permission". OAuth Apps and tokens get the same
# sentence with a different subject; all of them are the same permission refusal.
REFUSAL_RE = re.compile(
    r"refusing to allow an? [^\n]*?to create or update workflow[^\n]*?without [`']?workflows?[`']? "
    r"(?:permission|scope)",
    re.IGNORECASE,
)
# A PR comment is capped at 65,536 characters; leave room for the surrounding text.
COMMENT_PATCH_LIMIT = 60_000

SPLIT_REMAINING = 0
SPLIT_NOT_REFUSAL = 2
SPLIT_NOTHING_LEFT = 3


class PushError(RuntimeError):
    """A git step needed to publish the agent's work failed."""


@dataclasses.dataclass
class Split:
    files: list[str]
    patch_path: Path
    remaining: bool


def is_workflow_refusal(log: str) -> bool:
    return bool(REFUSAL_RE.search(log or ""))


def _git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
    if check and proc.returncode != 0:
        raise PushError(f"git {args[0]} failed: {proc.stderr.strip()}")
    return proc


def _write_outputs(**values: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        for key, value in values.items():
            handle.write(f"{key.replace('_', '-')}={value}\n")


def push_once(remote: str, branch: str) -> tuple[bool, str]:
    """Push HEAD once; echo git's output so the job log keeps it."""
    proc = _git("push", remote, f"HEAD:refs/heads/{branch}", check=False)
    log = f"{proc.stdout}{proc.stderr}"
    if log:
        sys.stderr.write(log if log.endswith("\n") else f"{log}\n")
    return proc.returncode == 0, log


def fetch_remote_tip(remote: str, branch: str) -> str | None:
    if _git("fetch", remote, branch, check=False).returncode != 0:
        return None
    proc = _git("rev-parse", "--verify", "FETCH_HEAD", check=False)
    return proc.stdout.strip() if proc.returncode == 0 else None


def sync_onto_remote(remote: str, branch: str) -> None:
    """Rebase onto the advanced branch, falling back to a merge, as the runners always did."""
    if fetch_remote_tip(remote, branch) is None:
        return
    if _git("rebase", "FETCH_HEAD", check=False).returncode == 0:
        return
    print("::warning::Rebase failed on retry; attempting merge.", file=sys.stderr)
    _git("rebase", "--abort", check=False)
    _git("pull", "--no-rebase", remote, branch, "--allow-unrelated-histories", check=False)


def _exists_at(rev: str, path: str) -> bool:
    return _git("cat-file", "-e", f"{rev}:{path}", check=False).returncode == 0


def split_refused(remote: str, branch: str, patch_path: Path) -> Split:
    """Move the agent's workflow-file changes into a patch and re-commit everything else."""
    tip = fetch_remote_tip(remote, branch)
    if tip is None:
        raise PushError(f"cannot read {branch} on the remote to separate the refused files")
    base = _git("merge-base", "HEAD", tip).stdout.strip()
    files = [
        line
        for line in _git(
            "diff", "--name-only", "--no-renames", base, "HEAD", "--", WORKFLOW_DIR
        ).stdout.splitlines()
        if line
    ]
    if not files:
        # The agent edited a workflow file and later reverted it. GitHub still refuses the
        # intermediate commit, so squash the history; nothing is refused and no patch is written.
        touched = _git("log", "--format=%H", f"{base}..HEAD", "--", WORKFLOW_DIR).stdout.strip()
        if not touched:
            raise PushError(
                "push was refused for a workflow file, but no unpushed commit touches one"
            )
    else:
        patch = _git("diff", "--binary", "--no-renames", base, "HEAD", "--", WORKFLOW_DIR).stdout
        patch_path.parent.mkdir(parents=True, exist_ok=True)
        patch_path.write_text(patch, encoding="utf-8")
    message = _git("log", "-1", "--format=%B", "HEAD").stdout.strip() or "Agent update"

    # One new commit replaces the agent's commits: GitHub checks every pushed commit, so a later
    # commit that only reverts the workflow files would still be refused.
    _git("reset", "--soft", base)
    for path in files:
        if _exists_at(base, path):
            _git("checkout", base, "--", path)
        else:
            _git("rm", "-q", "-f", "--cached", "--ignore-unmatch", "--", path)
            Path(path).unlink(missing_ok=True)
    remaining = _git("diff", "--cached", "--quiet", check=False).returncode != 0
    if remaining:
        listed = "\n".join(f"- {path}" for path in files)
        _git(
            "commit",
            "-m",
            message,
            "-m",
            f"Workflow file changes refused by GitHub were left out (see {PATCH_NAME}):\n{listed}",
        )
    if not files:
        print(
            "::notice::Squashed unpushed commits whose workflow-file edits were later reverted; "
            "no workflow change is refused.",
            file=sys.stderr,
        )
        return Split(files=files, patch_path=patch_path, remaining=remaining)
    _write_outputs(
        push_outcome=WORKFLOW_FILE_REFUSED,
        refused_files=",".join(files),
        refused_patch=str(patch_path),
    )
    print(
        f"::warning::GitHub refused {len(files)} workflow file(s) without the workflows "
        f"permission: {', '.join(files)}. Saved them to {patch_path}; a local agent must apply "
        "the patch.",
        file=sys.stderr,
    )
    return Split(files=files, patch_path=patch_path, remaining=remaining)


def push_agent_changes(
    remote: str,
    branch: str,
    patch_path: Path,
    *,
    attempts: int = 3,
    sleep_seconds: float = 5.0,
) -> int:
    """Publish HEAD; a workflow-permission refusal is never retried as the same push."""
    split: Split | None = None
    failures = 0
    while True:
        ok, log = push_once(remote, branch)
        if ok:
            sha = _git("rev-parse", "HEAD").stdout.strip()
            _write_outputs(
                commit_sha=sha,
                push_outcome=WORKFLOW_FILE_REFUSED if split and split.files else "pushed",
            )
            print(f"::notice::Push succeeded (SHA: {sha})", file=sys.stderr)
            return 0
        if is_workflow_refusal(log):
            if split is not None:
                print("::error::Push still refused after removing workflow files.", file=sys.stderr)
                return 1
            try:
                split = split_refused(remote, branch, patch_path)
            except PushError as exc:
                print(f"::error::{exc}", file=sys.stderr)
                return 1
            if not split.remaining:
                _write_outputs(commit_sha="", changes_made="false")
                print("::notice::Only refused workflow files changed; nothing else to push.")
                return 0
            continue
        failures += 1
        print(f"::warning::Push failed (attempt {failures}/{attempts})", file=sys.stderr)
        if failures >= attempts:
            print(f"::error::Failed to push after {attempts} attempts.", file=sys.stderr)
            return 1
        time.sleep(failures * sleep_seconds)
        sync_onto_remote(remote, branch)


def _fence(text: str) -> str:
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def build_comment(
    files: list[str], patch: str, *, run_url: str, head_sha: str, artifact: str
) -> str:
    truncated = len(patch) > COMMENT_PATCH_LIMIT
    shown = patch[:COMMENT_PATCH_LIMIT]
    fence = _fence(shown)
    listed = "\n".join(f"- `{path}`" for path in files)
    note = (
        f"\n\n_The patch is truncated here; download the full file from the run artifact `{artifact}`._"
        if truncated
        else ""
    )
    return (
        f"{COMMENT_MARKER}\n"
        "### Workflow file changes refused by GitHub\n\n"
        "The hosted agent changed files under `.github/workflows/`. GitHub refuses those from the "
        "GitHub App without the `workflows` permission, so the other changes were pushed and "
        "these were not:\n\n"
        f"{listed}\n\n"
        f"**A local agent must apply this patch** (`git apply {PATCH_NAME}`). It is also saved "
        f"as the run artifact `{artifact}`.\n\n"
        f"<details>\n<summary>{PATCH_NAME}</summary>\n\n"
        f"{fence}diff\n{shown}{'' if shown.endswith(chr(10)) else chr(10)}{fence}\n"
        f"</details>{note}\n\n"
        f"_Latest refused round: head `{head_sha or 'unknown'}`, [run]({run_url}). "
        "This comment is edited in later rounds._\n"
    )


def _gh(*args: str, stdin: str | None = None) -> str:
    proc = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise PushError(f"gh {' '.join(args[:2])} failed: {proc.stderr.strip()}")
    return proc.stdout


def upsert_comment(repo: str, pr_number: str, body: str) -> str:
    """Edit the existing refused-files comment, or create it once."""
    listing = _gh(
        "api",
        "--paginate",
        f"repos/{repo}/issues/{pr_number}/comments",
        "--jq",
        f'.[] | select(.body | contains("{COMMENT_MARKER}")) | .id',
    )
    payload = json.dumps({"body": body})
    existing = next((line for line in listing.splitlines() if line.strip()), "")
    if existing:
        _gh(
            "api",
            "--method",
            "PATCH",
            f"repos/{repo}/issues/comments/{existing.strip()}",
            "--input",
            "-",
            stdin=payload,
        )
        return "edited"
    _gh(
        "api",
        "--method",
        "POST",
        f"repos/{repo}/issues/{pr_number}/comments",
        "--input",
        "-",
        stdin=payload,
    )
    return "created"


def _cmd_push(args: argparse.Namespace) -> int:
    return push_agent_changes(
        args.remote,
        args.branch,
        Path(args.patch_file),
        attempts=args.attempts,
        sleep_seconds=args.sleep_seconds,
    )


def _cmd_split(args: argparse.Namespace) -> int:
    log = Path(args.push_log).read_text(encoding="utf-8", errors="replace")
    if not is_workflow_refusal(log):
        return SPLIT_NOT_REFUSAL
    try:
        split = split_refused(args.remote, args.branch, Path(args.patch_file))
    except PushError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    if not split.remaining:
        _write_outputs(commit_sha="", changes_made="false")
        return SPLIT_NOTHING_LEFT
    return SPLIT_REMAINING


def _cmd_comment(args: argparse.Namespace) -> int:
    patch_path = Path(args.patch_file)
    files = [path for path in args.files.split(",") if path]
    if not files or not patch_path.is_file():
        print("No refused workflow files to report.")
        return 0
    body = build_comment(
        files,
        patch_path.read_text(encoding="utf-8", errors="replace"),
        run_url=args.run_url,
        head_sha=args.head_sha,
        artifact=args.artifact,
    )
    print(f"Refused-files comment {upsert_comment(args.repo, args.pr_number, body)}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    for name in ("push", "split"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--remote", required=True)
        cmd.add_argument("--branch", required=True)
        cmd.add_argument("--patch-file", default=PATCH_NAME)
    push = sub.choices["push"]
    push.add_argument("--attempts", type=int, default=3)
    push.add_argument("--sleep-seconds", type=float, default=5.0)
    push.set_defaults(func=_cmd_push)
    split = sub.choices["split"]
    split.add_argument("--push-log", required=True)
    split.set_defaults(func=_cmd_split)

    comment = sub.add_parser("comment")
    comment.add_argument("--repo", required=True)
    comment.add_argument("--pr-number", required=True)
    comment.add_argument("--patch-file", default=PATCH_NAME)
    comment.add_argument("--files", default="")
    comment.add_argument("--run-url", default="")
    comment.add_argument("--head-sha", default="")
    comment.add_argument("--artifact", default="refused-workflow-files")
    comment.set_defaults(func=_cmd_comment)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
