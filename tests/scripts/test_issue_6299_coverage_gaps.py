"""Issue #6299 — scripts/sync_test_dependencies.py coverage (lane D bundle)."""

from __future__ import annotations

from pathlib import Path

import pytest
import scripts.sync_test_dependencies as sync_deps
from scripts.sync_test_dependencies import LockDeclarationError, _locked_nonpackage_dependencies


@pytest.mark.parametrize(
    "line",
    [
        "pkg@1.0",
        "pkg==1.*",
        "pkg==1.0; python_version >= '3.10'",
        "pkg[extra]==1.0",
    ],
)
def test_locked_nonpackage_rejects_unsupported_lock_pins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, line: str
) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "requirements.lock").write_text(f"{line}\n", encoding="utf-8")
    monkeypatch.chdir(root)
    monkeypatch.setattr(sync_deps, "_config_root", lambda: root)
    with pytest.raises(LockDeclarationError, match="unsupported declaration"):
        _locked_nonpackage_dependencies()


def test_sync_main_without_project_table_advises_lock_maintenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "consumer"
    root.mkdir()
    pyproject = root / "pyproject.toml"
    pyproject.write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    monkeypatch.chdir(root)
    monkeypatch.setattr(sync_deps, "PYPROJECT_FILE", pyproject)
    monkeypatch.setattr(sync_deps, "find_missing_dependencies", lambda: {"pandas"})

    assert sync_deps.main([]) == 0
    assert "requirements.lock maintenance" in capsys.readouterr().out


def test_extract_requirement_name_returns_none_for_whitespace_token() -> None:
    assert sync_deps._extract_requirement_name("   ") is None


def test_sync_main_reports_lock_declaration_errors(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "requirements.lock").write_text("not-a-pin\n", encoding="utf-8")
    (root / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    monkeypatch.chdir(root)
    monkeypatch.setattr(sync_deps, "PYPROJECT_FILE", root / "pyproject.toml")
    assert sync_deps.main(["--verify"]) == 2


def test_sync_main_verify_with_project_table_exits_one_when_deps_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    pyproject = root / "pyproject.toml"
    pyproject.write_text(
        "\n".join(
            [
                "[project]",
                "dependencies = []",
                "",
                "[project.optional-dependencies]",
                "dev = []",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    tests = root / "tests"
    tests.mkdir()
    (tests / "test_needs_pandas.py").write_text("import pandas\n", encoding="utf-8")
    monkeypatch.chdir(root)
    monkeypatch.setattr(sync_deps, "PYPROJECT_FILE", pyproject)
    assert sync_deps.main(["--verify"]) == 1
    assert "sync_test_dependencies.py --fix" in capsys.readouterr().out


def test_sync_main_verify_fails_when_dependencies_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    pyproject = root / "pyproject.toml"
    pyproject.write_text(
        "\n".join(
            [
                "[project]",
                'dependencies = ["requests==2.32.0"]',
                "",
                "[project.optional-dependencies]",
                "dev = []",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    tests = root / "tests"
    tests.mkdir()
    (tests / "test_extra.py").write_text("import pandas\n", encoding="utf-8")
    monkeypatch.chdir(root)
    monkeypatch.setattr(sync_deps, "PYPROJECT_FILE", pyproject)
    assert sync_deps.main(["--verify"]) == 1


def test_sync_locked_nonpackage_skips_comments_and_blank_pins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "requirements.lock").write_text(
        "\n".join(["", "# comment", "requests==2.32.0", "   "]) + "\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(root)
    monkeypatch.setattr(sync_deps, "_config_root", lambda: root)
    declared, groups = sync_deps._locked_nonpackage_dependencies()
    assert "requests" in declared
    assert groups["requirements.lock"] == ["requests==2.32.0"]


def test_sync_add_dependencies_exits_for_non_package_repos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    pyproject = root / "pyproject.toml"
    pyproject.write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    monkeypatch.setattr(sync_deps, "PYPROJECT_FILE", pyproject)
    with pytest.raises(SystemExit, match="Cannot --fix a non-package"):
        sync_deps.add_dependencies_to_pyproject({"pandas"}, fix=True)


def test_extract_requirement_name_returns_none_for_bare_specifier_token() -> None:
    assert sync_deps._extract_requirement_name("==1.0") is None


def test_extract_requirement_name_returns_none_for_bracket_only_token() -> None:
    assert sync_deps._extract_requirement_name("[extra]==1.0") is None


def test_sync_pythonpath_helpers_recognize_tests_directory_entries() -> None:
    assert sync_deps._pythonpath_entry_is_tests_dir("./tests")
    assert sync_deps._pythonpath_entry_is_tests_dir("pkg/./tests")
    assert not sync_deps._pythonpath_entry_is_tests_dir("src")
    assert sync_deps._pythonpath_has_tests("src tests")
    assert sync_deps._pythonpath_has_tests(["lib", "tests"])


def test_extract_requirement_name_returns_none_when_token_is_only_whitespace() -> None:
    assert sync_deps._extract_requirement_name("   \t  ") is None


def test_sync_declared_dependencies_skip_unnamed_requirement_tokens(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    pyproject = root / "pyproject.toml"
    pyproject.write_text(
        "\n".join(
            [
                "[project]",
                'dependencies = ["===1.0"]',
                "",
                "[project.optional-dependencies]",
                "dev = []",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(root)
    monkeypatch.setattr(sync_deps, "PYPROJECT_FILE", pyproject)
    declared, groups = sync_deps.get_declared_dependencies()
    assert declared == set()
    assert groups["dependencies"] == ["===1.0"]


def test_sync_pythonpath_has_tests_accepts_list_entries() -> None:
    assert sync_deps._pythonpath_has_tests(["src", "tests", "extra"]) is True


def test_sync_pytest_toml_pythonpath_returns_false_on_invalid_toml(tmp_path: Path) -> None:
    broken = tmp_path / "pytest.toml"
    broken.write_bytes(b"[[[not valid toml")
    assert sync_deps._tests_dir_on_pytest_toml_pythonpath(broken) is False


def test_sync_tests_dir_on_pythonpath_reads_tox_ini_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "tox.ini").write_text("[pytest]\npythonpath = tests\n", encoding="utf-8")
    monkeypatch.chdir(root)
    monkeypatch.setattr(sync_deps, "PYPROJECT_FILE", root / "missing-pyproject.toml")
    assert sync_deps._tests_dir_on_pythonpath() is True


def test_sync_pyproject_pythonpath_reads_ini_options_table(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[tool.pytest.ini_options]\npythonpath = ["tests"]\n', encoding="utf-8")
    assert sync_deps._tests_dir_on_pyproject_pythonpath(pyproject) is True


def test_sync_read_local_modules_skips_comments_and_blanks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    modules_file = tmp_path / ".project_modules.txt"
    modules_file.write_text("# ignore\n\nhelper\n  \n", encoding="utf-8")
    monkeypatch.setattr(sync_deps, "LOCAL_MODULES_FILE", modules_file)
    assert sync_deps._read_local_modules() == {"helper"}


def test_sync_pythonpath_has_tests_returns_false_for_non_string_iterable() -> None:
    assert sync_deps._pythonpath_has_tests(42) is False


def test_pythonpath_has_tests_splits_string_entries_on_whitespace() -> None:
    assert sync_deps._pythonpath_has_tests('src "tests/helpers"') is False
    assert sync_deps._pythonpath_has_tests("lib tests extra") is True


def test_sync_locked_nonpackage_raises_when_lock_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    lock = root / "requirements.lock"
    lock.write_text("requests==2.32.0\n", encoding="utf-8")
    monkeypatch.chdir(root)
    monkeypatch.setattr(sync_deps, "_config_root", lambda: root)
    real_read_text = Path.read_text

    def selective_read_text(self: Path, *args: object, **kwargs: object) -> str:
        if self == lock:
            raise OSError("permission denied")
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", selective_read_text)
    with pytest.raises(LockDeclarationError, match="cannot read canonical lock"):
        _locked_nonpackage_dependencies()
