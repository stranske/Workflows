"""Patch issue bodies with repo-local canonical acceptance when gates are not extractable."""

from __future__ import annotations

import sys
from collections.abc import Callable
from types import ModuleType

from scripts import issue_6054_acceptance
from scripts.runner_lib.acceptance_gate import extract_commands

# Static allowlist: issue number -> canonical acceptance module (no dynamic imports).
_ISSUE_ACCEPTANCE_MODULES: dict[int, ModuleType] = {
    6054: issue_6054_acceptance,
}


def _import_acceptance_module(issue_number: int) -> ModuleType | None:
    return _ISSUE_ACCEPTANCE_MODULES.get(issue_number)


def _patch_body_for_extractable_gates(
    issue_number: int,
    body: str,
    patcher_name: str,
) -> str:
    """Return ``body`` or a patched copy when a canonical acceptance module defines gates."""
    if extract_commands(body):
        return body
    mod = _import_acceptance_module(issue_number)
    if mod is None:
        return body
    patcher: Callable[[str], str] | None = getattr(mod, patcher_name, None)
    if not callable(patcher):
        return body
    patched = patcher(body)
    if extract_commands(patched):
        return patched
    return body


def patch_issue_body_for_extractable_gates(issue_number: int, body: str) -> str:
    """Return ``body`` or a patched issue copy when a canonical acceptance module defines gates."""
    return _patch_body_for_extractable_gates(
        issue_number,
        body,
        "issue_body_with_keepalive_gates",
    )


def patch_pr_body_for_extractable_gates(issue_number: int, body: str) -> str:
    """Return ``body`` or a patched PR copy when a canonical acceptance module defines gates."""
    return _patch_body_for_extractable_gates(
        issue_number,
        body,
        "pr_body_with_keepalive_gates",
    )


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 2 or args[0] not in ("--patch", "--patch-pr"):
        print(
            "usage: python3 -m scripts.runner_lib.keepalive_canonical_acceptance "
            "--patch|--patch-pr ISSUE_NUMBER",
            file=sys.stderr,
        )
        return 2
    issue_number = int(args[1])
    body = sys.stdin.read()
    if args[0] == "--patch-pr":
        sys.stdout.write(patch_pr_body_for_extractable_gates(issue_number, body))
    else:
        sys.stdout.write(patch_issue_body_for_extractable_gates(issue_number, body))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
