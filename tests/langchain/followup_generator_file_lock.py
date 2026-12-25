"""Serialize tests that temporarily rewrite followup_issue_generator.py on disk."""

from __future__ import annotations

import fcntl
from contextlib import contextmanager
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
GENERATOR_PATH = REPO_ROOT / "scripts/langchain/followup_issue_generator.py"
_FOLLOWUP_GENERATOR_TEST_LOCK = REPO_ROOT / ".git" / "pytest-followup-generator.lock"


@contextmanager
def locked_followup_generator_module_file():
    """Hold an exclusive lock while the generator module file may be mutated or read from disk."""
    _FOLLOWUP_GENERATOR_TEST_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with _FOLLOWUP_GENERATOR_TEST_LOCK.open("a+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
