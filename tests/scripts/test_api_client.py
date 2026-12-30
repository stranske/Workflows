from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from scripts import api_client


def test_native_conditional_write_has_one_attempt_and_keeps_http_status():
    import urllib.error

    calls = []
    with urllib.error.HTTPError("https://example.invalid", 503, "unavailable", {}, None) as refusal:

        def opener(request, **kwargs):
            calls.append((request, kwargs))
            raise refusal

        with pytest.raises(urllib.error.HTTPError) as raised:
            api_client.request_json_once(
                "PUT", "/repos/o/r/contents/state", "test", {}, opener=opener
            )
        assert raised.value is refusal
        assert len(calls) == 1
        assert calls[0][0].method == "PUT"
        assert not refusal.closed  # the propagating API caller owns its response


def test_native_conditional_write_decodes_successful_json_response():
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, *_args):
            return b'{"ok": true}'

    result = api_client.request_json_once(
        "GET", "/repos/o/r", "test", opener=lambda *_args, **_kwargs: Response()
    )

    assert result == {"ok": True}


@pytest.mark.parametrize("path", ["https://other.invalid", "//other.invalid/path", "relative"])
def test_native_conditional_write_rejects_foreign_api_origin(path):
    with pytest.raises(ValueError, match="relative API path"):
        api_client.request_json_once(
            "GET", path, "test", opener=lambda *a, **kw: pytest.fail("network")
        )


class FakeRequestException(Exception):
    pass


class FakeResponse:
    def __init__(
        self,
        *,
        status_code: int = 200,
        payload: Any = None,
        text: str = "",
        headers: dict[str, str] | None = None,
        json_error: bool = False,
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.headers = headers
        self.json_error = json_error
        self.json_calls = 0

    def json(self) -> Any:
        self.json_calls += 1
        if self.json_error:
            raise ValueError("not json")
        return self._payload


class FakeRequests:
    RequestException = FakeRequestException

    def __init__(self, *effects: FakeResponse | BaseException) -> None:
        self.effects = list(effects)
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((method, url, kwargs))
        effect = self.effects.pop(0)
        if isinstance(effect, BaseException):
            raise effect
        return effect


def install_fake_requests(
    monkeypatch: pytest.MonkeyPatch, *effects: FakeResponse | BaseException
) -> FakeRequests:
    fake = FakeRequests(*effects)
    monkeypatch.setattr(api_client, "requests", fake)
    monkeypatch.setattr(api_client.time, "sleep", lambda delay: None)
    return fake


@pytest.mark.parametrize("status_code", [429, 500, 502, 503, 504])
def test_should_retry_retryable_statuses(status_code: int) -> None:
    assert api_client._should_retry(status_code, None) is True


def test_should_retry_rate_limit_403_message_only() -> None:
    assert api_client._should_retry(403, {"message": "API rate limit exceeded"}) is True
    assert api_client._should_retry(403, "rate limit exceeded") is True
    assert api_client._should_retry(403, {"error": "rate limit exceeded"}) is False
    assert api_client._should_retry(403, {"message": "forbidden"}) is False


@pytest.mark.parametrize("status_code", [200, 201, 400, 401, 404])
def test_should_retry_non_retryable_statuses(status_code: int) -> None:
    assert api_client._should_retry(status_code, {"message": "error"}) is False


def test_build_url_handles_empty_and_encoded_params() -> None:
    base = "https://api.github.com/search/issues"

    assert api_client._build_url(base, None) == base
    assert api_client._build_url(base, {}) == base
    assert (
        api_client._build_url(base, {"q": "label:bug is:open", "page": 2})
        == "https://api.github.com/search/issues?q=label%3Abug+is%3Aopen&page=2"
    )


def test_request_response_success_sets_headers_timeout_and_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = FakeResponse(payload={"ok": True})
    fake = install_fake_requests(monkeypatch, response)

    result = api_client._request_response("POST", "https://api.github.com/test", "tok", {"x": 1})

    assert result is response
    method, url, kwargs = fake.calls[0]
    assert method == "POST"
    assert url == "https://api.github.com/test"
    assert kwargs["headers"]["Authorization"] == "Bearer tok"
    assert kwargs["headers"]["Accept"] == "application/vnd.github+json"
    assert kwargs["timeout"] == api_client.DEFAULT_TIMEOUT
    assert kwargs["json"] == {"x": 1}


def test_request_response_raises_final_http_error_with_detail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_fake_requests(
        monkeypatch,
        FakeResponse(status_code=404, text="Not found", json_error=True),
    )

    with pytest.raises(RuntimeError, match="GitHub API error 404: Not found"):
        api_client._request_response(
            "GET", "https://api.github.com/test", "tok", None, max_attempts=1
        )


def test_request_response_retries_retryable_http_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = install_fake_requests(
        monkeypatch,
        FakeResponse(status_code=503, payload={"message": "try later"}),
        FakeResponse(status_code=200, payload={"ok": True}),
    )

    result = api_client._request_response(
        "GET", "https://api.github.com/test", "tok", None, max_attempts=2, backoff=0
    )

    assert result.status_code == 200
    assert len(fake.calls) == 2


def test_request_response_retries_request_exception_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = install_fake_requests(
        monkeypatch,
        FakeRequestException("connection reset"),
        FakeResponse(status_code=200, payload={"ok": True}),
    )

    result = api_client._request_response(
        "GET", "https://api.github.com/test", "tok", None, max_attempts=2, backoff=0
    )

    assert result.status_code == 200
    assert len(fake.calls) == 2


def test_request_response_raises_final_request_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_fake_requests(monkeypatch, FakeRequestException("connection reset"))

    with pytest.raises(RuntimeError, match="GitHub API request failed"):
        api_client._request_response(
            "GET", "https://api.github.com/test", "tok", None, max_attempts=1
        )


def test_request_json_returns_none_for_204_without_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = FakeResponse(status_code=204, payload={"unused": True})
    install_fake_requests(monkeypatch, response)

    assert api_client._request_json("DELETE", "https://api.github.com/test", "tok", None) is None
    assert response.json_calls == 0


def test_request_json_returns_parsed_json(monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake_requests(monkeypatch, FakeResponse(status_code=200, payload={"ok": True}))

    assert api_client._request_json("GET", "https://api.github.com/test", "tok", None) == {
        "ok": True
    }


def test_retry_kwargs_omits_missing_values() -> None:
    assert api_client._retry_kwargs(None, None) == {}
    assert api_client._retry_kwargs(5, None) == {"max_attempts": 5}
    assert api_client._retry_kwargs(None, 0.5) == {"backoff": 0.5}
    assert api_client._retry_kwargs(5, 0.5) == {"max_attempts": 5, "backoff": 0.5}


def test_fetch_issue_validates_shape_and_applies_parser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = install_fake_requests(monkeypatch, FakeResponse(payload={"number": 12, "title": "T"}))

    assert api_client.fetch_issue("owner/repo", 12, "tok", parser=lambda data: data["title"]) == "T"
    assert fake.calls[0][1] == "https://api.github.com/repos/owner/repo/issues/12"

    install_fake_requests(monkeypatch, FakeResponse(payload=[]))
    with pytest.raises(RuntimeError, match="JSON object for the issue"):
        api_client.fetch_issue("owner/repo", 12, "tok")


def test_fetch_pull_request_and_diff_use_shared_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_client, "_request_json", lambda *args, **kwargs: {"title": "PR"})
    response = SimpleNamespace(text="diff --git a/a b/a")
    calls: list[dict[str, object]] = []

    def fake_response(*args: object, **kwargs: object) -> object:
        calls.append(kwargs)
        return response

    monkeypatch.setattr(api_client, "_request_response", fake_response)

    assert api_client.fetch_pull_request("owner/repo", 7, "tok") == {"title": "PR"}
    assert api_client.fetch_pull_request_diff("owner/repo", 7, "tok") == response.text
    assert calls == [{"payload": None, "accept": "application/vnd.github.v3.diff"}]


def test_fetch_pull_request_rejects_nonobject_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        api_client, "_request_json", lambda *args, **kwargs: ["not", "an", "object"]
    )

    with pytest.raises(RuntimeError, match="JSON object for the pull request"):
        api_client.fetch_pull_request("owner/repo", 7, "tok")


def test_fetch_issues_validates_shape_and_encodes_labels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = install_fake_requests(
        monkeypatch,
        FakeResponse(payload=[{"number": 1}]),
        FakeResponse(payload=[{"number": 2}]),
    )

    assert api_client.fetch_issues("owner/repo", "tok", labels=["bug", "help wanted"], page=3) == [
        {"number": 1}
    ]
    assert (
        fake.calls[0][1]
        == "https://api.github.com/repos/owner/repo/issues?state=open&page=3&per_page=100&labels=bug%2Chelp+wanted"
    )

    assert api_client.fetch_issues(
        "owner/repo",
        "tok",
        labels=None,
        page=1,
        state="closed",
        since="2026-12-28T00:00:00Z",
    ) == [{"number": 2}]
    assert (
        fake.calls[1][1]
        == "https://api.github.com/repos/owner/repo/issues?state=closed&page=1&per_page=100&since=2026-12-28T00%3A00%3A00Z"
    )

    with pytest.raises(ValueError, match="state must be"):
        api_client.fetch_issues("owner/repo", "tok", labels=None, page=1, state="invalid")

    install_fake_requests(monkeypatch, FakeResponse(payload={"not": "a list"}))
    with pytest.raises(RuntimeError, match="JSON array for issues"):
        api_client.fetch_issues("owner/repo", "tok", labels=None, page=1)


def test_fetch_issue_comments_validates_shape_and_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = install_fake_requests(
        monkeypatch,
        FakeResponse(payload=[{"body": "hi"}]),
        FakeResponse(payload=[{"body": "p5"}]),
    )

    assert api_client.fetch_issue_comments("owner/repo", 7, "tok") == [{"body": "hi"}]
    assert (
        fake.calls[0][1] == "https://api.github.com/repos/owner/repo/issues/7/comments?per_page=100"
    )
    assert api_client.fetch_issue_comments("owner/repo", 7, "tok", per_page=5) == [{"body": "p5"}]
    assert (
        fake.calls[1][1] == "https://api.github.com/repos/owner/repo/issues/7/comments?per_page=5"
    )

    install_fake_requests(monkeypatch, FakeResponse(payload={"not": "a list"}))
    with pytest.raises(RuntimeError, match="JSON array for issue comments"):
        api_client.fetch_issue_comments("owner/repo", 7, "tok")


def test_create_issue_builds_payload_and_validates_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = install_fake_requests(monkeypatch, FakeResponse(status_code=201, payload={"number": 3}))

    assert api_client.create_issue("owner/repo", "tok", "Title", "Body", ["bug"]) == {"number": 3}
    assert fake.calls[0][0] == "POST"
    assert fake.calls[0][1] == "https://api.github.com/repos/owner/repo/issues"
    assert fake.calls[0][2]["json"] == {
        "title": "Title",
        "body": "Body",
        "labels": ["bug"],
    }

    install_fake_requests(monkeypatch, FakeResponse(status_code=201, payload=[]))
    with pytest.raises(RuntimeError, match="JSON object for the issue"):
        api_client.create_issue("owner/repo", "tok", "Title", None, None)


def test_fetch_oauth_scopes_handles_headers_and_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_fake_requests(
        monkeypatch,
        FakeResponse(headers={"X-OAuth-Scopes": "repo, workflow"}),
    )
    assert api_client.fetch_oauth_scopes("tok") == "repo, workflow"

    install_fake_requests(monkeypatch, FakeResponse(headers={}))
    assert api_client.fetch_oauth_scopes("tok") is None

    install_fake_requests(monkeypatch, FakeRequestException("connection reset"))
    assert api_client.fetch_oauth_scopes("tok", retry_attempts=1) is None


def test_fetch_actions_job_log_requests_job_logs_url_and_returns_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = FakeResponse(status_code=200, text="ERROR: backplane\n", payload={"ignored": True})
    fake = install_fake_requests(monkeypatch, response)

    log_text = api_client.fetch_actions_job_log(
        "owner",
        "repo",
        4242,
        "tok",
        retry_attempts=4,
        retry_backoff=0.25,
    )

    assert log_text == "ERROR: backplane\n"
    assert response.json_calls == 0
    method, url, kwargs = fake.calls[0]
    assert method == "GET"
    assert url == "https://api.github.com/repos/owner/repo/actions/jobs/4242/logs"
    assert kwargs["headers"]["Authorization"] == "Bearer tok"
    assert len(fake.calls) == 1


def test_fetch_actions_job_log_forwards_retry_options(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_kwargs: list[dict[str, Any]] = []
    original_request_response = api_client._request_response

    def recording_request_response(*args: Any, **kwargs: Any) -> Any:
        captured_kwargs.append(
            {key: kwargs[key] for key in ("max_attempts", "backoff") if key in kwargs}
        )
        return original_request_response(*args, **kwargs)

    monkeypatch.setattr(api_client, "_request_response", recording_request_response)
    fake = install_fake_requests(
        monkeypatch,
        FakeResponse(status_code=503, payload={"message": "try later"}),
        FakeResponse(status_code=503, payload={"message": "try later"}),
        FakeResponse(status_code=200, text="step log\n"),
    )
    delays: list[float] = []
    monkeypatch.setattr(api_client.time, "sleep", delays.append)

    log_text = api_client.fetch_actions_job_log(
        "owner",
        "repo",
        99,
        "tok",
        retry_attempts=3,
        retry_backoff=0.5,
    )

    assert log_text == "step log\n"
    assert len(fake.calls) == 3
    assert delays == [0.5, 1.0]
    assert captured_kwargs == [{"max_attempts": 3, "backoff": 0.5}]


def test_client_handles_zero_backoff_default_parser_and_non_mapping_scope_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    delays: list[float] = []
    monkeypatch.setattr(api_client.time, "sleep", delays.append)
    api_client._sleep_with_backoff(0, 1)
    api_client._sleep_with_backoff(0.5, 3)
    assert delays == [2.0]

    fake = install_fake_requests(monkeypatch, FakeResponse(payload={"number": 12}))
    assert api_client.fetch_issue("owner/repo", 12, "tok") == {"number": 12}
    assert len(fake.calls) == 1

    install_fake_requests(monkeypatch, FakeResponse(headers=None))
    assert api_client.fetch_oauth_scopes("tok") is None


def test_post_github_api_no_content_rejects_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    import urllib.error
    import urllib.request

    handler = api_client._NoRedirectHandler()
    req = urllib.request.Request(
        "https://api.github.com/repos/o/r/actions/workflows/w/dispatches", method="POST"
    )
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        handler.redirect_request(req, None, 302, "Found", {}, "https://evil.example/dispatch")
    assert excinfo.value.code == 302

    class RedirectingOpener:
        def open(self, request, timeout=0):
            raise urllib.error.HTTPError(request.full_url, 302, "refusing redirect", {}, None)

    monkeypatch.setattr(api_client, "_no_redirect_opener", lambda: RedirectingOpener())
    with pytest.raises(urllib.error.HTTPError):
        api_client.post_github_api_no_content(
            "/repos/o/r/actions/workflows/w/dispatches", "tok", {"ref": "main"}
        )
