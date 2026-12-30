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

``publish``
    Run the Codex runner's pinned publisher once, and on that refusal strip the refused files and
    run the pinned publisher again, so its guards apply to the retry. Shared by the pre-timeout
    watchdog and the final publisher. Prints the verified commit SHA on stdout. Exit 78: nothing
    but refused files changed.

Outputs (appended to ``$GITHUB_OUTPUT`` when set, each name prefixed by ``$PUSH_OUTPUT_PREFIX``):
``push-outcome`` (``pushed``, ``workflow_file_refused``, or ``workflow_merge_push_refused``),
``refused-files`` (comma-separated),
``refusal-head-sha`` (the verified delivery SHA, or for a refusal-only round the exact remote head
the rejected push targeted), ``refused-patch``, ``refused-merge-bundle`` (unpushed commits when a
merge must not be flattened), and ``commit-sha``.
"""

from __future__ import annotations

import argparse
import base64
import dataclasses
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
from pathlib import Path
from typing import Any

# The runners start this file by path from inside another repository, which can have its own
# ``scripts`` package. Put this checkout first, wherever it already sits on the path (#6633).
_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT in sys.path:
    sys.path.remove(_REPO_ROOT)
sys.path.insert(0, _REPO_ROOT)

from scripts.api_client import request_json_once  # noqa: E402

WORKFLOW_DIR = ".github/workflows/"
PATCH_NAME = "refused-workflow-files.patch"
BUNDLE_NAME = "refused-unpushed-commits.bundle"
COMMENT_MARKER = "<!-- refused-workflow-files:v1 -->"
WORKFLOW_FILE_REFUSED = "workflow_file_refused"
# GitHub refused a push that still carries an unpushed merge commit whose history touches a
# workflow file. Flattening would drop the merge (#6414).
WORKFLOW_MERGE_PUSH_REFUSED = "workflow_merge_push_refused"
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

# Match Codex keepalive publication: closed target, nothing to publish.
EXIT_TARGET_PR_CLOSED = 78


class PushError(RuntimeError):
    """A git step needed to publish the agent's work failed."""


@dataclasses.dataclass
class Split:
    files: list[str]
    patch_path: Path
    remaining: bool
    rejected_head: str = ""
    blocked_merge: bool = False


def is_workflow_refusal(log: str) -> bool:
    return bool(REFUSAL_RE.search(log or ""))


def _git_env() -> dict[str, str]:
    # Every path handed to git here is a literal file name, never a glob.
    return {**os.environ, "GIT_LITERAL_PATHSPECS": "1"}


def _git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", *args], capture_output=True, text=True, check=False, env=_git_env()
    )
    if check and proc.returncode != 0:
        raise PushError(f"git {args[0]} failed: {proc.stderr.strip()}")
    return proc


def _git_bytes(*args: str) -> bytes:
    """Run git and return stdout unchanged: no decoding and no newline translation."""
    proc = subprocess.run(["git", *args], capture_output=True, check=False, env=_git_env())
    if proc.returncode != 0:
        raise PushError(f"git {args[0]} failed: {proc.stderr.decode('utf-8', 'replace').strip()}")
    return proc.stdout


def _output_name(key: str) -> str:
    return f"{os.environ.get('PUSH_OUTPUT_PREFIX', '')}{key.replace('_', '-')}"


def _write_outputs(**values: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8", errors="backslashreplace") as handle:
        for key, value in values.items():
            handle.write(f"{_output_name(key)}={value}\n")


def _carried_refusal() -> list[str]:
    """Files an earlier publication in this step, or the watchdog, already reported as refused."""
    files = [path for path in os.environ.get("CARRIED_REFUSED_FILES", "").split(",") if path]
    path = os.environ.get("GITHUB_OUTPUT")
    if path and Path(path).is_file():
        outcome = _output_name("push_outcome")
        names = _output_name("refused_files")
        values: dict[str, str] = {}
        for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, value = line.partition("=")
            values[key] = value  # later writes win, as in GitHub Actions
        if values.get(outcome) in {
            WORKFLOW_FILE_REFUSED,
            WORKFLOW_MERGE_PUSH_REFUSED,
        } and values.get(names):
            # Append new refused files to the carried ones, not overwrite.
            additional = [name for name in values[names].split(",") if name]
            files = list(dict.fromkeys(files + additional))  # preserve order, dedup
    return files


def _refused_so_far(files: list[str]) -> list[str]:
    """This refusal's files after every file an earlier refusal in this job reported."""
    return list(dict.fromkeys(_carried_refusal() + files))


def _record_delivery(split: Split | None, sha: str) -> None:
    """Report a verified delivery without losing a refusal it follows."""
    files = _refused_so_far(split.files if split else [])
    if files:
        # The refusal is bound to the head this delivery produced.
        _write_outputs(
            push_outcome=WORKFLOW_FILE_REFUSED,
            refused_files=",".join(files),
            refusal_head_sha=sha,
        )
    else:
        _write_outputs(push_outcome="pushed")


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


def _unpushed_includes_merge(base: str) -> bool:
    log = _git("log", "--format=%P", f"{base}..HEAD").stdout.strip()
    return any(len(parents.split()) >= 2 for parents in log.splitlines() if parents)


def _workflow_paths_in_unpushed_history(base: str) -> list[str]:
    """Workflow paths touched in unpushed commits even when HEAD matches ``base`` for them."""
    names = _git_bytes("log", "--name-only", "-z", "--format=", f"{base}..HEAD", "--", WORKFLOW_DIR)
    return list(dict.fromkeys(os.fsdecode(name) for name in names.split(b"\0") if name))


def _save_patch(patch_path: Path, base: str, files: list[str]) -> None:
    """Write the refused changes without dropping an earlier refusal in this job.

    The watchdog and the final publisher share one patch path. Each refused file keeps its own
    section, held in a sidecar index next to the patch. A later refusal of the same file replaces
    its section: that file was restored to the branch version, so the later diff is the whole
    change. The patch is rebuilt from every section, earliest file first.
    """
    index_path = patch_path.with_name(f"{patch_path.name}.json")
    sections: dict[str, str] = {}
    if index_path.is_file():
        sections = json.loads(index_path.read_text(encoding="utf-8"))
    for path in files:
        # Save the exact bytes before the index changes: CRLF and non-UTF-8 content must survive.
        diff = _git_bytes("diff", "--binary", "--no-renames", base, "HEAD", "--", path)
        sections[path] = base64.b64encode(diff).decode("ascii")
    patch_path.parent.mkdir(parents=True, exist_ok=True)
    patch_path.write_bytes(b"".join(base64.b64decode(value) for value in sections.values()))
    index_path.write_text(json.dumps(sections), encoding="utf-8")


def _save_unpushed_bundle(bundle_path: Path, base: str) -> None:
    """Persist unpushed commits so a local agent can recover a refused merge."""
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    bundle_path.unlink(missing_ok=True)
    _git("bundle", "create", str(bundle_path), f"{base}..HEAD")


def split_refused(remote: str, branch: str, patch_path: Path) -> Split:
    """Move the agent's workflow-file changes into a patch and re-commit everything else."""
    tip = fetch_remote_tip(remote, branch)
    if tip is None:
        raise PushError(f"cannot read {branch} on the remote to separate the refused files")
    base = _git("merge-base", "HEAD", tip).stdout.strip()
    # NUL-separated names are never quoted or re-encoded, whatever characters they hold.
    names = _git_bytes(
        "diff", "--name-only", "-z", "--no-renames", base, "HEAD", "--", WORKFLOW_DIR
    )
    files = [os.fsdecode(name) for name in names.split(b"\0") if name]
    history_files: list[str] = []
    if not files:
        history_files = _workflow_paths_in_unpushed_history(base)
        if not history_files:
            raise PushError(
                "push was refused for a workflow file, but no unpushed commit touches one"
            )
    refused_names = files if files else history_files
    if _unpushed_includes_merge(base):
        if files:
            _save_patch(patch_path, base, files)
        bundle_path = patch_path.with_name(BUNDLE_NAME)
        _save_unpushed_bundle(bundle_path, base)
        outputs: dict[str, str] = {
            "push_outcome": WORKFLOW_MERGE_PUSH_REFUSED,
            "refused_files": ",".join(_refused_so_far(refused_names)),
            "refused_merge_bundle": str(bundle_path),
            "refusal_head_sha": base,
        }
        if files:
            outputs["refused_patch"] = str(patch_path)
        _write_outputs(**outputs)
        print(
            f"::warning::GitHub refused workflow file history on an unpushed merge commit "
            f"({', '.join(refused_names)}). Leaving the remote branch unchanged; a local agent "
            "must finish the merge and push.",
            file=sys.stderr,
        )
        return Split(
            files=refused_names,
            patch_path=patch_path,
            remaining=False,
            rejected_head=base,
            blocked_merge=True,
        )
    if files:
        _save_patch(patch_path, base, files)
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
        return Split(files=files, patch_path=patch_path, remaining=remaining, rejected_head=base)
    # The rejected push targeted ``base``: the remote head the agent's commits sit on. A round with
    # nothing else to deliver keeps this identity; a delivery replaces it with the delivered SHA.
    _write_outputs(
        push_outcome=WORKFLOW_FILE_REFUSED,
        refused_files=",".join(_refused_so_far(files)),
        refused_patch=str(patch_path),
        refusal_head_sha=base,
    )
    print(
        f"::warning::GitHub refused {len(files)} workflow file(s) without the workflows "
        f"permission: {', '.join(files)}. Saved them to {patch_path}; a local agent must apply "
        "the patch.",
        file=sys.stderr,
    )
    return Split(files=files, patch_path=patch_path, remaining=remaining, rejected_head=base)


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
            _write_outputs(commit_sha=sha)
            _record_delivery(split, sha)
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
            if split.blocked_merge:
                _write_outputs(commit_sha="", changes_made="false")
                return 0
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


_SHA_RE = re.compile(r"[0-9a-f]{40}")


def _run_publisher(
    remote: str, branch: str, *, mode: str, pr_number: str, operation: str, require_publisher: bool
) -> tuple[int, str, str]:
    """Run the pinned Codex publisher once: (status, verified SHA, git/publisher log)."""
    publisher = os.environ.get("PUSH_CODEX_BRANCH", "")
    if not publisher:
        if require_publisher or (mode == "keepalive" and pr_number):
            return 79, "", "::error::Codex publisher definition is unavailable.\n"
        if operation == "verify":
            return 0, "", ""
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        token = os.environ.get("PUSH_TOKEN", "")
        blocked = assert_open_target_pr_for_push(repo, pr_number, token)
        if blocked:
            return blocked, "", ""
        proc = _git("push", remote, f"HEAD:{branch}", check=False)
        log = f"{proc.stdout}{proc.stderr}"
        if proc.returncode != 0:
            return proc.returncode, "", log
        return 0, _git("rev-parse", "HEAD").stdout.strip(), log
    # The pinned publisher reaches bash through the inherited environment, never through argv: the
    # program bash runs is this literal, and the publisher sees the same positional arguments.
    command = ["bash", "-c", 'eval "$PUSH_CODEX_BRANCH"', "--", mode, pr_number, branch, remote]
    if operation == "verify":
        command.append("verify")
    proc = subprocess.run(command, capture_output=True, text=True, check=False)
    return proc.returncode, proc.stdout.strip(), proc.stderr


def publish_with_refusal_recovery(
    remote: str,
    branch: str,
    patch_path: Path,
    *,
    mode: str,
    pr_number: str,
    operation: str = "push",
    require_publisher: bool = False,
) -> tuple[int, str]:
    """Publish through the pinned publisher; a workflow refusal is split off and published once.

    The pinned publisher runs again for the remaining changes, so its pull request and
    fast-forward guards apply to them exactly as to the first push.
    """
    kwargs: dict[str, Any] = {
        "mode": mode,
        "pr_number": pr_number,
        "operation": operation,
        "require_publisher": require_publisher,
    }
    status, sha, log = _run_publisher(remote, branch, **kwargs)
    if log:
        sys.stderr.write(log if log.endswith("\n") else f"{log}\n")
    split: Split | None = None
    if status != 0 and operation != "verify" and is_workflow_refusal(log):
        try:
            split = split_refused(remote, branch, patch_path)
        except PushError as exc:
            print(f"::error::{exc}", file=sys.stderr)
            return 1, ""
        if split.blocked_merge:
            _write_outputs(commit_sha="", changes_made="false")
            return 78, ""
        if not split.remaining:
            return 78, ""
        status, sha, log = _run_publisher(remote, branch, **kwargs)
        if log:
            sys.stderr.write(log if log.endswith("\n") else f"{log}\n")
    if status != 0:
        return status, ""
    if operation != "verify" and _SHA_RE.fullmatch(sha):
        _record_delivery(split, sha)
    return 0, sha


def _fence(text: str) -> str:
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def build_comment(
    files: list[str], patch: str, *, run_url: str, head_sha: str, artifact: str, outcome: str = ""
) -> str:
    listed = "\n".join(f"- `{path}`" for path in files)
    bundle_only = outcome == WORKFLOW_MERGE_PUSH_REFUSED and not patch
    if bundle_only:
        action = (
            f"**A local agent must finish the merge and push.** The remote branch is still at "
            f"`{head_sha or 'unknown'}`; the unpushed merge commits are in the bundle "
            f"`{BUNDLE_NAME}` in the run artifact `{artifact}`."
        )
        intro = (
            "The hosted agent left an unpushed merge commit whose history touches "
            "`.github/workflows/`. GitHub refuses any push that carries those commits from the "
            "GitHub App without the `workflows` permission, so **the remote branch was not "
            "updated** and these workflow paths appear in the refused history:\n\n"
        )
        patch_block = ""
    elif outcome == WORKFLOW_MERGE_PUSH_REFUSED:
        action = (
            f"**A local agent must finish the merge and push.** The workflow file changes are saved "
            f"as the patch `{PATCH_NAME}` and the unpushed merge commits are in the bundle "
            f"`{BUNDLE_NAME}`. Both are available in the run artifact `{artifact}`."
        )
        intro = (
            "The hosted agent changed files under `.github/workflows/`. GitHub refuses those from "
            "the GitHub App without the `workflows` permission, so the other changes were pushed "
            "and these were not:\n\n"
        )
        patch_block = _comment_patch_block(patch)
    else:
        action = (
            f"**A local agent must apply this patch** (`git apply {PATCH_NAME}`). It is also saved "
            f"as the run artifact `{artifact}`."
        )
        intro = (
            "The hosted agent changed files under `.github/workflows/`. GitHub refuses those from "
            "the GitHub App without the `workflows` permission, so the other changes were pushed "
            "and these were not:\n\n"
        )
        patch_block = _comment_patch_block(patch)
    return (
        f"{COMMENT_MARKER}\n"
        "### Workflow file changes refused by GitHub\n\n"
        f"{intro}"
        f"{listed}\n\n"
        f"{action}\n\n"
        f"{patch_block}"
        f"_Latest refused round: head `{head_sha or 'unknown'}`, [run]({run_url}). "
        "This comment is edited in later rounds._\n"
    )


def _comment_patch_block(patch: str) -> str:
    truncated = len(patch) > COMMENT_PATCH_LIMIT
    shown = patch[:COMMENT_PATCH_LIMIT]
    fence = _fence(shown)
    note = (
        "\n\n_The patch is truncated here; download the full file from the run artifact._"
        if truncated
        else ""
    )
    return (
        f"<details>\n<summary>{PATCH_NAME}</summary>\n\n"
        f"{fence}diff\n{shown}{'' if shown.endswith(chr(10)) else chr(10)}{fence}\n"
        f"</details>{note}\n\n"
    )


def _gh(*args: str, stdin: str | None = None) -> str:
    proc = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise PushError(f"gh {' '.join(args[:2])} failed: {proc.stderr.strip()}")
    return proc.stdout


def _transient_pr_lookup_error(exc: BaseException) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in (429,) or exc.code >= 500
    return not isinstance(exc, PushError)


def lookup_target_pull(
    repo: str,
    pr_number: int,
    token: str,
    *,
    attempts: int = 3,
    delay_ms: int = 2000,
) -> dict[str, Any]:
    """Read pull request state with the push token; retry transient failures."""
    owner, _, name = repo.partition("/")
    if not owner or not name:
        raise PushError(f"invalid repository {repo!r}")
    path = f"/repos/{owner}/{name}/pulls/{pr_number}"
    last: BaseException | None = None
    for attempt in range(1, attempts + 1):
        try:
            pull = request_json_once("GET", path, token)
            if not isinstance(pull, dict):
                raise PushError("PR lookup returned unexpected payload")
            return pull
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code == 404:
                raise PushError(f"target PR #{pr_number} not found") from exc
            transient = _transient_pr_lookup_error(exc)
        except Exception as exc:  # noqa: BLE001 — network errors are transient here
            last = exc
            transient = _transient_pr_lookup_error(exc)
        if attempt >= attempts or not transient:
            message = str(last) if last else "PR lookup failed"
            raise PushError(
                f"target PR lookup failed after {attempt} attempt(s): {message}"
            ) from last
        print(
            f"::warning::Target PR lookup attempt {attempt} failed: {last}; retrying.",
            file=sys.stderr,
        )
        time.sleep((delay_ms * attempt) / 1000.0)
    raise PushError("target PR lookup failed")  # pragma: no cover


def target_pr_state(pull: dict[str, Any]) -> str:
    state = str(pull.get("state") or "").lower()
    if state == "open":
        return "open"
    if state == "closed":
        return "closed"
    return "unknown"


def _rev_list_shas(start_sha: str, end: str = "HEAD") -> list[str]:
    if not start_sha:
        return []
    proc = _git("rev-list", "--reverse", f"{start_sha}..{end}", check=False)
    if proc.returncode != 0:
        return []
    return [line for line in proc.stdout.splitlines() if line.strip()]


def _extract_issue_number_from_pull(pull: dict[str, Any]) -> int | None:
    root = Path(os.environ.get("GITHUB_WORKSPACE", "."))
    script = root / ".github/scripts/source_context.js"
    if not script.is_file():
        lib = root / ".workflows-lib/.github/scripts/source_context.js"
        script = lib if lib.is_file() else script
    if not script.is_file():
        return None
    payload = json.dumps(pull)
    proc = subprocess.run(
        [
            "node",
            "-e",
            "const { extractIssueNumberFromPull } = require(process.argv[1]); "
            "const value = extractIssueNumberFromPull(JSON.parse(process.argv[2])); "
            "process.stdout.write(value == null ? '' : String(value));",
            str(script),
            payload,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        return int(proc.stdout.strip())
    except ValueError:
        return None


def _gh_with_token(token: str, *args: str, stdin: str | None = None) -> str:
    env = {**os.environ, "GH_TOKEN": token, "GITHUB_TOKEN": token}
    proc = subprocess.run(
        ["gh", *args], input=stdin, capture_output=True, text=True, check=False, env=env
    )
    if proc.returncode != 0:
        raise PushError(f"gh {' '.join(args[:2])} failed: {proc.stderr.strip()}")
    return proc.stdout


def _issue_has_marker(repo: str, issue_number: int, token: str, marker: str) -> bool:
    listing = _gh_with_token(
        token,
        "api",
        "--paginate",
        f"repos/{repo}/issues/{issue_number}/comments",
        "--jq",
        ".[].body",
    )
    return marker in listing


def build_blocked_delivery_notice(
    *,
    outcome: str,
    pr_number: int,
    run_url: str,
    recovery_artifact: str,
    shas: list[str],
    marker: str,
) -> str:
    lines = [
        marker,
        outcome,
        "",
        f"Target PR: #{pr_number}",
        f"Run: {run_url}",
        "",
        "Unpushed commits created during this run:",
        *([f"- `{sha}`" for sha in shas] if shas else ["- None."]),
        "",
        f"Recovery artifact: `{recovery_artifact}` "
        "(commits bundle, staged/unstaged patches, untracked files).",
    ]
    return "\n".join(lines)


def notify_blocked_delivery(
    repo: str,
    pull: dict[str, Any],
    *,
    token: str,
    body: str,
    marker: str,
) -> None:
    issue_number = _extract_issue_number_from_pull(pull)
    if not issue_number:
        print(
            "::warning::No unambiguous source issue; unpushed commits retained in the run summary.",
            file=sys.stderr,
        )
        return
    try:
        if _issue_has_marker(repo, issue_number, token, marker):
            return
        _gh_with_token(
            token,
            "api",
            "--method",
            "POST",
            f"repos/{repo}/issues/{issue_number}/comments",
            "--input",
            "-",
            stdin=json.dumps({"body": body}),
        )
    except PushError as exc:
        print(
            f"::warning::Source issue #{issue_number} notification failed: {exc}; "
            "evidence retained in the run summary.",
            file=sys.stderr,
        )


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


def _cmd_publish(args: argparse.Namespace) -> int:
    os.environ["PUSH_OUTPUT_PREFIX"] = args.output_prefix
    status, sha = publish_with_refusal_recovery(
        args.remote,
        args.branch,
        Path(args.patch_file),
        mode=args.mode,
        pr_number=args.pr_number,
        operation=args.operation,
        require_publisher=args.require_publisher,
    )
    if status == 0 and sha:
        print(sha)
    return status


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


def _cmd_check_target_pr(args: argparse.Namespace) -> int:
    token = os.environ.get("PUSH_TOKEN", "")
    _write_outputs(push_allowed="false", target_pr_state="unknown")
    raw = (args.pr_number or "").strip()
    if not raw.isdigit() or int(raw) <= 0:
        print(
            "::notice::skipped: no target PR; blocking=no_target_pr drainable=none", file=sys.stderr
        )
        _write_outputs(target_pr_state="no_target", push_allowed="true")
        return 0
    if not token:
        print("::error::PUSH_TOKEN is required to read the target PR state.", file=sys.stderr)
        return 1
    pr_number = int(raw)
    try:
        pull = lookup_target_pull(
            args.repo,
            pr_number,
            token,
            attempts=args.attempts,
            delay_ms=args.delay_ms,
        )
    except PushError as exc:
        print(
            f"::warning::{exc}; blocking=target_pr_unknown drainable=next_run",
            file=sys.stderr,
        )
        _write_outputs(target_pr_state="unknown")
        return 1
    state = target_pr_state(pull)
    if state == "open":
        print("::notice::blocking=none drainable=push_existing_pr", file=sys.stderr)
        _write_outputs(push_allowed="true", target_pr_state="open")
        return 0
    if state != "closed":
        print(f"::error::Target PR #{pr_number} has unknown state {state!r}.", file=sys.stderr)
        _write_outputs(target_pr_state="unknown")
        return 1
    outcome = "skipped: target PR merged/closed mid-run"
    _write_outputs(push_allowed="false", target_pr_state="closed", outcome=outcome)
    print(
        f"::notice::{outcome}; blocking=target_pr_closed drainable=source_issue_comment",
        file=sys.stderr,
    )
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    run_id = os.environ.get("GITHUB_RUN_ID", "0")
    marker = f"<!-- {args.marker_prefix}:{pr_number}:{run_id} -->"
    shas = _rev_list_shas(args.start_sha)
    run_url = f"{server}/{args.repo}/actions/runs/{run_id}"
    body = build_blocked_delivery_notice(
        outcome=outcome,
        pr_number=pr_number,
        run_url=run_url,
        recovery_artifact=args.recovery_artifact,
        shas=shas,
        marker=marker,
    )
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        Path(summary_path).write_text(body, encoding="utf-8")
    notify_blocked_delivery(args.repo, pull, token=token, body=body, marker=marker)
    return 0


def assert_open_target_pr_for_push(
    repo: str,
    pr_number: str,
    token: str,
    *,
    attempts: int = 3,
    delay_ms: int = 2000,
) -> int:
    """Publisher helper: return 0 when open, EXIT_TARGET_PR_CLOSED when closed, 1 when unknown."""
    raw = pr_number.strip()
    if not raw.isdigit() or int(raw) <= 0:
        return 0
    if not token:
        print("::error::PUSH_TOKEN is required to read the target PR state.", file=sys.stderr)
        return 79
    try:
        pull = lookup_target_pull(repo, int(raw), token, attempts=attempts, delay_ms=delay_ms)
    except PushError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 79
    state = target_pr_state(pull)
    if state == "open":
        return 0
    if state == "closed":
        print("::notice::Target PR is closed; skipping branch publication.", file=sys.stderr)
        return EXIT_TARGET_PR_CLOSED
    print("::error::Publication requires a known open PR state.", file=sys.stderr)
    return 79


def _cmd_assert_open_target_pr(args: argparse.Namespace) -> int:
    return assert_open_target_pr_for_push(
        args.repo,
        args.pr_number,
        os.environ.get("PUSH_TOKEN", ""),
        attempts=args.attempts,
        delay_ms=args.delay_ms,
    )


def _cmd_comment(args: argparse.Namespace) -> int:
    patch_path = Path(args.patch_file)
    files = [path for path in args.files.split(",") if path]
    if not files:
        print("No refused workflow files to report.")
        return 0
    bundle_only = args.outcome == WORKFLOW_MERGE_PUSH_REFUSED and not patch_path.is_file()
    if not patch_path.is_file() and not bundle_only:
        print("No refused workflow files to report.")
        return 0
    patch = ""
    if patch_path.is_file():
        patch = patch_path.read_bytes().decode("utf-8", errors="replace")
    body = build_comment(
        files,
        patch,
        run_url=args.run_url,
        head_sha=args.head_sha,
        artifact=args.artifact,
        outcome=args.outcome,
    )
    try:
        outcome = upsert_comment(args.repo, args.pr_number, body)
    except PushError as exc:
        # The patch is still in the run artifact; losing the comment must not hide that.
        print(f"::warning::Could not publish the refused-files comment: {exc}", file=sys.stderr)
        return 1
    print(f"Refused-files comment {outcome}.")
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

    publish = sub.add_parser("publish")
    publish.add_argument("--remote", required=True)
    publish.add_argument("--branch", required=True)
    publish.add_argument("--patch-file", default=PATCH_NAME)
    publish.add_argument("--mode", default="")
    publish.add_argument("--pr-number", default="")
    publish.add_argument("--operation", choices=["push", "verify"], default="push")
    publish.add_argument("--require-publisher", action="store_true")
    publish.add_argument("--output-prefix", default="")
    publish.set_defaults(func=_cmd_publish)

    comment = sub.add_parser("comment")
    comment.add_argument("--repo", required=True)
    comment.add_argument("--pr-number", required=True)
    comment.add_argument("--patch-file", default=PATCH_NAME)
    comment.add_argument("--files", default="")
    comment.add_argument("--run-url", default="")
    comment.add_argument("--head-sha", default="")
    comment.add_argument("--artifact", default="refused-workflow-files")
    comment.add_argument("--outcome", default="")
    comment.set_defaults(func=_cmd_comment)

    check_pr = sub.add_parser("check-target-pr")
    check_pr.add_argument("--repo", required=True)
    check_pr.add_argument("--pr-number", default="")
    check_pr.add_argument("--start-sha", default="")
    check_pr.add_argument("--recovery-artifact", default="blocked-delivery")
    check_pr.add_argument("--marker-prefix", default="agent-target-closed")
    check_pr.add_argument("--attempts", type=int, default=3)
    check_pr.add_argument("--delay-ms", type=int, default=2000)
    check_pr.set_defaults(func=_cmd_check_target_pr)

    assert_open = sub.add_parser("assert-open-target-pr")
    assert_open.add_argument("--repo", required=True)
    assert_open.add_argument("--pr-number", required=True)
    assert_open.add_argument("--attempts", type=int, default=3)
    assert_open.add_argument("--delay-ms", type=int, default=2000)
    assert_open.set_defaults(func=_cmd_assert_open_target_pr)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
