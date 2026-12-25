"""Patch issue bodies with repo-local canonical acceptance when gates are not extractable."""

from __future__ import annotations

import importlib
import sys
from collections.abc import Callable

from scripts.runner_lib.acceptance_gate import extract_commands


def _acceptance_module_name(issue_number: int) -> str:
    return f"scripts.runner_lib.issue_{issue_number}_acceptance"


def patch_issue_body_for_extractable_gates(issue_number: int, body: str) -> str:
    """Return ``body`` or a patched copy when a canonical acceptance module defines gates."""
    if extract_commands(body):
        return body
    try:
        mod = importlib.import_module(_acceptance_module_name(issue_number))
    except ModuleNotFoundError:
        return body
    patcher: Callable[[str], str] | None = getattr(mod, "issue_body_with_keepalive_gates", None)
    if not callable(patcher):
        return body
    patched = patcher(body)
    if extract_commands(patched):
        return patched
    return body


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 2 or args[0] != "--patch":
        print(
            "usage: python3 -m scripts.runner_lib.keepalive_canonical_acceptance --patch ISSUE_NUMBER",
            file=sys.stderr,
        )
        return 2
    issue_number = int(args[1])
    body = sys.stdin.read()
    sys.stdout.write(patch_issue_body_for_extractable_gates(issue_number, body))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
