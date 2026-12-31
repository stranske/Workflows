"""Tests for scripts/run_recipe.py and shipped recipes."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from scripts import run_recipe

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNNER = REPO_ROOT / "scripts" / "run_recipe.py"
FEE_PATH_RECIPE = REPO_ROOT / "recipes" / "fee-path.json"
RETURNS_PATH_RECIPE = REPO_ROOT / "recipes" / "returns-path.json"
IDENTITY_PATH_RECIPE = REPO_ROOT / "recipes" / "identity-path.json"


def _write_json(path: Path, payload: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def _make_step_repo(root: Path, module_name: str, code: str) -> Path:
    module_path = root.joinpath(*module_name.split(".")).with_suffix(".py")
    module_path.parent.mkdir(parents=True, exist_ok=True)
    module_path.write_text(code, encoding="utf-8")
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
    assert not step_b_dir.exists()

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


def test_identity_path_recipe_is_valid_and_ordered() -> None:
    recipe = run_recipe.load_recipe(IDENTITY_PATH_RECIPE)

    assert recipe["schema_version"] == "recipe/v1"
    assert recipe["id"] == "identity-path"
    assert recipe["stage"] == "real_documents"

    assert [(s["repo"], s["module"]) for s in recipe["steps"]] == [
        ("stranske/Manager-Database", "scripts.emit_reference_run"),
        ("stranske/Pension-Data", "pension_data.interop.resolve_report"),
    ]

    for step in recipe["steps"]:
        for arg in step["args"]:
            assert not arg.endswith(".sh"), f"shell script argument forbidden: {arg}"

    stdout_values = [
        entry["stdout_contains"] for entry in recipe["expect"] if "stdout_contains" in entry
    ]
    assert "resolved 4 of 62 (page_index 84)" in stdout_values


def test_returns_path_recipe_is_valid_and_ordered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recipe = run_recipe.load_recipe(RETURNS_PATH_RECIPE)

    assert recipe["schema_version"] == "recipe/v1"
    assert recipe["id"] == "returns-path"
    assert recipe["stage"] == "real_documents"
    assert recipe["title"] == (
        "TSP C Fund: 12 monthly returns read from public FRTIB reviews, "
        "annual return and volatility in Trend"
    )

    assert [(s["repo"], s["module"]) for s in recipe["steps"]] == [
        ("stranske/Inv-Man-Intake", "inv_man_intake.cli.ingest"),
        ("stranske/Trend_Model_Project", "trend_analysis.io.fact_set_metrics"),
        ("stranske/Deliverable-Render", "deliverable_render.cli.render_metrics"),
    ]
    intake, trend, render = recipe["steps"]
    assert intake["id"] == "inv-man-intake"
    assert trend["id"] == "trend"
    assert render["id"] == "deliverable-render"
    assert intake["ref"] == trend["ref"] == render["ref"] == "main"
    assert intake["extras"] == ["extraction-doc-lineage"]
    assert trend["extras"] == []
    assert render["extras"] == []

    inputs = intake["inputs"]
    assert len(inputs) == 13
    fixture_dir = "tests/fixtures/real_documents/frtib_c_fund"
    bundle = f"{fixture_dir}/bundle.json"
    months = [f"2025-{month:02}" for month in range(5, 13)]
    months += [f"2026-{month:02}" for month in range(1, 5)]
    assert inputs == [
        bundle,
        *(f"{fixture_dir}/frtib-ipr-{month}.pdf" for month in months),
    ]
    assert intake["args"] == [bundle, "--out", "{out}"]
    assert trend["args"] == ["{step:inv-man-intake}/facts.json", "--out", "{out}"]
    assert trend["inputs"] == []
    assert render["args"] == [
        "--metrics",
        "{step:trend}/facts.json",
        "--returns",
        "{step:inv-man-intake}/facts.json",
        "--document-root",
        "{step:inv-man-intake}",
        "--out",
        "{out}/return-statistics.html",
        "--title",
        "TSP C Fund: return statistics",
    ]
    assert render["inputs"] == []

    for step in recipe["steps"]:
        for arg in step["args"]:
            assert not arg.endswith(".sh"), f"shell script argument forbidden: {arg}"

    assert recipe["expect"] == [
        {
            "step": "inv-man-intake",
            "file": "facts.json",
            "contains": '"value": 0.1049',
        },
        {
            "step": "trend",
            "file": "metrics.json",
            "contains": "fund:tsp_c_fund",
        },
        {
            "step": "trend",
            "stdout_contains": (
                "fund:tsp_c_fund periods=12 frequency=M "
                "annual_return=0.3102503394 volatility=0.1341427293"
            ),
        },
        {
            "step": "deliverable-render",
            "file": "return-statistics.html",
            "contains": "Annual return, 1 year, net of fees, USD: 31.03%",
        },
        {
            "step": "deliverable-render",
            "file": "return-statistics.html",
            "contains": "Maximum drawdown, 1 year, net of fees, USD: 5.70%",
        },
        {
            "step": "deliverable-render",
            "file": "return-statistics.html",
            "contains": "source/frtib-ipr-2026-04.pdf#page=6",
        },
    ]

    def reject_subprocess(*args: Any, **kwargs: Any) -> None:
        pytest.fail("--check must validate the returns recipe without launching a subprocess")

    with monkeypatch.context() as offline_check:
        offline_check.setattr(subprocess, "Popen", reject_subprocess)
        assert run_recipe.main(["--check", str(RETURNS_PATH_RECIPE)]) == 0

    recipe["steps"].reverse()
    reversed_recipe_path = _write_json(tmp_path / RETURNS_PATH_RECIPE.name, recipe)
    proc = _invoke_cli("--check", str(reversed_recipe_path))
    assert proc.returncode == 2, proc.stderr
    assert "placeholder '{step:inv-man-intake}' must reference an earlier step" in proc.stderr


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.requires_network
@pytest.mark.parametrize("break_expectation", [False, True], ids=["unchanged", "wrong-return"])
def test_returns_path_recipe_real_run(tmp_path: Path, break_expectation: bool) -> None:
    _assert_returns_path_run(tmp_path, break_expectation)


@pytest.mark.parametrize("break_expectation", [False, True], ids=["unchanged", "wrong-return"])
def test_returns_path_recipe_with_local_steps(tmp_path: Path, break_expectation: bool) -> None:
    intake_repo = _make_step_repo(
        tmp_path / "intake",
        "inv_man_intake.cli.ingest",
        """
import sys
from pathlib import Path

bundle, out_flag, out = sys.argv[1:]
assert out_flag == "--out"
(Path(out) / "facts.json").write_text(Path(bundle).read_text(encoding="utf-8"), encoding="utf-8")
""",
    )
    trend_repo = _make_step_repo(
        tmp_path / "trend",
        "trend_analysis.io.fact_set_metrics",
        """
import json
import sys
from pathlib import Path

facts, out_flag, out = sys.argv[1:]
assert out_flag == "--out"
fact = json.loads(Path(facts).read_text(encoding="utf-8"))
fund = fact["fund"]
(Path(out) / "metrics.json").write_text(json.dumps({"fund": fund}), encoding="utf-8")
(Path(out) / "facts.json").write_text(json.dumps({"fund": fund}), encoding="utf-8")
print(f"{fund} periods=12 frequency=M annual_return=0.3102503394 volatility=0.1341427293")
""",
    )
    render_repo = _make_step_repo(
        tmp_path / "render",
        "deliverable_render.cli.render_metrics",
        """
import argparse
from pathlib import Path

parser = argparse.ArgumentParser()
for flag in ("--metrics", "--returns", "--document-root", "--out", "--title"):
    parser.add_argument(flag, required=True)
args = parser.parse_args()
assert Path(args.metrics).is_file() and Path(args.returns).is_file()
assert Path(args.document_root).is_dir()
Path(args.out).write_text(
    "Annual return, 1 year, net of fees, USD: 31.03%\\n"
    "Maximum drawdown, 1 year, net of fees, USD: 5.70%\\n"
    '<a href="source/frtib-ipr-2026-04.pdf#page=6">April 2026</a>\\n',
    encoding="utf-8",
)
""",
    )
    intake, _, _ = run_recipe.load_recipe(RETURNS_PATH_RECIPE)["steps"]
    bundle, *reviews = intake["inputs"]
    _write_json(intake_repo / bundle, {"fund": "fund:tsp_c_fund", "value": 0.1049})
    for review in reviews:
        (intake_repo / review).write_text("stub review\n", encoding="utf-8")

    _assert_returns_path_run(
        tmp_path,
        break_expectation,
        "--checkout",
        f"stranske/Inv-Man-Intake={intake_repo}",
        "--checkout",
        f"stranske/Trend_Model_Project={trend_repo}",
        "--checkout",
        f"stranske/Deliverable-Render={render_repo}",
        "--python",
        f"stranske/Inv-Man-Intake={sys.executable}",
        "--python",
        f"stranske/Trend_Model_Project={sys.executable}",
        "--python",
        f"stranske/Deliverable-Render={sys.executable}",
    )


def _assert_returns_path_run(tmp_path: Path, break_expectation: bool, *overrides: str) -> None:
    recipe_path = RETURNS_PATH_RECIPE
    if break_expectation:
        recipe = run_recipe.load_recipe(recipe_path)
        stdout_expectation = next(entry for entry in recipe["expect"] if "stdout_contains" in entry)
        stdout_expectation["stdout_contains"] = stdout_expectation["stdout_contains"].replace(
            "annual_return=0.3102503394", "annual_return=0.3102503395"
        )
        recipe_path = _write_json(tmp_path / recipe_path.name, recipe)

    out_dir = tmp_path / "run-out"
    out_dir.mkdir()
    proc = _invoke_cli(str(recipe_path), "--out", str(out_dir), *overrides)
    record_path = out_dir / "recipe-run.json"
    assert record_path.is_file(), proc.stderr
    record = json.loads(record_path.read_text(encoding="utf-8"))
    failure = record["first_failure"]

    if break_expectation:
        assert proc.returncode == 1, failure
        assert record["status"] == "failed", record
        assert failure is not None
        assert (failure["step"], failure["at"]) == ("trend", "expect"), failure
        assert "annual_return=0.3102503395" in failure["detail"], failure
        assert [entry["ok"] for entry in record["expect"]] == [True, True, False, True, True, True]
    else:
        assert proc.returncode == 0, failure
        assert record["status"] == "passed", record
        assert failure is None
        assert [entry["ok"] for entry in record["expect"]] == [True] * 6

    assert [(step["id"], step["status"], step["exit_code"]) for step in record["steps"]] == [
        ("inv-man-intake", "passed", 0),
        ("trend", "passed", 0),
        ("deliverable-render", "passed", 0),
    ]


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


def test_malformed_arg_diagnostics_are_bounded(tmp_path: Path) -> None:
    recipe = _base_two_step_recipe("many-braces")
    recipe["steps"][0]["args"] = ["}" * 500]
    recipe_path = _write_json(tmp_path / "many-braces.json", recipe)

    with pytest.raises(run_recipe.RecipeError) as exc_info:
        run_recipe.load_recipe(recipe_path)

    problems = exc_info.value.problems
    assert len(problems) == 500
    assert "args[0]" in problems[0]
    assert "offset 0" in problems[0]
    assert "offset 499" in problems[-1]
    assert sum(len(msg) for msg in problems) < 50_000


def test_check_reports_invalid_utf8_and_continues(tmp_path: Path) -> None:
    bad_utf8 = tmp_path / "bad-utf8.json"
    bad_utf8.write_bytes(b"\xff\xfe")

    other_bad = _base_two_step_recipe("wrong-id")
    other_bad_path = _write_json(tmp_path / "different-name.json", other_bad)

    proc = _invoke_cli("--check", str(bad_utf8), str(other_bad_path))
    assert proc.returncode == 2
    stderr_lower = proc.stderr.lower()
    assert "bad-utf8.json" in proc.stderr
    assert "utf-8" in stderr_lower
    assert "different-name.json" in proc.stderr
    assert "file name" in stderr_lower


def test_nul_in_args_rejected_while_empty_arg_allowed(tmp_path: Path) -> None:
    valid_recipe = _base_two_step_recipe("empty-arg")
    valid_recipe["steps"][0]["args"] = ["", "--out", "{out}"]
    valid_path = _write_json(tmp_path / "empty-arg.json", valid_recipe)
    assert run_recipe.load_recipe(valid_path)["id"] == "empty-arg"

    nul_recipe = _base_two_step_recipe("nul-arg")
    nul_recipe["steps"][0]["args"] = ["a\x00b", "--out", "{out}"]
    nul_path = _write_json(tmp_path / "nul-arg.json", nul_recipe)

    proc = _invoke_cli("--check", str(nul_path))
    assert proc.returncode == 2
    assert "nul" in proc.stderr.lower()


def test_recipe_bytes_hashed_from_single_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_a = _make_step_repo(tmp_path / "repo_a", "step_a", "print('ok')\n")
    recipe = {
        "schema_version": "recipe/v1",
        "id": "single-read",
        "title": "Single read hash check",
        "stage": "fixtures",
        "steps": [
            {
                "id": "a",
                "repo": "example/step-a",
                "ref": "main",
                "extras": [],
                "module": "step_a",
                "args": [],
                "inputs": [],
            }
        ],
        "expect": [{"step": "a", "stdout_contains": "ok"}],
    }
    recipe_path = _write_json(tmp_path / "single-read.json", recipe)
    original_bytes = recipe_path.read_bytes()
    expected_sha = hashlib.sha256(original_bytes).hexdigest()

    real_read_bytes = Path.read_bytes
    mutated = {"done": False}

    def _read_bytes_then_mutate(self: Path) -> bytes:
        data = real_read_bytes(self)
        if self == recipe_path and not mutated["done"]:
            mutated["done"] = True
            modified = dict(recipe, title="Modified after validation read")
            _write_json(recipe_path, modified)
        return data

    monkeypatch.setattr(Path, "read_bytes", _read_bytes_then_mutate)

    out_dir = tmp_path / "out"
    code, record = run_recipe.run_recipe(
        recipe_path,
        out_dir,
        checkouts={"example/step-a": repo_a},
        pythons={"example/step-a": sys.executable},
    )

    assert code == 0
    assert record["recipe_sha256"] == expected_sha
    assert hashlib.sha256(recipe_path.read_bytes()).hexdigest() != expected_sha


def test_unusable_work_path_fails_before_creating_out_dir(tmp_path: Path) -> None:
    recipe_path = _write_json(tmp_path / "sample-chain.json", _base_two_step_recipe())
    work_file = tmp_path / "work-is-a-file"
    work_file.write_text("not a dir", encoding="utf-8")
    out_dir = tmp_path / "should-not-exist"

    proc = _invoke_cli(str(recipe_path), "--out", str(out_dir), "--work", str(work_file))

    assert proc.returncode == 2
    assert not out_dir.exists()
    assert "--work" in proc.stderr


def test_reusing_work_dir_creates_fresh_venvs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_a = _make_step_repo(
        tmp_path / "repo_a",
        "step_a",
        """
import sys
from pathlib import Path
print("prefix=" + sys.prefix)
try:
    import stale_marker_mod
    print("LEAKED_MARKER")
except ImportError:
    print("CLEAN_VENV")
""",
    )
    recipe = {
        "schema_version": "recipe/v1",
        "id": "venv-iso",
        "title": "Venv isolation across shared work dir",
        "stage": "fixtures",
        "steps": [
            {
                "id": "a",
                "repo": "example/step-a",
                "ref": "main",
                "extras": [],
                "module": "step_a",
                "args": [],
                "inputs": [],
            }
        ],
        "expect": [{"step": "a", "stdout_contains": "CLEAN_VENV"}],
    }
    recipe_path = _write_json(tmp_path / "venv-iso.json", recipe)
    work_dir = tmp_path / "shared-work"

    real_run = subprocess.run
    venv_cmds: list[list[str]] = []

    def _patched_run(cmd: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(cmd, list) and len(cmd) >= 3 and cmd[1:3] == ["-m", "venv"]:
            venv_cmds.append(list(cmd))
        if isinstance(cmd, list) and len(cmd) >= 4 and cmd[1:4] == ["-m", "pip", "install"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="mock pip ok", stderr="")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", _patched_run)

    out1 = tmp_path / "out1"
    code1, _ = run_recipe.run_recipe(
        recipe_path, out1, work_dir=work_dir, checkouts={"example/step-a": repo_a}
    )
    assert code1 == 0
    assert len(venv_cmds) == 1
    assert "--clear" in venv_cmds[0]
    venv1_dir = Path(venv_cmds[0][-1])

    site_packages_dirs = list(venv1_dir.glob("**/site-packages"))
    assert site_packages_dirs, f"no site-packages found under {venv1_dir}"
    (site_packages_dirs[0] / "stale_marker_mod.py").write_text("X = 1\n", encoding="utf-8")

    out2 = tmp_path / "out2"
    code2, _ = run_recipe.run_recipe(
        recipe_path, out2, work_dir=work_dir, checkouts={"example/step-a": repo_a}
    )
    assert code2 == 0
    assert len(venv_cmds) == 2
    venv2_dir = Path(venv_cmds[1][-1])
    assert venv2_dir != venv1_dir
    assert "LEAKED_MARKER" not in (out2 / "logs" / "a.stdout.txt").read_text(encoding="utf-8")


def test_reusing_work_dir_creates_fresh_clones_and_shares_within_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    origin_repo = tmp_path / "origin-repo"
    _make_step_repo(origin_repo, "step_mod", "print('cloned_ok')\n")
    git_env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(
        ["git", "init", "-b", "main"], cwd=origin_repo, env=git_env, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "add", "."], cwd=origin_repo, env=git_env, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "commit", "-m", "init"],
        cwd=origin_repo,
        env=git_env,
        check=True,
        capture_output=True,
    )

    recipe = {
        "schema_version": "recipe/v1",
        "id": "clone-reuse",
        "title": "Clone reuse within run and fresh across runs",
        "stage": "fixtures",
        "steps": [
            {
                "id": "first",
                "repo": "example/local-repo",
                "ref": "main",
                "extras": [],
                "module": "step_mod",
                "args": [],
                "inputs": [],
            },
            {
                "id": "second",
                "repo": "example/local-repo",
                "ref": "main",
                "extras": [],
                "module": "step_mod",
                "args": [],
                "inputs": [],
            },
        ],
        "expect": [
            {"step": "first", "stdout_contains": "cloned_ok"},
            {"step": "second", "stdout_contains": "cloned_ok"},
        ],
    }
    recipe_path = _write_json(tmp_path / "clone-reuse.json", recipe)
    work_dir = tmp_path / "shared-work"

    real_run = subprocess.run
    clone_dests: list[str] = []

    def _patched_run(cmd: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(cmd, list) and len(cmd) >= 2 and cmd[0:2] == ["git", "clone"]:
            rewritten = [
                (
                    f"file://{origin_repo}"
                    if arg == "https://github.com/example/local-repo.git"
                    else arg
                )
                for arg in cmd
            ]
            clone_dests.append(rewritten[-1])
            return real_run(rewritten, *args, **kwargs)
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", _patched_run)

    code1, rec1 = run_recipe.run_recipe(
        recipe_path,
        tmp_path / "out1",
        work_dir=work_dir,
        pythons={"example/local-repo": sys.executable},
    )
    assert code1 == 0
    assert rec1["steps"][0]["commit"] is not None
    assert len(clone_dests) == 1  # shared between step 'first' and step 'second'

    code2, rec2 = run_recipe.run_recipe(
        recipe_path,
        tmp_path / "out2",
        work_dir=work_dir,
        pythons={"example/local-repo": sys.executable},
    )
    assert code2 == 0
    assert rec2["steps"][0]["commit"] == rec1["steps"][0]["commit"]
    assert len(clone_dests) == 2
    assert clone_dests[0] != clone_dests[1]


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="POSIX non-root permission test",
)
def test_unreadable_input_records_inputs_failure_and_preserves_prior_hashes(
    tmp_path: Path,
) -> None:
    repo_a = _make_step_repo(tmp_path / "repo_a", "step_a", "print('should not run')\n")
    data_dir = repo_a / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    good_file = data_dir / "good.txt"
    good_file.write_text("hello\n", encoding="utf-8")
    good_sha = hashlib.sha256(good_file.read_bytes()).hexdigest()
    secret_file = data_dir / "secret.txt"
    secret_file.write_text("hidden\n", encoding="utf-8")
    secret_file.chmod(0o000)

    repo_b = _make_step_repo(tmp_path / "repo_b", "step_b", "print('b')\n")

    recipe = _base_two_step_recipe("unreadable-input")
    recipe["steps"][0]["inputs"] = ["data/good.txt", "data/secret.txt"]
    recipe_path = _write_json(tmp_path / "unreadable-input.json", recipe)
    out_dir = tmp_path / "out"

    try:
        code, record = run_recipe.run_recipe(
            recipe_path,
            out_dir,
            checkouts={"example/step-a": repo_a, "example/step-b": repo_b},
            pythons={"example/step-a": sys.executable, "example/step-b": sys.executable},
        )
    finally:
        secret_file.chmod(0o644)

    assert code == 1
    assert (out_dir / "recipe-run.json").is_file()
    assert record["status"] == "failed"
    assert record["first_failure"]["step"] == "a"
    assert record["first_failure"]["at"] == "inputs"
    assert "unreadable input file" in record["first_failure"]["detail"]
    assert record["steps"][0]["status"] == "failed"
    assert record["steps"][0]["failed_at"] == "inputs"
    assert record["steps"][0]["inputs"] == [{"path": "data/good.txt", "sha256": good_sha}]
    assert record["steps"][1]["status"] == "not_run"


def test_timeout_terminates_helper_subprocess_before_finalizing(tmp_path: Path) -> None:
    helper_sentinel = tmp_path / "helper_wrote.txt"
    repo_a = _make_step_repo(
        tmp_path / "repo_a",
        "step_a",
        f"""
import subprocess, sys, time
helper_code = (
    "import time; from pathlib import Path; "
    "time.sleep(1.3); "
    "Path({str(helper_sentinel)!r}).write_text('late', encoding='utf-8')"
)
subprocess.Popen([sys.executable, "-c", helper_code])
time.sleep(10)
""",
    )
    repo_b = _make_step_repo(tmp_path / "repo_b", "step_b", "print('b')\n")

    recipe = _base_two_step_recipe("timeout-helper")
    recipe["steps"][0]["inputs"] = []
    recipe["steps"][0]["args"] = []
    recipe["steps"][0]["timeout_seconds"] = 1
    recipe_path = _write_json(tmp_path / "timeout-helper.json", recipe)
    out_dir = tmp_path / "out"

    code, record = run_recipe.run_recipe(
        recipe_path,
        out_dir,
        checkouts={"example/step-a": repo_a, "example/step-b": repo_b},
        pythons={"example/step-a": sys.executable, "example/step-b": sys.executable},
    )

    assert code == 1
    assert record["status"] == "failed"
    assert record["first_failure"]["step"] == "a"
    assert record["first_failure"]["at"] == "run"
    assert "timed out" in record["first_failure"]["detail"]
    assert record["steps"][1]["status"] == "not_run"
    assert not (out_dir / "steps" / "b").exists()

    time.sleep(0.8)
    assert not helper_sentinel.exists()


def test_step_failure_preserved_when_stderr_log_deleted(tmp_path: Path) -> None:
    repo_a = _make_step_repo(
        tmp_path / "repo_a",
        "step_a",
        """
import argparse, sys
from pathlib import Path
parser = argparse.ArgumentParser()
parser.add_argument("--out", required=True)
ns = parser.parse_args()
# Remove redirected stderr log before exiting nonzero.
run_dir = Path(ns.out).parents[1]
(run_dir / "logs" / "a.stderr.txt").unlink()
raise SystemExit(7)
""",
    )
    recipe = {
        "schema_version": "recipe/v1",
        "id": "missing-stderr",
        "title": "Missing stderr log on nonzero exit",
        "stage": "fixtures",
        "steps": [
            {
                "id": "a",
                "repo": "example/step-a",
                "ref": "main",
                "extras": [],
                "module": "step_a",
                "args": ["--out", "{out}"],
                "inputs": [],
            }
        ],
        "expect": [{"step": "a", "stdout_contains": "never"}],
    }
    recipe_path = _write_json(tmp_path / "missing-stderr.json", recipe)
    out_dir = tmp_path / "out"

    code, record = run_recipe.run_recipe(
        recipe_path,
        out_dir,
        checkouts={"example/step-a": repo_a},
        pythons={"example/step-a": sys.executable},
    )

    assert code == 1
    assert (out_dir / "recipe-run.json").is_file()
    assert record["steps"][0]["exit_code"] == 7
    assert record["steps"][0]["status"] == "failed"
    assert record["first_failure"]["at"] == "run"
    assert "code 7" in record["first_failure"]["detail"]
    assert "unable to read stderr log" in record["first_failure"]["detail"]


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="POSIX non-root permission test",
)
def test_unreadable_expectation_artifacts_recorded_as_failed_expectations(
    tmp_path: Path,
) -> None:
    repo_a = _make_step_repo(
        tmp_path / "repo_a",
        "step_a",
        """
import argparse
from pathlib import Path
parser = argparse.ArgumentParser()
parser.add_argument("--out", required=True)
ns = parser.parse_args()
out = Path(ns.out)
secret = out / "secret.txt"
secret.write_text("needle", encoding="utf-8")
secret.chmod(0o000)
(out / "good.txt").write_text("present", encoding="utf-8")
print("stdout-needle")
stdout_log = out.parents[1] / "logs" / "a.stdout.txt"
stdout_log.chmod(0o000)
""",
    )
    recipe = {
        "schema_version": "recipe/v1",
        "id": "unreadable-expect",
        "title": "Unreadable expectation artifacts",
        "stage": "fixtures",
        "steps": [
            {
                "id": "a",
                "repo": "example/step-a",
                "ref": "main",
                "extras": [],
                "module": "step_a",
                "args": ["--out", "{out}"],
                "inputs": [],
            }
        ],
        "expect": [
            {"step": "a", "file": "secret.txt", "contains": "needle"},
            {"step": "a", "stdout_contains": "stdout-needle"},
            {"step": "a", "file": "good.txt", "contains": "present"},
        ],
    }
    recipe_path = _write_json(tmp_path / "unreadable-expect.json", recipe)
    out_dir = tmp_path / "out"

    try:
        code, record = run_recipe.run_recipe(
            recipe_path,
            out_dir,
            checkouts={"example/step-a": repo_a},
            pythons={"example/step-a": sys.executable},
        )
    finally:
        for path in (out_dir / "steps" / "a" / "secret.txt", out_dir / "logs" / "a.stdout.txt"):
            if path.exists():
                path.chmod(0o644)

    assert code == 1
    assert (out_dir / "recipe-run.json").is_file()
    assert record["status"] == "failed"
    assert record["first_failure"]["step"] == "a"
    assert record["first_failure"]["at"] == "expect"
    assert "unable to read" in record["first_failure"]["detail"]
    assert [entry["ok"] for entry in record["expect"]] == [False, False, True]


def _single_step_stdout_recipe(recipe_id: str, expected_stdout: str) -> dict[str, Any]:
    return {
        "schema_version": "recipe/v1",
        "id": recipe_id,
        "title": f"Single-step recipe {recipe_id}",
        "stage": "fixtures",
        "steps": [
            {
                "id": "a",
                "repo": "example/step-a",
                "ref": "main",
                "extras": [],
                "module": "step_a",
                "args": [],
                "inputs": [],
            }
        ],
        "expect": [{"step": "a", "stdout_contains": expected_stdout}],
    }


@pytest.mark.parametrize("precreate_out", [False, True], ids=["absent-out", "empty-out"])
def test_concurrent_out_dir_interleaving_prevents_overwriting_owner_outputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    precreate_out: bool,
) -> None:
    first_repo = _make_step_repo(tmp_path / "repo_first", "step_a", "print('from-first')\n")
    second_repo = _make_step_repo(tmp_path / "repo_second", "step_a", "print('from-second')\n")
    first_recipe = _write_json(
        tmp_path / "run-first.json", _single_step_stdout_recipe("run-first", "from-first")
    )
    second_recipe = _write_json(
        tmp_path / "run-second.json", _single_step_stdout_recipe("run-second", "from-second")
    )

    out_dir = tmp_path / "shared-out"
    if precreate_out:
        out_dir.mkdir()

    first_checked = threading.Event()
    second_finished = threading.Event()
    real_check = run_recipe._check_out_dir_empty

    def _paused_check(path: Path) -> str | None:
        result = real_check(path)
        if threading.current_thread().name == "first-run":
            first_checked.set()
            assert second_finished.wait(timeout=5), "timed out waiting for second invocation"
        return result

    monkeypatch.setattr(run_recipe, "_check_out_dir_empty", _paused_check)

    first_outcome: dict[str, Any] = {}
    second_outcome: dict[str, Any] = {}

    def _run_first() -> None:
        try:
            first_outcome["result"] = run_recipe.run_recipe(
                first_recipe,
                out_dir,
                checkouts={"example/step-a": first_repo},
                pythons={"example/step-a": sys.executable},
            )
        except Exception as exc:
            first_outcome["error"] = exc

    def _run_second() -> None:
        try:
            assert first_checked.wait(timeout=5), "timed out waiting for first invocation check"
            second_outcome["result"] = run_recipe.run_recipe(
                second_recipe,
                out_dir,
                checkouts={"example/step-a": second_repo},
                pythons={"example/step-a": sys.executable},
            )
        except Exception as exc:
            second_outcome["error"] = exc
        finally:
            second_finished.set()

    t1 = threading.Thread(target=_run_first, name="first-run")
    t2 = threading.Thread(target=_run_second, name="second-run")
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)
    assert not t1.is_alive() and not t2.is_alive()

    assert "error" not in second_outcome, f"second invocation failed: {second_outcome.get('error')}"
    second_code, second_record = second_outcome["result"]
    assert second_code == 0
    assert second_record["recipe_id"] == "run-second"

    assert isinstance(first_outcome.get("error"), ValueError), (
        "first invocation must fail to claim --out instead of overwriting the owner's outputs; "
        f"got {first_outcome!r}"
    )

    stdout_text = (out_dir / "logs" / "a.stdout.txt").read_text(encoding="utf-8")
    assert "from-second" in stdout_text
    assert "from-first" not in stdout_text

    persisted = json.loads((out_dir / "recipe-run.json").read_text(encoding="utf-8"))
    assert persisted["recipe_id"] == "run-second"
    assert persisted["status"] == "passed"
    assert not (out_dir / ".recipe-run.lock").exists()


@pytest.mark.parametrize("precreate_out", [False, True], ids=["absent-out", "empty-out"])
def test_concurrent_out_dir_blocked_while_owner_is_active_before_step_runs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    precreate_out: bool,
) -> None:
    owner_repo = _make_step_repo(tmp_path / "repo_owner", "step_a", "print('from-owner')\n")
    contender_sentinel = tmp_path / "contender_ran.txt"
    contender_repo = _make_step_repo(
        tmp_path / "repo_contender",
        "step_a",
        f"""
from pathlib import Path
Path({str(contender_sentinel)!r}).write_text("ran", encoding="utf-8")
print("from-contender")
""",
    )
    owner_recipe = _write_json(
        tmp_path / "run-owner.json", _single_step_stdout_recipe("run-owner", "from-owner")
    )
    contender_recipe = _write_json(
        tmp_path / "run-contender.json",
        _single_step_stdout_recipe("run-contender", "from-contender"),
    )

    out_dir = tmp_path / "shared-out"
    if precreate_out:
        out_dir.mkdir()

    owner_in_prepare = threading.Event()
    contender_done = threading.Event()
    real_git_commit_sha = run_recipe._git_commit_sha
    owner_repo_resolved = owner_repo.resolve()

    def _paused_git_commit_sha(checkout_dir: Path) -> str | None:
        if checkout_dir.resolve() == owner_repo_resolved:
            owner_in_prepare.set()
            assert contender_done.wait(timeout=5), "timed out waiting for contender invocation"
        return real_git_commit_sha(checkout_dir)

    monkeypatch.setattr(run_recipe, "_git_commit_sha", _paused_git_commit_sha)

    owner_outcome: dict[str, Any] = {}
    contender_outcome: dict[str, Any] = {}

    def _run_owner() -> None:
        try:
            owner_outcome["result"] = run_recipe.run_recipe(
                owner_recipe,
                out_dir,
                checkouts={"example/step-a": owner_repo},
                pythons={"example/step-a": sys.executable},
            )
        except Exception as exc:
            owner_outcome["error"] = exc

    def _run_contender() -> None:
        try:
            assert owner_in_prepare.wait(timeout=5), "timed out waiting for owner in prepare"
            contender_outcome["exit_code"] = run_recipe.main(
                [
                    str(contender_recipe),
                    "--out",
                    str(out_dir),
                    "--checkout",
                    f"example/step-a={contender_repo}",
                    "--python",
                    f"example/step-a={sys.executable}",
                ]
            )
        except Exception as exc:
            contender_outcome["error"] = exc
        finally:
            contender_done.set()

    t1 = threading.Thread(target=_run_owner, name="owner-run")
    t2 = threading.Thread(target=_run_contender, name="contender-run")
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)
    assert not t1.is_alive() and not t2.is_alive()

    assert "error" not in owner_outcome, f"owner invocation failed: {owner_outcome.get('error')}"
    owner_code, owner_record = owner_outcome["result"]
    assert owner_code == 0
    assert owner_record["recipe_id"] == "run-owner"

    assert "error" not in contender_outcome
    assert contender_outcome["exit_code"] == 2
    assert not contender_sentinel.exists()

    stdout_text = (out_dir / "logs" / "a.stdout.txt").read_text(encoding="utf-8")
    assert "from-owner" in stdout_text
    assert "from-contender" not in stdout_text

    persisted = json.loads((out_dir / "recipe-run.json").read_text(encoding="utf-8"))
    assert persisted["recipe_id"] == "run-owner"
    assert persisted["status"] == "passed"
    assert not (out_dir / ".recipe-run.lock").exists()


@pytest.mark.parametrize("precreate_out", [False, True], ids=["absent-out", "empty-out"])
def test_concurrent_out_dir_simultaneous_race_allows_only_one_owner(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    precreate_out: bool,
) -> None:
    alpha_repo = _make_step_repo(tmp_path / "repo_alpha", "step_a", "print('from-alpha')\n")
    beta_repo = _make_step_repo(tmp_path / "repo_beta", "step_a", "print('from-beta')\n")
    alpha_recipe = _write_json(
        tmp_path / "run-alpha.json", _single_step_stdout_recipe("run-alpha", "from-alpha")
    )
    beta_recipe = _write_json(
        tmp_path / "run-beta.json", _single_step_stdout_recipe("run-beta", "from-beta")
    )

    out_dir = tmp_path / "shared-out"
    if precreate_out:
        out_dir.mkdir()

    barrier = threading.Barrier(2, timeout=5)
    real_check = run_recipe._check_out_dir_empty

    def _barrier_check(path: Path) -> str | None:
        result = real_check(path)
        barrier.wait()
        return result

    monkeypatch.setattr(run_recipe, "_check_out_dir_empty", _barrier_check)

    outcomes: dict[str, dict[str, Any]] = {"run-alpha": {}, "run-beta": {}}

    def _worker(label: str, recipe_path: Path, repo_path: Path) -> None:
        try:
            outcomes[label]["result"] = run_recipe.run_recipe(
                recipe_path,
                out_dir,
                checkouts={"example/step-a": repo_path},
                pythons={"example/step-a": sys.executable},
            )
        except Exception as exc:
            outcomes[label]["error"] = exc

    t1 = threading.Thread(target=_worker, args=("run-alpha", alpha_recipe, alpha_repo))
    t2 = threading.Thread(target=_worker, args=("run-beta", beta_recipe, beta_repo))
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)
    assert not t1.is_alive() and not t2.is_alive()

    winners = [label for label, data in outcomes.items() if "result" in data]
    losers = [label for label, data in outcomes.items() if "error" in data]
    assert len(winners) == 1, f"expected exactly one winner, got {outcomes!r}"
    assert len(losers) == 1, f"expected exactly one loser, got {outcomes!r}"

    winner = winners[0]
    loser = losers[0]
    assert isinstance(outcomes[loser]["error"], ValueError)
    winner_code, winner_record = outcomes[winner]["result"]
    assert winner_code == 0
    assert winner_record["recipe_id"] == winner

    expected_token = "from-alpha" if winner == "run-alpha" else "from-beta"
    other_token = "from-beta" if winner == "run-alpha" else "from-alpha"

    stdout_text = (out_dir / "logs" / "a.stdout.txt").read_text(encoding="utf-8")
    assert expected_token in stdout_text
    assert other_token not in stdout_text

    persisted = json.loads((out_dir / "recipe-run.json").read_text(encoding="utf-8"))
    assert persisted["recipe_id"] == winner
    assert persisted["status"] == "passed"
    assert not (out_dir / ".recipe-run.lock").exists()
