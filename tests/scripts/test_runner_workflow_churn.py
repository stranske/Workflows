import subprocess
from pathlib import Path
from unittest.mock import Mock, call

import pytest
from scripts.keepalive import runner_workflow_churn as churn

HEAD = "f" * 40
SHAS = [f"{index:040x}" for index in range(1, 12)]
CODEX = ".github/workflows/reusable-codex-run.yml"
CURSOR = ".github/workflows/reusable-cursor-run.yml"
GEMINI = ".github/workflows/reusable-gemini-run.yml"
MUSE = ".github/workflows/reusable-muse-run.yml"
OTHER = ".github/workflows/pr-00-gate.yml"


def _run_git(cwd: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()


def _commit_files(repo: Path, files: dict[str, str], message: str) -> str:
    for rel_path, content in files.items():
        path = repo / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        _run_git(repo, "add", rel_path)
    _run_git(repo, "commit", "-m", message)
    return _run_git(repo, "rev-parse", "HEAD")


def _init_repo(path: Path) -> None:
    _run_git(path, "init", "-b", "main")
    _run_git(path, "config", "user.name", "Test User")
    _run_git(path, "config", "user.email", "test@example.com")


@pytest.fixture
def git(monkeypatch):
    git = Mock()
    monkeypatch.setattr(churn, "_git", git)
    return git


@pytest.mark.parametrize("commits", [[], SHAS[:9]])
def test_reports_count_without_comparison_for_incomplete_sample(git, capsys, commits):
    git.side_effect = ["false\n", HEAD + "\n", "", "\n".join(commits)]

    churn.main()

    assert capsys.readouterr().out.splitlines() == [
        f"origin/main {HEAD}",
        f"Qualifying post-merge commits: {len(commits)}",
        "A4 pending until 10 qualifying commits exist.",
    ]
    assert git.call_count == 4


def test_compares_first_ten_commits_using_distinct_workflow_paths(git, capsys):
    git.side_effect = [
        "false\n",
        HEAD + "\n",
        "",
        "\n".join(SHAS) + "\n",
        f"{CURSOR}\0{GEMINI}\0{MUSE}\0",
        f"{CURSOR}\0{CURSOR}\0{GEMINI}\0{OTHER}\0",
        *[f"{MUSE}\0"] * 8,
    ]

    churn.main()

    assert git.call_args_list == [
        call("rev-parse", "--is-shallow-repository"),
        call("rev-parse", "origin/main"),
        call("merge-base", "--is-ancestor", churn.MERGE, HEAD),
        call(
            "log", "--reverse", "--format=%H", f"{churn.MERGE}..{HEAD}", "--", churn.RUNNER_PATHSPEC
        ),
        *(
            call("show", "--diff-merges=first-parent", "--name-only", "--format=", "-z", sha)
            for sha in SHAS[:10]
        ),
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


def test_rejects_shallow_repository_before_walking_git_log(git):
    git.side_effect = ["true\n"]

    with pytest.raises(SystemExit, match="Shallow repository"):
        churn.main()

    assert git.call_args_list == [call("rev-parse", "--is-shallow-repository")]


def test_rejects_real_shallow_checkout_with_truncated_topic_history(tmp_path, monkeypatch):
    origin = tmp_path / "origin"
    origin.mkdir()
    _init_repo(origin)
    merge_anchor = _commit_files(
        origin,
        {CODEX: "v0\n", CURSOR: "v0\n", GEMINI: "v0\n", MUSE: "v0\n"},
        "merge anchor",
    )
    _run_git(origin, "checkout", "-b", "topic")
    _commit_files(origin, {CURSOR: "v1\n"}, "topic cursor change")
    _commit_files(origin, {GEMINI: "v1\n"}, "topic gemini change")
    _run_git(origin, "checkout", "main")
    _commit_files(origin, {CODEX: "v1\n"}, "main codex change")
    _run_git(origin, "merge", "--no-ff", "topic", "-m", "merge topic into main")

    shallow = tmp_path / "shallow"
    subprocess.check_call(
        ["git", "clone", "--depth=1", f"file://{origin}", str(shallow)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    assert _run_git(shallow, "rev-parse", "--is-shallow-repository") == "true"

    monkeypatch.chdir(shallow)
    monkeypatch.setattr(churn, "MERGE", merge_anchor)

    with pytest.raises(SystemExit, match="Shallow repository"):
        churn.main()


def test_real_merge_with_different_runner_changes_on_parents_uses_first_parent(
    tmp_path, monkeypatch, capsys
):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)

    merge_anchor = _commit_files(
        repo,
        {CODEX: "v0\n", CURSOR: "v0\n", GEMINI: "v0\n", MUSE: "v0\n"},
        "merge anchor",
    )

    # Side branch touches three distinct runner workflows across separate commits.
    _run_git(repo, "checkout", "-b", "topic")
    _commit_files(repo, {CURSOR: "v1\n"}, "touch cursor")
    _commit_files(repo, {GEMINI: "v1\n"}, "touch gemini")
    _commit_files(repo, {MUSE: "v1\n"}, "touch muse")

    # First parent touches a different runner workflow so the clean merge is not
    # TREESAME to either parent and enters the literal git-log sample.
    _run_git(repo, "checkout", "main")
    _commit_files(repo, {CODEX: "v1\n"}, "touch codex")
    _run_git(repo, "merge", "--no-ff", "topic", "-m", "merge topic runner changes")
    merge_sha = _run_git(repo, "rev-parse", "HEAD")

    # Default combined diff omits all paths on this clean merge, whereas
    # first-parent diff surfaces the three runner workflows brought in from topic.
    assert _run_git(repo, "show", "--name-only", "--format=", merge_sha) == ""

    for index in range(5):
        _commit_files(repo, {MUSE: f"followup-{index}\n"}, f"followup {index}")

    head_sha = _run_git(repo, "rev-parse", "HEAD")
    _run_git(repo, "update-ref", "refs/remotes/origin/main", head_sha)

    monkeypatch.chdir(repo)
    monkeypatch.setattr(churn, "MERGE", merge_anchor)

    churn.main()

    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == f"origin/main {head_sha}"
    assert lines[1] == "Qualifying post-merge commits: 10"
    assert f"{merge_sha} {CURSOR}, {GEMINI}, {MUSE}" in lines[2:-1]
    assert lines[-1] == (
        "Commits touching 3 or more runner workflows: 1/10 (10.0%) vs "
        "13/33 (39.4%) before the refactor."
    )


@pytest.mark.parametrize("commits", [[], SHAS[:9]])
def test_collect_churn_marks_sample_incomplete_below_ten_commits(git, commits):
    git.side_effect = ["false\n", HEAD + "\n", "", "\n".join(commits)]

    result = churn.collect_churn()

    assert result == {
        "merge": churn.MERGE,
        "head": HEAD,
        "qualifying_count": len(commits),
        "sample_size": churn.SAMPLE_SIZE,
        "complete": False,
        "sample": [],
        "multi_workflow_commits": None,
    }


def test_collect_churn_marks_sample_complete_at_ten_commits(git):
    git.side_effect = [
        "false\n",
        HEAD + "\n",
        "",
        "\n".join(SHAS) + "\n",
        f"{CURSOR}\0{GEMINI}\0{MUSE}\0",
        *[f"{MUSE}\0"] * 9,
    ]

    result = churn.collect_churn()

    assert result["complete"] is True
    assert result["qualifying_count"] == 11
    assert result["sample_size"] == 10
    assert result["multi_workflow_commits"] == 1
    assert len(result["sample"]) == 10
    assert result["sample"][0] == {
        "sha": SHAS[0],
        "paths": [CURSOR, GEMINI, MUSE],
        "runner_count": 3,
    }
