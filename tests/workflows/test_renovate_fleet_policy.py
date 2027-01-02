import json
import tomllib
from pathlib import Path

import pytest
from scripts import sync_dev_dependencies as sdd
from scripts.list_registered_consumer_repos import extract_repos

PRESET_PATH = Path(__file__).resolve().parents[2] / "renovate-presets" / "fleet.json"
REPO_ROOT = PRESET_PATH.parents[1]


def _preset() -> dict:
    return json.loads(PRESET_PATH.read_text(encoding="utf-8"))


def _rule(preset: dict, **expected: object) -> dict:
    matches = [
        rule
        for rule in preset["packageRules"]
        if all(rule.get(key) == value for key, value in expected.items())
    ]
    assert len(matches) == 1
    return matches[0]


def test_fleet_renovate_intake_budget_is_bounded_to_the_weekly_window() -> None:
    preset = _preset()

    assert preset["timezone"] == "America/Chicago"
    # The window must be wider than the gap between Mend's hosted runs. On 11-23 all three
    # sampled consumer dashboards were edited at 06:38-06:39Z and next at 11:56Z or later, so
    # no run fell inside the old 4-hour window (01:00-05:00 Chicago = 07:00-11:00Z) and no
    # branch moved that week. The widest edit gap seen 11-15..11-28 was about 12h; all of
    # Monday (24h) covers it. Intake stays bounded by the hourly and concurrency limits.
    assert preset["schedule"] == ["on monday"]
    assert preset["commitHourlyLimit"] == 2
    assert preset["prConcurrentLimit"] == 3
    assert preset["branchConcurrentLimit"] == 3
    # Consumer Gate runs only on pull_request, so a Renovate branch push gets no checks of its
    # own (only Renovate's internal stability-days status). "not-pending" therefore waited
    # forever for checks that only a PR starts: consumers opened 0 Renovate PRs from 08-01
    # to 11-28 while their branches kept being refreshed. Open the PR at once.
    assert preset["prCreation"] == "immediate"
    assert preset["minimumReleaseAge"] == "3 days"


def _assert_github_actions_digest_pin_skips_release_age(preset: dict) -> None:
    digest_pin = _rule(
        preset,
        matchManagers=["github-actions"],
        matchUpdateTypes=["digest", "pin"],
    )
    minor_patch = _rule(
        preset,
        matchManagers=["github-actions"],
        matchUpdateTypes=["minor", "patch"],
    )

    assert "minimumReleaseAge" in digest_pin and digest_pin["minimumReleaseAge"] is None
    assert minor_patch["minimumReleaseAge"] == preset["minimumReleaseAge"] == "3 days"
    assert "6540" in digest_pin["description"]


def test_trusted_action_digests_are_grouped() -> None:
    preset = _preset()
    digest_pin = _rule(
        preset,
        matchManagers=["github-actions"],
        matchUpdateTypes=["digest", "pin"],
    )
    minor_patch = _rule(
        preset,
        matchManagers=["github-actions"],
        matchUpdateTypes=["minor", "patch"],
    )

    for rule in (digest_pin, minor_patch):
        assert rule["groupName"] == "github-actions"
        assert rule["automerge"] is True


def test_action_digests_do_not_wait_for_a_release_age() -> None:
    _assert_github_actions_digest_pin_skips_release_age(_preset())


def test_deliberate_break_github_actions_digest_without_null_fails_release_age_policy() -> None:
    """Acceptance deliberate-break: dropping minimumReleaseAge: null lets digests inherit the 3-day wait."""
    preset = _preset()
    digest_pin = _rule(
        preset,
        matchManagers=["github-actions"],
        matchUpdateTypes=["digest", "pin"],
    )
    digest_pin.pop("minimumReleaseAge", None)
    with pytest.raises(AssertionError):
        _assert_github_actions_digest_pin_skips_release_age(preset)


def test_fleet_preset_keeps_workflows_owned_dev_tool_pins_out_of_renovate() -> None:
    rule = _rule(_preset(), enabled=False)

    assert rule["matchPackageNames"] == [
        "ruff",
        "black",
        "mypy",
        "pytest",
        "pytest-cov",
        "pytest-xdist",
        "coverage",
        "isort",
        "docformatter",
    ]


def test_vulnerability_alerts_bypass_routine_intake_delays() -> None:
    alerts = _preset()["vulnerabilityAlerts"]

    assert alerts == {
        "schedule": [],
        "minimumReleaseAge": None,
        "prCreation": "immediate",
    }


def test_major_updates_stay_visible_but_require_dashboard_approval() -> None:
    preset = _preset()
    rule = _rule(preset, matchUpdateTypes=["major"])

    assert preset["dependencyDashboard"] is True
    assert rule["dependencyDashboardApproval"] is True
    assert rule["automerge"] is False


def test_lock_file_maintenance_has_the_same_explicit_weekly_cadence() -> None:
    lock_maintenance = _preset()["lockFileMaintenance"]

    assert lock_maintenance == {
        "enabled": True,
        "groupName": "weekly lock file maintenance",
        "schedule": _preset()["schedule"],
    }


def test_python_lock_refreshes_do_not_share_a_branch_with_npm_and_cargo() -> None:
    """renovate/stability-days is one status per branch, so an npm or cargo entry, which keeps
    the Renovate age check, holds every Python refresh that shares its branch."""
    preset = _preset()

    def effective(manager: str) -> dict:
        config = dict(preset["lockFileMaintenance"])
        config["minimumReleaseAge"] = preset["minimumReleaseAge"]
        for rule in preset["packageRules"]:  # Renovate applies matching rules in order
            if "lockFileMaintenance" in rule.get("matchUpdateTypes", []) and manager in rule.get(
                "matchManagers", []
            ):
                config.update({k: v for k, v in rule.items() if not k.startswith("match")})
        return config

    python = [effective("pip-compile"), effective("pep621")]
    other = [effective("npm"), effective("cargo")]
    assert {c["groupName"] for c in python} == {"weekly lock file maintenance"}
    assert {c["groupName"] for c in other} == {"weekly npm and cargo lock file maintenance"}
    assert {c["minimumReleaseAge"] for c in python} == {None}
    assert {c["minimumReleaseAge"] for c in other} == {"3 days"}


def test_native_automerge_is_limited_to_repos_that_require_the_gate() -> None:
    """#7003: GitHub's native auto-merge ignores the optional pending Gate / gate placeholder.

    Renovate's own merge waits for it, so a repository that is not known to require its Gate,
    a newly registered one included, must get platformAutomerge: false.
    """
    preset = _preset()

    def native_automerge(repo: str) -> bool:
        value = preset.get("platformAutomerge", True)  # Renovate's default
        for rule in preset["packageRules"]:  # Renovate applies matching rules in order
            if "platformAutomerge" in rule:
                assert {key for key in rule if key.startswith("match")} == {"matchRepositories"}
                if repo in rule["matchRepositories"]:
                    value = rule["platformAutomerge"]
        return value

    repos = extract_repos(REPO_ROOT / ".github/workflows/maint-68-sync-consumer-repos.yml")
    assert {"stranske/Manager-Database", "stranske/Manager-Diagnostics"} <= set(repos)
    # main of these required the Gate on 2027-01-01 (branch protection or a ruleset).
    assert {
        repo
        for repo in [*repos, "stranske/Workflows", "stranske/newly-registered"]
        if native_automerge(repo)
    } == {
        "stranske/Workflows",
        "stranske/Inv-Man-Intake",
        "stranske/Travel-Plan-Permission",
        "stranske/Ready",
        "stranske/Pension-Data",
        "stranske/trip-planner",
        "stranske/Portable-Alpha-Extension-Model",
    }
    # ignoreTests would let Renovate's own merge ignore the placeholder too.
    for config in (preset, *preset["packageRules"]):
        assert not config.get("ignoreTests")


def test_workflows_and_consumer_entrypoints_share_the_bounded_fleet_policy() -> None:
    expected_preset = "github>stranske/Workflows//renovate-presets/fleet"
    entrypoints = (
        REPO_ROOT / "renovate.json",
        REPO_ROOT / "templates" / "consumer-repo" / ".github" / "renovate.json",
    )

    for entrypoint in entrypoints:
        config = json.loads(entrypoint.read_text(encoding="utf-8"))
        assert config["extends"] == [expected_preset]

    preset = _preset()
    assert preset["prConcurrentLimit"] == preset["branchConcurrentLimit"] == 3


def test_workflows_dependency_updates_preserve_reviewed_runtime_and_packets() -> None:
    config = json.loads((REPO_ROOT / "renovate.json").read_text())
    assert "config/verify_paired/**" in config["ignorePaths"]
    assert ".github/actions/trial-codex-cli/**" in config["ignorePaths"]
    trial_freeze = _rule(
        config,
        matchFileNames=[".github/actions/trial-codex-cli/**"],
        enabled=False,
    )
    assert set(trial_freeze) <= {"description", "matchFileNames", "enabled"}
    runtime = _rule(
        config,
        matchManagers=["github-actions"],
        matchPackageNames=["actions/python-versions", "python"],
    )
    assert runtime["allowedVersions"] == "<3.15"


def test_workflows_renovate_excludes_the_verifier_codex_cli() -> None:
    config = json.loads((REPO_ROOT / "renovate.json").read_text(encoding="utf-8"))
    verifier_path = ".github/actions/verifier-codex-cli/**"

    assert verifier_path in config["ignorePaths"]
    verifier_rule = _rule(config, matchManagers=["npm"], matchFileNames=[verifier_path])
    assert verifier_rule["enabled"] is False
    assert set(verifier_rule) <= {"description", "matchManagers", "matchFileNames", "enabled"}


def test_workflows_has_no_private_pr_creation_override() -> None:
    """The fleet preset is the one writer of prCreation; Workflows used to override it alone."""
    workflows_config = json.loads((REPO_ROOT / "renovate.json").read_text(encoding="utf-8"))
    rules = workflows_config.get("packageRules", [])
    assert all("prCreation" not in rule for rule in rules)
    assert "prCreation" not in workflows_config


def test_fleet_python_runtime_stays_inside_policy() -> None:
    """2026-12-03: the non-major group auto-merged trip-planner#2092 (Python 3.14 -> 3.15, a "minor" update to
    Renovate), which put trip-planner past every hosted agent runner's Python. The cap follows CI_PYTHON_VERSION.
    """
    preset = _preset()
    env = dict(
        line.split("=", 1)
        for line in (REPO_ROOT / ".github/workflows/ci-python-versions.env")
        .read_text()
        .splitlines()
        if line and not line.startswith("#")
    )
    # Cap at the primary runtime, not the newest tested one: 3.15 is an added CI leg, and
    # raising the cap would let Renovate rewrite the fleet's 3.14 pins to 3.15.
    major, minor = map(int, env["CI_PYTHON_VERSION"].split("."))
    cap = _rule(
        preset,
        matchPackageNames=["python", "actions/python-versions"],
        allowedVersions=f"<{major}.{minor + 1}",
    )
    assert "matchRepositories" not in cap
    names = [rule.get("groupName") for rule in preset["packageRules"]]
    assert preset["packageRules"].index(cap) > names.index("non-major updates")
    trip = _rule(
        preset,
        matchRepositories=["stranske/trip-planner"],
        matchPackageNames=["python", "actions/python-versions"],
    )
    assert trip["allowedVersions"] == "<3.16"
    assert preset["packageRules"].index(trip) > preset["packageRules"].index(cap)


def test_backup_runtime_jobs_are_not_bumped_away() -> None:
    """Orchestrator#1947 carried 3.13 -> 3.14 for the only whole-suite 3.13 job in that repo."""
    preset = _preset()
    keep = _rule(preset, matchCurrentValue="3.13")
    assert keep["allowedVersions"] == "<3.14"
    assert set(keep["matchPackageNames"]) == {"python", "actions/python-versions"}
    # The last matching rule wins, so this must follow the fleet cap it narrows.
    cap = _rule(preset, allowedVersions="<3.15")
    assert preset["packageRules"].index(keep) > preset["packageRules"].index(cap)


def test_lock_refresh_age_limit_lives_in_uv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#6136: Renovate's age check can never clear on a whole-lock refresh, so the preset
    drops it for lock maintenance only and uv enforces the same age instead.
    The two settings are one change: the preset may drop its own age check only while the
    sync rule writes the same limit into the product pyproject.toml.
    """
    preset = _preset()
    limit = preset["minimumReleaseAge"]
    assert limit == "3 days"

    # Renovate side: lock maintenance and grouped github-actions digest/pin drop the age.
    dropped = [
        rule
        for rule in preset["packageRules"]
        if "minimumReleaseAge" in rule and rule["minimumReleaseAge"] is None
    ]
    assert len(dropped) == 2
    lock_rule = _rule(
        preset,
        matchManagers=["pip-compile", "pep621"],
        matchUpdateTypes=["lockFileMaintenance"],
        minimumReleaseAge=None,
    )
    assert lock_rule["matchUpdateTypes"] == ["lockFileMaintenance"]
    actions_digest = _rule(
        preset,
        matchManagers=["github-actions"],
        matchUpdateTypes=["digest", "pin"],
        minimumReleaseAge=None,
    )
    assert actions_digest["groupName"] == "github-actions"
    rule = lock_rule
    # requirements.lock and uv.lock share one refresh branch, and both resolve through uv.
    assert rule["matchManagers"] == ["pip-compile", "pep621"]
    assert set(rule) <= {
        "description",
        "matchRepositories",
        "matchManagers",
        "matchUpdateTypes",
        "minimumReleaseAge",
    }
    assert preset["vulnerabilityAlerts"]["minimumReleaseAge"] is None
    assert "minimumReleaseAge" not in preset["lockFileMaintenance"]

    # uv side: the sync rule writes the same limit, exempting Workflows-pinned dev tools.
    assert limit == sdd.UV_EXCLUDE_NEWER
    # Drive the sync rule's real entry point, as Maint 52 runs it in each product.
    pin_file = tmp_path / "autofix-versions.env"
    pin_file.write_text("RUFF_VERSION=0.1.0\n", encoding="utf-8")
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(
        '[project]\nname = "product"\nversion = "0"\n\n'
        '[project.optional-dependencies]\ndev = ["ruff==0.1.0"]\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    assert sdd.main(["--check", "--pin-file", str(pin_file)]) == 1
    assert sdd.main(["--apply", "--pin-file", str(pin_file)]) == 0
    assert sdd.main(["--check", "--pin-file", str(pin_file)]) == 0
    uv = tomllib.loads(pyproject.read_text(encoding="utf-8"))["tool"]["uv"]
    assert uv["exclude-newer"] == limit
    tools = {name for names in sdd.TOOL_MAPPING.values() for name in names}
    assert uv["exclude-newer-package"] == dict.fromkeys(tools, False)
    assert sdd.sync_uv_age_limit(pyproject, apply=True) == ([], [])

    # Every checked-in product pyproject template carries the limit.
    for template in (
        REPO_ROOT / "pyproject.toml",
        REPO_ROOT / "templates" / "integration-repo" / "pyproject.toml",
    ):
        assert sdd.sync_uv_age_limit(template, apply=False) == ([], []), template


def test_uv_age_limit_sync_preserves_an_existing_uv_table(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(
        '[project]\nname = "product"\nversion = "0"\n\n'
        '[tool.uv]\nexclude-newer = "2026-01-01T00:00:00Z"\n'
        'exclude-newer-package = { "local-pkg" = false }\n'
        'index-strategy = "first-index"\n\n[tool.ruff]\nline-length = 100\n',
        encoding="utf-8",
    )
    changes, errors = sdd.sync_uv_age_limit(pyproject, apply=True)
    assert errors == []
    assert changes
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    uv = data["tool"]["uv"]
    assert uv["exclude-newer"] == sdd.UV_EXCLUDE_NEWER
    assert uv["exclude-newer-package"]["local-pkg"] is False
    assert uv["exclude-newer-package"]["ruff"] is False
    assert uv["index-strategy"] == "first-index"
    assert data["tool"]["ruff"] == {"line-length": 100}
