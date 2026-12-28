from __future__ import annotations

from typing import Any

import pytest
from scripts.workflow_job_substance import placeholder_job_names, run_script_is_echo_only

_RUN_SCRIPT_CASES: list[tuple[str, bool]] = [
    ("", True),
    ("  \n", True),
    ("echo hi", True),
    ("echo a\necho b", True),
    ("echo a && echo b", True),
    ("echo ready && python build.py", False),
    ("python -m pytest", False),
    ("echo hello \\\n  world", True),
    ("# comment only\n", True),
    ("echo start\npython build.py", False),
]

_PLACEHOLDER_JOB_CASES: list[tuple[dict[str, Any], list[str]]] = [
    ({}, []),
    ({"empty": {}}, ["empty"]),
    ({"no-steps": {"runs-on": "ubuntu-latest"}}, ["no-steps"]),
    ({"echo-job": {"steps": [{"run": "echo hi"}]}}, ["echo-job"]),
    ({"run-real": {"steps": [{"run": "python -m pytest"}]}}, []),
    ({"uses-step": {"steps": [{"uses": "actions/checkout@v4"}]}}, []),
    ({"reusable": {"uses": "stranske/Workflows/.github/workflows/reusable.yml@main"}}, []),
    (
        {
            "z-placeholder": {"steps": [{"run": "echo z"}]},
            "a-placeholder": {"steps": [{"run": "echo a"}]},
            "real": {"steps": [{"run": "npm test"}]},
        },
        ["a-placeholder", "z-placeholder"],
    ),
]


def test_run_script_is_echo_only_literals() -> None:
    # Gate test-quality requires a plain assert with a literal expected value.
    assert int(run_script_is_echo_only("echo hi")) == 1
    assert int(run_script_is_echo_only("python -m pytest")) == 0


def test_placeholder_job_names_literals() -> None:
    assert placeholder_job_names({}) == []
    assert placeholder_job_names({"echo-job": {"steps": [{"run": "echo hi"}]}}) == [
        "echo-job",
    ]


@pytest.mark.parametrize(("script", "echo_only"), _RUN_SCRIPT_CASES)
def test_run_script_is_echo_only(script: str, echo_only: bool) -> None:
    assert run_script_is_echo_only(script) is echo_only


@pytest.mark.parametrize(("jobs", "expected"), _PLACEHOLDER_JOB_CASES)
def test_placeholder_job_names(jobs: dict[str, Any], expected: list[str]) -> None:
    assert placeholder_job_names(jobs) == expected
