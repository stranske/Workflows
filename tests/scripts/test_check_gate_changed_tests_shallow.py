"""Unit tests for scripts/check_gate_changed_tests_shallow.py."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from scripts import check_gate_changed_tests_shallow as shallow


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _init_repo_with_commits(tmp_path: Path) -> tuple[Path, str, str, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "--quiet", "-b", "main")
    _git(repo, "config", "user.name", "Test Bot")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")

    (repo / "seed.txt").write_text("seed\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "--quiet", "-m", "c1")
    c1 = _git(repo, "rev-parse", "HEAD")

    (repo / "tests").mkdir()
    (repo / "tests" / "history_test.py").write_text(
        "import subprocess\n"
        "def test_shallow_depth_is_one() -> None:\n"
        "    count = subprocess.check_output(['git', 'rev-list', '--count', 'HEAD'], text=True).strip()\n"
        "    assert count == '1'\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "--quiet", "-m", "c2")
    c2 = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_head_only.py").write_text(
        "def test_ok() -> None:\n    assert True\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "--quiet", "-m", "c3")
    c3 = _git(repo, "rev-parse", "HEAD")

    return repo, c1, c2, c3


def test_test_files_selects_test_prefix_and_suffix_python_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        shallow,
        "_changed_files",
        lambda _base, _head: [
            "tests/test_alpha.py",
            "tests/sub/beta_test.py",
            "test_top.py",
            "top_test.py",
            "scripts/helper.py",
            "tests/conftest.py",
            ".github/scripts/__tests__/widget_test.js",
            "tests/widget_test.ts",
            "docs/test_notes.md",
        ],
    )
    assert shallow._test_files("origin/main", "HEAD") == [
        "tests/test_alpha.py",
        "tests/sub/beta_test.py",
        "test_top.py",
        "top_test.py",
    ]


def test_main_returns_zero_when_no_changed_tests(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(shallow, "_changed_files", lambda _base, _head: ["scripts/foo.py"])

    def _fail_checkout(_head: str, _dest: Path) -> None:
        raise AssertionError("checkout must not run when there are no changed tests")

    monkeypatch.setattr(shallow, "_shallow_checkout", _fail_checkout)
    assert shallow.main(["--base", "origin/main"]) == 0
    assert "no added or changed test files" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("pytest_exit", "expected_exit", "stream_name", "expected_text"),
    [
        (0, 0, "out", "passed 2 added/changed test file(s)"),
        (1, 1, "err", "failed in a depth-1 checkout"),
        (2, 2, "err", "failed in a depth-1 checkout"),
        (5, 0, "out", "deselected by marker expression"),
    ],
)
def test_main_pytest_exit_code_handling(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    pytest_exit: int,
    expected_exit: int,
    stream_name: str,
    expected_text: str,
) -> None:
    selected = ["tests/test_a.py", "tests/b_test.py"]
    monkeypatch.setattr(shallow, "_changed_files", lambda _base, _head: selected)
    monkeypatch.setattr(shallow, "_shallow_checkout", lambda _head, _dest: None)

    recorded: list[tuple[list[str], Path]] = []

    def _fake_run(
        cmd: list[str], *, cwd: Path, text: bool, **kwargs
    ) -> subprocess.CompletedProcess[str]:
        if kwargs.get("capture_output"):
            collected = len(selected)
            return subprocess.CompletedProcess(
                cmd,
                0,
                f"{collected} tests collected in 0.00s\n",
                "",
            )
        assert text is True
        recorded.append((cmd, cwd))
        return subprocess.CompletedProcess(cmd, pytest_exit, "", "")

    monkeypatch.setattr(shallow.subprocess, "run", _fake_run)

    rc = shallow.main(["--base", "origin/main", "--head", "HEAD"])
    assert rc == expected_exit
    captured = capsys.readouterr()
    assert expected_text in getattr(captured, stream_name)
    assert len(recorded) == 1
    cmd, cwd = recorded[0]
    assert cmd[1:6] == ["-m", "pytest", "-q", "-m", shallow.DEFAULT_MARKERS]
    assert cmd[6:] == selected
    assert not cwd.exists()


def test_main_forwards_custom_pytest_markers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shallow, "_changed_files", lambda _base, _head: ["tests/x_test.py"])
    monkeypatch.setattr(shallow, "_shallow_checkout", lambda _head, _dest: None)
    recorded: list[list[str]] = []

    def _fake_run(
        cmd: list[str], *, cwd: Path, text: bool, **kwargs
    ) -> subprocess.CompletedProcess[str]:
        if kwargs.get("capture_output"):
            return subprocess.CompletedProcess(cmd, 0, "1 test collected in 0.00s\n", "")
        recorded.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(shallow.subprocess, "run", _fake_run)

    assert shallow.main(["--base", "origin/main", "--pytest-markers", "not slow"]) == 0
    assert recorded[0][1:] == ["-m", "pytest", "-q", "-m", "not slow", "tests/x_test.py"]


def test_shallow_checkout_depth_1_clone_for_head_and_non_head(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, c1, c2, c3 = _init_repo_with_commits(tmp_path)
    monkeypatch.chdir(repo)

    head_dest = tmp_path / "shallow-head"
    shallow._shallow_checkout("HEAD", head_dest)
    assert _git(head_dest, "rev-parse", "HEAD") == c3
    assert len(_git(head_dest, "log", "--oneline").splitlines()) == 1
    assert (
        subprocess.run(
            ["git", "-C", str(head_dest), "cat-file", "-e", c1], capture_output=True
        ).returncode
        == 1
    )

    prev_dest = tmp_path / "shallow-prev"
    shallow._shallow_checkout("HEAD~1", prev_dest)
    assert _git(prev_dest, "rev-parse", "HEAD") == c2
    assert len(_git(prev_dest, "log", "--oneline").splitlines()) == 1
    assert (prev_dest / "tests" / "history_test.py").is_file()
    assert not (prev_dest / "tests" / "test_head_only.py").exists()
    assert (
        subprocess.run(
            ["git", "-C", str(prev_dest), "cat-file", "-e", c1], capture_output=True
        ).returncode
        == 1
    )


def test_main_runs_changed_suffix_test_in_depth_1_checkout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, c1, c2, _c3 = _init_repo_with_commits(tmp_path)
    monkeypatch.chdir(repo)
    assert shallow.main(["--base", c1, "--head", c2]) == 0


def test_shallow_checkout_from_already_shallow_source_with_requested_commit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, _c1, c2, c3 = _init_repo_with_commits(tmp_path)
    shallow_src = tmp_path / "shallow-src"
    subprocess.run(
        ["git", "clone", "-q", "--depth", "1", f"file://{repo.resolve()}", str(shallow_src)],
        check=True,
    )
    _git(shallow_src, "fetch", "--depth", "1", f"file://{repo.resolve()}", c2)
    monkeypatch.chdir(shallow_src)

    dest = tmp_path / "nested-shallow"
    shallow._shallow_checkout(c2, dest)
    assert _git(dest, "rev-parse", "HEAD") == c2
    assert len(_git(dest, "log", "--oneline").splitlines()) == 1

    head_dest = tmp_path / "nested-shallow-head"
    shallow._shallow_checkout("HEAD", head_dest)
    assert _git(head_dest, "rev-parse", "HEAD") == c3


def test_main_fails_when_changed_test_files_collect_zero_tests(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, c1, _c2, _c3 = _init_repo_with_commits(tmp_path)
    (repo / "tests" / "test_no_tests.py").write_text(
        "# intentional empty test module\n", encoding="utf-8"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "c4-empty")
    c4 = _git(repo, "rev-parse", "HEAD")
    parent = _git(repo, "rev-parse", "HEAD~1")
    monkeypatch.chdir(repo)
    assert shallow.main(["--base", parent, "--head", c4]) == 1
    assert "collected zero tests" in capsys.readouterr().err


def test_collected_count_ignores_stacked_quiet_flags(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "test_ok.py").write_text(
        "def test_ok() -> None:\n    assert True\n", encoding="utf-8"
    )
    monkeypatch.setenv("PYTEST_ADDOPTS", "-q")
    assert shallow._collected_test_count(tmp_path, ["test_ok.py"]) == 1


def test_collected_count_ignores_config_quiet_addopts(tmp_path: Path) -> None:
    (tmp_path / "test_ok.py").write_text(
        "def test_ok() -> None:\n    assert True\n", encoding="utf-8"
    )
    (tmp_path / "pytest.ini").write_text("[pytest]\naddopts = -q\n", encoding="utf-8")
    assert shallow._collected_test_count(tmp_path, ["test_ok.py"]) == 1


def test_collected_count_zero_for_empty_module(tmp_path: Path) -> None:
    (tmp_path / "test_empty.py").write_text("# no tests\n", encoding="utf-8")
    assert shallow._collected_test_count(tmp_path, ["test_empty.py"]) == 0


def test_main_noops_when_collected_tests_all_deselected_by_markers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, c1, _c2, _c3 = _init_repo_with_commits(tmp_path)
    (repo / "tests" / "test_quarantined_only.py").write_text(
        "import pytest\n\n\n@pytest.mark.quarantine\ndef test_skipped_by_gate_markers() -> None:\n"
        "    assert True\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "c4-quarantined")
    c4 = _git(repo, "rev-parse", "HEAD")
    parent = _git(repo, "rev-parse", "HEAD~1")
    monkeypatch.chdir(repo)
    assert shallow.main(["--base", parent, "--head", c4]) == 0
    assert "deselected by marker expression" in capsys.readouterr().out
