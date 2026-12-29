import pytest
from scripts import repo_review_evaluator as evaluator

# Import before patching so REAL_RESOLVE_ORCHESTRATOR_CLI is captured in _orchestrator_cli_guard.
from tests.scripts.repo_review import _orchestrator_cli_guard  # noqa: F401


@pytest.fixture(autouse=True)
def _repo_review_tests_do_not_resolve_orchestrator_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    """Repo-review tests must not start the local keepalive_evidence Brain (real GitHub calls)."""
    monkeypatch.setattr(evaluator, "_resolve_orchestrator_cli", lambda *_args, **_kwargs: None)
