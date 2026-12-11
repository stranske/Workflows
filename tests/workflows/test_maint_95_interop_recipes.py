from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/maint-95-interop-recipes.yml"
STATUS_CONFIG = ROOT / "config/interop_readers.json"


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _recipes_config() -> dict:
    return json.loads(STATUS_CONFIG.read_text(encoding="utf-8"))["recipes"]


def test_recipe_job_name_matches_the_status_config():
    config = _recipes_config()
    recipe_job = _workflow()["jobs"].get("recipe", {})

    assert WORKFLOW.name == config["workflow"]
    assert recipe_job.get("name") == config["job_prefix"] + "${{ matrix.recipe }}"


def test_unattended_triggers_cover_the_counted_events():
    workflow = _workflow()
    # PyYAML's YAML 1.1 loader parses the unquoted GitHub Actions key `on` as True.
    triggers = workflow.get("on", workflow.get(True, {}))

    assert set(_recipes_config()["unattended_events"]) <= triggers.keys()
    assert triggers["push"]["branches"] == ["main"]
    assert "schedule" in triggers


def test_recipe_step_runs_the_runner_without_template_expansion():
    steps = _workflow()["jobs"]["recipe"]["steps"]
    run_step = next(step for step in steps if "scripts/run_recipe.py" in step.get("run", ""))

    assert run_step["env"]["RECIPE"] == "${{ matrix.recipe }}"
    assert '"recipes/${RECIPE}.json"' in run_step["run"]
    assert "${{" not in run_step["run"]
