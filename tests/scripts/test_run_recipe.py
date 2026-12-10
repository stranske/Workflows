"""Tests for scripts/run_recipe.py and recipes/fee-path.json."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from scripts import run_recipe

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNNER = REPO_ROOT / "scripts" / "run_recipe.py"
FEE_PATH_RECIPE = REPO_ROOT / "recipes" / "fee-path.json"


def _write_json(path: Path, payload: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def _make_step_repo(root: Path, module_name: str, code: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / f"{module_name}.py").write_text(code, encoding="utf-8")
    return root


def _base_two_step_recipe(recipe_id: str = "sample-chain") -> dict[str, Any]:
    return {
        "schema_version": "recipe/v1",
        "id": recipe_id,
        "title": "Two-step sample chain",
        "stage": "fixtures",
        "steps": [
            {
                "id": "a",
                "repo": "example/step-a",
                "ref": "main",
                "extras": [],
                "module": "step_a",
                "args": ["--out", "{out}", "--in", "data/input.txt"],
                "inputs": ["data/input.txt"],
            },
            {
                "id": "b",
                "repo": "example/step-b",
                "ref": "main",
                "extras": [],
                "module": "step_b",
                "args": ["--from", "{step:a}/value.txt", "--out", "{out}/page.html"],
                "inputs": [],
            },
        ],
        "expect": [
            {
                "step": "b",
                "file": "page.html",
                "contains": "value 42",
            }
        ],
    }


def _invoke_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(RUNNER), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_two_step_recipe_chains_output_folders(tmp_path: Path) -> None:
    repo_a = _make_step_repo(
        tmp_path / "repo_a",
        "step_a",
        """
import argparse
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--out", required=True)
parser.add_argument("--in", dest="inp", required=True)
ns = parser.parse_args()
text = Path(ns.inp).read_text(encoding="utf-8").strip()
(Path(ns.out) / "value.txt").write_text(text, encoding="utf-8")
print("step_a_ok")
""",
    )
    input_file = repo_a / "data" / "input.txt"
    input_file.parent.mkdir(parents=True, exist_ok=True)
    input_file.write_text("42\n", encoding="utf-8")
    expected_sha = hashlib.sha256(input_file.read_bytes()).hexdigest()

    repo_b = _make_step_repo(
        tmp_path / "repo_b",
        "step_b",
        """
import argparse
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--from", dest="src", required=True)
parser.add_argument("--out", required=True)
ns = parser.parse_args()
val = Path(ns.src).read_text(encoding="utf-8").strip()
Path(ns.out).write_text(f"<p>value {val}</p>", encoding="utf-8")
print("step_b_ok")
""",
    )

    recipe_path = _write_json(tmp_path / "sample-chain.json", _base_two_step_recipe())
    out_dir = tmp_path / "run-out"

    proc = _invoke_cli(
        str(recipe_path),
        "--out",
        str(out_dir),
        "--checkout",
        f"example/step-a={repo_a}",
        "--checkout",
        f"example/step-b={repo_b}",
        "--python",
        f"example/step-a={sys.executable}",
        "--python",
        f"example/step-b={sys.executable}",
    )

    assert proc.returncode == 0, proc.stderr
    assert (out_dir / "steps" / "a" / "value.txt").read_text(encoding="utf-8") == "42"
    assert (out_dir / "steps" / "b" / "page.html").read_text(encoding="utf-8") == "<p>value 42</p>"

    record = json.loads((out_dir / "recipe-run.json").read_text(encoding="utf-8"))
    assert record["schema_version"] == "recipe-run/v1"
    assert record["recipe_id"] == "sample-chain"
    assert record["recipe_sha256"] == hashlib.sha256(recipe_path.read_bytes()).hexdigest()
    assert record["status"] == "passed"
    assert record["first_failure"] is None

    steps_by_id = {step["id"]: step for step in record["steps"]}
    assert steps_by_id["a"]["status"] == "passed"
    assert steps_by_id["a"]["exit_code"] == 0
    assert steps_by_id["a"]["commit"] is None
    assert steps_by_id["a"]["inputs"] == [{"path": "data/input.txt", "sha256": expected_sha}]
    assert steps_by_id["b"]["status"] == "passed"
    assert steps_by_id["b"]["exit_code"] == 0
    assert record["expect"] == [
        {"step": "b", "file": "page.html", "contains": "value 42", "ok": True}
    ]


def test_failing_step_stops_the_recipe_and_names_it(tmp_path: Path) -> None:
    repo_a = _make_step_repo(
        tmp_path / "repo_a",
        "step_a",
        """
import sys
for i in range(25):
    print(f"stderr line {i}", file=sys.stderr)
raise SystemExit(3)
""",
    )
    (repo_a / "data").mkdir(parents=True, exist_ok=True)
    (repo_a / "data" / "input.txt").write_text("42\n", encoding="utf-8")

    sentinel = tmp_path / "step_b_ran.txt"
    repo_b = _make_step_repo(
        tmp_path / "repo_b",
        "step_b",
        f"""
from pathlib import Path
Path({str(sentinel)!r}).write_text("ran", encoding="utf-8")
""",
    )

    recipe_path = _write_json(tmp_path / "sample-chain.json", _base_two_step_recipe())
    out_dir = tmp_path / "run-out"

    proc = _invoke_cli(
        str(recipe_path),
        "--out",
        str(out_dir),
        "--checkout",
        f"example/step-a={repo_a}",
        "--checkout",
        f"example/step-b={repo_b}",
        "--python",
        f"example/step-a={sys.executable}",
        "--python",
        f"example/step-b={sys.executable}",
    )

    assert proc.returncode == 1
    assert not sentinel.exists()

    step_b_dir = out_dir / "steps" / "b"
    assert not step_b_dir.exists() or not any(step_b_dir.iterdir())

    record = json.loads((out_dir / "recipe-run.json").read_text(encoding="utf-8"))
    assert record["status"] == "failed"
    assert record["first_failure"]["step"] == "a"
    assert record["first_failure"]["at"] == "run"
    assert "stderr line 24" in record["first_failure"]["detail"]
    assert "stderr line 5" in record["first_failure"]["detail"]
    assert "stderr line 4" not in record["first_failure"]["detail"]

    steps_by_id = {step["id"]: step for step in record["steps"]}
    assert steps_by_id["a"]["status"] == "failed"
    assert steps_by_id["a"]["failed_at"] == "run"
    assert steps_by_id["a"]["exit_code"] == 3
    assert steps_by_id["b"]["status"] == "not_run"
    assert steps_by_id["b"]["exit_code"] is None


def test_unmet_expectation_fails_the_recipe(tmp_path: Path) -> None:
    repo_a = _make_step_repo(
        tmp_path / "repo_a",
        "step_a",
        """
import argparse
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--out", required=True)
parser.add_argument("--in", dest="inp", required=True)
ns = parser.parse_args()
(Path(ns.out) / "value.txt").write_text("99", encoding="utf-8")
""",
    )
    (repo_a / "data").mkdir(parents=True, exist_ok=True)
    (repo_a / "data" / "input.txt").write_text("99\n", encoding="utf-8")

    repo_b = _make_step_repo(
        tmp_path / "repo_b",
        "step_b",
        """
import argparse
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--from", dest="src", required=True)
parser.add_argument("--out", required=True)
ns = parser.parse_args()
val = Path(ns.src).read_text(encoding="utf-8").strip()
Path(ns.out).write_text(f"<p>value {val}</p>", encoding="utf-8")
""",
    )

    recipe_path = _write_json(tmp_path / "sample-chain.json", _base_two_step_recipe())
    out_dir = tmp_path / "run-out"

    proc = _invoke_cli(
        str(recipe_path),
        "--out",
        str(out_dir),
        "--checkout",
        f"example/step-a={repo_a}",
        "--checkout",
        f"example/step-b={repo_b}",
        "--python",
        f"example/step-a={sys.executable}",
        "--python",
        f"example/step-b={sys.executable}",
    )

    assert proc.returncode == 1
    record = json.loads((out_dir / "recipe-run.json").read_text(encoding="utf-8"))
    assert record["status"] == "failed"
    assert record["first_failure"]["step"] == "b"
    assert record["first_failure"]["at"] == "expect"
    assert [step["status"] for step in record["steps"]] == ["passed", "passed"]
    assert record["expect"][0]["ok"] is False


def test_missing_input_fails_before_the_step_runs(tmp_path: Path) -> None:
    sentinel = tmp_path / "step_a_ran.txt"
    repo_a = _make_step_repo(
        tmp_path / "repo_a",
        "step_a",
        f"""
from pathlib import Path
Path({str(sentinel)!r}).write_text("ran", encoding="utf-8")
""",
    )
    repo_b = _make_step_repo(tmp_path / "repo_b", "step_b", "print('b')\n")

    recipe_path = _write_json(tmp_path / "sample-chain.json", _base_two_step_recipe())
    out_dir = tmp_path / "run-out"

    proc = _invoke_cli(
        str(recipe_path),
        "--out",
        str(out_dir),
        "--checkout",
        f"example/step-a={repo_a}",
        "--checkout",
        f"example/step-b={repo_b}",
        "--python",
        f"example/step-a={sys.executable}",
        "--python",
        f"example/step-b={sys.executable}",
    )

    assert proc.returncode == 1
    assert not sentinel.exists()

    record = json.loads((out_dir / "recipe-run.json").read_text(encoding="utf-8"))
    assert record["status"] == "failed"
    assert record["first_failure"]["step"] == "a"
    assert record["first_failure"]["at"] == "inputs"

    steps_by_id = {step["id"]: step for step in record["steps"]}
    assert steps_by_id["a"]["status"] == "failed"
    assert steps_by_id["a"]["failed_at"] == "inputs"
    assert steps_by_id["a"]["exit_code"] is None
    assert steps_by_id["a"]["argv"] is None
    assert steps_by_id["b"]["status"] == "not_run"


@pytest.mark.parametrize(
    ("case_name", "filename", "mutator", "expected_fragment"),
    [
        (
            "command_key",
            "sample-chain.json",
            lambda r: r["steps"][0].__setitem__("command", "echo hi"),
            "command",
        ),
        (
            "forward_step_placeholder",
            "sample-chain.json",
            lambda r: r["steps"][0]["args"].append("{step:b}"),
            "earlier step",
        ),
        (
            "duplicate_step_id",
            "sample-chain.json",
            lambda r: r["steps"][1].__setitem__("id", "a"),
            "duplicate step id",
        ),
        (
            "shell_module_name",
            "sample-chain.json",
            lambda r: r["steps"][0].__setitem__("module", "bash -c x"),
            "module",
        ),
        (
            "id_filename_mismatch",
            "other-name.json",
            lambda r: None,
            "file name",
        ),
    ],
)
def test_check_refuses_invalid_recipes(
    tmp_path: Path,
    case_name: str,
    filename: str,
    mutator: Any,
    expected_fragment: str,
) -> None:
    recipe = _base_two_step_recipe()
    mutator(recipe)
    recipe_path = _write_json(tmp_path / filename, recipe)

    proc = _invoke_cli("--check", str(recipe_path))
    combined = (proc.stdout + proc.stderr).lower()

    assert proc.returncode == 2, f"{case_name}: expected exit 2, got {proc.returncode}"
    assert (
        expected_fragment.lower() in combined
    ), f"{case_name}: expected {expected_fragment!r} in output:\n{combined}"


def test_fee_path_recipe_is_valid_and_ordered() -> None:
    recipe = run_recipe.load_recipe(FEE_PATH_RECIPE)

    assert recipe["schema_version"] == "recipe/v1"
    assert recipe["id"] == "fee-path"
    assert recipe["stage"] == "real_documents"

    assert [(s["repo"], s["module"]) for s in recipe["steps"]] == [
        ("stranske/Doc-Lineage", "doc_lineage.cli"),
        ("stranske/Inv-Man-Intake", "inv_man_intake.cli.ingest"),
        ("stranske/Manager-Mosaic", "manager_mosaic.importer"),
        ("stranske/Deliverable-Render", "deliverable_render.cli.render_html"),
    ]

    for step in recipe["steps"]:
        for arg in step["args"]:
            assert not arg.endswith(".sh"), f"shell script argument forbidden: {arg}"

    contains_values = [entry["contains"] for entry in recipe["expect"] if "contains" in entry]
    assert "Sources differ" in contains_values
    assert (
        "176555769998f0823e4e3cc7545d3f65a327cdfa0f8ab6abbecb19b300db1dc3.pdf#page=3"
        in contains_values
    )
    assert (
        "7b1a46c2df6ab3663296d3d5a8603f24418d80a037697328db5e927040b54cc3.pdf#page=4"
        in contains_values
    )


def test_non_empty_out_dir_exits_two_without_running(tmp_path: Path) -> None:
    sentinel = tmp_path / "ran.txt"
    repo_a = _make_step_repo(
        tmp_path / "repo_a",
        "step_a",
        f"from pathlib import Path\nPath({str(sentinel)!r}).write_text('x', encoding='utf-8')\n",
    )
    (repo_a / "data").mkdir(parents=True, exist_ok=True)
    (repo_a / "data" / "input.txt").write_text("42\n", encoding="utf-8")
    repo_b = _make_step_repo(tmp_path / "repo_b", "step_b", "print('b')\n")

    recipe_path = _write_json(tmp_path / "sample-chain.json", _base_two_step_recipe())
    out_dir = tmp_path / "non-empty"
    out_dir.mkdir()
    (out_dir / "existing.txt").write_text("keep", encoding="utf-8")

    proc = _invoke_cli(
        str(recipe_path),
        "--out",
        str(out_dir),
        "--checkout",
        f"example/step-a={repo_a}",
        "--checkout",
        f"example/step-b={repo_b}",
        "--python",
        f"example/step-a={sys.executable}",
        "--python",
        f"example/step-b={sys.executable}",
    )

    assert proc.returncode == 2
    assert not sentinel.exists()
    assert not (out_dir / "recipe-run.json").exists()


def test_stdout_expectation_and_checkout_placeholder(tmp_path: Path) -> None:
    repo_a = _make_step_repo(
        tmp_path / "repo_a",
        "step_a",
        """
import argparse, json
parser = argparse.ArgumentParser()
parser.add_argument("--checkout", required=True)
ns = parser.parse_args()
print(json.dumps({"checkout": ns.checkout, "discrepancies": 1}))
""",
    )
    recipe = {
        "schema_version": "recipe/v1",
        "id": "stdout-check",
        "title": "Stdout and checkout placeholder check",
        "stage": "fixtures",
        "steps": [
            {
                "id": "a",
                "repo": "example/step-a",
                "ref": "main",
                "extras": [],
                "module": "step_a",
                "args": ["--checkout", "{checkout}"],
                "inputs": [],
            }
        ],
        "expect": [{"step": "a", "stdout_contains": '"discrepancies": 1'}],
    }
    recipe_path = _write_json(tmp_path / "stdout-check.json", recipe)
    out_dir = tmp_path / "out"

    proc = _invoke_cli(
        str(recipe_path),
        "--out",
        str(out_dir),
        "--checkout",
        f"example/step-a={repo_a}",
        "--python",
        f"example/step-a={sys.executable}",
    )

    assert proc.returncode == 0, proc.stderr
    record = json.loads((out_dir / "recipe-run.json").read_text(encoding="utf-8"))
    assert record["status"] == "passed"
    assert record["steps"][0]["argv"][-1] == str(repo_a.resolve())
    assert record["expect"] == [{"step": "a", "stdout_contains": '"discrepancies": 1', "ok": True}]
