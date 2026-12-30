"""Patch issue bodies with repo-local canonical acceptance when gates are not extractable."""

from __future__ import annotations

import importlib
import importlib.util
import os
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

_ISSUE_ACCEPTANCE_MODULE_NAMES: dict[int, str] = {
    6054: "scripts.issue_6054_acceptance",
    6358: "scripts.issue_6358_acceptance",
    6642: "scripts.issue_6642_acceptance",
    6672: "scripts.keepalive_cancelled_gate_rate_limit_acceptance",
    6719: "scripts.gate_coverage_target_comparison_acceptance",
}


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


def _import_acceptance_module(issue_number: int) -> ModuleType | None:
    module_name = _ISSUE_ACCEPTANCE_MODULE_NAMES.get(issue_number)
    if module_name is None:
        return None
    try:
        mod = importlib.import_module(module_name)
    except ImportError:
        return None
    current_repo = os.environ.get("GITHUB_REPOSITORY", "stranske/Workflows")
    repo = getattr(mod, "REPO", None)
    if repo and current_repo != repo:
        return None
    return mod


def _patch_body_for_extractable_gates(
    issue_number: int,
    body: str,
    patcher_name: str,
) -> str:
    """Return ``body`` or a patched copy when a canonical acceptance module defines gates."""
    mod = _import_acceptance_module(issue_number)
    patcher: Callable[[str], str] | None = (
        getattr(mod, patcher_name, None) if mod is not None else None
    )
    should_patch: Callable[[str], bool] | None = (
        getattr(mod, "should_patch_body", None) if mod is not None else None
    )
    if mod is not None and callable(patcher) and callable(should_patch) and should_patch(body):
        patched = patcher(body)
        if extract_commands(patched):
            return patched
    if extract_commands(body):
        return body
    if mod is None or not callable(patcher):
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


def patch_pr_body_for_extractable_gates(
    issue_number: int,
    body: str,
    *,
    reconcile_passing: bool = False,
) -> str:
    """Return ``body`` or a patched PR copy when a canonical acceptance module defines gates.

    When ``reconcile_passing`` is true (persist on the live PR), run documented gate
    commands before checking acceptance boxes. Markdown resolution for gate planning
    uses the default false so nested pytest suites are not executed on every extract.
    """
    mod = _import_acceptance_module(issue_number)
    if mod is not None and reconcile_passing:
        reconciled = getattr(mod, "pr_body_with_reconciled_passing_gates", None)
        if callable(reconciled):
            patched = reconciled(body)
            if extract_commands(patched):
                return patched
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
        sys.stdout.write(
            patch_pr_body_for_extractable_gates(issue_number, body, reconcile_passing=True)
        )
    else:
        sys.stdout.write(patch_issue_body_for_extractable_gates(issue_number, body))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
