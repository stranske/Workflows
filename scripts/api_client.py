from __future__ import annotations

import importlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any, Protocol, cast
from urllib.parse import urlencode

GITHUB_API = "https://api.github.com"
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
DEFAULT_TIMEOUT = 30
DEFAULT_RETRY_ATTEMPTS = 3
DEFAULT_RETRY_BACKOFF = 1.0
RETRY_STATUS_CODES = {429, 500, 502, 503, 504}


class _NoCrossHostAuthRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Strip Authorization when GitHub redirects artifact downloads to object storage."""

    def redirect_request(  # type: ignore[override]
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        parsed_new = urllib.parse.urlsplit(newurl)
        new_scheme = parsed_new.scheme.lower()
        new_hostname = (parsed_new.hostname or "").lower()
        if new_scheme != "https" and not (new_scheme == "http" and new_hostname in _LOOPBACK_HOSTS):
            raise urllib.error.URLError(f"Refusing redirect to disallowed scheme: {new_scheme!r}")
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is None:
            return None
        old_host = urllib.parse.urlsplit(req.full_url).netloc.lower()
        new_host = parsed_new.netloc.lower()
        if old_host != new_host:
            for hdr_map in (redirected.headers, redirected.unredirected_hdrs):
                for key in list(hdr_map.keys()):
                    if key.lower() == "authorization":
                        del hdr_map[key]
        return redirected


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject every redirect: a dispatch POST must never follow one with its token."""

    def redirect_request(  # type: ignore[override]
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        _msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        raise urllib.error.HTTPError(
            req.full_url, code, f"refusing redirect to {newurl!r}", headers, fp
        )


def _github_bytes_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoCrossHostAuthRedirectHandler())


def _no_redirect_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoRedirectHandler())


def fetch_github_api_bytes(
    method: str,
    path: str,
    token: str | None = None,
    payload: Mapping[str, Any] | None = None,
    *,
    timeout: int = DEFAULT_TIMEOUT,
) -> bytes:
    """Fetch raw bytes from a relative GitHub API path (redirect-safe for artifact zips)."""
    if not path.startswith("/") or path.startswith("//") or "://" in path:
        raise ValueError("GitHub request requires a relative API path")
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if payload is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        GITHUB_API + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        method=method,
        headers=headers,
    )
    with _github_bytes_opener().open(request, timeout=timeout) as response:
        return response.read()


def post_github_api_no_content(
    path: str,
    token: str,
    payload: Mapping[str, Any],
    *,
    timeout: int = DEFAULT_TIMEOUT,
) -> None:
    """POST to GitHub REST API; succeed on HTTP 200 or 204 with an empty body."""
    if not path.startswith("/") or path.startswith("//") or "://" in path:
        raise ValueError("GitHub request requires a relative API path")
    headers = {
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if not token.strip():
        raise ValueError("token must be non-empty")
    headers["Authorization"] = f"Bearer {token.strip()}"
    request = urllib.request.Request(
        GITHUB_API + path,
        data=json.dumps(payload).encode(),
        method="POST",
        headers=headers,
    )
    with _no_redirect_opener().open(request, timeout=timeout) as response:
        status = getattr(response, "status", 200)
        if status not in (200, 204):
            raise urllib.error.HTTPError(
                request.full_url,
                status,
                "unexpected workflow dispatch status",
                response.headers,
                None,
            )


def request_json_once(
    method: str,
    path: str,
    token: str | None = None,
    payload: Mapping[str, Any] | None = None,
    *,
    opener: Any = None,
) -> Any:
    """One native attempt with original HTTP status, for conditional state writes.

    The caller owns its operation allowlist and unknown-outcome reconciliation.
    Retrying a conditional write here could hide a landed write from that owner.
    """
    if not path.startswith("/") or path.startswith("//") or "://" in path:
        raise ValueError("GitHub request requires a relative API path")
    headers = {
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        GITHUB_API + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        method=method,
        headers=headers,
    )
    with (opener or urllib.request.urlopen)(request, timeout=DEFAULT_TIMEOUT) as response:
        return json.load(response)


class _Response(Protocol):
    status_code: int
    text: str

    def json(self) -> Any: ...


class _RequestsModule(Protocol):
    RequestException: type[Exception]

    def request(self, method: str, url: str, **kwargs: Any) -> _Response: ...


# The single-attempt urllib path can run on an interpreter without Requests.
requests: _RequestsModule | None
try:
    requests = cast(_RequestsModule, importlib.import_module("requests"))
except ModuleNotFoundError as exc:
    if exc.name != "requests":
        raise
    requests = None


def _should_retry(status_code: int, detail: Any) -> bool:
    if status_code in RETRY_STATUS_CODES:
        return True
    if status_code == 403:
        message = ""
        if isinstance(detail, dict):
            message = str(detail.get("message") or "")
        else:
            message = str(detail or "")
        if "rate limit" in message.lower():
            return True
    return False


def _sleep_with_backoff(backoff: float, attempt: int) -> None:
    if backoff <= 0:
        return
    delay = backoff * (2 ** (attempt - 1))
    time.sleep(delay)


def _request_json(
    method: str,
    url: str,
    token: str | None,
    payload: dict[str, Any] | None,
    *,
    max_attempts: int = DEFAULT_RETRY_ATTEMPTS,
    backoff: float = DEFAULT_RETRY_BACKOFF,
) -> Any:
    response = _request_response(
        method,
        url,
        token,
        payload,
        max_attempts=max_attempts,
        backoff=backoff,
    )
    if response.status_code == 204:
        return None
    return response.json()


def _request_response(
    method: str,
    url: str,
    token: str | None,
    payload: dict[str, Any] | None,
    *,
    accept: str = "application/vnd.github+json",
    max_attempts: int = DEFAULT_RETRY_ATTEMPTS,
    backoff: float = DEFAULT_RETRY_BACKOFF,
) -> _Response:
    transport = requests
    if transport is None:
        transport = cast(_RequestsModule, importlib.import_module("requests"))
    attempts = max(1, max_attempts)
    for attempt in range(1, attempts + 1):
        try:
            headers = {"Accept": accept}
            if token:
                headers["Authorization"] = f"Bearer {token}"
            request_kwargs: dict[str, Any] = {
                "headers": headers,
                "timeout": DEFAULT_TIMEOUT,
            }
            if payload is not None:
                request_kwargs["json"] = payload
            response = transport.request(
                method,
                url,
                **request_kwargs,
            )
        except transport.RequestException as exc:
            if attempt >= attempts:
                raise RuntimeError("GitHub API request failed.") from exc
            _sleep_with_backoff(backoff, attempt)
            continue

        if response.status_code >= 400:
            try:
                detail = response.json()
            except ValueError:
                detail = response.text
            if _should_retry(response.status_code, detail) and attempt < attempts:
                _sleep_with_backoff(backoff, attempt)
                continue
            raise RuntimeError(f"GitHub API error {response.status_code}: {detail}")

        return response

    raise RuntimeError("GitHub API request failed after retries.")


def _retry_kwargs(
    retry_attempts: int | None,
    retry_backoff: float | None,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {}
    if retry_attempts is not None:
        kwargs["max_attempts"] = retry_attempts
    if retry_backoff is not None:
        kwargs["backoff"] = retry_backoff
    return kwargs


def _build_url(base_url: str, params: dict[str, Any] | None) -> str:
    if not params:
        return base_url
    return f"{base_url}?{urlencode(params)}"


def fetch_issue(
    repo: str,
    issue_number: int,
    token: str,
    *,
    parser: Callable[[dict[str, Any]], Any] | None = None,
    retry_attempts: int | None = None,
    retry_backoff: float | None = None,
) -> Any:
    url = f"{GITHUB_API}/repos/{repo}/issues/{issue_number}"
    data = _request_json(
        "GET",
        url,
        token,
        payload=None,
        **_retry_kwargs(retry_attempts, retry_backoff),
    )
    if not isinstance(data, dict):
        raise RuntimeError("GitHub API did not return a JSON object for the issue.")
    if parser is not None:
        return parser(data)
    return data


def fetch_pull_request(
    repo: str,
    pull_number: int,
    token: str | None = None,
    *,
    retry_attempts: int | None = None,
    retry_backoff: float | None = None,
) -> dict[str, Any]:
    """Fetch pull-request metadata through the shared retrying API client."""
    url = f"{GITHUB_API}/repos/{repo}/pulls/{pull_number}"
    data = _request_json(
        "GET",
        url,
        token,
        payload=None,
        **_retry_kwargs(retry_attempts, retry_backoff),
    )
    if not isinstance(data, dict):
        raise RuntimeError("GitHub API did not return a JSON object for the pull request.")
    return data


def fetch_commit_check_runs(
    owner: str,
    repo: str,
    ref: str,
    token: str | None = None,
    *,
    per_page: int = 100,
    retry_attempts: int | None = None,
    retry_backoff: float | None = None,
) -> dict[str, Any]:
    """Fetch check runs for a commit ref through the shared retrying API client."""
    url = f"{GITHUB_API}/repos/{owner}/{repo}/commits/{ref}/check-runs?per_page={per_page}"
    data = _request_json(
        "GET",
        url,
        token,
        payload=None,
        **_retry_kwargs(retry_attempts, retry_backoff),
    )
    if not isinstance(data, dict):
        raise RuntimeError("GitHub API did not return a JSON object for commit check runs.")
    return data


def fetch_check_run_annotations(
    owner: str,
    repo: str,
    check_run_id: int,
    token: str | None = None,
    *,
    retry_attempts: int | None = None,
    retry_backoff: float | None = None,
) -> list[dict[str, Any]]:
    """Fetch annotations for a check run through the shared retrying API client."""
    url = f"{GITHUB_API}/repos/{owner}/{repo}/check-runs/{check_run_id}/annotations"
    data = _request_json(
        "GET",
        url,
        token,
        payload=None,
        **_retry_kwargs(retry_attempts, retry_backoff),
    )
    if not isinstance(data, list):
        raise RuntimeError("GitHub API did not return a JSON array for check run annotations.")
    return data


def fetch_actions_job_log(
    owner: str,
    repo: str,
    job_id: int,
    token: str | None = None,
    *,
    retry_attempts: int | None = None,
    retry_backoff: float | None = None,
) -> str:
    """Fetch a GitHub Actions job log (follows the logs redirect to stored output)."""
    url = f"{GITHUB_API}/repos/{owner}/{repo}/actions/jobs/{job_id}/logs"
    response = _request_response(
        "GET",
        url,
        token,
        payload=None,
        **_retry_kwargs(retry_attempts, retry_backoff),
    )
    return response.text


def fetch_pull_request_diff(
    repo: str,
    pull_number: int,
    token: str,
    *,
    retry_attempts: int | None = None,
    retry_backoff: float | None = None,
) -> str:
    """Fetch a pull-request diff through the shared retrying API client."""
    url = f"{GITHUB_API}/repos/{repo}/pulls/{pull_number}"
    response = _request_response(
        "GET",
        url,
        token,
        payload=None,
        accept="application/vnd.github.v3.diff",
        **_retry_kwargs(retry_attempts, retry_backoff),
    )
    return response.text


def fetch_issues(
    repo: str,
    token: str,
    *,
    labels: list[str] | None,
    page: int,
    state: str = "open",
    since: str | None = None,
    retry_attempts: int | None = None,
    retry_backoff: float | None = None,
    per_page: int = 100,
) -> list[dict[str, Any]]:
    if state not in {"open", "closed", "all"}:
        raise ValueError("state must be 'open', 'closed', or 'all'")
    params: dict[str, Any] = {"state": state, "page": page, "per_page": per_page}
    if labels:
        params["labels"] = ",".join(labels)
    if since:
        params["since"] = since
    url = _build_url(f"{GITHUB_API}/repos/{repo}/issues", params)
    data = _request_json(
        "GET",
        url,
        token,
        payload=None,
        **_retry_kwargs(retry_attempts, retry_backoff),
    )
    if not isinstance(data, list):
        raise RuntimeError("GitHub API did not return a JSON array for issues.")
    return data


def fetch_issue_comments(
    repo: str,
    issue_number: int,
    token: str,
    *,
    per_page: int = 100,
    retry_attempts: int | None = None,
    retry_backoff: float | None = None,
) -> list[dict[str, Any]]:
    if per_page < 1 or per_page > 100:
        raise ValueError("per_page must be between 1 and 100")
    url = f"{GITHUB_API}/repos/{repo}/issues/{issue_number}/comments?per_page={per_page}"
    data = _request_json(
        "GET",
        url,
        token,
        payload=None,
        **_retry_kwargs(retry_attempts, retry_backoff),
    )
    if not isinstance(data, list):
        raise RuntimeError("GitHub API did not return a JSON array for issue comments.")
    return data


def create_issue_comment(
    repo: str,
    issue_number: int,
    token: str,
    body: str,
    *,
    retry_attempts: int | None = None,
    retry_backoff: float | None = None,
) -> dict[str, Any]:
    url = f"{GITHUB_API}/repos/{repo}/issues/{issue_number}/comments"
    data = _request_json(
        "POST",
        url,
        token,
        payload={"body": body},
        **_retry_kwargs(retry_attempts, retry_backoff),
    )
    if not isinstance(data, dict):
        raise RuntimeError("GitHub API did not return a JSON object for the issue comment.")
    return data


def create_issue(
    repo: str,
    token: str,
    title: str,
    body: str | None,
    labels: list[str] | None,
    *,
    retry_attempts: int | None = None,
    retry_backoff: float | None = None,
) -> dict[str, Any]:
    url = f"{GITHUB_API}/repos/{repo}/issues"
    payload: dict[str, Any] = {"title": title}
    if body is not None:
        payload["body"] = body
    if labels:
        payload["labels"] = labels
    data = _request_json(
        "POST",
        url,
        token,
        payload=payload,
        **_retry_kwargs(retry_attempts, retry_backoff),
    )
    if not isinstance(data, dict):
        raise RuntimeError("GitHub API did not return a JSON object for the issue.")
    return data


def close_issue(
    repo: str,
    issue_number: int,
    token: str,
    *,
    state_reason: str | None = None,
    retry_attempts: int | None = None,
    retry_backoff: float | None = None,
) -> dict[str, Any]:
    url = f"{GITHUB_API}/repos/{repo}/issues/{issue_number}"
    payload: dict[str, Any] = {"state": "closed"}
    if state_reason:
        payload["state_reason"] = state_reason
    data = _request_json(
        "PATCH",
        url,
        token,
        payload=payload,
        **_retry_kwargs(retry_attempts, retry_backoff),
    )
    if not isinstance(data, dict):
        raise RuntimeError("GitHub API did not return a JSON object when closing the issue.")
    return data


def fetch_oauth_scopes(
    token: str,
    *,
    retry_attempts: int | None = None,
    retry_backoff: float | None = None,
) -> str | None:
    try:
        response = _request_response(
            "GET",
            GITHUB_API,
            token,
            payload=None,
            **_retry_kwargs(retry_attempts, retry_backoff),
        )
    except RuntimeError:
        return None
    headers = getattr(response, "headers", None)
    if not isinstance(headers, Mapping):
        return None
    scopes = headers.get("X-OAuth-Scopes")
    return str(scopes) if scopes is not None else None
