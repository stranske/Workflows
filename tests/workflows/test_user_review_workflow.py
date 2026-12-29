"""Tests for templates/consumer-repo/.github/workflows/agents-user-review.yml."""

from __future__ import annotations

import copy
import json
import os
import re
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
USER_REVIEW_WORKFLOW = ROOT / "templates/consumer-repo/.github/workflows/agents-user-review.yml"
MAINT_76_WORKFLOW = (
    ROOT / "templates/consumer-repo/.github/workflows/maint-76-claude-code-review.yml"
)
CODERABBIT_CONFIG = ROOT / "templates/consumer-repo/.coderabbit.yaml"

_TOKEN_RE = re.compile(
    r"\s*(?:"
    r"(?P<AND>&&)|"
    r"(?P<OR>\|\|)|"
    r"(?P<EQ>==)|"
    r"(?P<NEQ>!=)|"
    r"(?P<NOT>!)|"
    r"(?P<LPAREN>\()|"
    r"(?P<RPAREN>\))|"
    r"(?P<COMMA>,)|"
    r"(?P<STRING>'(?:''|[^'])*')|"
    r"(?P<IDENT>[A-Za-z_][A-Za-z0-9_.-]*)"
    r")"
)


class _GhaExprEvaluator:
    """Minimal recursive-descent evaluator for GitHub Actions job `if` expressions."""

    def __init__(self, expr: str, context: dict[str, Any]) -> None:
        cleaned = expr.strip()
        if cleaned.startswith("${{") and cleaned.endswith("}}"):
            cleaned = cleaned[3:-2].strip()
        self.tokens: list[tuple[str, str]] = []
        pos = 0
        while pos < len(cleaned):
            match = _TOKEN_RE.match(cleaned, pos)
            if not match:
                raise ValueError(
                    f"Unexpected token at offset {pos} in expression: {cleaned[pos:]!r}"
                )
            kind = match.lastgroup
            assert kind is not None
            self.tokens.append((kind, match.group(kind)))
            pos = match.end()
        self.index = 0
        self.context = context

    def _peek(self) -> tuple[str, str] | None:
        if self.index >= len(self.tokens):
            return None
        return self.tokens[self.index]

    def _consume(self, expected: str | None = None) -> tuple[str, str]:
        tok = self._peek()
        if tok is None:
            raise ValueError(f"Unexpected end of expression (expected {expected})")
        if expected is not None and tok[0] != expected:
            raise ValueError(f"Expected {expected}, got {tok}")
        self.index += 1
        return tok

    def evaluate(self) -> Any:
        value = self._parse_or()
        if self._peek() is not None:
            raise ValueError(f"Unexpected trailing token: {self._peek()}")
        return value

    def _parse_or(self) -> Any:
        left = self._parse_and()
        while (tok := self._peek()) is not None and tok[0] == "OR":
            self._consume("OR")
            right = self._parse_and()
            left = bool(left) or bool(right)
        return left

    def _parse_and(self) -> Any:
        left = self._parse_equality()
        while (tok := self._peek()) is not None and tok[0] == "AND":
            self._consume("AND")
            right = self._parse_equality()
            left = bool(left) and bool(right)
        return left

    def _parse_equality(self) -> Any:
        left = self._parse_unary()
        while (tok := self._peek()) is not None and tok[0] in {"EQ", "NEQ"}:
            op = self._consume()[0]
            right = self._parse_unary()
            left = self._equals(left, right) if op == "EQ" else not self._equals(left, right)
        return left

    @staticmethod
    def _equals(left: Any, right: Any) -> bool:
        if isinstance(left, str) and isinstance(right, str):
            return left.casefold() == right.casefold()
        return bool(left == right)

    def _parse_unary(self) -> Any:
        if (tok := self._peek()) is not None and tok[0] == "NOT":
            self._consume("NOT")
            return not bool(self._parse_unary())
        return self._parse_primary()

    def _parse_primary(self) -> Any:
        tok = self._peek()
        if tok is None:
            raise ValueError("Unexpected end of expression")
        kind, text = tok
        if kind == "LPAREN":
            self._consume("LPAREN")
            value = self._parse_or()
            self._consume("RPAREN")
            return value
        if kind == "STRING":
            self._consume("STRING")
            return text[1:-1].replace("''", "'")
        if kind == "IDENT":
            self._consume("IDENT")
            if (nxt := self._peek()) is not None and nxt[0] == "LPAREN":
                return self._call_function(text)
            lowered = text.lower()
            if lowered == "null":
                return None
            if lowered == "true":
                return True
            if lowered == "false":
                return False
            return self._lookup(text)
        raise ValueError(f"Unexpected token {tok}")

    def _call_function(self, name: str) -> Any:
        self._consume("LPAREN")
        args: list[Any] = []
        if (tok := self._peek()) is not None and tok[0] != "RPAREN":
            args.append(self._parse_or())
            while (nxt := self._peek()) is not None and nxt[0] == "COMMA":
                self._consume("COMMA")
                args.append(self._parse_or())
        self._consume("RPAREN")
        fn = name.lower()
        if fn == "contains":
            if len(args) != 2:
                raise ValueError(f"contains() requires 2 arguments, got {len(args)}")
            haystack, needle = args
            if isinstance(haystack, (list, tuple)):
                return any(self._equals(item, needle) for item in haystack)
            haystack_str = "" if haystack is None else str(haystack)
            needle_str = "" if needle is None else str(needle)
            return needle_str.casefold() in haystack_str.casefold()
        raise ValueError(f"Unsupported GitHub Actions function: {name}")

    def _lookup(self, dotted: str) -> Any:
        current: Any = self.context
        for part in dotted.split("."):
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                return None
        return current


def _eval_gha_if(expr: str, event: dict[str, Any]) -> bool:
    return bool(_GhaExprEvaluator(expr, {"github": {"event": event}}).evaluate())


def _load_workflow(path: Path = USER_REVIEW_WORKFLOW) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _entry_jobs(jobs: dict[str, dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    return [(job_id, job) for job_id, job in jobs.items() if not job.get("needs")]


def test_only_the_cap_notice_starts_a_runner() -> None:
    """Only CodeRabbit's rate-limit comment on a pull request may start a runner."""
    workflow = _load_workflow()
    triggers = workflow.get("on") or workflow.get(True) or {}
    assert triggers == {"issue_comment": {"types": ["created", "edited"]}}

    jobs = workflow["jobs"]
    roots = _entry_jobs(jobs)
    assert len(roots) == 1, f"Expected exactly one entry job, found {[j for j, _ in roots]}"
    _, entry_job = roots[0]
    condition = entry_job.get("if")
    assert isinstance(condition, str) and condition.strip(), "Entry job must define an if condition"

    cap_body = (
        "<!-- This is an auto-generated comment: rate limited by coderabbit.ai -->\n"
        "> ## Review limit reached"
    )
    ordinary_body = (
        "<!-- This is an auto-generated comment: summarize by coderabbit.ai -->\n"
        "Summary of changes"
    )

    cap_notice_pr = {
        "issue": {"number": 42, "pull_request": {"url": "https://api.github.com/pulls/42"}},
        "comment": {"user": {"login": "coderabbitai[bot]"}, "body": cap_body},
    }
    ordinary_coderabbit_pr = {
        "issue": {"number": 42, "pull_request": {"url": "https://api.github.com/pulls/42"}},
        "comment": {"user": {"login": "coderabbitai[bot]"}, "body": ordinary_body},
    }
    human_cap_notice_pr = {
        "issue": {"number": 42, "pull_request": {"url": "https://api.github.com/pulls/42"}},
        "comment": {"user": {"login": "octocat"}, "body": cap_body},
    }
    cap_notice_issue = {
        "issue": {"number": 42},
        "comment": {"user": {"login": "coderabbitai[bot]"}, "body": cap_body},
    }

    assert _eval_gha_if(condition, cap_notice_pr) is True
    assert _eval_gha_if(condition, ordinary_coderabbit_pr) is False
    assert _eval_gha_if(condition, human_cap_notice_pr) is False
    assert _eval_gha_if(condition, cap_notice_issue) is False


def test_review_job_cannot_write() -> None:
    """The job running claude-code-action has contents: read only and no write token."""
    workflow = _load_workflow()
    maint76 = _load_workflow(MAINT_76_WORKFLOW)

    maint76_pin = next(
        step["uses"]
        for job in maint76["jobs"].values()
        for step in job.get("steps") or []
        if isinstance(step, dict)
        and str(step.get("uses", "")).startswith("anthropics/claude-code-action@")
    )

    workflow_perms = workflow.get("permissions") or {}
    assert all(level != "write" for level in workflow_perms.values()), workflow_perms

    model_jobs = [
        (job_id, job)
        for job_id, job in workflow["jobs"].items()
        if any(
            isinstance(step, dict)
            and str(step.get("uses", "")).startswith("anthropics/claude-code-action@")
            for step in job.get("steps") or []
        )
    ]
    assert len(model_jobs) == 1, f"Expected one model job, found {[j for j, _ in model_jobs]}"
    _, review_job = model_jobs[0]

    assert review_job.get("permissions") == {"contents": "read"}

    steps = review_job.get("steps") or []
    checkout_steps = [
        step for step in steps if str(step.get("uses", "")).startswith("actions/checkout@")
    ]
    assert len(checkout_steps) == 2
    head_checkout = next(
        step
        for step in checkout_steps
        if step.get("name") == "Checkout PR head without credentials"
    )
    checkout_with = head_checkout.get("with", {})
    assert checkout_with.get("ref") == "${{ needs.prepare.outputs.head_sha }}"
    assert checkout_with.get("persist-credentials") is False
    assert checkout_with.get("submodules") is False
    table_checkout = next(
        step for step in checkout_steps if step.get("name") == "Checkout shared model table"
    )
    assert table_checkout.get("id") == "model_table_checkout"
    assert table_checkout.get("continue-on-error") is True
    table_with = table_checkout.get("with", {})
    assert table_with.get("repository") == "stranske/Workflows"
    assert table_with.get("path") == ".workflows-lib"
    assert table_with.get("persist-credentials") is False

    # Inline helper steps must run outside the untrusted PR checkout.
    for step in steps:
        if isinstance(step, dict) and "run" in step:
            assert step.get("working-directory") == "${{ runner.temp }}"

    claude_step = next(
        step
        for step in steps
        if str(step.get("uses", "")).startswith("anthropics/claude-code-action@")
    )
    assert claude_step["uses"] == maint76_pin

    # Must not mint a GitHub App token or reference any write PAT/App secrets.
    serialized_job = yaml.safe_dump(review_job)
    assert "create-github-app-token" not in serialized_job
    for forbidden_secret in (
        "SERVICE_BOT_PAT",
        "OWNER_PR_PAT",
        "ACTIONS_BOT_PAT",
        "AGENTS_AUTOMATION_PAT",
        "WORKFLOWS_APP_PRIVATE_KEY",
        "KEEPALIVE_APP_PRIVATE_KEY",
        "GH_APP_PRIVATE_KEY",
        "APP_1_PRIVATE_KEY",
        "APP_2_PRIVATE_KEY",
    ):
        assert forbidden_secret not in serialized_job, f"Forbidden write token: {forbidden_secret}"

    # Verify claude_args restricts the model to read-only tools and blocks PR code/hooks/MCP execution.
    claude_with = claude_step.get("with", {})
    assert claude_with.get("github_token") == "${{ github.token }}"
    assert claude_with.get("allowed_bots") == "coderabbitai[bot]"
    claude_settings = json.loads(str(claude_with.get("settings", "{}")))
    assert claude_settings.get("disableAllHooks") is True
    assert claude_settings.get("enableAllProjectMcpServers") is False

    assert claude_with.get("claude_args") == "${{ steps.claude_args.outputs.args }}"
    assemble_step = next(
        step for step in steps if isinstance(step, dict) and step.get("id") == "claude_args"
    )
    assemble_run = str(assemble_step["run"])
    assert '"--tools" "Read,Grep,Glob"' in assemble_run
    claude_args = assemble_run
    assert '"--allowedTools" "Read,Grep,Glob"' in claude_args
    assert "--setting-sources user" in claude_args
    assert """--mcp-config '{"mcpServers":{}}'""" in claude_args
    assert "--strict-mcp-config" in claude_args
    assert "--add-dir '${{ runner.temp }}/user-review-context'" in claude_args
    assert "--disallowedTools" in claude_args
    disallowed_match = re.search(
        r'"--disallowedTools"\s+"([^"]+)"',
        claude_args,
    )
    assert disallowed_match is not None
    disallowed_tools = set(disallowed_match.group(1).split(","))
    for blocked_tool in (
        "Bash",
        "Edit",
        "Write",
        "MultiEdit",
        "NotebookEdit",
        "WebFetch",
        "WebSearch",
        "Agent",
        "Task",
        "Skill",
    ):
        assert blocked_tool in disallowed_tools, f"Missing disallowed tool: {blocked_tool}"

    # Fork PRs are blocked in `prepare` before `review` runs, so `review` skips the
    # action's redundant pulls.get lookup and remains strictly `contents: read` on private repos.
    assert review_job.get("needs") == ["prepare"]
    assert "needs.prepare.outputs.should_run == 'true'" in str(review_job.get("if", ""))
    assert str(claude_with.get("allow_fork_prs", "")).lower() == "true"


def test_prepare_job_enforces_coderabbit_sync_labels_and_switch() -> None:
    """Prepare job honors USER_REVIEW_ENABLED and every sync label and ignored bot from .coderabbit.yaml."""
    coderabbit = yaml.safe_load(CODERABBIT_CONFIG.read_text(encoding="utf-8"))
    expected_sync_labels = {
        label.lstrip("!").lower()
        for label in coderabbit["reviews"]["auto_review"]["labels"]
        if isinstance(label, str) and label.startswith("!")
    }
    assert expected_sync_labels

    expected_ignored_bots = {
        user.lower()
        for user in coderabbit["reviews"]["auto_review"]["ignore_usernames"]
        if isinstance(user, str) and user.strip()
    }
    assert expected_ignored_bots

    workflow_text = USER_REVIEW_WORKFLOW.read_text(encoding="utf-8")
    assert "USER_REVIEW_ENABLED" in workflow_text
    for sync_label in sorted(expected_sync_labels):
        assert f"'{sync_label}'" in workflow_text, f"Missing sync label guard: {sync_label}"
    for bot_login in sorted(expected_ignored_bots):
        assert f"'{bot_login}'" in workflow_text, f"Missing ignored bot guard: {bot_login}"


def test_prepare_job_binds_collected_diff_to_selected_head() -> None:
    """Prepare job aborts upload/review if PR head or base moves during context collection."""
    workflow = _load_workflow()
    prepare_job = workflow["jobs"]["prepare"]
    outputs = prepare_job.get("outputs") or {}
    assert "steps.collect.outputs.ready == 'true'" in str(outputs.get("should_run", ""))

    steps_by_id = {
        step.get("id"): step
        for step in prepare_job.get("steps") or []
        if isinstance(step, dict) and step.get("id")
    }
    collect_script = str(steps_by_id["collect"]["with"]["script"])
    assert "head_changed" in collect_script
    assert "afterHeadSha !== headSha" in collect_script
    assert "afterBaseSha !== baseSha" in collect_script

    upload_step = next(
        step
        for step in prepare_job.get("steps") or []
        if str(step.get("uses", "")).startswith("actions/upload-artifact@")
    )
    assert "steps.collect.outputs.ready == 'true'" in str(upload_step.get("if", ""))


def test_prepare_job_bounds_json_encoded_prompt_below_arg_limit() -> None:
    """Prompt assembly bounds JSON-encoded bytes so ALL_INPUTS cannot hit Linux E2BIG."""
    workflow = _load_workflow()
    prepare_job = workflow["jobs"]["prepare"]
    collect_step = next(
        step
        for step in prepare_job.get("steps") or []
        if isinstance(step, dict) and step.get("id") == "collect"
    )
    collect_script = str(collect_step["with"]["script"])
    assert "maxJsonPromptBytes = 64000" in collect_script
    assert "sliceJsonUtf8" in collect_script

    match = re.search(
        r"(const jsonByteLength = [\s\S]*?;\s*\n\s*const sliceJsonUtf8 = [\s\S]*?\n\s*\};)",
        collect_script,
    )
    assert match is not None, "Expected jsonByteLength and sliceJsonUtf8 helpers in collect script"
    helper_js = match.group(1)

    probe = f"""
{helper_js}
const adversarial = "\\x01\\n\\"\\\\😀".repeat(40000);
const sliced = sliceJsonUtf8(adversarial, 48000);
const encodedBytes = Buffer.byteLength(JSON.stringify(sliced), "utf8");
if (encodedBytes > 48000) {{
  throw new Error("Exceeded JSON byte budget: " + encodedBytes);
}}
// Must not split a UTF-16 surrogate pair at the end of the slice.
const lastCode = sliced.charCodeAt(sliced.length - 1);
if (lastCode >= 0xd800 && lastCode <= 0xdbff) {{
  throw new Error("Left dangling high surrogate");
}}
console.log(JSON.stringify({{ encodedBytes, length: sliced.length }}));
"""
    completed = subprocess.run(
        ["node", "-e", probe],
        check=True,
        capture_output=True,
        text=True,
    )
    result = json.loads(completed.stdout.strip())
    assert 0 < result["encodedBytes"] <= 48000
    assert result["length"] > 0


def test_prepare_job_ignores_review_markers_from_other_accounts() -> None:
    """Run the eligibility script: a typed marker must not stop the review (#6395)."""
    steps = _load_workflow()["jobs"]["prepare"]["steps"]
    script = next(step for step in steps if step.get("id") == "eligibility")["with"]["script"]
    harness = """
const [source, login] = JSON.parse(process.argv[1]);
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
const sha = 'a'.repeat(40);
const body = `<!-- user-review:v1 -->\\n<!-- user-review-head:${sha} -->`;
const pr = { state: 'open', draft: false, user: { login: 'author' }, labels: [],
  head: { sha, repo: { full_name: 'o/r' } } };
const listComments = Symbol('comments');
const github = { rest: { pulls: { get: async () => ({ data: pr }) }, issues: { listComments } },
  paginate: async (method) => (method === listComments ? [{ body, user: { login } }] : []) };
const outputs = {};
const core = { info() {}, setOutput: (key, value) => { outputs[key] = value; } };
const context = { repo: { owner: 'o', repo: 'r' }, payload: { issue: { number: 1 } } };
const load = () => ({ ensureRateLimitWrapped: async () => github });
new AsyncFunction('github', 'core', 'context', 'require', source)(github, core, context, load)
  .then(() => console.log(outputs.reason));
"""

    def reason(login: str) -> str:
        completed = subprocess.run(
            ["node", "-e", harness, json.dumps([script, login])],
            capture_output=True,
            text=True,
            check=True,
            env={"PATH": os.environ["PATH"], "HAS_CLAUDE_TOKEN": "true"},
        )
        return completed.stdout.strip()

    assert reason("someone-else") == "eligible"
    assert reason("github-actions[bot]") == "already_reviewed"


def _review_job_steps() -> dict[str, dict[str, Any]]:
    review_job = _load_workflow()["jobs"]["review"]
    return {
        step["id"]: step
        for step in review_job.get("steps") or []
        if isinstance(step, dict) and step.get("id")
    }


def _run_assemble_claude_args_script(
    *,
    model: str = "",
    effort: str = "",
    fallback: str = "",
) -> list[str]:
    script = str(_review_job_steps()["claude_args"]["run"])
    with tempfile.NamedTemporaryFile("w+", encoding="utf-8") as handle:
        github_output = handle.name
        env = {
            **os.environ,
            "MODEL": model,
            "MODEL_EFFORT": effort,
            "MODEL_FALLBACK": fallback,
            "GITHUB_OUTPUT": github_output,
        }
        subprocess.run(["bash", "-c", script], check=True, env=env)
        handle.seek(0)
        output_text = handle.read()
    match = re.search(r"^args<<([^\n]+)\n(.*)\n\1\n?$", output_text, re.MULTILINE | re.DOTALL)
    assert match is not None, output_text
    serialized = match.group(2).strip()
    assert serialized, output_text
    return shlex.split(serialized)


def _claude_action_step() -> dict[str, Any]:
    return next(
        step
        for step in _load_workflow()["jobs"]["review"]["steps"]
        if isinstance(step, dict)
        and str(step.get("uses", "")).startswith("anthropics/claude-code-action@")
    )


def test_review_model_comes_from_the_model_table() -> None:
    """User review passes table full tier, high effort, and fallback through claude_args."""
    from scripts import agent_model_table as amt

    steps = _review_job_steps()
    resolve_run = str(steps["model_table"]["run"])
    model_table_env = steps["model_table"].get("env") or {}
    assert model_table_env.get("WORKSPACE_DIR") == "${{ github.workspace }}"
    assert model_table_env["CHECKOUT_OUTCOME"] == "${{ steps.model_table_checkout.outcome }}"
    assert "$WORKSPACE_DIR/.workflows-lib/scripts/agent_model_table.py" in resolve_run
    assert (
        'CHECKOUT_OUTCOME" = "success"' in resolve_run
        or '[ "$CHECKOUT_OUTCOME" = "success" ]' in resolve_run
    )
    assert "python3 -I" in resolve_run
    assert "--agent claude --surface hosted --work-kind implement" in resolve_run

    load_prompt_run = str(steps["load-prompt"]["run"])
    assert ".workflows-lib" in load_prompt_run
    assert "rm -rf" in load_prompt_run

    table = amt.load_table()
    expected = amt.resolve(table, "claude", "hosted", work_kind="implement")
    assert expected["tier"] == "full"
    assert expected["reasoning_effort"] == "high"

    assert _claude_action_step()["with"]["claude_args"] == "${{ steps.claude_args.outputs.args }}"

    args = _run_assemble_claude_args_script(
        model=expected["model"],
        effort=expected["reasoning_effort"],
        fallback=expected["fallback_model"],
    )
    model_index = args.index("--model")
    assert args[model_index + 1] == expected["model"]
    effort_index = args.index("--effort")
    assert args[effort_index + 1] == "high"
    if expected["fallback_model"]:
        fallback_index = args.index("--fallback-model")
        assert args[fallback_index + 1] == expected["fallback_model"]

    table2 = copy.deepcopy(table)
    table2["work_kinds"]["implement"]["effort"] = "medium"
    expected2 = amt.resolve(table2, "claude", "hosted", work_kind="implement")
    args2 = _run_assemble_claude_args_script(
        model=expected2["model"],
        effort=expected2["reasoning_effort"],
        fallback=expected2["fallback_model"],
    )
    assert args2[args2.index("--effort") + 1] == "medium"

    table3 = copy.deepcopy(table)
    table3["providers"]["claude"]["models"]["full"] = "claude-opus-test-only"
    expected3 = amt.resolve(table3, "claude", "hosted", work_kind="implement")
    args3 = _run_assemble_claude_args_script(
        model=expected3["model"],
        effort=expected3["reasoning_effort"],
        fallback=expected3["fallback_model"],
    )
    assert args3[args3.index("--model") + 1] == "claude-opus-test-only"

    assemble_run = str(steps["claude_args"]["run"])
    assert "shlex.join" in assemble_run
    mcp_index = args.index("--mcp-config")
    assert args[mcp_index + 1] == '{"mcpServers":{}}'
    schema_index = args.index("--json-schema")
    assert '"type":"object"' in args[schema_index + 1]


def test_unreadable_table_still_reviews() -> None:
    """Missing model table drops pin args but keeps the read-only review."""
    steps = _review_job_steps()
    resolve_run = str(steps["model_table"]["run"])
    assert "GITHUB_STEP_SUMMARY" in resolve_run
    assert "without \\`--model\\`, \\`--effort\\`, or \\`--fallback-model\\`" in resolve_run

    assemble_run = str(steps["claude_args"]["run"])
    assert '[ -n "${MODEL:-}" ]' in assemble_run
    assert '[ -n "${MODEL_EFFORT:-}" ]' in assemble_run
    assert '[ -n "${MODEL_FALLBACK:-}" ]' in assemble_run

    args = _run_assemble_claude_args_script()
    assert "--model" not in args
    assert "--effort" not in args
    assert "--fallback-model" not in args
    tools_index = args.index("--tools")
    assert args[tools_index + 1] == "Read,Grep,Glob"

    claude_step = _claude_action_step()
    assert claude_step.get("if") is None
    assert str(claude_step["with"].get("claude_args", "")).startswith(
        "${{ steps.claude_args.outputs.args"
    )
