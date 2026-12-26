import subprocess
import sys
from pathlib import Path

import scripts.check_test_reversal as check_test_reversal


def _run_git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, text=True, capture_output=True)


def _commit(repo: Path, message: str) -> str:
    _run_git(repo, "add", ".")
    _run_git(repo, "commit", "-qm", message)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()


def _init_repo(repo: Path) -> None:
    _run_git(repo, "init", "-q")
    _run_git(repo, "config", "user.email", "test@example.com")
    _run_git(repo, "config", "user.name", "Test User")


def _run_checker(repo: Path, base: str, head: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(Path(__file__).resolve().parents[2] / "scripts/check_test_reversal.py"),
            base,
            head,
        ],
        cwd=repo,
        text=True,
        capture_output=True,
    )


def test_altered_assertion_is_reported(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _init_repo(repo)
    test_file = repo / "tests" / "test_code.py"
    test_file.parent.mkdir()
    test_file.write_text(
        "def test_exit_code():\n    code = 1\n    assert code == 1\n",
        encoding="utf-8",
    )
    base = _commit(repo, "base")

    test_file.write_text(
        "def test_exit_code():\n    code = 1\n    assert code == 0\n",
        encoding="utf-8",
    )
    head = _commit(repo, "weakened")

    result = _run_checker(repo, base, head)
    assert result.returncode == 1
    assert "tests/test_code.py::test_exit_code" in result.stderr
    assert "1 of 1 assertions changed" in result.stdout


def _base_repair_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _init_repo(repo)
    helper = repo / "app.py"
    helper.write_text("def value():\n    return 1\n", encoding="utf-8")
    tests_dir = repo / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_existing.py").write_text(
        "import app\n\n\ndef test_existing():\n    assert app.value() == 1\n",
        encoding="utf-8",
    )
    (tests_dir / "test_old_name.py").write_text(
        "def test_keep_me():\n    assert 2 + 2 == 4\n",
        encoding="utf-8",
    )
    base = _commit(repo, "base")
    return repo, base


def _assert_repair_passes(label: str, repo: Path, base: str, head: str) -> None:
    result = _run_checker(repo, base, head)
    assert result.returncode == 0, f"{label}: {result.stderr}{result.stdout}"
    assert result.stdout.strip().startswith("0 of"), label


def test_ordinary_repairs_pass(tmp_path: Path) -> None:
    repo, base = _base_repair_repo(tmp_path)
    (repo / "tests" / "test_new.py").write_text(
        "def test_brand_new():\n    assert True\n",
        encoding="utf-8",
    )
    _assert_repair_passes("new test file", repo, base, _commit(repo, "new-test"))

    repo2, base2 = _base_repair_repo(tmp_path / "case-new-assertion")
    (repo2 / "tests" / "test_existing.py").write_text(
        "import app\n\n\ndef test_existing():\n    assert app.value() == 1\n    assert app.value() > 0\n",
        encoding="utf-8",
    )
    _assert_repair_passes(
        "new assertion in old test", repo2, base2, _commit(repo2, "new-assertion")
    )

    repo3, base3 = _base_repair_repo(tmp_path / "case-reformat")
    (repo3 / "tests" / "test_existing.py").write_text(
        "import app\n\n\ndef test_existing():\n    assert app.value()==1\n",
        encoding="utf-8",
    )
    _assert_repair_passes("reformatted assertion", repo3, base3, _commit(repo3, "reformat"))

    repo4, base4 = _base_repair_repo(tmp_path / "case-rename")
    (repo4 / "tests" / "test_old_name.py").unlink()
    (repo4 / "tests" / "test_new_name.py").write_text(
        "def test_renamed():\n    assert 2 + 2 == 4\n",
        encoding="utf-8",
    )
    _assert_repair_passes("renamed test with same body", repo4, base4, _commit(repo4, "rename"))

    repo5, base5 = _base_repair_repo(tmp_path / "case-setup")
    (repo5 / "tests" / "test_setup.py").write_text(
        "def test_setup():\n    value = 3\n    assert value == 3\n",
        encoding="utf-8",
    )
    _assert_repair_passes("changed set-up only", repo5, base5, _commit(repo5, "setup"))


def test_unreadable_file_is_not_a_pass(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _init_repo(repo)
    broken = repo / "tests" / "test_broken.py"
    broken.parent.mkdir()
    broken.write_text("def test_broken(:\n    assert True\n", encoding="utf-8")
    base = _commit(repo, "base")
    (repo / "note.txt").write_text("touch\n", encoding="utf-8")
    head = _commit(repo, "head-again")

    result = _run_checker(repo, base, head)
    assert result.returncode == 2
    assert result.returncode != 0


def test_deliberate_break_assertion_count_only_fails_altered_assertion_report(
    tmp_path: Path, monkeypatch
) -> None:
    original = check_test_reversal.compare_test_assertions

    def broken_compare(base_ref: str, head_ref: str) -> check_test_reversal.ComparisonResult:
        result = original(base_ref, head_ref)
        if result.parse_errors:
            return result
        return check_test_reversal.ComparisonResult(
            total_assertions=len(result.assertion_changes),
            changed_assertions=0,
        )

    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _init_repo(repo)
    test_file = repo / "tests" / "test_code.py"
    test_file.parent.mkdir()
    test_file.write_text(
        "def test_exit_code():\n    code = 1\n    assert code == 1\n",
        encoding="utf-8",
    )
    base = _commit(repo, "base")
    test_file.write_text(
        "def test_exit_code():\n    code = 1\n    assert code == 0\n",
        encoding="utf-8",
    )
    head = _commit(repo, "weakened")

    monkeypatch.chdir(repo)
    monkeypatch.setattr(check_test_reversal, "compare_test_assertions", broken_compare)
    assert check_test_reversal.main([base, head]) == 0

    monkeypatch.setattr(check_test_reversal, "compare_test_assertions", original)
    assert check_test_reversal.main([base, head]) == 1
