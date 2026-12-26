"""Tests for followup_generator_file_lock.py module."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.langchain.followup_generator_file_lock import (
    get_git_directory,
    get_lock_file_path,
    locked_followup_generator_module_file,
)


def test_get_git_directory_regular_repo(tmp_path: Path) -> None:
    """Test get_git_directory with a regular Git repo where .git is a directory."""
    git_dir = tmp_path / ".git"
    git_dir.mkdir()

    result = get_git_directory(tmp_path)
    assert result == git_dir


def test_get_git_directory_linked_worktree(tmp_path: Path) -> None:
    """Test get_git_directory with a linked worktree where .git is a file."""
    # Create a .git file pointing to another directory
    git_dir = tmp_path / "actual_git"
    git_dir.mkdir()

    git_file = tmp_path / ".git"
    git_file.write_text(f"gitdir: {git_dir}")

    result = get_git_directory(tmp_path)
    assert result == git_dir


def test_get_git_directory_relative_gitdir(tmp_path: Path) -> None:
    """Test get_git_directory with a relative gitdir: path."""
    # Create a subdirectory for the actual git
    git_dir = tmp_path / "subdir" / ".git"
    git_dir.mkdir(parents=True)

    git_file = tmp_path / ".git"
    git_file.write_text("gitdir: subdir/.git")

    result = get_git_directory(tmp_path)
    assert result == git_dir


def test_get_git_directory_expanded_user(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test get_git_directory with ~ expansion in gitdir: path."""
    # Create a home directory
    home = tmp_path / "home"
    home.mkdir()
    git_dir = home / ".git"
    git_dir.mkdir()

    # Create repo with ~ path
    repo = tmp_path / "repo"
    repo.mkdir()
    git_file = repo / ".git"
    git_file.write_text("gitdir: ~/.git")

    monkeypatch.setenv("HOME", str(home))
    result = get_git_directory(repo)
    assert result == git_dir


def test_get_lock_file_path(tmp_path: Path) -> None:
    """Test get_lock_file_path returns correct path."""
    git_dir = tmp_path / ".git"
    git_dir.mkdir()

    lock_path = get_lock_file_path(tmp_path)
    assert lock_path == git_dir / "pytest-followup-generator.lock"


def test_locked_followup_generator_module_file_creates_directory(tmp_path: Path) -> None:
    """Test locked_followup_generator_module_file creates the directory."""
    git_dir = tmp_path / "subdir" / ".git"

    # Create .git as a file pointing to git_dir
    git_file = tmp_path / ".git"
    git_file.write_text("gitdir: subdir/.git")

    # The actual git directory doesn't exist yet
    assert not git_dir.exists()

    # Call the function which should create it
    lock_path = locked_followup_generator_module_file(tmp_path)

    # Check that the directory was created
    assert git_dir.exists()
    assert git_dir.is_dir()
    assert lock_path == git_dir / "pytest-followup-generator.lock"


def test_locked_followup_generator_module_file_linked_worktree(tmp_path: Path) -> None:
    """Regression test: locked_followup_generator_module_file works in linked worktrees."""
    # Simulate a linked worktree where .git is a file
    actual_git = tmp_path / "actual_git"
    actual_git.mkdir()

    repo_root = tmp_path / "worktree"
    repo_root.mkdir()
    git_file = repo_root / ".git"
    git_file.write_text("gitdir: ../actual_git")

    # Call the function
    lock_path = locked_followup_generator_module_file(repo_root)

    # Verify the lock file path is in the actual git directory
    assert lock_path.parent == actual_git
    assert lock_path.name == "pytest-followup-generator.lock"

    # Verify the directory was created
    assert actual_git.exists()
    assert actual_git.is_dir()
