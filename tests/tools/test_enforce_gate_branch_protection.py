from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from tools import enforce_gate_branch_protection as gate


class FakeResponse:
    def __init__(
        self,
        *,
        status_code: int = 200,
        json_data: Any = None,
        text: str = "",
        headers: dict[str, str] | None = None,
        content: bytes | None = b"{}",
        json_error: Exception | None = None,
    ) -> None:
        self.status_code = status_code
        self._json_data = json_data
        self.text = text
        self.headers = headers or {}
        self.content = content if content is not None else b""
        self._json_error = json_error

    def json(self) -> Any:
        if self._json_error is not None:
            raise self._json_error
        if isinstance(self._json_data, Exception):
            raise self._json_data
        if self._json_data is None and self.content == b"":
            raise ValueError("No JSON data available and content is empty")
        return self._json_data


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, str, dict | None]] = []

    def get(self, url: str, *, timeout: int) -> FakeResponse:
        self.calls.append(("GET", url, None))
        return self.responses.pop(0)

    def patch(self, url: str, *, json: dict | None = None, timeout: int) -> FakeResponse:
        self.calls.append(("PATCH", url, json))
        return self.responses.pop(0)

    def put(self, url: str, *, json: dict | None = None, timeout: int) -> FakeResponse:
        self.calls.append(("PUT", url, json))
        return self.responses.pop(0)


def test_resolve_api_root_prefers_explicit_env_and_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert gate.resolve_api_root(" https://github.example.com/api/v3/ ") == (
        "https://github.example.com/api/v3"
    )
    assert gate.resolve_api_root("   ") == gate.DEFAULT_API_ROOT

    monkeypatch.setenv("GITHUB_API_URL", "https://enterprise.example/api/v3///")
    assert gate.resolve_api_root(None) == "https://enterprise.example/api/v3"

    monkeypatch.delenv("GITHUB_API_URL", raising=False)
    assert gate.resolve_api_root(None) == gate.DEFAULT_API_ROOT


def test_status_and_branch_urls_use_normalized_api_root() -> None:
    api_root = gate.resolve_api_root("https://github.example.com/api/v3/")

    assert gate._status_checks_url("octo/repo", "main", api_root=api_root) == (
        "https://github.example.com/api/v3/repos/octo/repo/branches/main"
        "/protection/required_status_checks"
    )
    assert gate._branch_url("octo/repo", "release/v1", api_root=api_root) == (
        "https://github.example.com/api/v3/repos/octo/repo/branches/release/v1"
    )


def test_state_from_status_payload_normalizes_contexts_and_strict() -> None:
    state = gate._state_from_status_payload(
        {"contexts": ["zeta", 3, "alpha"]},
        default_strict=None,
    )
    assert state == gate.StatusCheckState(strict=None, contexts=["3", "alpha", "zeta"])

    state = gate._state_from_status_payload(
        {"contexts": "Gate / gate", "strict": 0},
        default_strict=True,
    )
    assert state == gate.StatusCheckState(strict=False, contexts=[])


def test_response_message_prefers_json_message_and_falls_back_to_text() -> None:
    assert (
        gate._response_message(FakeResponse(json_data={"message": "secondary rate limit"}))
        == "secondary rate limit"
    )
    assert (
        gate._response_message(FakeResponse(json_data={"message": "   "}, text="  plain error  "))
        == "plain error"
    )
    assert (
        gate._response_message(FakeResponse(json_data=ValueError("not json"), text=" raw "))
        == "raw"
    )


def test_is_rate_limit_response_detects_status_headers_and_messages() -> None:
    assert gate._is_rate_limit_response(FakeResponse(status_code=429)) is True
    assert (
        gate._is_rate_limit_response(
            FakeResponse(status_code=403, headers={"X-RateLimit-Remaining": "0"})
        )
        is True
    )
    assert (
        gate._is_rate_limit_response(
            FakeResponse(
                status_code=403,
                headers={"x-ratelimit-remaining": "not-a-number"},
                json_data={"message": "secondary Rate Limit reached"},
            )
        )
        is True
    )
    assert (
        gate._is_rate_limit_response(
            FakeResponse(status_code=403, headers={"X-RateLimit-Remaining": "1"})
        )
        is False
    )
    assert gate._is_rate_limit_response(FakeResponse(status_code=500)) is False


def test_retry_delay_seconds_uses_retry_after_reset_and_minimum(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gate, "RATE_LIMIT_BASE_DELAY", 2.0)
    monkeypatch.setattr(gate, "RATE_LIMIT_MIN_DELAY", 1.0)

    assert (
        gate._retry_delay_seconds(
            FakeResponse(headers={"Retry-After": "7"}),
            attempt=1,
        )
        == 7
    )
    assert (
        gate._retry_delay_seconds(
            FakeResponse(headers={"Retry-After": "bad"}),
            attempt=1,
        )
        == 2
    )

    monkeypatch.setattr(gate.time, "time", lambda: 100.0)
    assert gate._retry_delay_seconds(
        FakeResponse(headers={"x-ratelimit-reset": "105"}),
        attempt=1,
    ) == pytest.approx(5.5)

    monkeypatch.setattr(gate, "RATE_LIMIT_BASE_DELAY", 0.1)
    monkeypatch.setattr(gate, "RATE_LIMIT_MIN_DELAY", 1.5)
    assert gate._retry_delay_seconds(FakeResponse(), attempt=1) == 1.5


def test_call_with_rate_limit_retry_returns_success_after_sleep(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = FakeSession(
        [
            FakeResponse(status_code=429, headers={"Retry-After": "3"}),
            FakeResponse(status_code=200, json_data={"ok": True}),
        ]
    )
    sleeps: list[float] = []

    monkeypatch.setattr(gate, "RATE_LIMIT_MAX_ATTEMPTS", 3)
    monkeypatch.setattr(gate, "_sleep", sleeps.append)

    response = gate._call_with_rate_limit_retry(
        "fetching guard state",
        lambda: session.get("https://api.example.test/repos/octo/repo", timeout=30),
    )

    assert response.status_code == 200
    assert sleeps == [3]
    assert session.calls == [
        ("GET", "https://api.example.test/repos/octo/repo", None),
        ("GET", "https://api.example.test/repos/octo/repo", None),
    ]


def test_call_with_rate_limit_retry_raises_after_exhaustion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = FakeSession(
        [
            FakeResponse(status_code=429, json_data={"message": "slow down"}),
            FakeResponse(status_code=403, headers={"X-RateLimit-Remaining": "0"}),
        ]
    )
    sleeps: list[float] = []

    monkeypatch.setattr(gate, "RATE_LIMIT_MAX_ATTEMPTS", 2)
    monkeypatch.setattr(gate, "RATE_LIMIT_BASE_DELAY", 0.5)
    monkeypatch.setattr(gate, "RATE_LIMIT_MIN_DELAY", 0.5)
    monkeypatch.setattr(gate, "_sleep", sleeps.append)

    with pytest.raises(gate.BranchProtectionError) as exc_info:
        gate._call_with_rate_limit_retry(
            "fetching guard state",
            lambda: session.get("https://api.example.test/repos/octo/repo", timeout=30),
        )

    assert sleeps == [0.5]
    assert "exhausted 2 attempts" in str(exc_info.value)
    assert "Last response: 403" in str(exc_info.value)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"protection": None},
        {"protection": {"enabled": False}},
        {"protection": {"enabled": True}},
        {"protection": {"enabled": True, "required_status_checks": None}},
    ],
)
def test_state_from_branch_payload_raises_for_disabled_or_missing_protection(
    payload: dict[str, Any],
) -> None:
    with pytest.raises(gate.BranchProtectionMissingError):
        gate._state_from_branch_payload(payload)


def test_state_from_branch_payload_uses_required_status_checks() -> None:
    state = gate._state_from_branch_payload(
        {
            "protection": {
                "enabled": True,
                "required_status_checks": {
                    "contexts": ["Health 45 Agents Guard / guard", "Gate / gate"],
                },
            }
        }
    )

    assert state == gate.StatusCheckState(
        strict=None,
        contexts=["Gate / gate", "Health 45 Agents Guard / guard"],
    )


def test_state_from_branch_payload_preserves_explicit_strict_value() -> None:
    state = gate._state_from_branch_payload(
        {
            "protection": {
                "enabled": True,
                "required_status_checks": {
                    "strict": False,
                    "contexts": ["Gate / gate"],
                },
            }
        }
    )

    assert state == gate.StatusCheckState(strict=False, contexts=["Gate / gate"])


def test_allow_non_strict_accepts_a_deliberately_non_strict_policy(monkeypatch, capsys):
    """A non-strict ruleset is not drift when the reviewed policy is non-strict."""
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=False, contexts=["summary"]),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--check",
            "--allow-non-strict",
            "--no-clean",
            "--context",
            "summary",
        ]
    )

    out = capsys.readouterr().out
    assert exit_code == 0
    assert "No changes required." in out
    assert "Desired 'require up to date': False" in out


def test_snapshot_desired_strict_tracks_allow_non_strict(monkeypatch, tmp_path):
    """The health artifact must not claim strict enforcement --apply would not create."""
    import json

    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=False, contexts=["summary"]),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())
    snapshot_path = tmp_path / "snapshot.json"

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--check",
            "--allow-non-strict",
            "--no-clean",
            "--context",
            "summary",
            "--snapshot",
            str(snapshot_path),
        ]
    )

    snapshot = json.loads(snapshot_path.read_text())
    assert exit_code == 0
    assert snapshot["desired"]["strict"] is False


def test_allow_non_strict_snapshot_keeps_already_strict_as_accepted_target(monkeypatch, tmp_path):
    """Already-strict + --allow-non-strict must not report a True→False 'In sync' target."""
    import json

    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=True, contexts=["summary"]),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())
    snapshot_path = tmp_path / "snapshot.json"

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--check",
            "--allow-non-strict",
            "--no-clean",
            "--context",
            "summary",
            "--snapshot",
            str(snapshot_path),
        ]
    )

    snapshot = json.loads(snapshot_path.read_text())
    assert exit_code == 0
    assert snapshot["changes_required"] is False
    assert snapshot["current"]["strict"] is True
    assert snapshot["desired"]["strict"] is True


def test_fetch_error_snapshot_under_allow_non_strict_records_non_strict_desired(
    monkeypatch, tmp_path
):
    """Error-path snapshots must keep desired.strict=False under --allow-non-strict."""
    import json

    monkeypatch.setenv("GITHUB_TOKEN", "token")

    def _raise(*_a, **_k):
        raise gate.BranchProtectionError("status checks unavailable")

    monkeypatch.setattr(gate, "fetch_status_checks", _raise)
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())
    snapshot_path = tmp_path / "snapshot.json"

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--check",
            "--allow-non-strict",
            "--no-clean",
            "--context",
            "summary",
            "--snapshot",
            str(snapshot_path),
        ]
    )

    snapshot = json.loads(snapshot_path.read_text())
    assert exit_code == 1
    assert snapshot["error"] == "status checks unavailable"
    assert snapshot["desired"]["strict"] is False


def test_apply_allow_non_strict_preserves_already_strict_during_context_drift(
    monkeypatch, tmp_path
):
    """Context updates under --allow-non-strict must not disable an already-strict policy."""
    import json

    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=True, contexts=["summary"]),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())
    captured: dict[str, Any] = {}

    def _update(_session, _repo, _branch, *, contexts, strict, api_root=None):
        captured["contexts"] = list(contexts)
        captured["strict"] = strict
        return gate.StatusCheckState(strict=strict, contexts=list(contexts))

    monkeypatch.setattr(gate, "update_status_checks", _update)
    snapshot_path = tmp_path / "snapshot.json"

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--apply",
            "--allow-non-strict",
            "--no-clean",
            "--context",
            "Gate / gate",
            "--snapshot",
            str(snapshot_path),
        ]
    )

    snapshot = json.loads(snapshot_path.read_text())
    assert exit_code == 0
    assert captured["strict"] is True
    assert "Gate / gate" in captured["contexts"]
    assert snapshot["desired"]["strict"] is True
    assert snapshot["after"]["strict"] is True


def test_without_allow_non_strict_a_non_strict_policy_is_still_drift(monkeypatch, capsys):
    """The default is unchanged: non-strict counts as drift unless opted out."""
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=False, contexts=["summary"]),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    exit_code = gate.main(["--repo", "octo/repo", "--check", "--no-clean", "--context", "summary"])

    out = capsys.readouterr().out
    assert exit_code == 1
    assert "Would enable 'require branches to be up to date'." in out


def test_allow_non_strict_conflicts_with_require_strict(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    with pytest.raises(SystemExit):
        gate.main(["--repo", "octo/repo", "--check", "--allow-non-strict", "--require-strict"])


def test_resolve_api_root_prefers_explicit_and_env(monkeypatch: pytest.MonkeyPatch) -> None:
    assert gate.resolve_api_root("https://api.example.com/") == "https://api.example.com"

    monkeypatch.setenv("GITHUB_API_URL", "https://enterprise.example.com/api/v3/")
    assert gate.resolve_api_root(None) == "https://enterprise.example.com/api/v3"

    monkeypatch.delenv("GITHUB_API_URL", raising=False)
    assert gate.resolve_api_root("") == gate.DEFAULT_API_ROOT


def test_state_from_status_payload_handles_contexts_and_strict() -> None:
    state = gate._state_from_status_payload(
        {"contexts": ["b", "a"], "strict": None},
        default_strict=True,
    )
    assert state.contexts == ["a", "b"]
    assert state.strict is None


def test_is_rate_limit_response_detects_exhaustion() -> None:
    assert gate._is_rate_limit_response(FakeResponse(status_code=429)) is True

    assert (
        gate._is_rate_limit_response(
            FakeResponse(status_code=403, headers={"X-RateLimit-Remaining": "0"})
        )
        is True
    )

    assert (
        gate._is_rate_limit_response(
            FakeResponse(status_code=403, json_data={"message": "Rate limit exceeded"})
        )
        is True
    )

    assert gate._is_rate_limit_response(FakeResponse(status_code=403)) is False


def test_retry_delay_seconds_prefers_retry_after(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate, "RATE_LIMIT_BASE_DELAY", 1.0)
    monkeypatch.setattr(gate, "RATE_LIMIT_MIN_DELAY", 0.5)

    response = FakeResponse(headers={"Retry-After": "5"})
    assert gate._retry_delay_seconds(response, attempt=1) >= 5

    monkeypatch.setattr(gate.time, "time", lambda: 100.0)
    response = FakeResponse(headers={"X-RateLimit-Reset": "111"})
    assert gate._retry_delay_seconds(response, attempt=1) >= 11.0


def test_call_with_rate_limit_retry_recovers(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = [
        FakeResponse(status_code=429, headers={"Retry-After": "0.1"}),
        FakeResponse(status_code=200),
    ]
    sleeps: list[float] = []

    def fake_call() -> FakeResponse:
        return responses.pop(0)

    monkeypatch.setattr(gate, "_sleep", lambda delay: sleeps.append(delay))

    response = gate._call_with_rate_limit_retry("fetching", fake_call)

    assert response.status_code == 200
    assert sleeps


def test_fetch_status_checks_uses_ruleset_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    session = SimpleNamespace(get=lambda *args, **kwargs: FakeResponse(status_code=404))
    expected = gate.StatusCheckState(strict=True, contexts=["Gate / gate"])

    monkeypatch.setattr(gate, "_fetch_ruleset_status_checks", lambda *args, **kwargs: expected)

    assert (
        gate.fetch_status_checks(session, "octo/repo", "main", api_root="https://api.test")
        == expected
    )


def test_fetch_ruleset_status_checks_collects_contexts() -> None:
    rulesets = [
        {
            "id": 1,
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
        }
    ]
    ruleset_detail = {
        "rules": [
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": True,
                    "required_status_checks": [{"context": "Gate / gate"}],
                },
            }
        ]
    }

    def fake_get(url: str, timeout: int = 30) -> FakeResponse:
        if url.endswith("/rulesets"):
            return FakeResponse(status_code=200, json_data=rulesets)
        if url.endswith("/rulesets/1"):
            return FakeResponse(status_code=200, json_data=ruleset_detail)
        return FakeResponse(status_code=404)

    session = SimpleNamespace(get=fake_get)
    state = gate._fetch_ruleset_status_checks(
        session, "octo/repo", "main", api_root="https://api.test"
    )

    assert state is not None
    assert state.contexts == ["Gate / gate"]
    assert state.strict is True


def test_main_check_returns_nonzero_on_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_TOKEN", "token")

    def fake_fetch(*args, **kwargs):
        return gate.StatusCheckState(strict=False, contexts=[])

    monkeypatch.setattr(gate, "fetch_status_checks", fake_fetch)

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--check",
            "--context",
            "Gate / gate",
            "--context",
            "Health 45 Agents Guard / guard",
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 1
    assert "Would add contexts" in captured.out
    assert "Would enable 'require branches to be up to date'." in captured.out


def test_main_apply_updates_and_writes_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_TOKEN", "token")

    def fake_fetch(*args, **kwargs):
        return gate.StatusCheckState(strict=False, contexts=["Other / job"])

    def fake_update(*args, **kwargs):
        return gate.StatusCheckState(
            strict=True,
            contexts=[
                "Gate / gate",
                "Health 45 Agents Guard / guard",
            ],
        )

    monkeypatch.setattr(gate, "fetch_status_checks", fake_fetch)
    monkeypatch.setattr(gate, "update_status_checks", fake_update)
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    snapshot_path = tmp_path / "snapshot.json"

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--apply",
            "--snapshot",
            str(snapshot_path),
            "--context",
            "Gate / gate",
            "--context",
            "Health 45 Agents Guard / guard",
        ]
    )

    assert exit_code == 0
    payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert payload["changes_applied"] is True
    assert payload["after"]["strict"] is True


def test_state_from_api_normalizes_payload() -> None:
    state = gate.StatusCheckState.from_api({"contexts": ["beta", "alpha"], "strict": True})
    assert state == gate.StatusCheckState(strict=True, contexts=["alpha", "beta"])


def test_state_from_api_handles_missing_fields() -> None:
    state = gate.StatusCheckState.from_api({})
    assert state == gate.StatusCheckState(strict=False, contexts=[])


def test_retry_delay_seconds_uses_reset_epoch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate, "RATE_LIMIT_BASE_DELAY", 1.0)
    monkeypatch.setattr(gate, "RATE_LIMIT_MIN_DELAY", 0.5)
    monkeypatch.setattr(gate.time, "time", lambda: 100.0)

    response = FakeResponse(headers={"x-ratelimit-reset": "110.5"})
    delay = gate._retry_delay_seconds(response, attempt=2)
    assert delay == pytest.approx(11.0)


def test_retry_delay_seconds_uses_base_delay_as_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate, "RATE_LIMIT_BASE_DELAY", 2.0)
    monkeypatch.setattr(gate, "RATE_LIMIT_MIN_DELAY", 0.5)

    response = FakeResponse(headers={})
    delay = gate._retry_delay_seconds(response, attempt=3)
    assert delay == pytest.approx(6.0)


def test_retry_delay_seconds_min_delay_clamp(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate, "RATE_LIMIT_BASE_DELAY", 0.1)
    monkeypatch.setattr(gate, "RATE_LIMIT_MIN_DELAY", 1.0)

    response = FakeResponse(headers={})
    delay = gate._retry_delay_seconds(response, attempt=1)
    assert delay == 1.0


def test_resolve_default_branch_returns_branch_from_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = SimpleNamespace(
        get=lambda url, timeout=30: FakeResponse(
            status_code=200, json_data={"default_branch": "main"}
        )
    )
    result = gate._resolve_default_branch(session, "octo/repo")
    assert result == "main"


def test_resolve_default_branch_returns_none_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    session = SimpleNamespace(
        get=lambda url, timeout=30: FakeResponse(status_code=404, json_data={})
    )
    result = gate._resolve_default_branch(session, "octo/repo")
    assert result is None


def test_resolve_default_branch_returns_none_on_invalid_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = SimpleNamespace(
        get=lambda url, timeout=30: FakeResponse(
            status_code=200, json_data={"default_branch": None}
        )
    )
    result = gate._resolve_default_branch(session, "octo/repo")
    assert result is None


def test_resolve_default_branch_returns_none_on_non_dict_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = SimpleNamespace(
        get=lambda url, timeout=30: FakeResponse(status_code=200, json_data=["not", "a", "dict"])
    )
    result = gate._resolve_default_branch(session, "octo/repo")
    assert result is None


def test_fetch_ruleset_status_checks_returns_none_on_404(monkeypatch: pytest.MonkeyPatch) -> None:
    session = SimpleNamespace(get=lambda url, timeout=30: FakeResponse(status_code=404))
    result = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert result is None


def test_fetch_ruleset_status_checks_returns_none_on_error_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = SimpleNamespace(get=lambda url, timeout=30: FakeResponse(status_code=500))
    result = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert result is None


def test_fetch_ruleset_status_checks_returns_none_on_invalid_rulesets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = SimpleNamespace(
        get=lambda url, timeout=30: FakeResponse(status_code=200, json_data="not a list")
    )
    result = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert result is None


def test_fetch_ruleset_status_checks_returns_none_on_empty_rulesets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = SimpleNamespace(
        get=lambda url, timeout=30: FakeResponse(status_code=200, json_data=[])
    )
    result = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert result is None


def test_fetch_ruleset_status_checks_with_default_branch_pattern(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rulesets = [
        {
            "id": 1,
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        }
    ]
    ruleset_detail = {
        "rules": [
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": True,
                    "required_status_checks": [{"context": "Gate / gate"}],
                },
            }
        ]
    }

    call_count = [0]

    def fake_get(url: str, timeout: int = 30) -> FakeResponse:
        call_count[0] += 1
        if call_count[0] == 1 and url.endswith("/rulesets"):
            return FakeResponse(status_code=200, json_data=rulesets)
        elif "rulesets/1" in url:
            return FakeResponse(status_code=200, json_data=ruleset_detail)
        elif url.endswith("/repos/octo/repo"):
            return FakeResponse(status_code=200, json_data={"default_branch": "main"})
        return FakeResponse(status_code=404)

    session = SimpleNamespace(get=fake_get)
    monkeypatch.delenv("DEFAULT_BRANCH", raising=False)
    result = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert result is not None
    assert "Gate / gate" in result.contexts


def test_fetch_ruleset_status_checks_filters_non_active_rulesets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rulesets = [
        {
            "id": 1,
            "enforcement": "disabled",
            "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
        }
    ]

    session = SimpleNamespace(
        get=lambda url, timeout=30: FakeResponse(status_code=200, json_data=rulesets)
    )
    result = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert result is None


def test_fetch_ruleset_status_checks_filters_non_matching_branches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rulesets = [
        {
            "id": 1,
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/develop"], "exclude": []}},
        }
    ]

    session = SimpleNamespace(
        get=lambda url, timeout=30: FakeResponse(status_code=200, json_data=rulesets)
    )
    result = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert result is None


def test_fetch_ruleset_status_checks_excludes_excluded_branches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rulesets = [
        {
            "id": 1,
            "enforcement": "active",
            "conditions": {
                "ref_name": {
                    "include": ["refs/heads/*"],
                    "exclude": ["refs/heads/main"],
                }
            },
        }
    ]

    session = SimpleNamespace(
        get=lambda url, timeout=30: FakeResponse(status_code=200, json_data=rulesets)
    )
    result = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert result is None


def test_fetch_ruleset_status_checks_handles_missing_ruleset_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rulesets = [
        {
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
        }
    ]

    session = SimpleNamespace(
        get=lambda url, timeout=30: FakeResponse(status_code=200, json_data=rulesets)
    )
    result = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert result is None


def test_fetch_ruleset_status_checks_handles_failed_ruleset_detail_fetch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rulesets = [
        {
            "id": 1,
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
        }
    ]

    call_count = [0]

    def fake_get(url: str, timeout: int = 30) -> FakeResponse:
        call_count[0] += 1
        if call_count[0] == 1:
            return FakeResponse(status_code=200, json_data=rulesets)
        return FakeResponse(status_code=404)

    session = SimpleNamespace(get=fake_get)
    result = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert result is None


def test_fetch_ruleset_status_checks_aggregates_contexts_from_multiple_rulesets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rulesets = [
        {
            "id": 1,
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
        },
        {
            "id": 2,
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
        },
    ]
    ruleset_detail_1 = {
        "rules": [
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": False,
                    "required_status_checks": [{"context": "Gate / gate"}],
                },
            }
        ]
    }
    ruleset_detail_2 = {
        "rules": [
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": False,
                    "required_status_checks": [{"context": "summary"}],
                },
            }
        ]
    }

    call_count = [0]

    def fake_get(url: str, timeout: int = 30) -> FakeResponse:
        call_count[0] += 1
        if call_count[0] == 1:
            return FakeResponse(status_code=200, json_data=rulesets)
        elif call_count[0] == 2:
            return FakeResponse(status_code=200, json_data=ruleset_detail_1)
        elif call_count[0] == 3:
            return FakeResponse(status_code=200, json_data=ruleset_detail_2)
        return FakeResponse(status_code=404)

    session = SimpleNamespace(get=fake_get)
    result = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert result is not None
    assert "Gate / gate" in result.contexts
    assert "summary" in result.contexts


def test_fetch_status_checks_success(monkeypatch: pytest.MonkeyPatch) -> None:
    session = SimpleNamespace(
        get=lambda url, timeout=30: FakeResponse(
            status_code=200,
            json_data={"contexts": ["summary"], "strict": True},
        )
    )
    result = gate.fetch_status_checks(session, "octo/repo", "main")
    assert result == gate.StatusCheckState(strict=True, contexts=["summary"])


def test_fetch_status_checks_404_uses_ruleset_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_fetch_ruleset(*args, **kwargs):
        return gate.StatusCheckState(strict=False, contexts=["fallback"])

    monkeypatch.setattr(gate, "_fetch_ruleset_status_checks", fake_fetch_ruleset)

    session = SimpleNamespace(get=lambda url, timeout=30: FakeResponse(status_code=404))
    result = gate.fetch_status_checks(session, "octo/repo", "main")
    assert result == gate.StatusCheckState(strict=False, contexts=["fallback"])


def test_fetch_status_checks_404_no_ruleset_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gate, "_fetch_ruleset_status_checks", lambda *args, **kwargs: None)

    session = SimpleNamespace(get=lambda url, timeout=30: FakeResponse(status_code=404))
    with pytest.raises(gate.BranchProtectionMissingError):
        gate.fetch_status_checks(session, "octo/repo", "main")


def test_fetch_status_checks_403_uses_ruleset_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_fetch_ruleset(*args, **kwargs):
        return gate.StatusCheckState(strict=False, contexts=["fallback"])

    monkeypatch.setattr(gate, "_fetch_ruleset_status_checks", fake_fetch_ruleset)

    session = SimpleNamespace(get=lambda url, timeout=30: FakeResponse(status_code=403))
    result = gate.fetch_status_checks(session, "octo/repo", "main")
    assert result == gate.StatusCheckState(strict=False, contexts=["fallback"])


def test_fetch_status_checks_403_uses_branch_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_fetch_ruleset(*args, **kwargs):
        return None

    monkeypatch.setattr(gate, "_fetch_ruleset_status_checks", fake_fetch_ruleset)

    call_count = [0]

    def fake_get(url: str, timeout: int = 30) -> FakeResponse:
        call_count[0] += 1
        if call_count[0] == 1:
            return FakeResponse(status_code=403)
        elif call_count[0] == 2:
            return FakeResponse(
                status_code=200,
                json_data={
                    "protection": {
                        "enabled": True,
                        "required_status_checks": {"contexts": ["branch-check"], "strict": False},
                    }
                },
            )
        return FakeResponse(status_code=404)

    session = SimpleNamespace(get=fake_get)
    result = gate.fetch_status_checks(session, "octo/repo", "main")
    assert result == gate.StatusCheckState(strict=False, contexts=["branch-check"])


def test_fetch_status_checks_403_branch_not_found_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_fetch_ruleset(*args, **kwargs):
        return None

    monkeypatch.setattr(gate, "_fetch_ruleset_status_checks", fake_fetch_ruleset)

    call_count = [0]

    def fake_get(url: str, timeout: int = 30) -> FakeResponse:
        call_count[0] += 1
        if call_count[0] == 1:
            return FakeResponse(status_code=403)
        elif call_count[0] == 2:
            return FakeResponse(status_code=404)
        return FakeResponse(status_code=500)

    session = SimpleNamespace(get=fake_get)
    with pytest.raises(gate.BranchProtectionMissingError):
        gate.fetch_status_checks(session, "octo/repo", "main")


def test_fetch_status_checks_error_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    session = SimpleNamespace(
        get=lambda url, timeout=30: FakeResponse(status_code=500, text="Server error")
    )
    with pytest.raises(gate.BranchProtectionError):
        gate.fetch_status_checks(session, "octo/repo", "main")


def test_update_status_checks_success(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_session = FakeSession(
        [
            FakeResponse(
                status_code=200,
                json_data={"contexts": ["updated"], "strict": True},
            )
        ]
    )
    result = gate.update_status_checks(
        fake_session, "octo/repo", "main", contexts=["updated"], strict=True
    )
    assert result == gate.StatusCheckState(strict=True, contexts=["updated"])
    assert len(fake_session.calls) == 1
    method, url, json_payload = fake_session.calls[0]
    assert method == "PATCH"
    assert (
        url
        == "https://api.github.com/repos/octo/repo/branches/main/protection/required_status_checks"
    )
    assert json_payload == {"contexts": ["updated"], "strict": True}


def test_update_status_checks_error_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    session = SimpleNamespace(
        patch=lambda url, json=None, timeout=30: FakeResponse(status_code=500, text="Error")
    )
    with pytest.raises(gate.BranchProtectionError):
        gate.update_status_checks(session, "octo/repo", "main", contexts=["updated"], strict=True)


def test_bootstrap_branch_protection_success(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_session = FakeSession(
        [
            FakeResponse(
                status_code=200,
                json_data={"required_status_checks": {"contexts": ["boot"], "strict": True}},
            )
        ]
    )
    result = gate.bootstrap_branch_protection(
        fake_session, "octo/repo", "main", contexts=["boot"], strict=True
    )
    assert result == gate.StatusCheckState(strict=True, contexts=["boot"])
    assert len(fake_session.calls) == 1
    method, url, json_payload = fake_session.calls[0]
    assert method == "PUT"
    assert url == "https://api.github.com/repos/octo/repo/branches/main/protection"
    assert json_payload == {
        "required_status_checks": {"strict": True, "contexts": ["boot"]},
        "enforce_admins": True,
        "required_pull_request_reviews": None,
        "restrictions": None,
        "required_linear_history": True,
        "allow_force_pushes": False,
        "allow_deletions": False,
        "block_creations": False,
        "lock_branch": False,
        "allow_fork_syncing": True,
        "required_conversation_resolution": True,
    }


def test_bootstrap_branch_protection_uses_payload_on_missing_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = SimpleNamespace(
        put=lambda url, json=None, timeout=30: FakeResponse(
            status_code=200,
            content=b"",
        )
    )
    result = gate.bootstrap_branch_protection(
        session, "octo/repo", "main", contexts=["boot"], strict=True
    )
    assert result == gate.StatusCheckState(strict=True, contexts=["boot"])


def test_bootstrap_branch_protection_error_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    session = SimpleNamespace(
        put=lambda url, json=None, timeout=30: FakeResponse(status_code=500, text="Error")
    )
    with pytest.raises(gate.BranchProtectionError):
        gate.bootstrap_branch_protection(
            session, "octo/repo", "main", contexts=["boot"], strict=True
        )


def test_load_required_contexts_from_file(tmp_path: Path) -> None:
    config_path = tmp_path / "required-contexts.json"
    config_path.write_text('{"required_contexts": ["context-a", "context-b"]}')

    result = gate.load_required_contexts(str(config_path))
    assert result == ["context-a", "context-b"]


def test_load_required_contexts_from_file_alternate_key(tmp_path: Path) -> None:
    config_path = tmp_path / "required-contexts.json"
    config_path.write_text('{"contexts": ["context-a", "context-b"]}')

    result = gate.load_required_contexts(str(config_path))
    assert result == ["context-a", "context-b"]


def test_load_required_contexts_from_file_as_list(tmp_path: Path) -> None:
    config_path = tmp_path / "required-contexts.json"
    config_path.write_text('["context-a", "context-b"]')

    result = gate.load_required_contexts(str(config_path))
    assert result == ["context-a", "context-b"]


def test_load_required_contexts_returns_empty_on_file_not_found() -> None:
    result = gate.load_required_contexts("/nonexistent/path.json")
    assert result == []


def test_load_required_contexts_returns_empty_on_invalid_json(tmp_path: Path) -> None:
    config_path = tmp_path / "required-contexts.json"
    config_path.write_text("not valid json")

    result = gate.load_required_contexts(str(config_path))
    assert result == []


def test_load_required_contexts_skips_non_string_items(tmp_path: Path) -> None:
    config_path = tmp_path / "required-contexts.json"
    config_path.write_text('{"required_contexts": ["context-a", 123, null, ""]}')

    result = gate.load_required_contexts(str(config_path))
    assert result == ["context-a"]


def test_parse_contexts_with_values() -> None:
    result = gate.parse_contexts(["ctx-a", "ctx-b", "  ", ""])
    assert result == ["ctx-a", "ctx-b"]


def test_parse_contexts_without_values_uses_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = tmp_path / "required-contexts.json"
    config_path.write_text('{"required_contexts": ["default-a", "default-b"]}')

    result = gate.parse_contexts(None, config_path=str(config_path))
    assert result == ["default-a", "default-b"]


def test_parse_contexts_without_values_and_empty_config_uses_defaults() -> None:
    result = gate.parse_contexts(None, config_path="/nonexistent")
    assert result == list(gate.DEFAULT_CONTEXTS)


def test_parse_contexts_empty_list_uses_defaults() -> None:
    result = gate.parse_contexts(["", "  "], config_path="/nonexistent")
    assert result == list(gate.DEFAULT_CONTEXTS)


def test_normalise_contexts_removes_duplicates() -> None:
    result = gate.normalise_contexts(["a", "b", "a", "c", ""])
    assert result == ["a", "b", "c"]


def test_normalise_contexts_preserves_order() -> None:
    result = gate.normalise_contexts(["c", "b", "a", "c"])
    assert result == ["c", "b", "a"]


def test_format_contexts_empty() -> None:
    result = gate.format_contexts([])
    assert result == "(none)"


def test_format_contexts_non_empty() -> None:
    result = gate.format_contexts(["a", "b", "c"])
    assert result == "a, b, c"


def test_require_token_from_explicit() -> None:
    result = gate.require_token("explicit-token")
    assert result == "explicit-token"


def test_require_token_from_explicit_stripped() -> None:
    result = gate.require_token("  explicit-token  ")
    assert result == "explicit-token"


def test_require_token_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "env-token")
    monkeypatch.setenv("GH_TOKEN", "")
    result = gate.require_token(None)
    assert result == "env-token"


def test_require_token_from_gh_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GH_TOKEN", "gh-token")
    result = gate.require_token(None)
    assert result == "gh-token"


def test_require_token_raises_when_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    with pytest.raises(gate.BranchProtectionError):
        gate.require_token(None)


def test_diff_contexts_add_and_remove() -> None:
    current = ["a", "b", "c"]
    desired = ["b", "d", "e"]
    to_add, to_remove = gate.diff_contexts(current, desired)
    assert set(to_add) == {"d", "e"}
    assert set(to_remove) == {"a", "c"}


def test_diff_contexts_no_changes() -> None:
    current = ["a", "b"]
    desired = ["a", "b"]
    to_add, to_remove = gate.diff_contexts(current, desired)
    assert to_add == []
    assert to_remove == []


def test_diff_contexts_only_add() -> None:
    current = ["a"]
    desired = ["a", "b", "c"]
    to_add, to_remove = gate.diff_contexts(current, desired)
    assert set(to_add) == {"b", "c"}
    assert to_remove == []


def test_diff_contexts_only_remove() -> None:
    current = ["a", "b", "c"]
    desired = ["a"]
    to_add, to_remove = gate.diff_contexts(current, desired)
    assert to_add == []
    assert set(to_remove) == {"b", "c"}


def test_write_snapshot_creates_file(tmp_path: Path) -> None:
    snapshot_path = tmp_path / "snapshot.json"
    payload = {"key": "value", "nested": {"a": 1}}
    gate._write_snapshot(str(snapshot_path), payload)

    content = json.loads(snapshot_path.read_text())
    assert content == {"key": "value", "nested": {"a": 1}}


def test_write_snapshot_creates_parent_dirs(tmp_path: Path) -> None:
    snapshot_path = tmp_path / "subdir" / "nested" / "snapshot.json"
    payload = {"key": "value"}
    gate._write_snapshot(str(snapshot_path), payload)

    assert snapshot_path.exists()
    content = json.loads(snapshot_path.read_text())
    assert content == {"key": "value"}


def test_main_missing_repo_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    with pytest.raises(SystemExit) as exc_info:
        gate.main(["--token", "tok"])
    assert exc_info.value.code == 2


def test_main_check_no_changes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=True, contexts=["summary"]),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--check",
            "--no-clean",
            "--context",
            "summary",
        ]
    )

    out = capsys.readouterr().out
    assert exit_code == 0
    assert "No changes required." in out


def test_main_apply_updates_contexts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=True, contexts=["old"]),
    )
    monkeypatch.setattr(
        gate,
        "update_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=True, contexts=["new"]),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--apply",
            "--context",
            "new",
        ]
    )

    out = capsys.readouterr().out
    assert exit_code == 0
    assert "Update successful." in out


def test_main_bootstrap_on_missing_protection(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: (_ for _ in ()).throw(gate.BranchProtectionMissingError("missing")),
    )
    monkeypatch.setattr(
        gate,
        "bootstrap_branch_protection",
        lambda *a, **k: gate.StatusCheckState(strict=True, contexts=["summary"]),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--apply",
            "--context",
            "summary",
        ]
    )

    out = capsys.readouterr().out
    assert exit_code == 0
    assert "Created branch protection rule." in out


def test_main_check_with_strict_unknown_and_require_strict(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=None, contexts=["summary"]),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--check",
            "--require-strict",
            "--context",
            "summary",
        ]
    )

    out = capsys.readouterr().out
    assert exit_code == 1
    assert "Would enable 'require branches to be up to date'." in out


def test_main_apply_and_check_conflict(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    with pytest.raises(SystemExit) as exc_info:
        gate.main(["--repo", "octo/repo", "--apply", "--check"])
    assert exc_info.value.code == 2


def test_main_with_no_clean_preserves_existing_contexts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=True, contexts=["old", "summary"]),
    )
    monkeypatch.setattr(
        gate,
        "update_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=True, contexts=["old", "summary", "new"]),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--check",
            "--no-clean",
            "--context",
            "new",
        ]
    )

    out = capsys.readouterr().out
    assert exit_code == 1
    assert "Would add contexts: new" in out
    assert "Would remove contexts" not in out


def test_main_removes_contexts_without_no_clean(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=True, contexts=["old", "summary"]),
    )
    monkeypatch.setattr(
        gate,
        "update_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=True, contexts=["summary"]),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--check",
            "--context",
            "summary",
        ]
    )

    out = capsys.readouterr().out
    assert exit_code == 1
    assert "Would remove contexts: old" in out


def test_retry_delay_seconds_with_bad_retry_after(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate, "RATE_LIMIT_BASE_DELAY", 1.0)
    monkeypatch.setattr(gate, "RATE_LIMIT_MIN_DELAY", 0.5)

    response = FakeResponse(headers={"Retry-After": "bad-value"})
    delay = gate._retry_delay_seconds(response, attempt=1)
    assert delay == pytest.approx(1.0)


def test_retry_delay_seconds_with_bad_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate, "RATE_LIMIT_BASE_DELAY", 1.0)
    monkeypatch.setattr(gate, "RATE_LIMIT_MIN_DELAY", 0.5)
    monkeypatch.setattr(gate.time, "time", lambda: 100.0)

    response = FakeResponse(headers={"x-ratelimit-reset": "bad-value"})
    delay = gate._retry_delay_seconds(response, attempt=1)
    assert delay == pytest.approx(1.0)


def test_retry_delay_seconds_with_zero_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate, "RATE_LIMIT_BASE_DELAY", 1.0)
    monkeypatch.setattr(gate, "RATE_LIMIT_MIN_DELAY", 0.5)
    monkeypatch.setattr(gate.time, "time", lambda: 100.0)

    response = FakeResponse(headers={"x-ratelimit-reset": "0"})
    delay = gate._retry_delay_seconds(response, attempt=1)
    assert delay == pytest.approx(1.0)


def test_call_with_rate_limit_retry_exhausts_all_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = FakeSession(
        [
            FakeResponse(status_code=429, json_data={"message": "rate limit"}),
            FakeResponse(status_code=403, headers={"X-RateLimit-Remaining": "0"}),
            FakeResponse(status_code=403, headers={"X-RateLimit-Remaining": "0"}),
            FakeResponse(status_code=403, headers={"X-RateLimit-Remaining": "0"}),
            FakeResponse(status_code=403, headers={"X-RateLimit-Remaining": "0"}),
        ]
    )
    sleeps: list[float] = []

    monkeypatch.setattr(gate, "RATE_LIMIT_MAX_ATTEMPTS", 5)
    monkeypatch.setattr(gate, "RATE_LIMIT_BASE_DELAY", 0.1)
    monkeypatch.setattr(gate, "RATE_LIMIT_MIN_DELAY", 0.1)
    monkeypatch.setattr(gate, "_sleep", sleeps.append)

    with pytest.raises(gate.BranchProtectionError) as exc_info:
        gate._call_with_rate_limit_retry(
            "fetching",
            lambda: session.get("https://api.example.test/repos/octo/repo", timeout=30),
        )

    assert len(sleeps) == 4
    assert "exhausted 5 attempts" in str(exc_info.value)


def test_fetch_ruleset_status_checks_skips_non_mapping_ruleset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rulesets = [
        "not a mapping",
        {
            "id": 1,
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
        },
    ]
    ruleset_detail = {
        "rules": [
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": True,
                    "required_status_checks": [{"context": "Gate / gate"}],
                },
            }
        ]
    }

    call_count = [0]

    def fake_get(url: str, timeout: int = 30) -> FakeResponse:
        call_count[0] += 1
        if call_count[0] == 1:
            return FakeResponse(status_code=200, json_data=rulesets)
        elif "rulesets/1" in url:
            return FakeResponse(status_code=200, json_data=ruleset_detail)
        return FakeResponse(status_code=404)

    session = SimpleNamespace(get=fake_get)
    result = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert result is not None
    assert "Gate / gate" in result.contexts


def test_fetch_ruleset_status_checks_matches_refs_heads_wildcard() -> None:
    rulesets = [
        {
            "id": 1,
            "enforcement": "active",
            "conditions": {"ref_name": {"include": [], "exclude": []}},
        }
    ]
    ruleset_detail = {
        "rules": [
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": True,
                    "required_status_checks": [{"context": "Gate / gate"}],
                },
            }
        ]
    }

    def fake_get(url: str, timeout: int = 30) -> FakeResponse:
        if url.endswith("/rulesets"):
            return FakeResponse(status_code=200, json_data=rulesets)
        elif "rulesets/1" in url:
            return FakeResponse(status_code=200, json_data=ruleset_detail)
        return FakeResponse(status_code=404)

    session = SimpleNamespace(get=fake_get)
    result = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert result is not None
    assert "Gate / gate" in result.contexts


def test_fetch_ruleset_status_checks_skips_non_required_status_checks_rules() -> None:
    rulesets = [
        {
            "id": 1,
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
        }
    ]
    ruleset_detail = {
        "rules": [
            {
                "type": "required_pull_request_reviews",
                "parameters": {},
            }
        ]
    }

    def fake_get(url: str, timeout: int = 30) -> FakeResponse:
        if url.endswith("/rulesets"):
            return FakeResponse(status_code=200, json_data=rulesets)
        elif "rulesets/1" in url:
            return FakeResponse(status_code=200, json_data=ruleset_detail)
        return FakeResponse(status_code=404)

    session = SimpleNamespace(get=fake_get)
    result = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert result is None


def test_fetch_ruleset_status_checks_skips_non_mapping_rule() -> None:
    rulesets = [
        {
            "id": 1,
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
        }
    ]
    ruleset_detail = {
        "rules": [
            "not a mapping",
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": True,
                    "required_status_checks": [{"context": "Gate / gate"}],
                },
            },
        ]
    }

    def fake_get(url: str, timeout: int = 30) -> FakeResponse:
        if url.endswith("/rulesets"):
            return FakeResponse(status_code=200, json_data=rulesets)
        elif "rulesets/1" in url:
            return FakeResponse(status_code=200, json_data=ruleset_detail)
        return FakeResponse(status_code=404)

    session = SimpleNamespace(get=fake_get)
    result = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert result is not None
    assert "Gate / gate" in result.contexts


def test_fetch_status_checks_403_with_branch_403_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_fetch_ruleset(*args, **kwargs):
        return None

    monkeypatch.setattr(gate, "_fetch_ruleset_status_checks", fake_fetch_ruleset)

    call_count = [0]

    def fake_get(url: str, timeout: int = 30) -> FakeResponse:
        call_count[0] += 1
        if call_count[0] == 1 or call_count[0] == 2:
            return FakeResponse(status_code=403)
        return FakeResponse(status_code=500)

    session = SimpleNamespace(get=fake_get)
    with pytest.raises(gate.BranchProtectionError):
        gate.fetch_status_checks(session, "octo/repo", "main")


def test_bootstrap_branch_protection_empty_content_uses_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_session = FakeSession(
        [
            FakeResponse(
                status_code=200,
                content=b"",
                json_error=ValueError("Empty content cannot be parsed as JSON"),
            )
        ]
    )
    result = gate.bootstrap_branch_protection(
        fake_session, "octo/repo", "main", contexts=["boot"], strict=True
    )
    assert result == gate.StatusCheckState(strict=True, contexts=["boot"])


def test_bootstrap_branch_protection_non_mapping_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = SimpleNamespace(
        put=lambda url, json=None, timeout=30: FakeResponse(
            status_code=200,
            json_data=["not", "a", "mapping"],
        )
    )
    result = gate.bootstrap_branch_protection(
        session, "octo/repo", "main", contexts=["boot"], strict=True
    )
    assert result == gate.StatusCheckState(strict=True, contexts=["boot"])


def test_load_required_contexts_from_env_var(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text('{"required_contexts": ["env-a", "env-b"]}')

    monkeypatch.setenv("REQUIRED_CONTEXTS_FILE", str(config_path))
    result = gate.load_required_contexts()
    assert result == ["env-a", "env-b"]


def test_load_required_contexts_from_env_var_file_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REQUIRED_CONTEXTS_FILE", "/nonexistent/path.json")
    result = gate.load_required_contexts()
    assert result == []


def test_require_token_empty_explicit_uses_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "env-token")
    result = gate.require_token("   ")
    assert result == "env-token"


def test_main_bootstrap_with_error_on_apply(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: (_ for _ in ()).throw(gate.BranchProtectionMissingError("missing")),
    )
    monkeypatch.setattr(
        gate,
        "bootstrap_branch_protection",
        lambda *a, **k: (_ for _ in ()).throw(gate.BranchProtectionError("bootstrap failed")),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--apply",
            "--context",
            "summary",
        ]
    )

    assert exit_code == 1


def test_main_apply_with_error_on_update(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=True, contexts=["old"]),
    )
    monkeypatch.setattr(
        gate,
        "update_status_checks",
        lambda *a, **k: (_ for _ in ()).throw(gate.BranchProtectionError("update failed")),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    snapshot_path = tmp_path / "snapshot.json"
    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--apply",
            "--snapshot",
            str(snapshot_path),
            "--context",
            "new",
        ]
    )

    assert exit_code == 1
    snapshot = json.loads(snapshot_path.read_text())
    assert snapshot["error"] == "update failed"


def test_main_apply_success_writes_after_snapshot(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=True, contexts=["old"]),
    )
    monkeypatch.setattr(
        gate,
        "update_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=True, contexts=["new"]),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    snapshot_path = tmp_path / "snapshot.json"
    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--apply",
            "--snapshot",
            str(snapshot_path),
            "--context",
            "new",
        ]
    )

    assert exit_code == 0
    snapshot = json.loads(snapshot_path.read_text())
    assert snapshot["changes_applied"] is True
    assert snapshot["after"]["contexts"] == ["new"]


def test_main_check_strict_unknown_without_require_strict(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=None, contexts=["summary"]),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--check",
            "--context",
            "summary",
        ]
    )

    out = capsys.readouterr().out
    assert exit_code == 0
    assert "Current 'require up to date': (unknown" in out


def test_main_check_with_strict_change(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=False, contexts=["summary"]),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--check",
            "--context",
            "summary",
        ]
    )

    out = capsys.readouterr().out
    assert exit_code == 1
    assert "Would enable 'require branches to be up to date'." in out


def test_retry_delay_seconds_reset_epoch_in_past(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate, "RATE_LIMIT_BASE_DELAY", 1.0)
    monkeypatch.setattr(gate, "RATE_LIMIT_MIN_DELAY", 0.5)
    monkeypatch.setattr(gate.time, "time", lambda: 100.0)

    response = FakeResponse(headers={"x-ratelimit-reset": "50"})
    delay = gate._retry_delay_seconds(response, attempt=1)
    assert delay == pytest.approx(1.0)


def test_call_with_rate_limit_retry_exhausts_with_403(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeSession(
        [
            FakeResponse(status_code=403, headers={"X-RateLimit-Remaining": "0"}),
        ]
    )
    sleeps: list[float] = []

    monkeypatch.setattr(gate, "RATE_LIMIT_MAX_ATTEMPTS", 1)
    monkeypatch.setattr(gate, "RATE_LIMIT_BASE_DELAY", 0.1)
    monkeypatch.setattr(gate, "RATE_LIMIT_MIN_DELAY", 0.1)
    monkeypatch.setattr(gate, "_sleep", sleeps.append)

    with pytest.raises(gate.BranchProtectionError) as exc_info:
        gate._call_with_rate_limit_retry(
            "fetching",
            lambda: session.get("https://api.example.test/repos/octo/repo", timeout=30),
        )

    assert len(sleeps) == 0
    assert "exhausted 1 attempts" in str(exc_info.value)


def test_call_with_rate_limit_retry_raises_without_attempts_when_max_is_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = FakeSession([FakeResponse(status_code=200, json_data={})])

    monkeypatch.setattr(gate, "RATE_LIMIT_MAX_ATTEMPTS", 0)

    with pytest.raises(gate.BranchProtectionError) as exc_info:
        gate._call_with_rate_limit_retry(
            "fetching",
            lambda: session.get("https://api.example.test/repos/octo/repo", timeout=30),
        )

    assert session.calls == []
    assert "exhausted 0 attempts" in str(exc_info.value)
    assert "Last response: <unknown>" in str(exc_info.value)


def test_main_bootstrap_success_writes_after_snapshot(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: (_ for _ in ()).throw(gate.BranchProtectionMissingError("missing")),
    )
    monkeypatch.setattr(
        gate,
        "bootstrap_branch_protection",
        lambda *a, **k: gate.StatusCheckState(strict=True, contexts=["summary"]),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    snapshot_path = tmp_path / "snapshot.json"
    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--apply",
            "--snapshot",
            str(snapshot_path),
            "--context",
            "summary",
        ]
    )

    assert exit_code == 0
    snapshot = json.loads(snapshot_path.read_text())
    assert snapshot["changes_applied"] is True
    assert snapshot["after"]["contexts"] == ["summary"]


def test_fetch_ruleset_status_checks_ignores_non_string_branch_patterns() -> None:
    rulesets = [
        {
            "id": 1,
            "enforcement": "active",
            "conditions": {"ref_name": {"include": [123, "refs/heads/main"], "exclude": []}},
        }
    ]
    ruleset_detail = {
        "rules": [
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": True,
                    "required_status_checks": [{"context": "Gate"}],
                },
            }
        ]
    }

    def fake_get(url: str, timeout: int = 30) -> FakeResponse:
        if url.endswith("/rulesets"):
            return FakeResponse(status_code=200, json_data=rulesets)
        return FakeResponse(status_code=200, json_data=ruleset_detail)

    session = SimpleNamespace(get=fake_get)
    state = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert state is not None
    assert state.contexts == ["Gate"]


def test_main_would_create_branch_protection_reports_check_drift(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: (_ for _ in ()).throw(gate.BranchProtectionMissingError("missing")),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    snapshot_path = tmp_path / "snapshot.json"
    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--check",
            "--snapshot",
            str(snapshot_path),
            "--context",
            "summary",
        ]
    )
    out = capsys.readouterr().out
    assert exit_code == 1
    assert "Would create branch protection." in out
    snapshot = json.loads(snapshot_path.read_text())
    assert snapshot["changes_required"] is True


def test_main_would_create_branch_protection_without_check_returns_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: (_ for _ in ()).throw(gate.BranchProtectionMissingError("missing")),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    exit_code = gate.main(["--repo", "octo/repo", "--context", "summary"])
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "Would create branch protection." in out


def test_main_bootstrap_failure_writes_snapshot_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: (_ for _ in ()).throw(gate.BranchProtectionMissingError("missing")),
    )
    monkeypatch.setattr(
        gate,
        "bootstrap_branch_protection",
        lambda *a, **k: (_ for _ in ()).throw(gate.BranchProtectionError("bootstrap failed")),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    snapshot_path = tmp_path / "snapshot.json"
    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--apply",
            "--snapshot",
            str(snapshot_path),
            "--context",
            "summary",
        ]
    )
    assert exit_code == 1
    snapshot = json.loads(snapshot_path.read_text())
    assert snapshot["error"] == "bootstrap failed"


def test_main_fetch_failure_writes_desired_snapshot(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: (_ for _ in ()).throw(gate.BranchProtectionError("forbidden")),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    snapshot_path = tmp_path / "snapshot.json"
    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--check",
            "--snapshot",
            str(snapshot_path),
            "--context",
            "summary",
        ]
    )
    assert exit_code == 1
    snapshot = json.loads(snapshot_path.read_text())
    assert snapshot["error"] == "forbidden"
    assert snapshot["desired"]["contexts"] == ["summary"]


def test_fetch_ruleset_status_checks_default_branch_pattern_without_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rulesets = [
        {
            "id": 1,
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        }
    ]

    session = SimpleNamespace(
        get=lambda url, timeout=30: FakeResponse(status_code=200, json_data=rulesets)
    )
    monkeypatch.delenv("DEFAULT_BRANCH", raising=False)
    monkeypatch.setenv("DEFAULT_BRANCH", "")
    assert gate._fetch_ruleset_status_checks(session, "octo/repo", "main") is None


def test_fetch_ruleset_status_checks_ignores_checks_without_context() -> None:
    rulesets = [
        {
            "id": 1,
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
        }
    ]
    ruleset_detail = {
        "rules": [
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": False,
                    "required_status_checks": [{"context": ""}, {"context": "Gate"}],
                },
            }
        ]
    }

    def fake_get(url: str, timeout: int = 30) -> FakeResponse:
        if url.endswith("/rulesets"):
            return FakeResponse(status_code=200, json_data=rulesets)
        return FakeResponse(status_code=200, json_data=ruleset_detail)

    session = SimpleNamespace(get=fake_get)
    state = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert state is not None
    assert state.contexts == ["Gate"]


def test_main_without_apply_or_check_prints_apply_guidance(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=True, contexts=["old"]),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())
    snapshot_path = tmp_path / "snapshot.json"

    exit_code = gate.main(
        [
            "--repo",
            "octo/repo",
            "--snapshot",
            str(snapshot_path),
            "--context",
            "new",
        ]
    )

    out = capsys.readouterr().out
    assert exit_code == 0
    assert "Would add contexts: new" in out
    assert "Re-run with --apply to enforce the configuration." in out
    snapshot = json.loads(snapshot_path.read_text())
    assert snapshot["changes_required"] is True


def test_retry_delay_seconds_ignores_non_positive_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gate, "RATE_LIMIT_BASE_DELAY", 2.0)
    monkeypatch.setattr(gate, "RATE_LIMIT_MIN_DELAY", 1.5)

    response = FakeResponse(headers={"Retry-After": "0"})
    assert gate._retry_delay_seconds(response, attempt=1) == pytest.approx(2.0)


def test_fetch_ruleset_status_checks_skips_non_mapping_status_check_entries() -> None:
    rulesets = [
        {
            "id": 1,
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
        }
    ]
    ruleset_detail = {
        "rules": [
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": True,
                    "required_status_checks": ["legacy-string", {"context": "Gate"}],
                },
            }
        ]
    }

    def fake_get(url: str, timeout: int = 30) -> FakeResponse:
        if url.endswith("/rulesets"):
            return FakeResponse(status_code=200, json_data=rulesets)
        return FakeResponse(status_code=200, json_data=ruleset_detail)

    session = SimpleNamespace(get=fake_get)
    state = gate._fetch_ruleset_status_checks(session, "octo/repo", "main")
    assert state is not None
    assert state.contexts == ["Gate"]


def test_load_required_contexts_accepts_top_level_context_list(tmp_path: Path) -> None:
    config_path = tmp_path / "required-contexts.json"
    config_path.write_text('["ctx-a", 99, {"not": "str"}, "ctx-b"]')

    assert gate.load_required_contexts(str(config_path)) == ["ctx-a", "ctx-b"]


def test_load_required_contexts_ignores_string_context_values(tmp_path: Path) -> None:
    config_path = tmp_path / "required-contexts.json"
    config_path.write_text('{"required_contexts": "not-a-list"}')

    assert gate.load_required_contexts(str(config_path)) == []


def test_call_with_rate_limit_retry_sleeps_before_intermediate_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = FakeSession(
        [
            FakeResponse(status_code=429, headers={"Retry-After": "2"}),
            FakeResponse(status_code=200, json_data={}),
        ]
    )
    sleeps: list[float] = []

    monkeypatch.setattr(gate, "RATE_LIMIT_MAX_ATTEMPTS", 3)
    monkeypatch.setattr(gate, "RATE_LIMIT_BASE_DELAY", 1.0)
    monkeypatch.setattr(gate, "RATE_LIMIT_MIN_DELAY", 1.0)
    monkeypatch.setattr(gate, "_sleep", sleeps.append)

    response = gate._call_with_rate_limit_retry(
        "fetching",
        lambda: session.get("https://api.example.test/repos/octo/repo", timeout=30),
    )

    assert response.status_code == 200
    assert len(sleeps) == 1
    assert sleeps[0] >= 2.0


def test_main_fetch_failure_without_snapshot(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: (_ for _ in ()).throw(gate.BranchProtectionError("forbidden")),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    exit_code = gate.main(["--repo", "octo/repo", "--check", "--context", "summary"])
    err = capsys.readouterr().err
    assert exit_code == 1
    assert "error: forbidden" in err


def test_main_apply_update_failure_without_snapshot(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(
        gate,
        "fetch_status_checks",
        lambda *a, **k: gate.StatusCheckState(strict=True, contexts=["old"]),
    )
    monkeypatch.setattr(
        gate,
        "update_status_checks",
        lambda *a, **k: (_ for _ in ()).throw(gate.BranchProtectionError("update failed")),
    )
    monkeypatch.setattr(gate, "_build_session", lambda token: SimpleNamespace())

    exit_code = gate.main(["--repo", "octo/repo", "--apply", "--context", "new"])
    err = capsys.readouterr().err
    assert exit_code == 1
    assert "error: update failed" in err
