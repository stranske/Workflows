"""Only a trusted account's issue starts agent work (docs/LABELS.md, "Whose issues start agent work")."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SELF = ROOT / ".github/workflows"
CONSUMER = ROOT / "templates/consumer-repo/.github/workflows"
GATED = [
    (SELF / "agents-auto-label.yml", "auto-label"),
    (SELF / "agents-dedup.yml", "dedup"),
    (SELF / "agents-issue-format-guard.yml", "check"),
    (SELF / "agents-63-issue-intake.yml", "normalize_inputs"),
    (SELF / "maint-71-auto-fix-integration.yml", "detect-and-fix"),
    (CONSUMER / "agents-auto-label.yml", "auto-label"),
    (CONSUMER / "agents-dedup.yml", "dedup"),
    (CONSUMER / "agents-issue-format-guard.yml", "check"),
    (CONSUMER / "agents-issue-intake.yml", "check_labels"),
]
IDS = [f"{'self' if SELF in p.parents else 'consumer'}-{p.stem}" for p, _ in GATED]
LISTED = re.compile(r"contains\(fromJSON\('(\[[^']*\])'\), ([\w.]+)\)")


def _condition(path: Path, job: str) -> str:
    return " ".join(str(yaml.safe_load(path.read_text())["jobs"][job]["if"]).split())


def _evaluate(expression: str, github: dict) -> bool:
    """The subset of the Actions expression language these conditions use."""

    def value(dotted: str):
        node: object = {"github": github}
        for part in dotted.split("."):
            node = node.get(part) if isinstance(node, dict) else None
        return node

    names = [label["name"] for label in github["event"]["issue"]["labels"]]
    text = expression.replace("needs.route.outputs.should_run_bridge == 'true'", "True")
    text = re.sub(
        r"contains\((?:toJson\(|join\()?github\.event\.issue\.labels\.\*\.name(?:, ',')?\)?, ('[^']*')\)",
        lambda m: str(
            m[1].strip("'") in names
            if not re.search(r"toJson|join", m[0])
            else m[1].strip("'") in json.dumps(names)
        ),
        text,
    )
    text = re.sub(
        r"contains\(([\w.]+), ('[^']*')\)",
        lambda m: str(m[2].strip("'") in str(value(m[1]) or "")),
        text,
    )
    text = LISTED.sub(lambda m: str(value(m[2]) in json.loads(m[1])), text)
    text = re.sub(
        r"startsWith\(([\w.]+), ('[^']*')\)",
        lambda m: str(str(value(m[1]) or "").startswith(m[2].strip("'"))),
        text,
    )
    text = re.sub(r"github(?:\.\w+)+", lambda m: repr(value(m[0])), text)
    text = text.replace("&&", " and ").replace("||", " or ").replace("!=", "<>")
    text = text.replace("!", " not ").replace("<>", "!=")
    return bool(eval(text, {"__builtins__": {}}))  # noqa: S307 - text comes from this repository


def _event(login: str, association: str, *, sender: str | None = None, action: str = "opened"):
    return {
        "event_name": "issues",
        "repository_owner": "stranske",
        "event": {
            "action": action,
            "label": {"name": "agent:codex"},
            "sender": {"login": sender or login},
            "issue": {
                "state": "open",
                "title": "Integration CI failed",
                "author_association": association,
                "user": {"login": login, "type": "Bot" if login.endswith("[bot]") else "User"},
                "labels": [],
            },
        },
    }


def _runs(path: Path, job: str, github: dict) -> bool:
    if "intake" in path.name:  # intake only looks at issues that carry an agent label
        github["event"]["issue"]["labels"] = [{"name": "agent:codex"}]
    return _evaluate(_condition(path, job), github)


@pytest.mark.parametrize(("path", "job"), GATED, ids=IDS)
def test_an_outside_accounts_issue_runs_nothing(path: Path, job: str) -> None:
    for association in ("NONE", "CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR"):
        assert not _runs(path, job, _event("someone-else", association))
    assert not _runs(path, job, _event("github-actions", "NONE"))


@pytest.mark.parametrize(("path", "job"), GATED, ids=IDS)
def test_project_members_issues_still_run(path: Path, job: str) -> None:
    assert _runs(path, job, _event("stranske", "OWNER"))
    assert _runs(path, job, _event("stranske-automation-bot", "COLLABORATOR"))


@pytest.mark.parametrize(("path", "job"), GATED, ids=IDS)
def test_the_owner_can_vouch_for_an_outside_issue(path: Path, job: str) -> None:
    assert _runs(path, job, _event("someone-else", "NONE", sender="stranske"))


@pytest.mark.parametrize(
    ("path", "job"),
    [row for row in GATED if "dedup" not in row[0].name],  # dedup skips every bot by design
    ids=[name for name in IDS if "dedup" not in name],
)
def test_fleet_apps_issues_still_run(path: Path, job: str) -> None:
    for login in ("github-actions[bot]", "agents-workflows-bot[bot]", "stranske-keepalive[bot]"):
        assert _runs(path, job, _event(login, "CONTRIBUTOR"))


def test_every_gate_names_the_same_accounts() -> None:
    lists = {tuple(LISTED.findall(_condition(path, job))[:2]) for path, job in GATED}
    assert len(lists) == 1


def test_every_workflow_that_wakes_on_a_new_issue_is_listed_here() -> None:
    waking = set()
    for folder in (SELF, CONSUMER):
        for path in folder.glob("*.yml"):
            triggers = yaml.safe_load(path.read_text()).get(True) or {}
            issues = triggers.get("issues") if isinstance(triggers, dict) else None
            if issues is not None and {"opened", "edited"} & set(
                (issues or {}).get("types") or ["opened"]
            ):
                waking.add(path)
    assert waking == {path for path, _ in GATED}
