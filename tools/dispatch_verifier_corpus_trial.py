#!/usr/bin/env python3
"""Dispatch Maint 89's labelled verifier corpus trial (operator helper).

Session adjudication still happens outside this command; see docs/ops/VERIFIER_SHADOW.md.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence

WORKFLOW_FILE = "maint-89-verifier-shadow-report.yml"
WORKFLOW_TITLE = "Maint 89 Verifier Shadow Report"
_CANDIDATE = re.compile(r"^[a-z0-9-]+:[a-z0-9][a-z0-9._-]*$")


def build_gh_argv(
    *,
    ref: str,
    candidates: str,
    corpus_fresh: bool,
    adjudicator: str,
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
    argv = [
        "gh",
        "workflow",
        "run",
        WORKFLOW_TITLE,
        "--ref",
        ref,
        "-f",
        "corpus=true",
        "-f",
        f"corpus_candidates={cand}",
        "-f",
        f"corpus_adjudicator={adjudicator}",
        "-f",
        f"corpus_fresh={'true' if corpus_fresh else 'false'}",
    ]
    return argv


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
        help="Git ref to run against (branch or SHA; production pair comes from model_registry.json)",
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
        help="Resume shard checkpoints instead of corpus_fresh (use after changing candidates only)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the gh invocation and exit 0",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    if shutil.which("gh") is None and not args.dry_run:
        print("gh CLI not found on PATH", file=sys.stderr)
        return 2

    try:
        cmd = build_gh_argv(
            ref=args.ref,
            candidates=args.candidates,
            corpus_fresh=not args.no_fresh,
            adjudicator=args.adjudicator,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    return dispatch(cmd, dry_run=args.dry_run)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
