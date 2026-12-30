import pytest
from scripts import repo_review_evaluator as evaluator


@pytest.fixture(autouse=True)
def _repo_review_tests_do_not_resolve_orchestrator_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    """Repo-review tests must not start the local keepalive_evidence Brain (real GitHub calls)."""
    monkeypatch.setattr(evaluator, "_resolve_orchestrator_cli", lambda *_args, **_kwargs: None)
