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
        if (payload.failOnComment) {
          if (payload.persistCommentBeforeFailure) {
            comments.push({ ...params });
            if (target) {
              target.comments.push({ body: params.body });
            }
          }
          const err = new Error('Simulated createComment failure');
          err.status = 422;
          throw err;
        }
        comments.push({ ...params });
        if (target) {
          target.comments.push({ body: params.body });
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
    """Health 46 checks out scripts/codex_auth_alert.py and closes every alert status on recovery."""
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

    # Recovery step closes open alerts for both 'ok' and 'expiring' (usable replacement tokens),
    # and never for alert statuses.
    resolve_if = resolve_step.get("if")
    assert _eval_if_expr(resolve_if, {"steps": {"check": {"outputs": {"status": "ok"}}}}) is True
    assert (
        _eval_if_expr(resolve_if, {"steps": {"check": {"outputs": {"status": "expiring"}}}}) is True
    )
    for alert_status in codex_auth_alert.ALERT_STATUSES:
        assert (
            _eval_if_expr(resolve_if, {"steps": {"check": {"outputs": {"status": alert_status}}}})
            is False
        )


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
