#!/usr/bin/env python3
"""Dispatch Maint 89's labelled verifier corpus trial (operator helper).

Session adjudication still happens outside this command; see
docs/ops/VERIFIER_SHADOW.md.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.api_client import post_github_api_no_content, request_json_once  # noqa: E402

WORKFLOW_FILE = "maint-89-verifier-shadow-report.yml"
WORKFLOW_TITLE = "Maint 89 Verifier Shadow Report"
_CANDIDATE = re.compile(r"^[a-z0-9-]+:[a-z0-9][a-z0-9._-]*$")
_REGISTRY_PATH = "config/model_registry.json"
_DEFAULT_PROFILE = "verifier-balanced"
_PUBLIC_HOST = "github.com"
_HOST_LABEL = r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"
_HOSTNAME = re.compile(rf"(?:{_HOST_LABEL}\.)*{_HOST_LABEL}")


def github_api_token() -> str:
    """Token for workflow dispatch (GH_TOKEN or GITHUB_TOKEN)."""
    for key in ("GH_TOKEN", "GITHUB_TOKEN"):
        value = (os.environ.get(key) or "").strip()
        if value:
            return value
    return ""


def default_github_repository() -> str:
    return (os.environ.get("GITHUB_REPOSITORY") or "").strip()


def workflow_dispatch_inputs(
    *,
    candidates: str,
    corpus_fresh: bool,
    adjudicator: str,
) -> dict[str, str]:
    return {
        "corpus": "true",
        "corpus_candidates": candidates.strip(),
        "corpus_adjudicator": adjudicator,
        "corpus_fresh": "true" if corpus_fresh else "false",
    }


def production_pair_keys(registry: dict) -> set[str]:
    keys: set[str] = set()
    for sel in registry.get("selections", []):
        if str(sel.get("profile", "")).strip() != _DEFAULT_PROFILE:
            continue
        provider = str(sel.get("provider", "")).strip().lower()
        if provider not in {"openai", "anthropic"}:
            continue
        model_id = str(sel.get("model_id", "")).strip()
        if model_id:
            keys.add(f"{provider}:{model_id}")
    return keys


def _registry_from_github_contents(payload: object) -> dict:
    if not isinstance(payload, dict):
        raise ValueError(f"unexpected GitHub contents response for {_REGISTRY_PATH}")
    if payload.get("type") != "file":
        raise ValueError(f"{_REGISTRY_PATH} is not a file at this ref")
    encoding = payload.get("encoding")
    content = payload.get("content")
    if encoding != "base64" or not isinstance(content, str):
        raise ValueError(f"{_REGISTRY_PATH} contents are not base64-encoded")
    raw = base64.b64decode(content.replace("\n", ""), validate=True).decode("utf-8")
    return json.loads(raw)


def load_registry_from_github_api(*, repo: str, ref: str, token: str) -> dict:
    """Read ``config/model_registry.json`` at ``ref`` on the dispatch target repo."""
    if not _is_valid_owner_repo(repo):
        raise ValueError("repo must be owner/name")
    ref_clean = ref.strip()
    if not ref_clean:
        raise ValueError("ref must be non-empty")
    if not token.strip():
        raise ValueError("token must be non-empty for GitHub API registry lookup")
    path = f"/repos/{repo}/contents/{_REGISTRY_PATH}?ref={quote(ref_clean, safe='')}"
    payload = request_json_once("GET", path, token.strip())
    return _registry_from_github_contents(payload)


def _target_github_host() -> str:
    server_url = os.environ.get("GITHUB_SERVER_URL", "")
    if not server_url:
        return _PUBLIC_HOST
    server = urlparse(server_url)
    host = server.hostname or ""
    if server.scheme != "https" or server.port not in (None, 443) or not _is_supported_host(host):
        raise ValueError("GITHUB_SERVER_URL must specify a supported GitHub HTTPS host")
    return host


def _is_supported_host(host: str) -> bool:
    # gh strips the www. prefix, so it cannot dispatch to that exact hostname.
    return bool(_HOSTNAME.fullmatch(host)) and not host.startswith("www.")


def _is_valid_owner_repo(repo: str) -> bool:
    name = repo.rpartition("/")[2]
    return name not in {".", ".."} and bool(re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_.-]+", repo))


def _parse_repo_spec(value: str) -> tuple[str, str]:
    parts = value.split("/")
    if len(parts) in (2, 3):
        repo = "/".join(parts[-2:]).removesuffix(".git")
        host = parts[0].lower() if len(parts) == 3 else _target_github_host()
        if _is_supported_host(host) and _is_valid_owner_repo(repo):
            return host, repo
    raise ValueError("repo must be owner/name or host/owner/name")


def _parse_origin_owner_repo_raw(url: str) -> tuple[str, str, str] | None:
    """Return ``(host, owner, name)`` parsed from a git remote URL, preserving owner/name case."""
    raw = url.strip()
    if not raw:
        return None
    if raw.startswith("git@"):
        host_part, _, path = raw.partition(":")
        host = host_part.removeprefix("git@").lower()
        repo_path = path.strip().removesuffix(".git")
        owner, slash, name = repo_path.partition("/")
        if not slash or not owner or not name:
            return None
        return host, owner, name
    try:
        parsed = urlparse(raw)
        if parsed.scheme != "ssh" and (parsed.scheme != "https" or parsed.port not in (None, 443)):
            return None
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    repo_path = parsed.path.strip("/").removesuffix(".git")
    parts = repo_path.split("/", 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return None
    return host, parts[0], parts[1]


def _parse_origin_owner_repo(url: str) -> tuple[str, str, str] | None:
    """Return ``(host, owner, name)`` parsed from a git remote URL."""
    parsed = _parse_origin_owner_repo_raw(url)
    if parsed is None:
        return None
    host, owner, name = parsed
    return host, owner.lower(), name.lower()


def _origin_github_repo(target_host: str) -> str:
    """Infer ``owner/name`` from git remote ``origin`` when it points to the target GitHub host."""
    try:
        proc = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=False,
            cwd=_REPO_ROOT,
        )
    except OSError:
        return ""
    if proc.returncode != 0:
        return ""
    parsed = _parse_origin_owner_repo_raw((proc.stdout or "").strip())
    if parsed is None:
        return ""
    host, owner, name = parsed
    repo = f"{owner}/{name}"
    if host != target_host or not _is_valid_owner_repo(repo):
        return ""
    return repo


def resolve_dispatch_repo(explicit_repo: str = "") -> tuple[str, str]:
    """Resolve the target host and ``owner/name`` shared by preflight and dispatch.

    Checks ``--repo``, ``GITHUB_REPOSITORY``, ``GH_REPO``, and finally local
    git ``origin`` (when pointing at the target GitHub host).
    """
    for raw in (
        explicit_repo,
        default_github_repository(),
        os.environ.get("GH_REPO") or "",
    ):
        if raw.strip():
            return _parse_repo_spec(raw.strip())
    host = _target_github_host()
    if repo := _origin_github_repo(host):
        return host, repo
    raise ValueError(
        "cannot determine target GitHub repository; "
        "pass --repo [host/]owner/name or set GITHUB_REPOSITORY"
    )


def _local_origin_matches_repo(repo: str, *, host: str = _PUBLIC_HOST) -> bool:
    try:
        proc = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=False,
            cwd=_REPO_ROOT,
        )
    except OSError:
        return False
    if proc.returncode != 0:
        return False
    origin = _parse_origin_owner_repo((proc.stdout or "").strip())
    if origin is None:
        return False
    origin_host, owner, name = origin
    return origin_host == host and f"{owner}/{name}" == repo.lower()


def _load_registry_via_git_show(ref: str, *, object_ref: str | None = None) -> dict:
    git_ref = object_ref or ref
    try:
        proc = subprocess.run(
            ["git", "show", f"{git_ref}:{_REGISTRY_PATH}"],
            capture_output=True,
            text=True,
            check=False,
            cwd=_REPO_ROOT,
        )
    except OSError as exc:
        raise ValueError(f"cannot read registry at ref {ref!r}: {exc}") from exc
    if proc.returncode == 0 and (proc.stdout or "").strip():
        return json.loads(proc.stdout)
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
        cwd=_REPO_ROOT,
    )
    resolve_ref = subprocess.run(
        ["git", "rev-parse", ref],
        capture_output=True,
        text=True,
        check=False,
        cwd=_REPO_ROOT,
    )
    if (
        proc.returncode != 0
        and object_ref is None
        and head.returncode == 0
        and resolve_ref.returncode == 0
        and head.stdout.strip() == resolve_ref.stdout.strip()
    ):
        local_path = _REPO_ROOT / _REGISTRY_PATH
        return json.loads(local_path.read_text(encoding="utf-8"))
    detail = (proc.stderr or proc.stdout or "git show failed").strip()[:300]
    raise ValueError(f"cannot load {_REGISTRY_PATH} at ref {ref!r}: {detail}")


def _load_registry_after_git_fetch(*, host: str, repo: str, ref: str) -> dict:
    if not _local_origin_matches_repo(repo, host=host):
        raise ValueError(f"local origin does not match dispatch repo {host}/{repo}")
    ref_clean = ref.strip()
    try:
        fetch = subprocess.run(
            ["git", "fetch", "--quiet", "origin", ref_clean],
            capture_output=True,
            text=True,
            check=False,
            cwd=_REPO_ROOT,
        )
    except OSError as exc:
        raise ValueError(f"git fetch origin {ref_clean!r} failed: {exc}") from exc
    if fetch.returncode != 0:
        detail = (fetch.stderr or fetch.stdout or "git fetch failed").strip()[:300]
        raise ValueError(f"git fetch origin {ref_clean!r} failed: {detail}")
    return _load_registry_via_git_show(ref_clean, object_ref="FETCH_HEAD")


def load_registry_at_ref(
    ref: str, *, repo: str = "", token: str = "", host: str = _PUBLIC_HOST
) -> dict:
    """Load the production registry at ``ref`` for corpus-trial preflight.

    Use the contents API for github.com with a token, or fetch from a matching
    origin. Local ``git show`` is only for calls that supply no dispatch target.
    """
    ref = ref.strip()
    if not ref:
        raise ValueError("ref must be non-empty")
    repo = repo.strip()
    token = token.strip()

    if repo:
        if not _is_valid_owner_repo(repo):
            raise ValueError("repo must be owner/name")
        errors: list[str] = []
        if token and host == _PUBLIC_HOST:
            try:
                return load_registry_from_github_api(repo=repo, ref=ref, token=token)
            except (HTTPError, URLError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
                errors.append(f"GitHub API: {exc}")
        else:
            try:
                return _load_registry_after_git_fetch(host=host, repo=repo, ref=ref)
            except ValueError as exc:
                errors.append(str(exc))
        detail = "; ".join(errors)[:500]
        raise ValueError(f"cannot load {_REGISTRY_PATH} at ref {ref!r}: {detail}")

    try:
        return _load_registry_via_git_show(ref)
    except ValueError as exc:
        raise ValueError(f"cannot load {_REGISTRY_PATH} at ref {ref!r}: {exc}") from exc


def dispatch_via_github_api(
    *,
    repo: str,
    ref: str,
    inputs: dict[str, str],
    token: str,
    dry_run: bool,
) -> int:
    if not _is_valid_owner_repo(repo):
        print("repo must be owner/name", file=sys.stderr)
        return 2
    if not ref.strip():
        print("ref must be non-empty", file=sys.stderr)
        return 2
    if not token.strip():
        print("token must be non-empty", file=sys.stderr)
        return 2
    path = f"/repos/{repo}/actions/workflows/{WORKFLOW_FILE}/dispatches"
    body = {"ref": ref.strip(), "inputs": inputs}
    if dry_run:
        print(f"POST {path} ref={ref!r} inputs={inputs!r}")
        return 0
    try:
        post_github_api_no_content(path, token.strip(), body)
    except HTTPError as exc:
        detail = (exc.read() or b"").decode("utf-8", errors="replace")[:500]
        print(f"workflow dispatch failed: HTTP {exc.code} {detail}", file=sys.stderr)
        return 1
    except (URLError, ValueError, RuntimeError) as exc:
        print(f"workflow dispatch failed: {exc}", file=sys.stderr)
        return 1
    return 0


def validate_corpus_dispatch(
    candidates: str,
    ref: str,
    *,
    repo: str = "",
    token: str = "",
    host: str = _PUBLIC_HOST,
) -> None:
    """Refuse a dispatch that would not grade the candidate against the
    registry incumbent.

    The corpus trial always runs the production pair from
    ``config/model_registry.json`` ``selections`` at the dispatched ref.
    If the Anthropic selection already names the candidate (as on
    maint-89 run 52457431226), both production judges are the new models
    and blind adjudication cannot compare the candidate to the
    incumbent.
    """
    cand_parts = [p.strip() for p in candidates.split(",") if p.strip()]
    if not cand_parts:
        raise ValueError("candidates must be non-empty (provider:model or comma-separated list)")

    registry = load_registry_at_ref(ref, repo=repo, token=token, host=host)
    prod = production_pair_keys(registry)
    if not prod:
        raise ValueError("no openai/anthropic production judges resolved from the registry")

    overlap = sorted(set(cand_parts) & prod)
    if overlap:
        joined = ", ".join(overlap)
        raise ValueError(
            f"candidate(s) {joined} already in the production pair at this ref ({sorted(prod)}); "
            "restore the incumbent in config/model_registry.json selections before dispatching"
        )


def build_gh_argv(
    *,
    ref: str,
    candidates: str,
    corpus_fresh: bool,
    adjudicator: str,
    repo: str = "",
    host: str = _PUBLIC_HOST,
) -> list[str]:
    if not ref.strip():
        raise ValueError("ref must be non-empty")
    cand = candidates.strip()
    if not cand:
        raise ValueError("candidates must be non-empty (provider:model or comma-separated list)")
    for part in cand.split(","):
        token = part.strip()
        if not token or not _CANDIDATE.match(token):
            raise ValueError(f"invalid candidate {token!r}; expected provider:model")
    if adjudicator not in {"session", "api"}:
        raise ValueError("adjudicator must be session or api")
    if repo and not _is_valid_owner_repo(repo):
        raise ValueError("repo must be owner/name")
    argv = [
        "gh",
        "workflow",
        "run",
        WORKFLOW_TITLE,
        "--ref",
        ref,
    ]
    if repo:
        argv.extend(["--repo", f"{host}/{repo}"])
    argv.extend(
        [
            "-f",
            "corpus=true",
            "-f",
            f"corpus_candidates={cand}",
            "-f",
            f"corpus_adjudicator={adjudicator}",
            "-f",
            f"corpus_fresh={'true' if corpus_fresh else 'false'}",
        ]
    )
    return argv


def _candidate_provider_model(candidates: str) -> tuple[str, str]:
    first = candidates.split(",")[0].strip()
    if ":" not in first:
        raise ValueError(f"invalid candidate {first!r}; expected provider:model")
    provider, model_id = first.split(":", 1)
    return provider.strip(), model_id.strip()


def operator_runbook_lines(
    *,
    ref: str,
    candidates: str,
    adjudicator: str,
    corpus_fresh: bool,
    host: str,
    repo: str,
    gh_argv: Sequence[str],
) -> list[str]:
    """Operator steps after dispatch through registry promotion (session
    adjudication path)."""
    dispatch_cmd = subprocess.list2cmdline(gh_argv)
    helper = (
        f"python3 tools/dispatch_verifier_corpus_trial.py --ref {ref} "
        f"--candidates {candidates} --repo {host}/{repo}"
    )
    if adjudicator != "session":
        helper += f" --adjudicator {adjudicator}"
    if not corpus_fresh:
        helper += " --no-fresh"
    dispatch_lines = [f"   {helper}"]
    if host == _PUBLIC_HOST:
        dispatch_lines.append(f"   {helper} --via-api   # GitHub Actions / CI without gh login")
    promo_provider, promo_model = _candidate_provider_model(candidates)
    return [
        "Verifier corpus trial operator runbook",
        "",
        "1. Dispatch Maint 89 on the PR branch:",
        *dispatch_lines,
        f"   (equivalent: {dispatch_cmd})",
        "",
        "2. Record the workflow run id:",
        "   gh run list --workflow='Maint 89 Verifier Shadow Report' -L 3",
        "",
        "3. After the run finishes, download corpus shards and blind prompts:",
        "   python3 tools/verifier_corpus_fetch_run.py --run-id <RUN_ID> "
        "--prepare-prompts prompts/",
        "   python3 tools/verifier_corpus_fetch_run.py --run-id <RUN_ID> --via-api "
        f"--candidate {candidates.split(',')[0].strip()}   # Actions / CI without gh login",
        "",
        "4. Session adjudication (see docs/ops/VERIFIER_SHADOW.md): answer prompts, then:",
        "   python -m tools.verifier_shadow_corpus apply <corpus-shard-json> ...",
        "   python -m tools.verifier_shadow_corpus report <corpus-shard-json> ...",
        "",
        "5. When report JSON shows MEETS for the candidate, promote the registry:",
        "   python3 tools/apply_verifier_corpus_registry_promotion.py \\",
        "     --report-json maint-89-run-<RUN_ID>-report.json --run-id <RUN_ID> \\",
        f"     --provider {promo_provider} --model-id {promo_model} --write",
        "",
        "6. Verify: python3 tools/check_model_pins.py prints `0 stale` for registry selections.",
    ]


def dispatch(
    argv: Sequence[str],
    *,
    dry_run: bool,
    gh_executable: str = "gh",
) -> int:
    cmd = list(argv)
    cmd[0] = gh_executable
    if dry_run:
        print(subprocess.list2cmdline(cmd))
        return 0
    proc = subprocess.run(cmd, check=False)
    return int(proc.returncode)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ref",
        required=True,
        help="Git ref to run against (branch or tag; production pair comes from model_registry.json)",
    )
    parser.add_argument(
        "--candidates",
        required=True,
        help="Comma-separated provider:model list (empty in workflow means every shadow candidate)",
    )
    parser.add_argument(
        "--adjudicator",
        choices=["session", "api"],
        default="session",
        help="session: blind Claude Code adjudication (default); api: paid API adjudicator",
    )
    parser.add_argument(
        "--no-fresh",
        action="store_true",
        help="Resume shard checkpoints with unchanged candidates (omit after changing candidates)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the gh invocation and exit 0",
    )
    parser.add_argument(
        "--skip-preflight",
        action="store_true",
        help="Skip registry incumbent checks (not for promotion trials)",
    )
    parser.add_argument(
        "--print-runbook",
        action="store_true",
        help="Print dispatch through registry promotion steps and exit 0",
    )
    parser.add_argument(
        "--via-api",
        action="store_true",
        help="POST workflow_dispatch via GitHub REST API (uses GH_TOKEN or GITHUB_TOKEN)",
    )
    parser.add_argument(
        "--repo",
        default="",
        help="[host/]owner/repo for preflight and dispatch "
        "(default: GITHUB_REPOSITORY, GH_REPO, or git origin)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    corpus_fresh = not args.no_fresh
    token = github_api_token()
    use_api = args.via_api or (shutil.which("gh") is None and bool(token))
    if not args.dry_run and not args.print_runbook and not use_api and shutil.which("gh") is None:
        print(
            "gh CLI not found on PATH; set GITHUB_TOKEN and pass --via-api",
            file=sys.stderr,
        )
        return 2

    try:
        target_host, target_repo = resolve_dispatch_repo(args.repo)
        if use_api and target_host != _PUBLIC_HOST:
            raise ValueError(f"--via-api only supports {_PUBLIC_HOST}; got {target_host}")
        if not args.skip_preflight:
            validate_corpus_dispatch(
                args.candidates,
                args.ref,
                repo=target_repo,
                token=token,
                host=target_host,
            )
        cmd = build_gh_argv(
            ref=args.ref,
            candidates=args.candidates,
            corpus_fresh=corpus_fresh,
            adjudicator=args.adjudicator,
            repo=target_repo,
            host=target_host,
        )
        api_inputs = workflow_dispatch_inputs(
            candidates=args.candidates,
            corpus_fresh=corpus_fresh,
            adjudicator=args.adjudicator,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if args.print_runbook:
        for line in operator_runbook_lines(
            ref=args.ref,
            candidates=args.candidates,
            adjudicator=args.adjudicator,
            corpus_fresh=corpus_fresh,
            host=target_host,
            repo=target_repo,
            gh_argv=cmd,
        ):
            print(line)
        return 0

    if use_api:
        if not token:
            print("GH_TOKEN or GITHUB_TOKEN required for --via-api", file=sys.stderr)
            return 2
        return dispatch_via_github_api(
            repo=target_repo,
            ref=args.ref,
            inputs=api_inputs,
            token=token,
            dry_run=args.dry_run,
        )

    return dispatch(cmd, dry_run=args.dry_run)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
