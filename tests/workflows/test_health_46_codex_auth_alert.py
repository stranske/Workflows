"""Offline workflow and script tests for Health 46 Codex Auth Check alerts."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from scripts import codex_auth_alert

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "health-46-codex-auth-check.yml"

_TOKEN_RE = re.compile(r"\s*(?:(&&|\|\||==|!=|\(|\))|'([^']*)'|([A-Za-z_][A-Za-z0-9_.-]*))")


def _make_codex_auth_json(*, exp_offset: timedelta, now: datetime | None = None) -> str:
    current = now or datetime.now(tz=UTC)
    exp = int((current + exp_offset).timestamp())
    header = base64.urlsafe_b64encode(b'{"alg":"RS256","typ":"JWT"}').decode("ascii").rstrip("=")
    payload = (
        base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode("utf-8"))
        .decode("ascii")
        .rstrip("=")
    )
    return json.dumps({"tokens": {"access_token": f"{header}.{payload}.sig"}})


def _tokenize_expr(expr: str) -> list[tuple[str, str]]:
    text = expr.strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2].strip()
    tokens: list[tuple[str, str]] = []
    pos = 0
    while pos < len(text):
        match = _TOKEN_RE.match(text, pos)
        if not match:
            if text[pos].isspace():
                pos += 1
                continue
            raise ValueError(f"Unsupported token in workflow expression at {pos}: {text[pos:]!r}")
        pos = match.end()
        op, quoted, ident = match.groups()
        if op is not None:
            tokens.append(("OP", op))
        elif quoted is not None:
            tokens.append(("STR", quoted))
        else:
            tokens.append(("IDENT", ident))
    return tokens


def _resolve_ident(ident: str, context: dict[str, Any]) -> Any:
    if ident == "true":
        return True
    if ident == "false":
        return False
    cur: Any = context
    for part in ident.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return ""
    return cur


def _eval_if_expr(expr: str | None, context: dict[str, Any]) -> bool:
    """Evaluate the subset of GitHub Actions `if:` expressions used by Health 46."""
    if expr is None or not str(expr).strip():
        return True
    tokens = _tokenize_expr(str(expr))
    idx = 0

    def parse_or() -> bool:
        nonlocal idx
        left = parse_and()
        while idx < len(tokens) and tokens[idx] == ("OP", "||"):
            idx += 1
            right = parse_and()
            left = bool(left) or bool(right)
        return bool(left)

    def parse_and() -> bool:
        nonlocal idx
        left = parse_cmp()
        while idx < len(tokens) and tokens[idx] == ("OP", "&&"):
            idx += 1
            right = parse_cmp()
            left = bool(left) and bool(right)
        return bool(left)

    def parse_cmp() -> Any:
        nonlocal idx
        left = parse_atom()
        if idx < len(tokens) and tokens[idx][0] == "OP" and tokens[idx][1] in {"==", "!="}:
            op = tokens[idx][1]
            idx += 1
            right = parse_atom()
            return left == right if op == "==" else left != right
        return left

    def parse_atom() -> Any:
        nonlocal idx
        kind, val = tokens[idx]
        if kind == "OP" and val == "(":
            idx += 1
            inner = parse_or()
            assert tokens[idx] == ("OP", ")"), f"Missing closing paren in {expr!r}"
            idx += 1
            return inner
        idx += 1
        if kind == "STR":
            return val
        if kind == "IDENT":
            return _resolve_ident(val, context)
        raise ValueError(f"Unexpected token {(kind, val)!r} in {expr!r}")

    result = parse_or()
    if idx != len(tokens):
        raise ValueError(f"Unparsed trailing tokens {tokens[idx:]!r} in {expr!r}")
    return bool(result)


def _interpolate_env(template: str, context: dict[str, Any]) -> str:
    def replace(match: re.Match[str]) -> str:
        inner = match.group(1).strip()
        value = _resolve_ident(inner, context)
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    return re.sub(r"\$\{\{\s*([^}]+?)\s*\}\}", replace, str(template))


def _parse_github_output(path: Path) -> dict[str, str]:
    outputs: dict[str, str] = {}
    if not path.is_file():
        return outputs
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            outputs[key] = value
    return outputs


def _run_github_script_step(
    script: str,
    *,
    env: dict[str, str],
    open_issues: list[dict[str, Any]],
    repo: str,
    fail_on_comment: bool = False,
    persist_comment_before_failure: bool = False,
) -> dict[str, Any]:
    node = shutil.which("node")
    assert node is not None, "node is required to execute Health 46 github-script steps"
    owner, repo_name = repo.split("/", 1)
    harness = r"""
const payload = JSON.parse(process.env.TEST_HARNESS_PAYLOAD);
const openIssues = payload.openIssues.map((issue) => ({
  ...issue,
  comments: Array.isArray(issue.comments) ? issue.comments.map((c) => ({ ...c })) : [],
}));
const created = [];
const updated = [];
const comments = [];
const outputs = {};
let nextNumber = 9000;

const core = {
  setOutput(name, value) {
    outputs[String(name)] = String(value);
  },
};

const context = {
  repo: { owner: payload.owner, repo: payload.repo },
};

const github = {
  async paginate(method, params) {
    const res = await method(params);
    return res.data;
  },
  rest: {
    issues: {
      async listForRepo(params) {
        return { data: openIssues.map((issue) => ({ ...issue })) };
      },
      async listComments(params) {
        const target = openIssues.find((issue) => issue.number === params.issue_number);
        return { data: target ? target.comments.map((c) => ({ ...c })) : [] };
      },
      async create(params) {
        const number = nextNumber++;
        const record = { number, ...params };
        created.push(record);
        openIssues.unshift({ number, title: params.title, body: params.body, comments: [] });
        return { data: record };
      },
      async update(params) {
        updated.push({ ...params });
        const target = openIssues.find((issue) => issue.number === params.issue_number);
        if (target) {
          if (params.title !== undefined) target.title = params.title;
          if (params.body !== undefined) target.body = params.body;
        }
        return { data: target || params };
      },
      async createComment(params) {
        const target = openIssues.find((issue) => issue.number === params.issue_number);
        const trustedComment = {
          body: params.body,
          user: { id: 41898282, login: 'github-actions[bot]', type: 'Bot' },
          performed_via_github_app: { id: 15368, slug: 'github-actions' },
        };
        if (payload.failOnComment) {
          if (payload.persistCommentBeforeFailure) {
            comments.push({ ...params });
            if (target) {
              target.comments.push(trustedComment);
            }
          }
          const err = new Error('Simulated createComment failure');
          err.status = 422;
          throw err;
        }
        comments.push({ ...params });
        if (target) {
          target.comments.push(trustedComment);
        }
        return { data: params };
      },
    },
  },
};

const fn = new Function(
  'github',
  'context',
  'core',
  'require',
  'process',
  'console',
  `return (async () => {\n${payload.script}\n})();`
);

fn(github, context, core, require, process, { log() {}, warn() {}, error() {} })
  .then((result) => {
    if (result !== undefined) {
      outputs.result = String(result);
    }
    process.stdout.write(
      JSON.stringify({ outputs, created, updated, comments, openIssues, error: null })
    );
  })
  .catch((err) => {
    process.stdout.write(
      JSON.stringify({
        outputs,
        created,
        updated,
        comments,
        openIssues,
        error: String(err && err.message ? err.message : err),
      })
    );
  });
"""
    proc_env = {
        **os.environ,
        **env,
        "TEST_HARNESS_PAYLOAD": json.dumps(
            {
                "script": script,
                "openIssues": open_issues,
                "owner": owner,
                "repo": repo_name,
                "failOnComment": fail_on_comment,
                "persistCommentBeforeFailure": persist_comment_before_failure,
            }
        ),
    }
    completed = subprocess.run(
        [node, "-e", harness],
        cwd=REPO_ROOT,
        env=proc_env,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(completed.stdout)


@dataclass
class WorkflowRunResult:
    step_outputs: dict[str, dict[str, str]]
    created: list[dict[str, Any]]
    updated: list[dict[str, Any]]
    comments: list[dict[str, Any]]
    open_issues: list[dict[str, Any]]
    error: str | None = None


def _run_health_46_workflow(
    tmp_path: Path,
    *,
    raw_secret: str,
    open_issues: list[dict[str, Any]],
    force_check: bool = False,
    repo: str = "stranske/Workflows",
    fail_on_comment: bool = False,
    persist_comment_before_failure: bool = False,
) -> WorkflowRunResult:
    workflow = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["check-expiration"]["steps"]
    runner_temp = tmp_path / "runner_temp"
    runner_temp.mkdir(parents=True, exist_ok=True)

    context: dict[str, Any] = {
        "steps": {},
        "inputs": {"force_check": force_check},
        "secrets": {"CODEX_AUTH_JSON": raw_secret},
        "github": {
            "repository": repo,
            "server_url": "https://github.com",
            "run_id": "123456789",
            "token": "fake-token",
        },
        "runner": {"temp": str(runner_temp)},
    }

    current_issues = [dict(issue) for issue in open_issues]
    created: list[dict[str, Any]] = []
    updated: list[dict[str, Any]] = []
    comments: list[dict[str, Any]] = []
    step_error: str | None = None

    target_steps = {
        "Check for existing open issue",
        "Check token expiration",
        "Plan auth alert transition",
        "Create or update auth alert issue",
        "Create expiration warning issue",
    }

    for index, step in enumerate(steps):
        name = step.get("name", "")
        if name not in target_steps:
            continue

        step_id = step.get("id") or f"step_{index}"
        if not _eval_if_expr(step.get("if"), context):
            context["steps"][step_id] = {"outputs": {}}
            continue

        step_env = {
            "RUNNER_TEMP": str(runner_temp),
            **{key: _interpolate_env(val, context) for key, val in (step.get("env") or {}).items()},
        }

        if str(step.get("uses", "")).startswith("actions/github-script"):
            script = _interpolate_env(step["with"]["script"], context)
            js_result = _run_github_script_step(
                script,
                env=step_env,
                open_issues=current_issues,
                repo=repo,
                fail_on_comment=fail_on_comment,
                persist_comment_before_failure=persist_comment_before_failure,
            )
            context["steps"][step_id] = {"outputs": js_result["outputs"]}
            created.extend(js_result["created"])
            updated.extend(js_result["updated"])
            comments.extend(js_result["comments"])
            current_issues = js_result["openIssues"]
            if js_result["error"] is not None:
                if not fail_on_comment:
                    raise AssertionError(f"Step {name!r} failed unexpectedly: {js_result['error']}")
                step_error = js_result["error"]
                break
        elif "run" in step:
            gh_output = tmp_path / f"github_output_{index}.txt"
            gh_output.write_text("", encoding="utf-8")
            run_env = {
                **os.environ,
                **step_env,
                "GITHUB_OUTPUT": str(gh_output),
                "PATH": f"{Path(sys.executable).parent}:{os.environ.get('PATH', '')}",
            }
            subprocess.run(
                ["bash", "-c", step["run"]],
                cwd=REPO_ROOT,
                env=run_env,
                capture_output=True,
                text=True,
                check=True,
            )
            context["steps"][step_id] = {"outputs": _parse_github_output(gh_output)}

    return WorkflowRunResult(
        step_outputs={k: v["outputs"] for k, v in context["steps"].items()},
        created=created,
        updated=updated,
        comments=comments,
        open_issues=current_issues,
        error=step_error,
    )


def test_rotation_policy_issue_not_selected_over_genuine_alert(tmp_path: Path) -> None:
    """Unrelated auth-expiring issues mentioning CODEX_AUTH_JSON must not be overwritten."""
    policy_issue = {
        "number": 5000,
        "title": "Rotation policy: schedule CODEX_AUTH_JSON credential rotation",
        "body": "## Policy\n\nKeep this document unchanged by Health 46.\n",
    }
    genuine_alert = {
        "number": 5894,
        "title": "⚠️ CODEX_AUTH_JSON expires in 43 hours",
        "body": "<!-- codex-auth-status: expiring-soon -->\nLegacy body.",
    }
    expired_secret = _make_codex_auth_json(exp_offset=timedelta(hours=-3))

    # Policy listed first reproduces the old first-match-on-substring selection bug.
    result = _run_health_46_workflow(
        tmp_path,
        raw_secret=expired_secret,
        open_issues=[policy_issue, genuine_alert],
    )

    policy_after = next(i for i in result.open_issues if i["number"] == 5000)
    assert policy_after["title"] == policy_issue["title"]
    assert policy_after["body"] == policy_issue["body"]
    assert result.created == []
    assert len(result.updated) == 1
    assert result.updated[0]["issue_number"] == 5894
    assert "expired" in result.updated[0]["title"].lower()


def test_rotation_policy_issue_untouched_when_only_non_alert_exists(tmp_path: Path) -> None:
    """When no genuine alert exists, Health 46 creates a new issue without clobbering policy."""
    policy_issue = {
        "number": 5000,
        "title": "Rotation policy: schedule CODEX_AUTH_JSON credential rotation",
        "body": "Policy body must remain intact.",
    }
    expired_secret = _make_codex_auth_json(exp_offset=timedelta(hours=-3))

    result = _run_health_46_workflow(
        tmp_path,
        raw_secret=expired_secret,
        open_issues=[dict(policy_issue)],
    )

    policy_after = next(i for i in result.open_issues if i["number"] == 5000)
    assert policy_after["title"] == policy_issue["title"]
    assert policy_after["body"] == policy_issue["body"]
    assert len(result.created) == 1
    assert "CODEX_AUTH_JSON" in result.created[0]["title"]
    assert result.created[0]["number"] != 5000


def test_open_alert_escalates_when_login_expires(tmp_path: Path) -> None:
    """An open 'expiring' alert escalates to expired with one title update and one comment."""
    open_issues = [
        {
            "number": 5894,
            "title": "⚠️ CODEX_AUTH_JSON expires in 43 hours",
            "body": "## Codex Authentication Token Expiring Soon\n\nLegacy alert body.",
        }
    ]
    expired_secret = _make_codex_auth_json(exp_offset=timedelta(hours=-3))

    result = _run_health_46_workflow(
        tmp_path,
        raw_secret=expired_secret,
        open_issues=open_issues,
    )

    assert result.step_outputs["check"]["status"] == "expired"
    assert result.created == []
    assert len(result.updated) == 1
    assert result.updated[0]["issue_number"] == 5894
    assert "CODEX_AUTH_JSON" in result.updated[0]["title"]
    assert "expired" in result.updated[0]["title"].lower()
    assert "already expired" in result.updated[0]["body"].lower()
    assert len(result.comments) == 1
    assert result.comments[0]["issue_number"] == 5894
    assert "expired" in result.comments[0]["body"].lower()


def test_second_run_with_same_status_adds_no_comment(tmp_path: Path) -> None:
    """Repeating a run with the same status neither spams comments nor duplicates issues."""
    expired_secret = _make_codex_auth_json(exp_offset=timedelta(hours=-3))
    initial_issues = [
        {
            "number": 5894,
            "title": "⚠️ CODEX_AUTH_JSON expires in 43 hours",
            "body": "## Codex Authentication Token Expiring Soon\n",
        }
    ]

    first = _run_health_46_workflow(
        tmp_path / "run1",
        raw_secret=expired_secret,
        open_issues=initial_issues,
    )
    assert len(first.updated) == 1
    assert len(first.comments) == 1

    second = _run_health_46_workflow(
        tmp_path / "run2",
        raw_secret=expired_secret,
        open_issues=first.open_issues,
    )
    assert second.created == []
    assert second.updated == []
    assert second.comments == []

    # Same invariant for expiring-soon -> expiring-soon when hours tick down.
    expiring_secret = _make_codex_auth_json(exp_offset=timedelta(hours=20))
    repeat_expiring = _run_health_46_workflow(
        tmp_path / "run3",
        raw_secret=expiring_secret,
        open_issues=initial_issues,
    )
    assert repeat_expiring.created == []
    assert repeat_expiring.updated == []
    assert repeat_expiring.comments == []


@pytest.mark.parametrize(
    ("raw_secret", "expected_status", "expected_title_fragment", "expected_body_fragment"),
    [
        ("", "missing", "is missing", "secret is missing or empty"),
        (
            json.dumps({"tokens": {"access_token": "not-a-jwt"}}),
            "invalid",
            "is invalid",
            "usable jwt access token",
        ),
        (
            "{malformed-json",
            "error",
            "check error",
            "failed to read or decode",
        ),
    ],
)
def test_missing_invalid_and_error_open_and_update_with_distinct_text(
    tmp_path: Path,
    raw_secret: str,
    expected_status: str,
    expected_title_fragment: str,
    expected_body_fragment: str,
) -> None:
    """Missing, invalid, and error each open a dedicated alert and update an existing one."""
    created_run = _run_health_46_workflow(
        tmp_path / f"create_{expected_status}",
        raw_secret=raw_secret,
        open_issues=[],
    )
    assert created_run.step_outputs["check"]["status"] == expected_status
    assert len(created_run.created) == 1
    assert "CODEX_AUTH_JSON" in created_run.created[0]["title"]
    assert expected_title_fragment in created_run.created[0]["title"].lower()
    assert expected_body_fragment in created_run.created[0]["body"].lower()
    assert created_run.comments == []

    # Escalating from an open expiring-soon alert updates title/body and adds one comment.
    open_expiring = [
        {
            "number": 6001,
            "title": "⚠️ CODEX_AUTH_JSON expires in 18 hours",
            "body": "<!-- codex-auth-status: expiring-soon -->",
        }
    ]
    updated_run = _run_health_46_workflow(
        tmp_path / f"update_{expected_status}",
        raw_secret=raw_secret,
        open_issues=open_expiring,
    )
    assert updated_run.created == []
    assert len(updated_run.updated) == 1
    assert expected_title_fragment in updated_run.updated[0]["title"].lower()
    assert expected_body_fragment in updated_run.updated[0]["body"].lower()
    assert len(updated_run.comments) == 1
    assert expected_status in updated_run.comments[0]["body"].lower()

    # Repeating the same unusable status adds no second comment.
    repeat_run = _run_health_46_workflow(
        tmp_path / f"repeat_{expected_status}",
        raw_secret=raw_secret,
        open_issues=updated_run.open_issues,
    )
    assert repeat_run.created == []
    assert repeat_run.updated == []
    assert repeat_run.comments == []


def test_force_check_updates_existing_issue_without_comment(tmp_path: Path) -> None:
    """workflow_dispatch force_check=true refreshes the open alert without posting a comment."""
    open_issues = [
        {
            "number": 5894,
            "title": "⚠️ CODEX_AUTH_JSON expires in 43 hours",
            "body": "<!-- codex-auth-status: expiring-soon -->",
        }
    ]
    expiring_secret = _make_codex_auth_json(exp_offset=timedelta(hours=12))

    result = _run_health_46_workflow(
        tmp_path,
        raw_secret=expiring_secret,
        open_issues=open_issues,
        force_check=True,
    )
    assert result.created == []
    assert len(result.updated) == 1
    assert result.updated[0]["issue_number"] == 5894
    assert "expires in 12 hours" in result.updated[0]["title"]
    assert result.comments == []


def test_workflow_checks_out_script_and_resolves_all_alert_prefixes() -> None:
    """Health 46 checks out codex_auth_alert.py, lists resolve prefixes, and closes only on ok."""
    workflow = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["check-expiration"]["steps"]
    checkout = steps[0]
    assert "scripts/codex_auth_alert.py" in checkout["with"]["sparse-checkout"]

    resolve_step = next(s for s in steps if s.get("name") == "Close resolved auth-expiring issue")
    resolve_run = resolve_step["run"]
    for prefix in codex_auth_alert.ALERT_TITLE_PREFIXES:
        assert f'--title-prefix "{prefix}"' in resolve_run

    # Ensure every alert status title matches at least one resolve prefix and stays Codex-scoped.
    now = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
    samples = [
        codex_auth_alert.inspect_codex_auth_json(
            _make_codex_auth_json(exp_offset=timedelta(hours=12), now=now), now=now
        ),
        codex_auth_alert.inspect_codex_auth_json(
            _make_codex_auth_json(exp_offset=timedelta(hours=-2), now=now), now=now
        ),
        codex_auth_alert.inspect_codex_auth_json("", now=now),
        codex_auth_alert.inspect_codex_auth_json('{"tokens":{"access_token":"bad"}}', now=now),
        codex_auth_alert.inspect_codex_auth_json("{broken-secret-value", now=now),
    ]
    titles = [codex_auth_alert.build_alert_title(sample) for sample in samples]
    assert len(set(titles)) == 5
    for title in titles:
        assert "CODEX_AUTH_JSON" in title
        assert any(title.startswith(prefix) for prefix in codex_auth_alert.ALERT_TITLE_PREFIXES)
    # Never echo raw secret text in sanitized error detail.
    assert "broken-secret-value" not in samples[-1].detail

    # Recovery step closes open alerts only for 'ok', not for 'expiring' or alert statuses.
    resolve_if = resolve_step.get("if")
    assert _eval_if_expr(resolve_if, {"steps": {"check": {"outputs": {"status": "ok"}}}}) is True
    assert (
        _eval_if_expr(resolve_if, {"steps": {"check": {"outputs": {"status": "expiring"}}}})
        is False
    )
    for alert_status in codex_auth_alert.ALERT_STATUSES:
        assert (
            _eval_if_expr(resolve_if, {"steps": {"check": {"outputs": {"status": alert_status}}}})
            is False
        )

    # Concurrency serializes across refs without cancelling an in-progress run mid-update.
    assert workflow["concurrency"] == {
        "group": "${{ github.workflow }}",
        "cancel-in-progress": False,
    }


def test_untrusted_transition_comment_does_not_suppress_notification(tmp_path: Path) -> None:
    """Human or non-Actions comments with a spoofed transition marker are ignored."""
    expired_secret = _make_codex_auth_json(exp_offset=timedelta(hours=-3))
    spoofed_marker = "<!-- codex-auth-transition: 5894:1:expiring-soon->expired -->"
    untrusted_comments = [
        {
            "body": f"Spoofed by human {spoofed_marker}",
            "user": {"id": 999999, "login": "random-user", "type": "User"},
            "performed_via_github_app": None,
        },
        {
            "body": f"Spoofed by other bot {spoofed_marker}",
            "user": {"id": 123456, "login": "other-bot[bot]", "type": "Bot"},
            "performed_via_github_app": {"id": 99999, "slug": "other-app"},
        },
        {
            "body": f"Spoofed wrong app {spoofed_marker}",
            "user": {"id": 41898282, "login": "github-actions[bot]", "type": "Bot"},
            "performed_via_github_app": {"id": 99999, "slug": "not-github-actions"},
        },
    ]
    open_issues = [
        {
            "number": 5894,
            "title": "⚠️ CODEX_AUTH_JSON expires in 43 hours",
            "body": "## Codex Authentication Token Expiring Soon\n",
            "comments": untrusted_comments,
        }
    ]

    result = _run_health_46_workflow(
        tmp_path / "escalate",
        raw_secret=expired_secret,
        open_issues=open_issues,
    )
    assert len(result.updated) == 1
    assert len(result.comments) == 1
    assert spoofed_marker in result.comments[0]["body"]

    # After the trusted automation comment is posted, a follow-up run deduplicates properly.
    second = _run_health_46_workflow(
        tmp_path / "steady",
        raw_secret=expired_secret,
        open_issues=result.open_issues,
    )
    assert second.step_outputs["plan"]["action"] == "noop"
    assert second.comments == []


def test_incomplete_transition_comment_retries_without_duplicates(tmp_path: Path) -> None:
    """If issue update succeeds but createComment fails, the next run posts the missing comment once."""
    expired_secret = _make_codex_auth_json(exp_offset=timedelta(hours=-3))
    initial_issues = [
        {
            "number": 5894,
            "title": "⚠️ CODEX_AUTH_JSON expires in 43 hours",
            "body": "## Codex Authentication Token Expiring Soon\n",
            "comments": [],
        }
    ]

    # Run 1: issue update succeeds, then comment creation fails.
    failed = _run_health_46_workflow(
        tmp_path / "run1_fail",
        raw_secret=expired_secret,
        open_issues=initial_issues,
        fail_on_comment=True,
    )
    assert failed.error is not None
    assert len(failed.updated) == 1
    assert failed.comments == []
    assert "<!-- codex-auth-status: expired -->" in failed.open_issues[0]["body"]
    assert (
        "<!-- codex-auth-transition: 5894:1:expiring-soon->expired -->"
        in failed.open_issues[0]["body"]
    )

    # Run 2: same status reconciles the missing transition comment without re-updating the issue.
    recovered = _run_health_46_workflow(
        tmp_path / "run2_recover",
        raw_secret=expired_secret,
        open_issues=failed.open_issues,
    )
    assert recovered.step_outputs["plan"]["action"] == "comment"
    assert recovered.step_outputs["plan"]["reason"] == "retry-transition-comment"
    assert recovered.created == []
    assert recovered.updated == []
    assert len(recovered.comments) == 1
    assert "expiring-soon" in recovered.comments[0]["body"]
    assert "expired" in recovered.comments[0]["body"]
    assert (
        "<!-- codex-auth-transition: 5894:1:expiring-soon->expired -->"
        in recovered.comments[0]["body"]
    )

    # Run 3: transition comment is now recorded, so another run with the same status is a noop.
    steady = _run_health_46_workflow(
        tmp_path / "run3_steady",
        raw_secret=expired_secret,
        open_issues=recovered.open_issues,
    )
    assert steady.step_outputs["plan"]["action"] == "noop"
    assert steady.created == []
    assert steady.updated == []
    assert steady.comments == []

    # force_check while a transition comment is still pending refreshes the issue AND posts the
    # missing comment once, preserving the transition marker so a follow-up run stays noop.
    force_recovered = _run_health_46_workflow(
        tmp_path / "run_force_recover",
        raw_secret=expired_secret,
        open_issues=failed.open_issues,
        force_check=True,
    )
    assert force_recovered.step_outputs["plan"]["action"] == "update"
    assert force_recovered.step_outputs["plan"]["reason"] == "force-check-and-retry-comment"
    assert len(force_recovered.updated) == 1
    assert len(force_recovered.comments) == 1
    after_force = _run_health_46_workflow(
        tmp_path / "run_after_force",
        raw_secret=expired_secret,
        open_issues=force_recovered.open_issues,
    )
    assert after_force.step_outputs["plan"]["action"] == "noop"
    assert after_force.comments == []

    # If the comment persisted server-side before an error/timeout, the next run sees the stable
    # transition ID in existing comments and posts no duplicate.
    persisted_fail = _run_health_46_workflow(
        tmp_path / "run_persisted_fail",
        raw_secret=expired_secret,
        open_issues=initial_issues,
        fail_on_comment=True,
        persist_comment_before_failure=True,
    )
    assert persisted_fail.error is not None
    assert len(persisted_fail.open_issues[0]["comments"]) == 1
    deduped = _run_health_46_workflow(
        tmp_path / "run_deduped",
        raw_secret=expired_secret,
        open_issues=persisted_fail.open_issues,
    )
    assert deduped.step_outputs["plan"]["action"] == "noop"
    assert deduped.updated == []
    assert deduped.comments == []


def test_script_inspect_codex_auth_json_direct_without_actions() -> None:
    """Direct in-process coverage of codex_auth_alert token inspection branches."""
    now = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
    naive_now = datetime(2026, 12, 23, 12, 0)

    assert codex_auth_alert.inspect_codex_auth_json(None, now=now).status == "missing"
    assert codex_auth_alert.inspect_codex_auth_json("   ", now=now).status == "missing"

    malformed = codex_auth_alert.inspect_codex_auth_json("{secret-leak-check", now=now)
    assert malformed.status == "error"
    assert "secret-leak-check" not in malformed.detail

    for raw_invalid in (
        "[]",
        "{}",
        json.dumps({"tokens": []}),
        json.dumps({"tokens": {"access_token": "   "}}),
        json.dumps({"tokens": {"access_token": 123}}),
        json.dumps({"tokens": {"access_token": "a.b"}}),
    ):
        assert codex_auth_alert.inspect_codex_auth_json(raw_invalid, now=now).status == "invalid"

    header = base64.urlsafe_b64encode(b'{"alg":"RS256"}').decode("ascii").rstrip("=")
    no_exp_payload = base64.urlsafe_b64encode(b'{"sub":"u"}').decode("ascii").rstrip("=")
    bool_exp_payload = base64.urlsafe_b64encode(b'{"exp":true}').decode("ascii").rstrip("=")
    bad_utf8_payload = base64.urlsafe_b64encode(b"\xff\xfe").decode("ascii").rstrip("=")
    for payload in (no_exp_payload, bool_exp_payload, bad_utf8_payload):
        token = f"{header}.{payload}.sig"
        raw = json.dumps({"tokens": {"access_token": token}})
        assert codex_auth_alert.inspect_codex_auth_json(raw, now=now).status == "error"

    ok_result = codex_auth_alert.inspect_codex_auth_json(
        _make_codex_auth_json(exp_offset=timedelta(days=6), now=now), now=naive_now
    )
    assert ok_result.status == "ok"
    assert ok_result.days_left == 6

    expiring_result = codex_auth_alert.inspect_codex_auth_json(
        _make_codex_auth_json(exp_offset=timedelta(days=3), now=now), now=now
    )
    assert expiring_result.status == "expiring"

    soon_result = codex_auth_alert.inspect_codex_auth_json(
        _make_codex_auth_json(exp_offset=timedelta(hours=10), now=now), now=now
    )
    assert soon_result.status == "expiring-soon"

    expired_result = codex_auth_alert.inspect_codex_auth_json(
        _make_codex_auth_json(exp_offset=timedelta(seconds=0), now=now), now=now
    )
    assert expired_result.status == "expired"


def test_script_plan_alert_action_and_rendering_direct_without_actions() -> None:
    """Direct in-process unit tests for title, body, comment, and transition planning."""
    assert codex_auth_alert.detect_existing_status("🚨 CODEX_AUTH_JSON is missing") == "missing"
    assert codex_auth_alert.detect_existing_status("🚨 CODEX_AUTH_JSON is invalid") == "invalid"
    assert codex_auth_alert.detect_existing_status("🚨 CODEX_AUTH_JSON check error") == "error"
    assert codex_auth_alert.detect_existing_status("Unrelated title") is None
    assert not codex_auth_alert.is_genuine_codex_auth_alert(
        "Rotation policy: schedule CODEX_AUTH_JSON credential rotation"
    )
    assert codex_auth_alert.is_genuine_codex_auth_alert(
        "⚠️ CODEX_AUTH_JSON expires in 12 hours",
        "<!-- codex-auth-status: expiring-soon -->",
    )
    assert (
        codex_auth_alert.detect_existing_status(
            "🚨 CODEX_AUTH_JSON has expired",
            "<!-- codex-auth-status: not-a-status -->",
        )
        == "expired"
    )

    assert codex_auth_alert.parse_transition_id("bad-id") is None
    assert codex_auth_alert.parse_transition_id("abc:1:missing->expired") is None
    assert codex_auth_alert.parse_transition_id("12:1:missing->ok") is None
    assert codex_auth_alert.parse_transition_id("12:1:unknown->expired") == (
        12,
        1,
        None,
        "expired",
    )
    assert (
        codex_auth_alert.detect_transition_seq(
            "<!-- codex-auth-transition: 12:4:missing->expired -->"
        )
        == 4
    )
    assert codex_auth_alert.detect_transition_seq("no markers here") == 0

    ok_res = codex_auth_alert.TokenCheckResult(status="ok", expires_at="2026-12-30 00:00 UTC")
    with pytest.raises(ValueError):
        codex_auth_alert.build_alert_title(ok_res)
    with pytest.raises(ValueError):
        codex_auth_alert.build_alert_body(ok_res, repo="o/r")
    with pytest.raises(ValueError):
        codex_auth_alert.build_transition_comment(ok_res, previous_status="expired")

    soon_res = codex_auth_alert.TokenCheckResult(
        status="expiring-soon",
        expires_at="2026-12-24 12:00 UTC",
        days_left=0,
        hours_left=12,
    )
    soon_comment = codex_auth_alert.build_transition_comment(
        soon_res,
        previous_status=None,
        run_url="https://github.com/o/r/actions/runs/1",
        transition_id="9:1:unknown->expiring-soon",
    )
    assert "Status is now `expiring-soon`." in soon_comment
    assert "12 hours remaining" in soon_comment

    existing_soon = codex_auth_alert.ExistingAlert(
        number=42,
        title="⚠️ CODEX_AUTH_JSON expires in 20 hours",
        body="<!-- codex-auth-status: expiring-soon -->",
    )
    noop_ok = codex_auth_alert.plan_alert_action(ok_res, existing=existing_soon, repo="o/r")
    assert noop_ok.action == "noop"
    assert noop_ok.reason == "non-alert-status"
    assert noop_ok.to_dict()["action"] == "noop"

    # Creating a new alert when none exists.
    created = codex_auth_alert.plan_alert_action(soon_res, existing=None, repo="o/r")
    assert created.action == "create"
    assert created.comment is None

    # Status change with force_check=True still escalates with one transition comment.
    expired_res = codex_auth_alert.TokenCheckResult(
        status="expired", expires_at="2026-12-23 09:00 UTC", days_left=-1, hours_left=-3
    )
    escalated = codex_auth_alert.plan_alert_action(
        expired_res, existing=existing_soon, repo="o/r", force_check=True
    )
    assert escalated.action == "update"
    assert escalated.reason == "status-changed"
    assert escalated.comment is not None
    assert escalated.transition_id == "42:1:expiring-soon->expired"

    # Same status without force_check and already-posted comment -> noop.
    existing_after = codex_auth_alert.ExistingAlert(
        number=42,
        title=escalated.title,
        body=escalated.body,
        comment_transition_ids=codex_auth_alert.extract_transition_ids([escalated.comment]),
    )
    steady = codex_auth_alert.plan_alert_action(expired_res, existing=existing_after, repo="o/r")
    assert steady.action == "noop"
    assert steady.comment is None

    # Same status with force_check=True updates title/body with no duplicate comment.
    forced = codex_auth_alert.plan_alert_action(
        expired_res, existing=existing_after, repo="o/r", force_check=True
    )
    assert forced.action == "update"
    assert forced.reason == "force-check"
    assert forced.comment is None

    # Pending comment recovery when comment wasn't recorded.
    existing_missing_comment = codex_auth_alert.ExistingAlert(
        number=42,
        title=escalated.title,
        body=escalated.body,
        comment_transition_ids=frozenset(),
    )
    retried = codex_auth_alert.plan_alert_action(
        expired_res, existing=existing_missing_comment, repo="o/r"
    )
    assert retried.action == "comment"
    assert retried.reason == "retry-transition-comment"
    assert retried.comment is not None


def test_script_cli_check_and_plan_direct_without_actions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Direct in-process invocation of codex_auth_alert.main for check and plan subcommands."""
    gh_out = tmp_path / "github_output.txt"
    monkeypatch.delenv("CODEX_AUTH_JSON", raising=False)
    assert codex_auth_alert.main(["check", "--github-output", str(gh_out)]) == 0
    assert "status=missing" in gh_out.read_text(encoding="utf-8")
    assert "CODEX_AUTH_JSON secret is not set" in capsys.readouterr().out

    gh_out_invalid = tmp_path / "github_output_invalid.txt"
    monkeypatch.setenv("CODEX_AUTH_JSON", json.dumps({"tokens": {"access_token": "bad"}}))
    assert codex_auth_alert.main(["check", "--github-output", str(gh_out_invalid)]) == 0
    assert "status=invalid" in gh_out_invalid.read_text(encoding="utf-8")
    assert "CODEX_AUTH_JSON invalid:" in capsys.readouterr().out

    gh_out_ok = tmp_path / "github_output_ok.txt"
    monkeypatch.setenv("CODEX_AUTH_JSON", _make_codex_auth_json(exp_offset=timedelta(days=10)))
    assert codex_auth_alert.main(["check", "--github-output", str(gh_out_ok)]) == 0
    assert "status=ok" in gh_out_ok.read_text(encoding="utf-8")
    assert "Token expires:" in capsys.readouterr().out

    # Plan to stdout when no existing issue file exists.
    assert (
        codex_auth_alert.main(
            [
                "plan",
                "--status",
                "missing",
                "--detail",
                "CODEX_AUTH_JSON secret is not set",
                "--existing-issue-file",
                str(tmp_path / "does-not-exist.json"),
                "--force-check",
                "false",
                "--repo",
                "stranske/Workflows",
                "--github-output",
                "",
            ]
        )
        == 0
    )
    stdout_plan = json.loads(capsys.readouterr().out)
    assert stdout_plan["action"] == "create"
    assert stdout_plan["status"] == "missing"

    # Plan to JSON file with an existing issue JSON and invalid/empty payload fallback.
    bad_existing = tmp_path / "bad_existing.json"
    bad_existing.write_text(json.dumps({"title": "no number"}), encoding="utf-8")
    assert codex_auth_alert._load_existing_issue(str(bad_existing)) is None
    assert codex_auth_alert._parse_bool(True) is True
    assert codex_auth_alert._parse_bool(None) is False

    existing_json = tmp_path / "existing.json"
    existing_json.write_text(
        json.dumps(
            {
                "number": 5894,
                "title": "⚠️ CODEX_AUTH_JSON expires in 43 hours",
                "body": "<!-- codex-auth-status: expiring-soon -->",
                "comments": [],
            }
        ),
        encoding="utf-8",
    )
    plan_file = tmp_path / "plan.json"
    plan_out = tmp_path / "plan_output.txt"
    assert (
        codex_auth_alert.main(
            [
                "plan",
                "--status",
                "expired",
                "--expires-at",
                "2026-12-23 09:00 UTC",
                "--days-left",
                "-1",
                "--hours-left",
                "-3",
                "--existing-issue-file",
                str(existing_json),
                "--repo",
                "stranske/Workflows",
                "--run-url",
                "https://github.com/stranske/Workflows/actions/runs/1",
                "--output-json",
                str(plan_file),
                "--github-output",
                str(plan_out),
            ]
        )
        == 0
    )
    written_plan = json.loads(plan_file.read_text(encoding="utf-8"))
    assert written_plan["action"] == "update"
    assert written_plan["comment"] is not None
    assert "action=update" in plan_out.read_text(encoding="utf-8")
