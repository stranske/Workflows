"""The control-label and pause-label lists have one definition (cohesion cleanup, 2026-11-29).

`.github/scripts/agent_registry.js` defines CONTROL_AGENT_KEYS (`agent:needs-attention`,
`agent:rate-limited`, `agent:retry`), NON_ROUTING_AGENT_KEYS (those plus `agent:auto`) and
PAUSE_LABELS (`agents:paused`, `agents:pause`). Keepalive, the keepalive sweeps, hosted
autofix, delegation and Agents PR Health used to carry their own copies; a copy that drifts
silently changes which PRs count as agent work or as paused.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
REGISTRY_NAMES = {"agent_registry.js"}
SCAN_GLOBS = (
    ".github/scripts/*.js",
    "templates/consumer-repo/.github/scripts/*.js",
    ".github/workflows/*.yml",
    "templates/consumer-repo/.github/workflows/*.yml",
)
# An array literal that lists both a needs-attention and a retry label is a control-label copy.
CONTROL_LIST = re.compile(r"\[[^\[\]]*needs-attention[^\[\]]*\]")
PAUSE_LITERAL = re.compile(r"""['"]agents:pause['"]""")

READERS = {
    ".github/scripts/keepalive_loop.js": ("CONTROL_AGENT_KEYS", "PAUSE_LABELS"),
    ".github/scripts/agent_delegation_policy.js": ("NON_ROUTING_AGENT_KEYS",),
    ".github/workflows/agents-autofix-loop.yml": ("NON_ROUTING_AGENT_KEYS",),
    ".github/workflows/agents-keepalive-sweep.yml": ("CONTROL_AGENT_KEYS",),
    ".github/workflows/reusable-agents-pr-health.yml": ("CONTROL_AGENT_KEYS", "PAUSE_LABELS"),
    "templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml": (
        "CONTROL_AGENT_KEYS",
    ),
    "templates/consumer-repo/.github/workflows/agents-keepalive-sweep.yml": ("CONTROL_AGENT_KEYS",),
}


def _scanned() -> list[Path]:
    return sorted(
        path
        for pattern in SCAN_GLOBS
        for path in ROOT.glob(pattern)
        if path.name not in REGISTRY_NAMES
    )


def test_scan_reads_the_files_that_held_copies():
    names = {path.relative_to(ROOT).as_posix() for path in _scanned()}
    assert set(READERS) <= names


def test_no_control_label_copy_outside_the_registry():
    copies = []
    for path in _scanned():
        for match in CONTROL_LIST.finditer(path.read_text(encoding="utf-8")):
            if "retry" in match.group(0):
                copies.append(f"{path.relative_to(ROOT)}: {match.group(0)!r}")
    assert copies == [], "\n".join(copies)


def test_no_pause_label_copy_outside_the_registry():
    copies = [
        f"{path.relative_to(ROOT)}: {match.group(0)}"
        for path in _scanned()
        for match in PAUSE_LITERAL.finditer(path.read_text(encoding="utf-8"))
    ]
    assert copies == [], "\n".join(copies)


@pytest.mark.parametrize(("relative", "names"), sorted(READERS.items()))
def test_former_copies_read_the_registry(relative, names):
    text = (ROOT / relative).read_text(encoding="utf-8")
    assert "agent_registry" in text
    for name in names:
        assert name in text, f"{relative} should read {name} from agent_registry.js"


def test_sparse_checkouts_include_the_registry():
    """Workflows that sparse-check-out helpers must fetch agent_registry.js to require it."""
    for relative in (
        ".github/workflows/agents-keepalive-sweep.yml",
        "templates/consumer-repo/.github/workflows/agents-keepalive-sweep.yml",
        ".github/workflows/reusable-agents-pr-health.yml",
    ):
        text = (ROOT / relative).read_text(encoding="utf-8")
        requires = text.count("require('./.github/scripts/agent_registry.js')")
        assert requires >= 1, relative
        blocks = re.findall(r"sparse-checkout: \|\n((?:\s+\S+\n)+)", text)
        with_registry = [b for b in blocks if ".github/scripts/agent_registry.js" in b]
        assert with_registry, relative
