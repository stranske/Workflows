import importlib.util
import os
import subprocess
import sys
from types import ModuleType

import pytest

if importlib.util.find_spec("requests") is None:
    requests_stub = ModuleType("requests")
    requests_stub.post = None  # type: ignore[attr-defined]
    sys.modules["requests"] = requests_stub

from tests import network_guard
from tests._autofix_diag import DiagnosticsRecorder, autofix_recorder  # noqa: F401


def pytest_configure(config: pytest.Config) -> None:
    network_guard.install()
    network_guard.apply_to_env()


def pytest_runtest_setup(item: pytest.Item) -> None:
    if item.get_closest_marker("requires_network"):
        network_guard.uninstall()
    else:
        network_guard.install(active=True)


@pytest.fixture(scope="session", autouse=True)
def _guard_python_subprocesses() -> None:
    original_run = subprocess.run
    original_popen = subprocess.Popen

    def guarded_run(*args, **kwargs):
        return network_guard.guarded_subprocess_run(original_run, *args, **kwargs)

    class GuardedPopen(original_popen):
        def __init__(self, *args, **kwargs):
            cmd = args[0] if args else kwargs.get("args")
            if isinstance(cmd, (list, tuple)):
                kwargs = dict(kwargs)
                kwargs["env"] = dict(network_guard.apply_to_env(kwargs.get("env")))
                new_cmd = network_guard._rewrite_python_command(cmd)
                if args:
                    args = (new_cmd, *args[1:])
                else:
                    kwargs["args"] = new_cmd
            super().__init__(*args, **kwargs)

    subprocess.run = guarded_run  # type: ignore[assignment]
    subprocess.Popen = GuardedPopen  # type: ignore[misc,assignment]
    yield
    subprocess.run = original_run  # type: ignore[assignment]
    subprocess.Popen = original_popen  # type: ignore[assignment]


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Expose repair classification markers in compatible JUnit reports.

    ``user_properties`` are serialized only by pytest's JUnit reporter.  Skip
    ordinary runs and xunit2, whose schema does not allow testcase properties.
    """
    if not config.getoption("xmlpath", default=None) or config.getini("junit_family") not in {
        "xunit1",
        "legacy",
    }:
        return
    for item in items:
        for name in ("cosmetic", "runtime"):
            entry = ("test_markers", name)
            if item.get_closest_marker(name) is not None and entry not in item.user_properties:
                item.user_properties.append(entry)


@pytest.fixture
def injection_samples() -> list[dict[str, str]]:
    import json
    from pathlib import Path

    fixture_path = Path(__file__).resolve().parent / "fixtures" / "prompt_injection_samples.json"
    return json.loads(fixture_path.read_text(encoding="utf-8"))


@pytest.fixture
def llm_env_sentinel(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    values = {
        "GITHUB_REPOSITORY": "sentinel/repo",
        "GITHUB_RUN_ID": "run-777",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    return values


@pytest.fixture
def llm_metadata_sentinel(llm_env_sentinel: dict[str, str]):
    def _build(
        *,
        operation: str,
        pr_number: int | str | None = None,
        issue_number: int | str | None = None,
        issue_or_pr_number: int | str | None = None,
    ) -> dict[str, object]:
        if issue_or_pr_number is None:
            if pr_number is not None:
                issue_or_pr_number = pr_number
            elif issue_number is not None:
                issue_or_pr_number = issue_number
            else:
                issue_or_pr_number = "unknown"
        metadata = {
            "repo": llm_env_sentinel["GITHUB_REPOSITORY"],
            "run_id": llm_env_sentinel["GITHUB_RUN_ID"],
            "issue_or_pr_number": str(issue_or_pr_number),
            "operation": operation,
            "pr_number": str(pr_number) if pr_number is not None else None,
            "issue_number": str(issue_number) if issue_number is not None else None,
        }
        try:
            from tools import llm_provider

            langsmith_enabled = llm_provider._ensure_langsmith_enabled()
        except ImportError:
            langsmith_enabled = bool(os.environ.get("LANGSMITH_API_KEY"))
        if langsmith_enabled:
            metadata["langsmith_project"] = os.environ.get("LANGCHAIN_PROJECT", "workflows-agents")
        return metadata

    return _build


@pytest.fixture
def llm_config_sentinel(
    llm_env_sentinel: dict[str, str],
    llm_metadata_sentinel,
):
    def _build(
        *,
        operation: str,
        pr_number: int | str | None = None,
        issue_number: int | str | None = None,
        issue_or_pr_number: int | str | None = None,
    ) -> dict[str, object]:
        metadata = llm_metadata_sentinel(
            operation=operation,
            pr_number=pr_number,
            issue_number=issue_number,
            issue_or_pr_number=issue_or_pr_number,
        )
        tags = [
            "workflows-agents",
            f"operation:{operation}",
            f"repo:{llm_env_sentinel['GITHUB_REPOSITORY']}",
            f"issue_or_pr:{metadata['issue_or_pr_number']}",
            f"run_id:{llm_env_sentinel['GITHUB_RUN_ID']}",
        ]
        return {"metadata": metadata, "tags": tags}

    return _build


@pytest.fixture
def llm_typeerror_client_factory():
    class TypeErrorClient:
        def __init__(self, response: object, message: str = "bad config") -> None:
            self.response = response
            self.message = message
            self.calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
            self.fail_first = True

        def invoke(self, *args: object, **kwargs: object) -> object:
            self.calls.append((args, dict(kwargs)))
            if self.fail_first:
                self.fail_first = False
                raise TypeError(self.message)
            return self.response

    return TypeErrorClient
