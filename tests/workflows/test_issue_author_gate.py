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
ROOT_INTAKE = SELF / "agents-63-issue-intake.yml"
# Called by both intakes, so it has no ``issues`` trigger and no row in GATED. It asks for the author only.
BRIDGE = SELF / "reusable-agents-issue-bridge.yml"
GATED = [
    (SELF / "agents-auto-label.yml", "auto-label"),
    (SELF / "agents-dedup.yml", "dedup"),
    (SELF / "agents-issue-format-guard.yml", "check"),
    (SELF / "agents-63-issue-intake.yml", "normalize_inputs"),
    (SELF / "agents-issue-optimizer.yml", "optimize_issue"),
    (SELF / "maint-71-auto-fix-integration.yml", "detect-and-fix"),
    (CONSUMER / "agents-auto-label.yml", "auto-label"),
    (CONSUMER / "agents-dedup.yml", "dedup"),
    (CONSUMER / "agents-issue-format-guard.yml", "check"),
    (CONSUMER / "agents-issue-intake.yml", "route"),
    (CONSUMER / "agents-issue-optimizer.yml", "optimize_issue"),
]
IDS = [f"{'self' if SELF in p.parents else 'consumer'}-{p.stem}" for p, _ in GATED]
# The label each workflow that reacts to labels accepts. The last one reacts to nothing else.
LABELS = {
    "agents-63-issue-intake": "agent:codex",
    "agents-issue-intake": "agent:codex",
    "agents-issue-format-guard": "needs-human",
    "agents-issue-optimizer": "agents:format",
}
LABEL_ONLY = ("agents-issue-optimizer",)
LABELLED = [row for row in GATED if row[0].stem in LABELS]
LABELLED_IDS = [name for row, name in zip(GATED, IDS, strict=True) if row[0].stem in LABELS]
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

    issue = (github.get("event") or {}).get("issue") or {}
    names = [label["name"] for label in issue.get("labels", [])]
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


def _event(
    login: str,
    association: str,
    *,
    sender: str | None = None,
    action: str = "opened",
    label_name: str = "agent:codex",
):
    return {
        "event_name": "issues",
        "repository_owner": "stranske",
        "event": {
            "action": action,
            "label": {"name": label_name},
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
    if path.stem in LABEL_ONLY:
        github["event"]["action"] = "labeled"
    if github["event"]["action"] == "labeled":
        github["event"]["label"] = {"name": LABELS[path.stem]}
    if (
        path.name == "agents-issue-intake.yml" and job == "check_labels"
    ) or path.stem == "agents-63-issue-intake":
        github["event"]["issue"]["labels"] = [{"name": "agent:codex"}]
    return _evaluate(_condition(path, job), github)


def _evaluate_job(path: Path, job: str, github: dict) -> bool:
    expr = _condition(path, job)
    expr = expr.replace("needs.route.outputs.should_run_bridge == 'true'", "True")
    return _evaluate(expr, github)


def _dispatch_event(*, mode: str = "agent_bridge") -> dict:
    return {
        "event_name": "workflow_dispatch",
        "repository_owner": "stranske",
        "event": {"inputs": {"mode": mode}},
    }


CONSUMER_INTAKE = CONSUMER / "agents-issue-intake.yml"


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


@pytest.mark.parametrize(("path", "job"), LABELLED, ids=LABELLED_IDS)
def test_a_label_from_the_issue_form_does_not_count_but_the_owners_does(
    path: Path, job: str
) -> None:
    """GitHub reports a form's own label as added by the person who opened the issue."""
    assert not _runs(path, job, _event("someone-else", "NONE", action="labeled"))
    assert _runs(path, job, _event("someone-else", "NONE", sender="stranske", action="labeled"))


@pytest.mark.parametrize(
    ("path", "job"), [row for row in GATED if row[0].stem in LABEL_ONLY], ids=lambda v: str(v)[-40:]
)
def test_a_fleet_apps_label_on_an_admitted_issue_still_runs(path: Path, job: str) -> None:
    event = _event("someone-else", "NONE", sender="agents-workflows-bot[bot]", action="labeled")
    assert _runs(path, job, event)


@pytest.mark.parametrize("folder", [SELF, CONSUMER], ids=["self", "consumer"])
def test_closing_any_issue_runs_the_format_guard_for_cleanup_only(folder: Path) -> None:
    path = folder / "agents-issue-format-guard.yml"
    assert _runs(path, "check", _event("someone-else", "NONE", action="closed"))
    steps = yaml.safe_load(path.read_text())["jobs"]["check"]["steps"]
    cleanup = next(
        s for s in steps if s.get("name") == "Clear stale format lease from exempt issues"
    )
    assert "steps.issue.outputs.state == 'CLOSED'" in cleanup["if"]
    after = steps[steps.index(cleanup) + 1 :]
    assert after and all("steps.issue.outputs.exempt != 'true'" in s["if"] for s in after)


def test_every_gate_names_the_same_accounts() -> None:
    gates = [*GATED, (BRIDGE, "bridge")]
    lists = {tuple(LISTED.findall(_condition(path, job))[:2]) for path, job in gates}
    assert len(lists) == 1


def _triggers(data: object) -> object:
    if not isinstance(data, dict):
        return None
    if True in data:  # YAML 1.1 parses the ``on`` key as boolean True.
        return data[True]
    return data.get("on")


def _has_issues_trigger(data: object) -> bool:
    triggers = _triggers(data)
    if isinstance(triggers, str):
        return triggers == "issues"
    if isinstance(triggers, (list, tuple)):
        return "issues" in triggers
    if isinstance(triggers, dict):
        return "issues" in triggers
    return False


def _discover_issue_workflows(*folders: Path) -> set[Path]:
    waking: set[Path] = set()
    for folder in folders:
        for pattern in ("*.yml", "*.yaml"):
            for path in folder.glob(pattern):
                if _has_issues_trigger(yaml.safe_load(path.read_text())):
                    waking.add(path)
    return waking


def test_every_workflow_that_reacts_to_issues_is_listed_here() -> None:
    assert _discover_issue_workflows(SELF, CONSUMER) == {path for path, _ in GATED}


@pytest.mark.parametrize(
    ("filename", "content", "expected"),
    [
        ("scalar.yml", "on: issues\n", True),
        ("scalar.yaml", "on: issues\n", True),
        ("seq-flow.yml", "on: [issues, push]\n", True),
        ("seq-flow.yaml", "on: [issues, push]\n", True),
        ("seq-block.yml", "on:\n  - issues\n  - push\n", True),
        ("seq-block.yaml", "on:\n  - issues\n  - push\n", True),
        ("mapping.yml", "on:\n  issues:\n    types: [opened]\n", True),
        ("mapping.yaml", "on:\n  issues:\n    types: [opened]\n", True),
        ("mapping-empty.yml", "on:\n  issues:\n", True),
        ("mapping-empty.yaml", "on:\n  issues:\n", True),
        ("mapping-value.yml", "on:\n  issues: opened\n", True),
        ("quoted-on.yaml", "'on': issues\n", True),
        ("push-scalar.yml", "on: push\n", False),
        ("push-seq.yaml", "on: [push, pull_request]\n", False),
        ("push-mapping.yml", "on:\n  push:\n    branches: [main]\n", False),
        ("push-mapping-empty.yaml", "on:\n  push:\n", False),
        ("no-on.yml", "name: example\njobs: {}\n", False),
    ],
    ids=[
        "scalar-yml",
        "scalar-yaml",
        "sequence-flow-yml",
        "sequence-flow-yaml",
        "sequence-block-yml",
        "sequence-block-yaml",
        "mapping-yml",
        "mapping-yaml",
        "mapping-empty-yml",
        "mapping-empty-yaml",
        "mapping-scalar-value",
        "quoted-on-yaml",
        "control-push-scalar",
        "control-push-sequence",
        "control-push-mapping",
        "control-push-mapping-empty",
        "control-no-on",
    ],
)
def test_discovery_recognizes_issues_trigger_forms(
    tmp_path: Path, filename: str, content: str, expected: bool
) -> None:
    path = tmp_path / filename
    path.write_text(content)
    assert _discover_issue_workflows(tmp_path) == ({path} if expected else set())


@pytest.mark.parametrize("subfolder", ["self", "consumer"])
@pytest.mark.parametrize(
    ("extra_name", "content"),
    [
        ("extra.yml", "on: issues\n"),
        ("extra.yaml", "on: [issues, push]\n"),
        ("extra.yml", "on:\n  issues:\n"),
        ("extra.yaml", "on:\n  issues:\n    types: [opened]\n"),
    ],
    ids=["extra-scalar-yml", "extra-sequence-yaml", "extra-empty-yml", "extra-mapping-yaml"],
)
def test_extra_issue_workflow_fails_inventory_comparison(
    tmp_path: Path, subfolder: str, extra_name: str, content: str
) -> None:
    self_dir = tmp_path / "self"
    consumer_dir = tmp_path / "consumer"
    self_dir.mkdir()
    consumer_dir.mkdir()
    known = self_dir / "known.yml"
    known.write_text("on:\n  issues:\n    types: [opened]\n")
    folders = {"self": self_dir, "consumer": consumer_dir}
    extra = folders[subfolder] / extra_name
    # When the extra file would collide with ``known``, use a distinct name.
    if extra == known:
        extra = folders[subfolder] / "extra-known.yml"
    extra.write_text(content)
    discovered = _discover_issue_workflows(self_dir, consumer_dir)
    assert extra in discovered
    assert discovered != {known}


def test_root_intake_normalize_inputs_honors_trusted_labelers_on_labeled_events() -> None:
    job = "normalize_inputs"
    assert not _runs(ROOT_INTAKE, job, _event("someone-else", "NONE", action="labeled"))
    assert _runs(
        ROOT_INTAKE,
        job,
        _event("someone-else", "NONE", sender="stranske", action="labeled"),
    )
    assert _runs(
        ROOT_INTAKE,
        job,
        _event(
            "someone-else",
            "NONE",
            sender="stranske-automation-bot",
            action="labeled",
        ),
    )
    assert _runs(
        ROOT_INTAKE,
        job,
        _event("someone-else", "CONTRIBUTOR", sender="repo-maintainer", action="labeled"),
    )
    assert not _runs(
        ROOT_INTAKE,
        job,
        _event("someone-else", "NONE", sender="repo-maintainer", action="unlabeled"),
    )
    assert not _runs(
        ROOT_INTAKE,
        job,
        _event("someone-else", "NONE", sender="repo-maintainer", action="reopened"),
    )


def test_consumer_intake_route_is_the_trust_gate_before_any_runner() -> None:
    jobs = yaml.safe_load(CONSUMER_INTAKE.read_text())["jobs"]
    assert next(iter(jobs)) == "route"
    route_if = _condition(CONSUMER_INTAKE, "route")
    check_if = _condition(CONSUMER_INTAKE, "check_labels")
    assert LISTED.findall(route_if)
    assert not LISTED.findall(check_if)
    assert not _runs(CONSUMER_INTAKE, "route", _event("someone-else", "NONE", action="labeled"))
    assert _runs(
        CONSUMER_INTAKE,
        "route",
        _event("someone-else", "NONE", sender="stranske", action="labeled"),
    )
    assert _runs(
        CONSUMER_INTAKE,
        "route",
        _event(
            "someone-else",
            "NONE",
            sender="stranske-automation-bot",
            action="labeled",
        ),
    )
    assert _runs(
        CONSUMER_INTAKE,
        "route",
        _event("someone-else", "CONTRIBUTOR", sender="repo-maintainer", action="labeled"),
    )
    assert not _runs(
        CONSUMER_INTAKE,
        "route",
        _event("someone-else", "NONE", sender="repo-maintainer", action="unlabeled"),
    )
    assert not _runs(
        CONSUMER_INTAKE,
        "route",
        _event("someone-else", "NONE", sender="repo-maintainer", action="reopened"),
    )
    assert _runs(CONSUMER_INTAKE, "route", _event("stranske", "OWNER"))
    assert _evaluate(_condition(CONSUMER_INTAKE, "route"), _dispatch_event())
    assert _evaluate(_condition(CONSUMER_INTAKE, "route"), _dispatch_event(mode="chatgpt_sync"))


def test_consumer_intake_check_labels_keeps_downstream_eligibility_filters() -> None:
    path = CONSUMER_INTAKE
    trusted = _event("stranske", "OWNER", action="labeled")
    assert _runs(path, "check_labels", trusted)
    closed = _event("stranske", "OWNER", action="labeled")
    closed["event"]["issue"]["state"] = "closed"
    assert not _runs(path, "check_labels", closed)
    no_agent = _event("stranske", "OWNER", action="opened")
    assert not _evaluate_job(path, "check_labels", no_agent)
    assert _evaluate_job(path, "check_labels", _dispatch_event())
    assert _evaluate_job(path, "check_labels", _dispatch_event(mode="chatgpt_sync"))


def test_non_agent_label_by_maintainer_does_not_vouch_external_form_issue() -> None:
    """Non-agent labels from owner or maintainers must not vouch form-labeled external issues."""
    for sender in ("stranske", "repo-maintainer"):
        for label_name in ("wontfix", "agents:format"):
            external_event = _event(
                "someone-else",
                "NONE",
                sender=sender,
                action="labeled",
                label_name=label_name,
            )
            external_event["event"]["issue"]["labels"] = [{"name": "agent:codex"}]
            assert not _evaluate(_condition(ROOT_INTAKE, "normalize_inputs"), external_event)
            assert not _evaluate(_condition(CONSUMER_INTAKE, "route"), external_event)

        agent_vouch = _event(
            "someone-else",
            "NONE",
            sender=sender,
            action="labeled",
            label_name="agent:codex",
        )
        agent_vouch["event"]["issue"]["labels"] = [{"name": "agent:codex"}]
        assert _evaluate(_condition(ROOT_INTAKE, "normalize_inputs"), agent_vouch)
        assert _evaluate(_condition(CONSUMER_INTAKE, "route"), agent_vouch)


@pytest.mark.parametrize("event_name", ["issues", "issue_comment"])
@pytest.mark.parametrize("action", ["opened", "reopened", "labeled", "unlabeled"])
@pytest.mark.parametrize("association", ["NONE", "CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR"])
@pytest.mark.parametrize("sender", ["someone-else", "stranske", "stranske-automation-bot"])
def test_the_bridge_starts_nothing_for_an_outside_author(
    event_name: str, action: str, association: str, sender: str
) -> None:
    """Neither the event nor the person who labels the issue changes who wrote it."""
    event = _event("someone-else", association, sender=sender, action=action)
    event["event_name"] = event_name
    assert not _evaluate(_condition(BRIDGE, "bridge"), event)


def test_the_bridge_starts_for_trusted_authors_and_for_a_start_by_hand() -> None:
    condition = _condition(BRIDGE, "bridge")
    for login, association in (
        ("stranske", "OWNER"),
        ("a-member", "MEMBER"),
        ("stranske-automation-bot", "COLLABORATOR"),
        ("github-actions[bot]", "NONE"),
        ("agents-workflows-bot[bot]", "CONTRIBUTOR"),
        ("stranske-keepalive[bot]", "NONE"),
    ):
        for action in ("opened", "labeled"):
            assert _evaluate(condition, _event(login, association, action=action))
    assert not _evaluate(condition, _event("github-actions", "NONE"))
    assert _evaluate(condition, _dispatch_event())


def test_the_bridge_says_why_it_started_nothing() -> None:
    """A skipped job prints nothing, so a second job writes the reason and holds no permissions."""
    job = yaml.safe_load(BRIDGE.read_text())["jobs"]["not_started"]
    assert job["needs"] == "bridge"
    assert "always()" in job["if"] and "needs.bridge.result == 'skipped'" in job["if"]
    assert job["permissions"] == {}
    assert "GITHUB_STEP_SUMMARY" in job["steps"][0]["run"]
    assert "${{" not in job["steps"][0]["run"]
