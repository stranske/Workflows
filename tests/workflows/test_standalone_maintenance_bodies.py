"""Exercise the standalone cosmetic repair's authored steps."""

import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
import yaml

CHECKOUT = Path(__file__).resolve().parents[2]
ROTATED_PUBLISHER_SHA = "a1" * 20


def _git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True)


def _steps(template, *, publisher_ref=None):
    workflow = yaml.safe_load(
        (CHECKOUT / "templates" / f"{template}.yml").read_text(encoding="utf-8")
    )
    (job,) = workflow["jobs"].values()
    steps = {step["name"]: step for step in job["steps"]}
    if publisher_ref is not None:
        publish = steps["Create pull request"]
        action = publish["uses"].partition("@")[0]
        publish["uses"] = f"{action}@{publisher_ref}"
    return steps


def _commit(repo, message):
    _git(
        repo,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        message,
    )


def _fixture(tmp_path, name, text):
    repo = tmp_path / "repo"
    repo.mkdir()
    artifact = repo / name
    artifact.write_text(text, encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "add", "--", name)
    _commit(repo, "fixture")
    return repo, artifact


def _shell(repo, step, **env):
    subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", step["run"]],
        cwd=repo,
        env={**os.environ, **env},
        check=True,
        capture_output=True,
        text=True,
    )


def _capture_body(repo, steps, tmp_path):
    render = steps["Write pull request body"]
    publish = steps["Create pull request"]
    assert render["if"] == publish["if"]
    action, _, ref = publish["uses"].partition("@")
    expected_action = "peter-evans/create-pull-request"
    assert action == expected_action, f"Publisher must use {expected_action}, got {action!r}"
    assert re.fullmatch(r"[0-9a-f]{40}", ref), f"{action} must use a full commit SHA, got {ref!r}"
    assert "body" not in publish["with"]
    # Repeated captures must each produce a body, including after a pin rotation.
    with TemporaryDirectory(dir=tmp_path) as runner_temp:
        body_path = publish["with"]["body-path"].replace("${{ runner.temp }}", runner_temp)
        _shell(repo, render, RUNNER_TEMP=runner_temp)
        return Path(body_path).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "publisher_ref",
    [
        pytest.param(None, id="cosmetic-odd-name"),
        pytest.param(ROTATED_PUBLISHER_SHA, id="cosmetic-odd-name-rotated-sha"),
    ],
)
def test_standalone_pr_body_reads_real_changes(tmp_path, publisher_ref):
    repo, artifact = _fixture(tmp_path, "odd ``` name\nEOF.py", "x=1\n")
    steps = _steps("cosmetic-repair", publisher_ref=publisher_ref)
    output = tmp_path / "step-output"
    _shell(repo, steps["Check for changes"], GITHUB_OUTPUT=str(output))
    assert output.read_text() == "changed=false\n"
    # Exercise the renderer's fallback independently of its clean-run gate.
    assert "    See diff for details" in _capture_body(repo, steps, tmp_path)
    artifact.write_text("x = 1\n", encoding="utf-8")
    output.write_text("")
    _shell(repo, steps["Check for changes"], GITHUB_OUTPUT=str(output))
    assert output.read_text() == "changed=true\n"
    body = _capture_body(repo, steps, tmp_path)
    assert '    "odd ``` name\\nEOF.py"' in body
    assert "See diff for details" not in body


@pytest.mark.parametrize(
    "publisher_ref",
    [
        pytest.param(None, id="cosmetic-repair"),
        pytest.param(ROTATED_PUBLISHER_SHA, id="cosmetic-repair-rotated-sha"),
    ],
)
def test_standalone_pr_body_bounds_large_detail(tmp_path, publisher_ref):
    repo, _ = _fixture(tmp_path, "initial.py", "x = 1\n")
    for index in range(110):
        path = repo / f"fixture-{index:03}.py"
        path.write_text("x = 1\n")
    _git(repo, "add", "--", ".")
    # The authored detector considers unstaged differences to tracked files.
    _commit(repo, "many paths")
    for path in repo.glob("fixture-*.py"):
        path.write_text("x = 2\n")
    steps = _steps("cosmetic-repair", publisher_ref=publisher_ref)
    body = _capture_body(repo, steps, tmp_path)
    assert "fixture-000.py" in body
    assert "fixture-109.py" not in body
    assert body.count("Details truncated. See the pull request diff.") == 1
    assert len(body.encode()) < 12500


@pytest.mark.parametrize(
    ("ref", "valid_pin"),
    [
        pytest.param(ROTATED_PUBLISHER_SHA, True, id="rotated-sha"),
        pytest.param("v8.1.3", False, id="tag"),
        pytest.param("a1" * 4, False, id="short-sha"),
        pytest.param("a1" * 20 + "a", False, id="overlong-sha"),
        pytest.param("a1" * 19 + "ag", False, id="non-hex-sha"),
    ],
)
def test_cosmetic_repair_body_with_publisher_ref(tmp_path, ref, valid_pin):
    repo, artifact = _fixture(tmp_path, "changed.py", "x=1\n")
    artifact.write_text("x = 1\n", encoding="utf-8")
    original_body = _capture_body(repo, _steps("cosmetic-repair"), tmp_path)
    steps = _steps("cosmetic-repair", publisher_ref=ref)

    if valid_pin:
        assert "    changed.py" in original_body
        assert _capture_body(repo, steps, tmp_path) == original_body
    else:
        with pytest.raises(AssertionError, match="must use a full commit SHA"):
            _capture_body(repo, steps, tmp_path)


def test_cosmetic_repair_body_rejects_wrong_publisher(tmp_path):
    repo, _ = _fixture(tmp_path, "initial.py", "x = 1\n")
    steps = _steps("cosmetic-repair")
    steps["Create pull request"]["uses"] = f"actions/checkout@{ROTATED_PUBLISHER_SHA}"

    with pytest.raises(AssertionError, match="Publisher must use peter-evans/create-pull-request"):
        _capture_body(repo, steps, tmp_path)


@pytest.mark.parametrize(
    ("step", "tool", "status", "output", "ok"),
    [
        ("Apply Black formatting", "black", 2, "", False),
        ("Apply isort import sorting", "isort", 1, "", False),
        ("Apply Ruff fixes", "ruff", 1, '[{"code":"F841"}]', True),
        ("Apply Ruff fixes", "ruff", 1, '[{"code":"E902"}]', False),
        ("Apply Ruff fixes", "ruff", 1, '[{"code":"F841"},{"code":"invalid-syntax"}]', False),
        ("Apply Ruff fixes", "ruff", 1, "[]", False),
        ("Apply Ruff fixes", "ruff", 1, "invalid JSON", False),
        ("Apply Ruff fixes", "ruff", 1, "", False),
        ("Apply Ruff fixes", "ruff", 2, "", False),
        ("Apply docformatter", "docformatter", 3, "", True),
        ("Apply docformatter", "docformatter", 1, "", False),
    ],
)
def test_cosmetic_repair_formatter_completion(tmp_path, step, tool, status, output, ok):
    command = tmp_path / tool
    command.write_text('#!/bin/sh\nprintf "%s\\n" "$OUTPUT"\nexit "$STATUS"\n')
    command.chmod(0o755)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "STATUS": str(status), "OUTPUT": output}
    steps = _steps("cosmetic-repair")
    if ok:
        _shell(tmp_path, steps[step], **env)
    else:
        with pytest.raises(subprocess.CalledProcessError):
            _shell(tmp_path, steps[step], **env)
