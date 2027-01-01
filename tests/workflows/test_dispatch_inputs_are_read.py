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
CONSUMER_WORKFLOWS_DIR = REPO_ROOT / "templates/consumer-repo/.github/workflows"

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


def _load_workflow(path: Path) -> dict[object, object]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def _dispatch_inputs(path: Path, data: dict[object, object] | None = None) -> list[str]:
    workflow = _load_workflow(path) if data is None else data
    # PyYAML parses the bare `on` key as the boolean True.
    triggers = workflow.get("on", workflow.get(True)) or {}
    if not isinstance(triggers, dict):
        return []
    dispatch = triggers.get("workflow_dispatch") or {}
    if not isinstance(dispatch, dict):
        return []
    return list((dispatch.get("inputs") or {}).keys())


def _workflow_body_text(workflow: dict[object, object]) -> str:
    """Return all string values outside the ``on`` trigger block.

    Parsing through PyYAML excludes YAML comments and the ``on`` declaration
    itself, so mentioning ``inputs.<name>`` in a comment or input description
    does not count as reading the input.
    """
    strings: list[str] = []

    def _collect(value: object) -> None:
        if isinstance(value, str):
            strings.append(value)
        elif isinstance(value, list):
            for item in value:
                _collect(item)
        elif isinstance(value, dict):
            for nested in value.values():
                _collect(nested)

    for key, value in workflow.items():
        if key in ("on", True):
            continue
        _collect(value)
    return "\n".join(strings)


def _is_referenced(text: str, name: str) -> bool:
    n = re.escape(name)
    pattern = re.compile(
        rf"(?<![A-Za-z0-9_-])inputs\??\.{n}(?![A-Za-z0-9_-])"  # ${{ inputs.x }}, payload.inputs?.x
        rf"|(?<![A-Za-z0-9_-])inputs(?:\?\.)?\[\s*['\"]{n}['\"]\s*\]"  # inputs['x'], inputs?.['x']
        rf"|(?<![A-Za-z0-9_-])inputs\.get\(\s*['\"]{n}['\"]"  # Python: inputs.get("x")
    )
    return bool(pattern.search(text))


def _unread_inputs(workflows_dir: Path = WORKFLOWS_DIR) -> list[tuple[str, str]]:
    unread = []
    for path in sorted(workflows_dir.glob("*.y*ml")):
        workflow = _load_workflow(path)
        body_text = _workflow_body_text(workflow)
        for name in _dispatch_inputs(path, workflow):
            if not _is_referenced(body_text, name):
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
        "inputs?.['target']",
        'inputs.get("target")',
        "${{ inputs.target_extra }}",
        "${{ inputs.target-extra }}",
        "${{ other_inputs.target }}",
    ]
    assert [_is_referenced(text, "target") for text in samples] == [
        True,
        True,
        True,
        True,
        True,
        True,
        False,
        False,
        False,
    ]


def test_unread_inputs_flags_unused_comment_and_prefix_only_inputs(tmp_path: Path) -> None:
    workflow = tmp_path / "sample.yml"
    workflow.write_text(
        "\n".join(
            [
                "name: Sample",
                "on:",
                "  workflow_dispatch:",
                "    inputs:",
                "      used_input:",
                "        description: Used input",
                "      dry-run:",
                "        description: Hyphenated input",
                "      dry:",
                "        description: Prefix of dry-run that is never read",
                "      comment_only:",
                "        description: Legacy inputs.comment_only flag",
                "      unused_input:",
                "        description: Never referenced anywhere",
                "jobs:",
                "  run:",
                "    runs-on: ubuntu-latest",
                "    steps:",
                "      # inputs.comment_only",
                "      - run: echo '${{ inputs.used_input }} ${{ inputs.dry-run }}'",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    assert _unread_inputs(tmp_path) == [
        ("sample.yml", "dry"),
        ("sample.yml", "comment_only"),
        ("sample.yml", "unused_input"),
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

    for verifier_path in (
        WORKFLOWS_DIR / "agents-verifier.yml",
        CONSUMER_WORKFLOWS_DIR / "agents-verifier.yml",
    ):
        verifier = _load_workflow(verifier_path)
        triggers = verifier.get("on", verifier.get(True))
        assert isinstance(triggers, dict)
        options = triggers["workflow_dispatch"]["inputs"]["provider"]["options"]
        assert [option for option in options if option == "github-models"] == []

    maint_71 = (WORKFLOWS_DIR / "maint-71-merge-sync-prs.yml").read_text(encoding="utf-8")
    assert "trigger_reason" not in maint_71
