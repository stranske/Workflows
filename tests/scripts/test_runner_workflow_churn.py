from unittest.mock import Mock, call

import pytest
from scripts.keepalive import runner_workflow_churn as churn

HEAD = "f" * 40
SHAS = [f"{index:040x}" for index in range(1, 12)]
CURSOR = ".github/workflows/reusable-cursor-run.yml"
GEMINI = ".github/workflows/reusable-gemini-run.yml"
MUSE = ".github/workflows/reusable-muse-run.yml"
OTHER = ".github/workflows/pr-00-gate.yml"


@pytest.fixture
def git(monkeypatch):
    git = Mock()
    monkeypatch.setattr(churn, "_git", git)
    return git


@pytest.mark.parametrize("commits", [[], SHAS[:9]])
def test_reports_count_without_comparison_for_incomplete_sample(git, capsys, commits):
    git.side_effect = [HEAD + "\n", "", "\n".join(commits)]

    churn.main()

    assert capsys.readouterr().out.splitlines() == [
        f"origin/main {HEAD}",
        f"Qualifying post-merge commits: {len(commits)}",
        "A4 pending until 10 qualifying commits exist.",
    ]
    assert git.call_count == 3


def test_compares_first_ten_commits_using_distinct_workflow_paths(git, capsys):
    git.side_effect = [
        HEAD + "\n",
        "",
        "\n".join(SHAS) + "\n",
        f"{CURSOR}\0{GEMINI}\0{MUSE}\0",
        f"{CURSOR}\0{CURSOR}\0{GEMINI}\0{OTHER}\0",
        *[f"{MUSE}\0"] * 8,
    ]

    churn.main()

    assert git.call_args_list == [
        call("rev-parse", "origin/main"),
        call("merge-base", "--is-ancestor", churn.MERGE, HEAD),
        call(
            "log", "--reverse", "--format=%H", f"{churn.MERGE}..{HEAD}", "--", churn.RUNNER_PATHSPEC
        ),
        *(call("show", "--name-only", "--format=", "-z", sha) for sha in SHAS[:10]),
    ]
    lines = capsys.readouterr().out.splitlines()
    assert lines[2:-1] == [
        f"{SHAS[0]} {CURSOR}, {GEMINI}, {MUSE}",
        f"{SHAS[1]} {OTHER}, {CURSOR}, {GEMINI}",
        *(f"{sha} {MUSE}" for sha in SHAS[2:10]),
    ]
    assert lines[-1] == (
        "Commits touching 3 or more runner workflows: 1/10 (10.0%) vs "
        "13/33 (39.4%) before the refactor."
    )
