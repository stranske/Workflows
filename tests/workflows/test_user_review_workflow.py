"""Tests for templates/consumer-repo/.github/workflows/agents-user-review.yml."""

from __future__ import annotations

import copy
import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any

import yaml
from scripts import agent_model_table as amt

ROOT = Path(__file__).resolve().parents[2]
USER_REVIEW_WORKFLOW = ROOT / "templates/consumer-repo/.github/workflows/agents-user-review.yml"
MAINT_76_WORKFLOW = (
    ROOT / "templates/consumer-repo/.github/workflows/maint-76-claude-code-review.yml"
)
CODERABBIT_CONFIG = ROOT / "templates/consumer-repo/.coderabbit.yaml"
MODEL_TABLE_RESOLVER = ROOT / "scripts/agent_model_table.py"
MODEL_TABLE_JSON = ROOT / ".github/agents/model-table.json"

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


def _review_job_steps() -> dict[str, dict[str, Any]]:
    steps = _load_workflow()["jobs"]["review"]["steps"]
    return {str(step["id"]): step for step in steps if isinstance(step, dict) and step.get("id")}


def _parse_github_output(text: str) -> dict[str, str]:
    """Parse GitHub Actions $GITHUB_OUTPUT key=value and key<<DELIM blocks."""
    outputs: dict[str, str] = {}
    lines = text.splitlines()
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        if not line:
            idx += 1
            continue
        if "<<" in line and ("=" not in line or line.index("<<") < line.index("=")):
            key, delim = line.split("<<", 1)
            idx += 1
            value_lines: list[str] = []
            while idx < len(lines) and lines[idx] != delim:
                value_lines.append(lines[idx])
                idx += 1
            if idx >= len(lines):
                raise ValueError(f"Unterminated GITHUB_OUTPUT block for {key!r}")
            outputs[key] = "\n".join(value_lines)
            idx += 1
            continue
        if "=" not in line:
            raise ValueError(f"Unexpected GITHUB_OUTPUT line: {line!r}")
        key, value = line.split("=", 1)
        outputs[key] = value
        idx += 1
    return outputs


def _run_model_table_step(
    tmp_path: Path,
    *,
    checkout_outcome: str = "success",
    table_content: str | None = None,
    include_resolver: bool = True,
) -> tuple[dict[str, str], str, subprocess.CompletedProcess[str]]:
    """Execute the workflow's model_table bash step against a temp .workflows-lib fixture."""
    model_table_step = _review_job_steps()["model_table"]
    workspace = tmp_path / "workspace"
    runner_temp = tmp_path / "runner_temp"
    workspace.mkdir(parents=True, exist_ok=True)
    runner_temp.mkdir(parents=True, exist_ok=True)

    workflows_lib = workspace / ".workflows-lib"
    if include_resolver:
        resolver_dst = workflows_lib / "scripts" / "agent_model_table.py"
        resolver_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(MODEL_TABLE_RESOLVER, resolver_dst)
    if table_content is not None:
        table_dst = workflows_lib / ".github" / "agents" / "model-table.json"
        table_dst.parent.mkdir(parents=True, exist_ok=True)
        table_dst.write_text(table_content, encoding="utf-8")

    github_output = runner_temp / "model_table.output"
    github_summary = runner_temp / "step_summary.md"
    github_output.write_text("", encoding="utf-8")
    github_summary.write_text("", encoding="utf-8")

    completed = subprocess.run(
        ["bash", "-c", str(model_table_step["run"])],
        cwd=runner_temp,
        capture_output=True,
        text=True,
        env={
            "PATH": os.environ["PATH"],
            "CHECKOUT_OUTCOME": checkout_outcome,
            "WORKSPACE_DIR": str(workspace),
            "RUNNER_TEMP": str(runner_temp),
            "GITHUB_OUTPUT": str(github_output),
            "GITHUB_STEP_SUMMARY": str(github_summary),
        },
        check=False,
    )
    outputs = _parse_github_output(github_output.read_text(encoding="utf-8"))
    summary = github_summary.read_text(encoding="utf-8")
    return outputs, summary, completed


def _run_claude_args_step(
    tmp_path: Path, model_outputs: dict[str, str]
) -> tuple[str, list[str], Path]:
    """Execute the workflow's claude_args bash step fed with model_table GITHUB_OUTPUT."""
    claude_args_step = _review_job_steps()["claude_args"]
    runner_temp = tmp_path / "runner_temp"
    runner_temp.mkdir(parents=True, exist_ok=True)

    github_output = runner_temp / "claude_args.output"
    github_output.write_text("", encoding="utf-8")

    subprocess.run(
        ["bash", "-c", str(claude_args_step["run"])],
        cwd=runner_temp,
        capture_output=True,
        text=True,
        env={
            "PATH": os.environ["PATH"],
            "RUNNER_TEMP_DIR": str(runner_temp),
            "MODEL": model_outputs.get("model", ""),
            "MODEL_EFFORT": model_outputs.get("reasoning_effort", ""),
            "MODEL_FALLBACK": model_outputs.get("fallback_model", ""),
            "GITHUB_OUTPUT": str(github_output),
        },
        check=True,
    )
    outputs = _parse_github_output(github_output.read_text(encoding="utf-8"))
    raw_args = outputs["claude_args"]
    return raw_args, shlex.split(raw_args), runner_temp


def _flag_value(tokens: list[str], flag: str) -> str:
    idx = tokens.index(flag)
    assert idx + 1 < len(tokens), f"Missing value after {flag}"
    return tokens[idx + 1]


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


def test_review_job_cannot_write(tmp_path: Path) -> None:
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

    pr_checkout = next(
        step
        for step in checkout_steps
        if step.get("name") == "Checkout PR head without credentials"
    )
    pr_checkout_with = pr_checkout.get("with", {})
    assert pr_checkout_with.get("ref") == "${{ needs.prepare.outputs.head_sha }}"
    assert pr_checkout_with.get("persist-credentials") is False
    assert pr_checkout_with.get("submodules") is False

    table_checkout = next(
        step for step in checkout_steps if step.get("name") == "Checkout shared model table"
    )
    assert table_checkout.get("id") == "model_table_checkout"
    assert table_checkout.get("continue-on-error") is True
    table_with = table_checkout.get("with", {})
    assert table_with.get("repository") == "stranske/Workflows"
    assert table_with.get("ref") == "main"
    assert table_with.get("path") == ".workflows-lib"
    assert table_with.get("persist-credentials") is False
    assert table_with.get("submodules") is False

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
    assert claude_with.get("claude_args") == "${{ steps.claude_args.outputs.claude_args }}"

    _, tokens, runner_temp = _run_claude_args_step(tmp_path, {})
    assert "--" not in tokens
    assert _flag_value(tokens, "--tools") == "Read,Grep,Glob"
    assert _flag_value(tokens, "--allowedTools") == "Read,Grep,Glob"
    assert _flag_value(tokens, "--setting-sources") == "user"
    assert json.loads(_flag_value(tokens, "--mcp-config")) == {"mcpServers": {}}
    assert "--strict-mcp-config" in tokens
    assert _flag_value(tokens, "--add-dir") == f"{runner_temp}/user-review-context"
    schema = json.loads(_flag_value(tokens, "--json-schema"))
    assert schema["type"] == "object"
    assert "points" in schema["properties"]
    disallowed_tools = set(_flag_value(tokens, "--disallowedTools").split(","))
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


def test_review_model_comes_from_the_model_table(tmp_path: Path) -> None:
    """Resolve model_table -> claude_args end-to-end with real and modified tables."""
    workflow = _load_workflow()
    review_steps_list = workflow["jobs"]["review"]["steps"]
    steps = _review_job_steps()

    # PR-supplied .workflows-lib must be stripped after PR checkout and before shared checkout.
    pr_checkout_idx = next(
        idx
        for idx, step in enumerate(review_steps_list)
        if step.get("name") == "Checkout PR head without credentials"
    )
    strip_idx = next(
        idx for idx, step in enumerate(review_steps_list) if step.get("id") == "strip-workflows-lib"
    )
    table_checkout_idx = next(
        idx
        for idx, step in enumerate(review_steps_list)
        if step.get("id") == "model_table_checkout"
    )
    assert pr_checkout_idx < strip_idx < table_checkout_idx
    workspace = tmp_path / "pr checkout"
    pr_library = workspace / ".workflows-lib"
    pr_library.mkdir(parents=True)
    (pr_library / "untrusted.txt").touch()
    tracked_file = workspace / "README.md"
    tracked_file.touch()
    runner_temp = tmp_path / "runner_temp"
    runner_temp.mkdir()
    strip_step = steps["strip-workflows-lib"]
    assert strip_step.get("working-directory") == "${{ runner.temp }}"
    assert strip_step["env"]["WORKSPACE_DIR"] == "${{ github.workspace }}"
    subprocess.run(
        ["bash", "-c", str(strip_step["run"])],
        cwd=runner_temp,
        env={**os.environ, "WORKSPACE_DIR": str(workspace)},
        check=True,
    )
    assert not pr_library.exists()
    assert tracked_file.is_file()

    # Resolver runs isolated from runner.temp against WORKSPACE_DIR and CHECKOUT_OUTCOME.
    model_table_step = steps["model_table"]
    assert model_table_step.get("working-directory") == "${{ runner.temp }}"
    model_table_env = model_table_step.get("env") or {}
    assert model_table_env.get("WORKSPACE_DIR") == "${{ github.workspace }}"
    assert model_table_env.get("CHECKOUT_OUTCOME") == "${{ steps.model_table_checkout.outcome }}"
    resolve_run = str(model_table_step["run"])
    assert "python3 -I" in resolve_run
    assert "--agent claude --surface hosted --work-kind implement" in resolve_run

    # claude_args wires outputs from model_table and passes serialized args to claude-code-action.
    claude_args_step = steps["claude_args"]
    assert claude_args_step.get("working-directory") == "${{ runner.temp }}"
    claude_args_env = claude_args_step.get("env") or {}
    assert claude_args_env.get("MODEL") == "${{ steps.model_table.outputs.model }}"
    assert (
        claude_args_env.get("MODEL_EFFORT") == "${{ steps.model_table.outputs.reasoning_effort }}"
    )
    assert (
        claude_args_env.get("MODEL_FALLBACK") == "${{ steps.model_table.outputs.fallback_model }}"
    )
    assert steps["claude"]["with"]["claude_args"] == "${{ steps.claude_args.outputs.claude_args }}"

    # Save model output persists model.txt and Post review threads passes reviewModel.
    save_step = next(step for step in review_steps_list if step.get("name") == "Save model output")
    assert (save_step.get("env") or {}).get(
        "REVIEW_MODEL"
    ) == "${{ steps.model_table.outputs.model }}"
    assert "model.txt" in str(save_step["run"])

    post_step = next(
        step
        for step in workflow["jobs"]["post-review"]["steps"]
        if step.get("name") == "Post review threads"
    )
    assert (post_step.get("env") or {}).get("MODEL_FILE") == (
        "${{ runner.temp }}/user-review-result/model.txt"
    )
    assert "reviewModel" in str(post_step["with"]["script"])

    # 1. Execute model_table -> claude_args with the real repository model table.
    table = amt.load_table(MODEL_TABLE_JSON)
    expected = amt.resolve(table, "claude", "hosted", work_kind="implement")
    assert expected["tier"] == "full"
    assert expected["reasoning_effort"] == "high"

    outputs, summary, completed = _run_model_table_step(
        tmp_path / "valid",
        checkout_outcome="success",
        table_content=MODEL_TABLE_JSON.read_text(encoding="utf-8"),
    )
    assert completed.returncode == 0, completed.stderr
    assert outputs["model"] == expected["model"]
    assert outputs["reasoning_effort"] == "high"
    assert outputs["fallback_model"] == expected["fallback_model"]
    assert expected["model"] in summary

    raw_args, tokens, _ = _run_claude_args_step(tmp_path / "valid", outputs)
    assert "--" not in tokens, f"Spurious '--' token found in claude_args: {raw_args!r}"
    assert not raw_args.lstrip().startswith("-- ")
    assert _flag_value(tokens, "--model") == expected["model"]
    assert _flag_value(tokens, "--effort") == "high"
    assert _flag_value(tokens, "--fallback-model") == expected["fallback_model"]
    assert json.loads(_flag_value(tokens, "--mcp-config")) == {"mcpServers": {}}
    assert json.loads(_flag_value(tokens, "--json-schema"))["type"] == "object"

    # 2. Execute model_table -> claude_args with a modified model table and confirm both change.
    modified = copy.deepcopy(table)
    modified["providers"]["claude"]["models"]["full"] = "claude-opus-9-9"
    modified["providers"]["claude"]["fallback"] = "claude-sonnet-9-9"
    modified["providers"]["claude"]["effort"]["models"] = [
        "claude-sonnet-9-9",
        "claude-opus-9-9",
    ]
    modified["work_kinds"]["implement"]["effort"] = "max"

    mod_outputs, _, mod_completed = _run_model_table_step(
        tmp_path / "modified",
        checkout_outcome="success",
        table_content=json.dumps(modified),
    )
    assert mod_completed.returncode == 0, mod_completed.stderr
    assert mod_outputs["model"] == "claude-opus-9-9"
    assert mod_outputs["reasoning_effort"] == "max"
    assert mod_outputs["fallback_model"] == "claude-sonnet-9-9"

    mod_raw_args, mod_tokens, _ = _run_claude_args_step(tmp_path / "modified", mod_outputs)
    assert "--" not in mod_tokens, f"Spurious '--' token found in claude_args: {mod_raw_args!r}"
    assert _flag_value(mod_tokens, "--model") == "claude-opus-9-9"
    assert _flag_value(mod_tokens, "--effort") == "max"
    assert _flag_value(mod_tokens, "--fallback-model") == "claude-sonnet-9-9"


def test_unreadable_table_still_reviews(tmp_path: Path) -> None:
    """Missing/malformed table or failed checkout omits model flags, logs summary, and still reviews."""
    steps = _review_job_steps()
    assert steps["model_table_checkout"].get("continue-on-error") is True
    assert "if" not in steps["claude"], "Claude review step must not be skipped on table fallback"

    valid_table_text = MODEL_TABLE_JSON.read_text(encoding="utf-8")
    scenarios = [
        ("missing_table", "success", None, True),
        ("malformed_table", "success", "{not valid json", True),
        ("failed_checkout", "failure", valid_table_text, True),
    ]

    for name, checkout_outcome, table_content, include_resolver in scenarios:
        case_dir = tmp_path / name
        outputs, summary, completed = _run_model_table_step(
            case_dir,
            checkout_outcome=checkout_outcome,
            table_content=table_content,
            include_resolver=include_resolver,
        )
        assert completed.returncode == 0, f"{name}: resolver step must not fail: {completed.stderr}"
        assert outputs.get("model", "") == "", f"{name}: unexpected model output {outputs}"
        assert outputs.get("reasoning_effort", "") == "", f"{name}: unexpected effort output"
        assert outputs.get("fallback_model", "") == "", f"{name}: unexpected fallback output"
        assert "unpinned" in summary.lower(), f"{name}: fallback notice missing from summary"
        assert "--model" in summary and "--effort" in summary and "--fallback-model" in summary

        raw_args, tokens, _ = _run_claude_args_step(case_dir, outputs)
        assert "--" not in tokens, f"{name}: spurious '--' token in claude_args: {raw_args!r}"
        assert "--model" not in tokens, f"{name}: --model must be omitted on fallback"
        assert "--effort" not in tokens, f"{name}: --effort must be omitted on fallback"
        assert "--fallback-model" not in tokens, f"{name}: --fallback-model must be omitted"
        assert _flag_value(tokens, "--tools") == "Read,Grep,Glob"
        assert json.loads(_flag_value(tokens, "--mcp-config")) == {"mcpServers": {}}
        assert json.loads(_flag_value(tokens, "--json-schema"))["type"] == "object"
