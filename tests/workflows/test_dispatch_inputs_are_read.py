"""Every manual-run (``workflow_dispatch``) input on a root workflow must be read.

An input that nothing reads is a choice on the run form with no effect: the
person who sets it is not told it was ignored (#6046). This test lists the
``workflow_dispatch`` inputs of each workflow under ``.github/workflows/`` and
asserts each one is referenced in the same file, or is named in
``ALLOWED_UNREAD`` with a reason.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = REPO_ROOT / ".github/workflows"

# (workflow file, input name) -> reason the input is declared but not read.
ALLOWED_UNREAD: dict[tuple[str, str], str] = {
    # keepalive_post_work.js dispatches this workflow with these inputs. GitHub
    # rejects a dispatch that names an undeclared input (HTTP 422), so they
    # stay declared for the caller even though the sync job does not read them.
    ("agents-keepalive-branch-sync.yml", "agent"): "passed by keepalive_post_work.js dispatch",
    ("agents-keepalive-branch-sync.yml", "round"): "passed by keepalive_post_work.js dispatch",
    (
        "agents-keepalive-branch-sync.yml",
        "idempotency_key",
    ): "passed by keepalive_post_work.js dispatch",
    # Not named by #6046; unread today. Kept until its external dispatchers are
    # checked, because removing a passed input turns their dispatch into a 422.
    ("health-75-api-rate-diagnostic.yml", "verbose"): "unread; removal pending caller check",
}


def _dispatch_inputs(path: Path) -> list[str]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    # PyYAML parses the bare `on` key as the boolean True.
    triggers = data.get("on", data.get(True)) or {}
    if not isinstance(triggers, dict):
        return []
    dispatch = triggers.get("workflow_dispatch") or {}
    if not isinstance(dispatch, dict):
        return []
    return list((dispatch.get("inputs") or {}).keys())


def _is_referenced(text: str, name: str) -> bool:
    n = re.escape(name)
    pattern = re.compile(
        rf"inputs\??\.{n}\b"  # ${{ inputs.x }}, github.event.inputs.x, payload.inputs?.x
        rf"|inputs\[\s*['\"]{n}['\"]\s*\]"  # inputs['x']
        rf"|inputs\.get\(\s*['\"]{n}['\"]"  # Python: inputs.get("x")
    )
    return bool(pattern.search(text))


def _unread_inputs() -> list[tuple[str, str]]:
    unread = []
    for path in sorted(WORKFLOWS_DIR.glob("*.y*ml")):
        text = path.read_text(encoding="utf-8")
        for name in _dispatch_inputs(path):
            if not _is_referenced(text, name):
                unread.append((path.name, name))
    return unread


def test_every_dispatch_input_is_referenced() -> None:
    unread = _unread_inputs()
    unexplained = [item for item in unread if item not in ALLOWED_UNREAD]
    assert not unexplained, (
        "workflow_dispatch inputs that nothing in their workflow reads "
        "(read them, delete them, or add them to ALLOWED_UNREAD with a reason): "
        f"{unexplained}"
    )
    # An allow-list entry whose input is now read or removed is stale.
    stale = sorted(set(ALLOWED_UNREAD) - set(unread))
    assert not stale, f"ALLOWED_UNREAD entries no longer unread: {stale}"
    assert all(reason.strip() for reason in ALLOWED_UNREAD.values())


def test_reference_patterns_detect_reads() -> None:
    samples = [
        "${{ inputs.target }}",
        "${{ github.event.inputs.target }}",
        "context.payload.inputs?.target",
        "inputs['target']",
        'inputs.get("target")',
        "${{ inputs.target_extra }}",
    ]
    assert [_is_referenced(text, "target") for text in samples] == [
        True,
        True,
        True,
        True,
        True,
        False,
    ]


def test_issue_6046_inputs_are_removed() -> None:
    removed = [
        ("agents-pr-meta-v4.yml", "debug"),
        ("health-83-dependency-sync-efficiency.yml", "trigger_reason"),
    ]
    still_declared = [
        (name, key) for name, key in removed if key in _dispatch_inputs(WORKFLOWS_DIR / name)
    ]
    assert still_declared == []

    verifier = yaml.safe_load((WORKFLOWS_DIR / "agents-verifier.yml").read_text(encoding="utf-8"))
    triggers = verifier.get("on", verifier.get(True))
    options = triggers["workflow_dispatch"]["inputs"]["provider"]["options"]
    assert [option for option in options if option == "github-models"] == []
