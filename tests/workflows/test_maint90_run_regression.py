"""Maint 90 regression runner on real git repositories.

The negative control must come from the named test running and failing on the
unfixed code: a fix that adds its own test still runs that test after the
revert, and a collection error is never evidence.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RUNNER = (
    Path(__file__).resolve().parents[2]
    / ".github"
    / "scripts"
    / "consumer_sync"
    / "maint90_run_regression.py"
)
TEST_BODY = "from lib import inc\n\n\ndef test_inc():\n    assert inc(1) == 2\n"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def _repo_with_fix(
    tmp_path: Path, base_lib: str, fixed_lib: str, test_file: str = "test_reg.py"
) -> tuple[Path, str]:
    """A repo whose fix commit changes lib.py AND adds the regression test."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "maint90@example.invalid")
    _git(repo, "config", "user.name", "maint90")
    (repo / "lib.py").write_text(base_lib)
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    (repo / "lib.py").write_text(fixed_lib)
    (repo / test_file).write_text(TEST_BODY)
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "fix")
    return repo, _git(repo, "rev-parse", "HEAD")


def _run(
    tmp_path: Path, repo: Path, fix_sha: str, command: str, shims: dict[str, str] | None = None
) -> dict:
    assessment = {
        "ok": True,
        "assessment": {
            "verdict": "PASS",
            "fix": {"kind": "source", "sha": fix_sha},
            "validation": {"repository": "workflows", "command": command},
        },
    }
    (tmp_path / "assessment.json").write_text(json.dumps(assessment))
    (tmp_path / "item.json").write_text("{}")
    # The command runs `python -m pytest`; point `python` at this interpreter.
    shim = tmp_path / "bin"
    shim.mkdir()
    for name, line in {"python": f'exec "{sys.executable}" "$@"', **(shims or {})}.items():
        wrapper = shim / name
        wrapper.write_text(f"#!/bin/sh\n{line}\n")
        wrapper.chmod(0o755)
    env = {**os.environ, "PATH": f"{shim}{os.pathsep}{os.environ.get('PATH', '')}"}
    out = tmp_path / "regression.json"
    subprocess.run(
        [
            sys.executable,
            str(RUNNER),
            "--assessment",
            str(tmp_path / "assessment.json"),
            "--item",
            str(tmp_path / "item.json"),
            "--receiver",
            str(repo),
            "--workflows",
            str(repo),
            "--output",
            str(out),
            "--no-install",
        ],
        cwd=tmp_path,
        env=env,
        check=True,
        capture_output=True,
        text=True,
        timeout=300,
    )
    return json.loads(out.read_text())


@pytest.fixture(autouse=True)
def _needs_git() -> None:
    pytest.importorskip("defusedxml")
    if subprocess.run(["git", "--version"], capture_output=True).returncode != 0:
        pytest.skip("git unavailable")


def test_fix_that_adds_its_test_is_established(tmp_path: Path) -> None:
    repo, fix_sha = _repo_with_fix(
        tmp_path, "def inc(x):\n    return x + 2\n", "def inc(x):\n    return x + 1\n"
    )
    result = _run(tmp_path, repo, fix_sha, "python -m pytest test_reg.py -q -p no:cacheprovider")
    assert result["reason"] == "", result["with_fix"].get("tail")
    assert result["without_fix"]["test_present"] is True
    assert result["with_fix"]["tests"] == {"passed": 1, "failed": 0, "errors": 0, "skipped": 0}
    assert result["without_fix"]["exit_code"] == 1
    assert result["without_fix"]["tests"]["failed"] == 1
    assert result["negative_failed_tests"] == ["::[pytest]::test_reg::test_inc"]


# Stands in for the `node` of the runner image: it writes the JUnit report of Node 24.24, whose
# `file` attribute is absolute. The node on a developer's machine may be older and omit it.
FAKE_NODE = """
import os, sys
from pathlib import Path
from xml.sax.saxutils import quoteattr

dest = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--test-reporter-destination="))
file = quoteattr(os.path.abspath(sys.argv[-1]))
failed = "x + 1" not in Path("lib.py").read_text()
Path(dest).write_text(
    "<testsuites>"
    f'<testcase name="loads" classname="test" file={file}/>'
    f'<testcase name="adds one" classname="test" file={file}>'
    + ('<failure message="wrong"/>' if failed else "")
    + "</testcase></testsuites>"
)
sys.exit(1 if failed else 0)
"""


def test_node_report_with_absolute_paths_is_a_negative_control(tmp_path: Path) -> None:
    repo, fix_sha = _repo_with_fix(
        tmp_path,
        "def inc(x):\n    return x + 2\n",
        "def inc(x):\n    return x + 1\n",
        test_file="reg.test.js",
    )
    script = tmp_path / "fake_node.py"
    script.write_text(FAKE_NODE)
    result = _run(
        tmp_path,
        repo,
        fix_sha,
        "node --test reg.test.js",
        shims={"node": f'exec "{sys.executable}" "{script}" "$@"'},
    )
    assert result["with_fix"]["tests"] == {"passed": 2, "failed": 0, "errors": 0, "skipped": 0}
    assert result["without_fix"]["tests"] == {"passed": 1, "failed": 1, "errors": 0, "skipped": 0}
    assert result["negative_failed_tests"] == ["reg.test.js::::test::adds one"]
    assert result["reason"] == ""


def test_equal_test_names_in_two_files_stay_two_tests(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location("maint90_run_regression_names", RUNNER)
    assert spec and spec.loader
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    tree = tmp_path / "tree"
    tree.mkdir()
    report = tmp_path / "results.xml"
    report.write_text(
        "<testsuites>"
        f'<testcase name="t" classname="test" file="{tree}/a.test.js"/>'
        f'<testcase name="t" classname="test" file="{tree}/b.test.js"><failure/></testcase>'
        '<testcase name="t" classname="test" file="/elsewhere/c.test.js"/>'
        "</testsuites>"
    )
    results = runner.read_results(report, tree)
    assert results is not None
    assert results["passed"] == ["a.test.js::::test::t", "/elsewhere/c.test.js::::test::t"]
    assert results["failed"] == ["b.test.js::::test::t"]


FAKE_NODE_CROSS_SUITE = """
import os, sys
from pathlib import Path
from xml.sax.saxutils import quoteattr

dest = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--test-reporter-destination="))
file = quoteattr(os.path.abspath(sys.argv[-1]))
fixed = "x + 1" in Path("lib.py").read_text()
if fixed:
    xml = (
        "<testsuites>"
        f'<testsuite name="suite A"><testcase name="leaf" classname="test" file={file}/></testsuite>'
        f'<testsuite name="suite B"><testcase name="leaf" classname="test" file={file}><skipped/></testcase></testsuite>'
        "</testsuites>"
    )
    code = 0
else:
    xml = (
        "<testsuites>"
        f'<testsuite name="suite A"><testcase name="leaf" classname="test" file={file}/></testsuite>'
        f'<testsuite name="suite B"><testcase name="leaf" classname="test" file={file}>'
        '<failure message="wrong"/></testcase></testsuite>'
        "</testsuites>"
    )
    code = 1
Path(dest).write_text(xml)
sys.exit(code)
"""


def test_cross_suite_pass_and_failure_with_same_classname_and_name_do_not_match(
    tmp_path: Path,
) -> None:
    repo, fix_sha = _repo_with_fix(
        tmp_path,
        "def inc(x):\n    return x + 2\n",
        "def inc(x):\n    return x + 1\n",
        test_file="reg.test.js",
    )
    script = tmp_path / "fake_node_cross_suite.py"
    script.write_text(FAKE_NODE_CROSS_SUITE)
    result = _run(
        tmp_path,
        repo,
        fix_sha,
        "node --test reg.test.js",
        shims={"node": f'exec "{sys.executable}" "{script}" "$@"'},
    )
    assert result["with_fix"]["exit_code"] == 0
    assert result["with_fix"]["tests"] == {"passed": 1, "failed": 0, "errors": 0, "skipped": 1}
    assert result["without_fix"]["exit_code"] == 1
    assert result["without_fix"]["tests"] == {"passed": 1, "failed": 1, "errors": 0, "skipped": 0}
    assert result["negative_failed_tests"] == []
    assert result["reason"] == "negative_control_no_matching_test_failed"


FAKE_NODE_NESTED_SUITE_MATCH = """
import os, sys
from pathlib import Path
from xml.sax.saxutils import quoteattr

dest = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--test-reporter-destination="))
file = quoteattr(os.path.abspath(sys.argv[-1]))
failed = "x + 1" not in Path("lib.py").read_text()
xml = (
    "<testsuites>"
    '<testsuite name="suite A"><testsuite name="inner">'
    f'<testcase name="leaf" classname="suite A.inner" file={file}>'
    + ('<failure message="wrong"/>' if failed else "")
    + "</testcase></testsuite></testsuite>"
    '<testsuite name="suite B"><testsuite name="inner">'
    f'<testcase name="leaf" classname="suite B.inner" file={file}/>'
    "</testsuite></testsuite>"
    "</testsuites>"
)
Path(dest).write_text(xml)
sys.exit(1 if failed else 0)
"""


def test_same_nested_suite_test_matches_across_trees(tmp_path: Path) -> None:
    repo, fix_sha = _repo_with_fix(
        tmp_path,
        "def inc(x):\n    return x + 2\n",
        "def inc(x):\n    return x + 1\n",
        test_file="reg.test.js",
    )
    script = tmp_path / "fake_node_nested_match.py"
    script.write_text(FAKE_NODE_NESTED_SUITE_MATCH)
    result = _run(
        tmp_path,
        repo,
        fix_sha,
        "node --test reg.test.js",
        shims={"node": f'exec "{sys.executable}" "{script}" "$@"'},
    )
    assert result["reason"] == ""
    assert result["negative_failed_tests"] == ["reg.test.js::[suite A][inner]::suite A.inner::leaf"]


def test_suite_hierarchy_disambiguates_node_and_nested_junit_identities(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location("maint90_run_regression_suites", RUNNER)
    assert spec and spec.loader
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    tree = tmp_path / "tree"
    tree.mkdir()
    report = tmp_path / "results.xml"
    report.write_text(
        "<testsuites>"
        # Top-level test vs suite named "test" (Node 24 emits classname="test" for both)
        f'<testcase name="leaf" classname="test" file="{tree}/a.test.js"/>'
        f'<testsuite name="test"><testcase name="leaf" classname="test" file="{tree}/a.test.js">'
        "<failure/></testcase></testsuite>"
        # Dotted suite name vs nested suites (Node 24 emits classname="A.B" for both)
        f'<testsuite name="A.B"><testcase name="leaf" classname="A.B" file="{tree}/a.test.js"/>'
        "</testsuite>"
        '<testsuite name="A"><testsuite name="B">'
        f'<testcase name="leaf" classname="A.B" file="{tree}/a.test.js"><failure/></testcase>'
        "</testsuite></testsuite>"
        # Delimiter / escaping collisions and unnamed suite
        f'<testsuite name="A::B"><testcase name="leaf" classname="c" file="{tree}/a.test.js"/>'
        "</testsuite>"
        f'<testsuite name="A][B"><testcase name="leaf" classname="c" file="{tree}/a.test.js"/>'
        "</testsuite>"
        '<testsuite name="A"><testsuite name="B">'
        f'<testcase name="leaf" classname="c" file="{tree}/a.test.js"><failure/></testcase>'
        "</testsuite></testsuite>"
        f'<testsuite><testcase name="leaf" classname="test" file="{tree}/a.test.js"/>'
        "</testsuite>"
        "</testsuites>"
    )
    results = runner.read_results(report, tree)
    assert results is not None
    passed = set(results["passed"])
    failed = set(results["failed"])
    assert len(results["passed"]) == 5
    assert len(results["failed"]) == 3
    assert len(passed) == 5
    assert len(failed) == 3
    assert passed.isdisjoint(failed)

    # Single root <testsuite> without <testsuites> wrapper
    single_suite = tmp_path / "single.xml"
    single_suite.write_text(
        '<testsuite name="root">'
        f'<testcase name="leaf" classname="test" file="{tree}/a.test.js"/>'
        "</testsuite>"
    )
    single_results = runner.read_results(single_suite, tree)
    assert single_results is not None
    assert len(single_results["passed"]) == 1
    assert set(single_results["passed"]).isdisjoint(passed)


def test_collection_error_is_not_a_negative_control(tmp_path: Path) -> None:
    # Without the fix, `inc` does not exist: the test fails to import, never runs.
    repo, fix_sha = _repo_with_fix(tmp_path, "X = 1\n", "def inc(x):\n    return x + 1\n")
    result = _run(
        tmp_path,
        repo,
        fix_sha,
        "python -m pytest test_reg.py -q -p no:cacheprovider --continue-on-collection-errors",
    )
    assert result["without_fix"]["exit_code"] == 1
    assert result["without_fix"]["tests"]["errors"] == 1
    assert result["negative_failed_tests"] == []
    assert result["reason"] == "negative_control_collection_or_setup_error"


def test_test_that_ignores_the_fix_is_rejected(tmp_path: Path) -> None:
    repo, fix_sha = _repo_with_fix(
        tmp_path, "def inc(x):\n    return x + 1\n", "def inc(x):\n    return x + 1\n\n\n# no-op\n"
    )
    result = _run(tmp_path, repo, fix_sha, "python -m pytest test_reg.py -q -p no:cacheprovider")
    assert result["reason"] == "negative_control_passed_without_fix"


def test_fix_that_later_commits_edited_falls_back_to_its_parent_content(tmp_path: Path) -> None:
    # PAEM#2569: `git revert` of Workflows #5640 conflicted because later commits
    # edited the same lines, so no negative control was ever prepared.
    repo, fix_sha = _repo_with_fix(
        tmp_path, "def inc(x):\n    return x + 2\n", "def inc(x):\n    return x + 1\n"
    )
    (repo / "lib.py").write_text("def inc(x):\n    return (x + 1)  # later edit\n")
    _git(repo, "commit", "-qam", "later edit of the fixed line")
    result = _run(tmp_path, repo, fix_sha, "python -m pytest test_reg.py -q -p no:cacheprovider")
    assert result["reason"] == "", result["without_fix"].get("tail")
    assert result["without_fix"]["method"] == "restore-fix-parent"
    assert result["without_fix"]["exit_code"] == 1
    # The bracket's other side: the same file at the fix commit passes.
    assert result["fix_point"]["exit_code"] == 0
    assert result["fix_point"]["tests"]["passed"] == 1
    assert result["negative_failed_tests"] == ["::[pytest]::test_reg::test_inc"]
    # The supervisor's copy is restored, never the checkout under review.
    assert "(x + 1)" in (repo / "lib.py").read_text()


def test_fallback_rejects_a_test_that_needs_later_changes_to_the_fix_files(
    tmp_path: Path,
) -> None:
    # Workflows#5803 review: restoring lib.py to the fix's parent also drops a later,
    # independent fix to other(), so a test of other() alone "fails without the fix".
    repo, fix_sha = _repo_with_fix(
        tmp_path,
        "def inc(x):\n    return x + 2\n\n\ndef other():\n    return 0\n",
        "def inc(x):\n    return x + 1\n\n\ndef other():\n    return 0\n",
    )
    (repo / "lib.py").write_text(
        "def inc(x):\n    return (x + 1)  # later edit\n\n\ndef other():\n    return 1\n"
    )
    (repo / "test_other.py").write_text(
        "from lib import other\n\n\ndef test_other():\n    assert other() == 1\n"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "later: conflicting edit and an independent fix")
    result = _run(tmp_path, repo, fix_sha, "python -m pytest test_other.py -q -p no:cacheprovider")
    assert result["without_fix"]["method"] == "restore-fix-parent"
    assert result["without_fix"]["exit_code"] == 1
    assert result["fix_point"]["exit_code"] == 1
    assert result["negative_failed_tests"] == []
    assert result["reason"] == "negative_control_not_isolated"


@pytest.mark.parametrize("named", ["test_reg.py", "./test_reg.py"])
def test_fix_point_runs_the_current_named_test_however_the_command_spells_it(
    tmp_path: Path, named: str
) -> None:
    # Workflows#5803 review: git lists the fix's files without `./`. Spelled
    # `./test_reg.py`, the named test was staged back to its fix-commit body at the
    # fix point, so a test that now needs later changes passed there and the
    # bracket accepted it.
    repo, fix_sha = _repo_with_fix(
        tmp_path, "def inc(x):\n    return x + 2\n", "def inc(x):\n    return x + 1\n"
    )
    (repo / "lib.py").write_text("VERSION = 2\n\n\ndef inc(x):\n    return (x + 1)  # later edit\n")
    (repo / "test_reg.py").write_text(
        "import lib\n\n\ndef test_inc():\n    assert lib.inc(1) == 2 and lib.VERSION == 2\n"
    )
    _git(repo, "commit", "-qam", "later: conflicting edit, and the test now needs VERSION")
    result = _run(tmp_path, repo, fix_sha, f"python -m pytest {named} -q -p no:cacheprovider")
    assert result["test_paths"] == ["test_reg.py"]
    assert result["with_fix"]["exit_code"] == 0
    assert result["without_fix"]["method"] == "restore-fix-parent"
    assert result["fix_point"]["exit_code"] == 1
    assert result["negative_failed_tests"] == []
    assert result["reason"] == "negative_control_not_isolated"


def test_python_install_includes_the_declared_test_extra(tmp_path: Path, monkeypatch) -> None:
    # Workflows keeps jsonschema in its `dev` extra; `-e .` alone left the named
    # test failing at collection on the fixed tree (PAEM#2569, exit 4).
    spec = importlib.util.spec_from_file_location("maint90_run_regression", RUNNER)
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    steps: list[list[str]] = []
    monkeypatch.setattr(
        runner,
        "sandboxed",
        lambda argv, *a, **k: steps.append(argv) or {"exit_code": 0, "tail": ""},
    )
    monkeypatch.setattr(runner, "INSTALL", True)
    monkeypatch.setattr(runner, "RUN_AS", None)
    project = tmp_path / "project"
    project.mkdir()
    pyproject = project / "pyproject.toml"
    cases = [
        ('[project.optional-dependencies]\ndev = ["jsonschema"]\n', ".[dev]"),
        ('[project.optional-dependencies]\ndev = ["a"]\ntest = ["b"]\n', ".[test]"),
        ("[project.optional-dependencies]\napp = []\n", "."),
        ("[project\n", "."),
    ]
    for text, expected in cases:
        pyproject.write_text(
            f'[project]\nname = "x"\n{text}' if not text.startswith("[project\n") else text
        )
        steps.clear()
        runner.install_dependencies("python -m pytest t.py", project, "fixed")
        assert steps[-1][-2:] == ["-e", expected], (text, steps)
