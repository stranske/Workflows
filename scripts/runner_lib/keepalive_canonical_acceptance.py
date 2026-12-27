"""Patch issue bodies with repo-local canonical acceptance when gates are not extractable."""

from __future__ import annotations

import importlib
import importlib.util
import os
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType


def _load_extract_commands():
    """Load ``extract_commands`` without importing ``runner_lib`` package ``__init__``."""
    gate_path = Path(__file__).resolve().with_name("acceptance_gate.py")
    spec = importlib.util.spec_from_file_location("_keepalive_acceptance_gate", gate_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load acceptance gate from {gate_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.extract_commands


extract_commands = _load_extract_commands()

# Issue numbers that may use Workflows-local canonical acceptance modules (lazy-loaded).
_CANONICAL_ACCEPTANCE_ISSUES: frozenset[int] = frozenset({6054, 6358})


def _import_acceptance_module(issue_number: int) -> ModuleType | None:
    if issue_number not in _CANONICAL_ACCEPTANCE_ISSUES:
        return None
    try:
        # Workflows-only module. A static import fails type checking in consumers, which receive
        # runner_lib without it.
        mod = importlib.import_module(f"scripts.issue_{issue_number}_acceptance")
    except ImportError:
        return None
    current_repo = os.environ.get("GITHUB_REPOSITORY", "stranske/Workflows")
    if getattr(mod, "REPO", None) != current_repo:
        return None
    return mod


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
