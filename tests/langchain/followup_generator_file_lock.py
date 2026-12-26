"""
File lock utility for followup generator tests.

Provides safe file locking that works with both regular Git repos
and linked worktrees where .git is a file pointing to the actual Git directory.
"""

from __future__ import annotations

from pathlib import Path


def get_git_directory(repo_root: Path | None = None) -> Path:
    """Resolve the actual Git directory for a repository.

    Handles linked worktrees where .git is a file containing a gitdir: pointer.

    Args:
        repo_root: The repository root. If None, uses current working directory.

    Returns:
        The resolved Git directory path.
    """
    repo_root = Path.cwd() if repo_root is None else Path(repo_root)

    # Check if .git is a file (linked worktree)
    git_file = repo_root / ".git"
    if git_file.is_file():
        # Read the gitdir: pointer
        try:
            with git_file.open("r") as f:
                line = f.readline().strip()
                if line.startswith("gitdir: "):
                    git_dir_path = Path(line[8:]).expanduser()
                    # Handle relative paths
                    if not git_dir_path.is_absolute():
                        git_dir_path = (repo_root / git_dir_path).resolve()
                    return git_dir_path
        except OSError:
            pass
        # If not a valid gitdir file, fall back to .git directory

    # Check if .git is a directory
    git_dir = repo_root / ".git"
    if git_dir.is_dir():
        return git_dir

    # Fall back to using git rev-parse
    try:
        import subprocess

        result = subprocess.run(
            ["git", "rev-parse", "--git-dir"],
            capture_output=True,
            text=True,
            check=True,
            cwd=repo_root,
        )
        git_dir_path = Path(result.stdout.strip())
        if git_dir_path.is_absolute():
            return git_dir_path
        return (repo_root / git_dir_path).resolve()
    except Exception:
        pass

    # Final fallback
    return repo_root / ".git"


def get_lock_file_path(repo_root: Path | None = None) -> Path:
    """Get the path to the followup generator lock file.

    The lock file is placed in the resolved Git directory to ensure
    mkdir(parents=True, exist_ok=True) works in linked worktrees.

    Args:
        repo_root: The repository root. If None, uses current working directory.

    Returns:
        The path to the lock file.
    """
    git_dir = get_git_directory(repo_root)
    return git_dir / "pytest-followup-generator.lock"


def locked_followup_generator_module_file(
    repo_root: Path | None = None,
) -> Path:
    """Get the lock file path and ensure its directory exists.

    This is the main entry point for tests that need a lock file.
    The directory is created if it doesn't exist, which works correctly
    even in linked worktrees where .git is a file.

    Args:
        repo_root: The repository root. If None, uses current working directory.

    Returns:
        The path to the lock file.
    """
    lock_path = get_lock_file_path(repo_root)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    return lock_path
