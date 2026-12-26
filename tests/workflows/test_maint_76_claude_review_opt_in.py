from __future__ import annotations

import re
from functools import cache
from pathlib import Path
from typing import Any

import pytest
import yaml
from scripts.validate_workflow_yaml import validate_workflow

WORKFLOW = Path("templates/consumer-repo/.github/workflows/maint-76-claude-code-review.yml")
OPT_IN_CONDITION = (
    "github.event_name == 'workflow_dispatch' || "
    "contains(github.event.pull_request.labels.*.name, 'claude-review')"
)

_STATUS_FUNCTIONS = frozenset({"always", "cancelled", "failure", "success"})
_TOKEN_RE = re.compile(
    r"""
    \s*(?:
        (?P<op>\|\||&&|==|!=|!)
        | (?P<punct>[(),])
        | (?P<string>'(?:''|[^'])*')
        | (?P<ident>[A-Za-z_][A-Za-z0-9_-]*(?:\.(?:[A-Za-z_][A-Za-z0-9_-]*|\*))*)
    )
    """,
    re.VERBOSE,
)


def _load_jobs() -> dict[str, dict[str, Any]]:
    document = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    jobs: dict[str, dict[str, Any]] = document["jobs"]
    assert jobs, f"{WORKFLOW} defines no jobs"
    return jobs


def _strip_expression_delimiters(raw: Any) -> str:
    if isinstance(raw, bool):
        return "true" if raw else "false"
    text = str(raw).strip()
    if text.startswith("${{") and text.endswith("}}"):
        return text[3:-2].strip()
    return text


def _tokenize(expression: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    length = len(expression)
    while pos < length:
        if expression[pos].isspace():
            pos += 1
            continue
        match = _TOKEN_RE.match(expression, pos)
        if match is None:
            raise ValueError(f"Unsupported expression token at index {pos}: {expression[pos:]!r}")
        kind = match.lastgroup
        assert kind is not None
        tokens.append((kind, match.group(kind)))
        pos = match.end()
    return tokens


def _normalize_value(value: Any) -> Any:
    if isinstance(value, str):
        return value.casefold()
    return value


def _to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (list, dict)):
        # GitHub Actions expressions treat arrays and objects as truthy even when empty.
        return True
    if value is None or value == "":
        return False
    return bool(value)


class _ExpressionEvaluator:
    """Evaluates the GitHub Actions job `if:` expression subset."""

    def __init__(
        self,
        tokens: list[tuple[str, str]],
        *,
        event_name: str,
        labels: list[str],
        needs_succeeded: bool,
        job_outputs: dict[str, dict[str, str]],
    ) -> None:
        self._tokens = tokens
        self._pos = 0
        self._event_name = event_name
        self._labels = labels
        self._needs_succeeded = needs_succeeded
        self._job_outputs = job_outputs
        self.uses_status_function = False

    def evaluate(self) -> bool:
        result = self._parse_or()
        if self._pos != len(self._tokens):
            raise ValueError(f"Unexpected trailing token: {self._tokens[self._pos]!r}")
        return _to_bool(result)

    def _peek(self) -> tuple[str, str] | None:
        if self._pos >= len(self._tokens):
            return None
        return self._tokens[self._pos]

    def _consume(self) -> tuple[str, str]:
        token = self._tokens[self._pos]
        self._pos += 1
        return token

    def _parse_or(self) -> Any:
        left = self._parse_and()
        while self._peek() == ("op", "||"):
            self._consume()
            right = self._parse_and()
            left = left if _to_bool(left) else right
        return left

    def _parse_and(self) -> Any:
        left = self._parse_comparison()
        while self._peek() == ("op", "&&"):
            self._consume()
            right = self._parse_comparison()
            left = right if _to_bool(left) else left
        return left

    def _parse_comparison(self) -> Any:
        left = self._parse_not()
        token = self._peek()
        if token in {("op", "=="), ("op", "!=")}:
            _, operator = self._consume()
            right = self._parse_not()
            # Actions coerces mixed types and compares arrays by identity.
            if type(left) is not type(right) or not isinstance(left, (str, bool)):
                raise ValueError("Only same-type string and boolean comparisons are supported")
            equal = _normalize_value(left) == _normalize_value(right)
            return equal if operator == "==" else not equal
        return left

    def _parse_not(self) -> Any:
        if self._peek() == ("op", "!"):
            self._consume()
            return not _to_bool(self._parse_not())
        return self._parse_primary()

    def _parse_primary(self) -> Any:
        token = self._peek()
        if token is None:
            raise ValueError("Unexpected end of expression")

        kind, value = self._consume()
        if kind == "punct" and value == "(":
            inner = self._parse_or()
            if self._peek() != ("punct", ")"):
                raise ValueError("Missing closing parenthesis")
            self._consume()
            return inner

        if kind == "string":
            return value[1:-1].replace("''", "'")

        if kind == "ident":
            if self._peek() == ("punct", "("):
                return self._parse_call(value)
            lowered = value.casefold()
            if lowered == "true":
                return True
            if lowered == "false":
                return False
            return self._resolve_path(value)

        raise ValueError(f"Unexpected token: {(kind, value)!r}")

    def _parse_call(self, name: str) -> Any:
        self._consume()  # '('
        args: list[Any] = []
        if self._peek() != ("punct", ")"):
            args.append(self._parse_or())
            while self._peek() == ("punct", ","):
                self._consume()
                args.append(self._parse_or())
        if self._peek() != ("punct", ")"):
            raise ValueError(f"Missing closing parenthesis in call to {name}")
        self._consume()

        func = name.casefold()
        if func in _STATUS_FUNCTIONS:
            if args:
                raise ValueError(f"Status function {name} expects 0 arguments, got {len(args)}")
            self.uses_status_function = True
            if func == "always":
                return True
            if func == "success":
                return self._needs_succeeded
            return False

        if func == "contains" and len(args) == 2:
            haystack, needle = args
            needle_cf = str(needle).casefold()
            if isinstance(haystack, list):
                return any(str(item).casefold() == needle_cf for item in haystack)
            return needle_cf in str(haystack).casefold()

        raise ValueError(f"Unsupported function call: {name}({len(args)} args)")

    def _resolve_path(self, path: str) -> Any:
        if path == "github.event_name":
            return self._event_name
        if path == "github.event.pull_request.labels.*.name":
            return list(self._labels)
        parts = path.split(".")
        if len(parts) == 4 and parts[0] == "needs" and parts[2] == "outputs":
            job_id, output_name = parts[1], parts[3]
            return self._job_outputs.get(job_id, {}).get(output_name, "")
        raise ValueError(f"Unsupported context path: {path!r}")


def _reachable_jobs(
    jobs: dict[str, dict[str, Any]],
    *,
    event_name: str,
    labels: list[str] | None = None,
    outputs_by_job: dict[str, dict[str, str]] | None = None,
    fail_closed_on_unknown: bool = False,
) -> list[str]:
    pr_labels = list(labels or [])
    configured_outputs = outputs_by_job or {}

    @cache
    def can_start(job_id: str) -> bool:
        job = jobs[job_id]
        needs = job.get("needs") or []
        if isinstance(needs, str):
            needs = [needs]
        needs_succeeded = all(can_start(dependency) for dependency in needs)

        available_outputs = {
            dependency: configured_outputs.get(dependency, {})
            for dependency in needs
            if can_start(dependency)
        }

        if "if" not in job:
            return needs_succeeded

        expression = _strip_expression_delimiters(job["if"])
        if not expression:
            return needs_succeeded

        try:
            tokens = _tokenize(expression)
            evaluator = _ExpressionEvaluator(
                tokens,
                event_name=event_name,
                labels=pr_labels,
                needs_succeeded=needs_succeeded,
                job_outputs=available_outputs,
            )
            result = evaluator.evaluate()
        except ValueError:
            if fail_closed_on_unknown:
                return True
            raise

        if evaluator.uses_status_function:
            return result
        return needs_succeeded and result

    return [job_id for job_id in jobs if can_start(job_id)]


def test_resolve_target_declares_opt_in_job_condition() -> None:
    assert validate_workflow(WORKFLOW), f"{WORKFLOW} failed workflow YAML validation"
    jobs = _load_jobs()
    raw_condition = jobs["resolve-target"].get("if")
    assert raw_condition is not None, "resolve-target must declare a job-level opt-in condition"
    normalized = " ".join(_strip_expression_delimiters(raw_condition).split())
    assert normalized == OPT_IN_CONDITION


@pytest.fixture
def workflow_jobs() -> dict[str, dict[str, Any]]:
    return _load_jobs()


def test_unlabelled_pull_request_starts_no_runner_job(
    workflow_jobs: dict[str, dict[str, Any]],
) -> None:
    for labels in ([], ["bug", "not-claude-review"], ["claude-review-extra"]):
        reachable_jobs = _reachable_jobs(
            workflow_jobs,
            event_name="pull_request",
            labels=labels,
            fail_closed_on_unknown=True,
        )
        assert reachable_jobs == [], (
            f"Jobs reachable on an unlabelled pull request (labels={labels!r}): "
            f"{reachable_jobs}"
        )


def test_unlabelled_regression_rejects_removed_resolve_guard(
    workflow_jobs: dict[str, dict[str, Any]],
) -> None:
    del workflow_jobs["resolve-target"]["if"]
    with pytest.raises(AssertionError, match=r"Jobs reachable .*\['resolve-target'\]"):
        test_unlabelled_pull_request_starts_no_runner_job(workflow_jobs)


def test_reachability_evaluator_flags_status_overrides_and_unknown_conditions() -> None:
    jobs = _load_jobs()

    # Downstream jobs using status-check overrides still run even when resolve-target is skipped.
    for status_if in ("always()", "!failure()", "!cancelled()", "!success()"):
        with_override = {job_id: dict(job) for job_id, job in jobs.items()}
        with_override["override-job"] = {
            "needs": "resolve-target",
            "if": f"${{{{ {status_if} }}}}",
        }
        assert _reachable_jobs(
            with_override,
            event_name="pull_request",
            labels=[],
            fail_closed_on_unknown=True,
        ) == ["override-job"]

    # Empty arrays are truthy in GitHub Actions expressions, and multiple ${{ ... }} blocks
    # interpolate into a non-empty (truthy) string.
    for truthy_if in (
        "github.event.pull_request.labels.*.name",
        "${{ false }} || ${{ false }}",
    ):
        with_truthy = {job_id: dict(job) for job_id, job in jobs.items()}
        with_truthy["truthy-job"] = {"if": truthy_if}
        assert _reachable_jobs(
            with_truthy,
            event_name="pull_request",
            labels=[],
            fail_closed_on_unknown=True,
        ) == ["truthy-job"]

    # Unknown context expressions fail closed (treated as reachable) on unlabelled PR checks.
    with_unknown = {job_id: dict(job) for job_id, job in jobs.items()}
    with_unknown["unknown-guard"] = {
        "if": "github.event.action == 'labeled'",
    }
    assert _reachable_jobs(
        with_unknown,
        event_name="pull_request",
        labels=[],
        fail_closed_on_unknown=True,
    ) == ["unknown-guard"]

    with_mixed_type_comparison = {job_id: dict(job) for job_id, job in jobs.items()}
    with_mixed_type_comparison["override-job"] = {
        "needs": "resolve-target",
        # Actions coerces the skipped dependency's empty output and false to zero.
        "if": "always() && needs.resolve-target.outputs.should_run == false",
    }
    assert _reachable_jobs(
        with_mixed_type_comparison,
        event_name="pull_request",
        labels=[],
        fail_closed_on_unknown=True,
    ) == ["override-job"]

    # Unary `!` binds tighter than `==`/`!=` (matching GitHub Actions expression grammar),
    # and `||`/`&&` preserve operand values rather than coercing intermediate results to bool.
    with_unary = {
        "negated-rhs": {"if": "true == !false"},
        "negated-lhs": {"if": "!false == true"},
        "or-value": {"if": "('' || github.event_name) == 'pull_request'"},
        "and-value": {"if": "(true && github.event_name) == 'pull_request'"},
    }
    assert _reachable_jobs(
        with_unary,
        event_name="pull_request",
        labels=[],
        fail_closed_on_unknown=False,
    ) == ["negated-rhs", "negated-lhs", "or-value", "and-value"]


def test_skipped_not_opted_in_only_runs_for_refused_manual_dispatch() -> None:
    jobs = _load_jobs()
    if "skipped-not-opted-in" not in jobs:
        return

    # Even if resolve-target ran on a labeled PR and refused, skipped-not-opted-in must not run.
    labeled_refused = _reachable_jobs(
        jobs,
        event_name="pull_request",
        labels=["claude-review"],
        outputs_by_job={"resolve-target": {"should_run": "false"}},
    )
    assert "skipped-not-opted-in" not in labeled_refused

    # Accepted manual dispatch must not run skipped-not-opted-in.
    dispatch_accepted = _reachable_jobs(
        jobs,
        event_name="workflow_dispatch",
        outputs_by_job={
            "resolve-target": {"should_run": "true"},
            "detect-secret": {
                "has_token": "true",
                "token_reason": "configured",
                "workflow_unchanged": "true",
            },
        },
    )
    assert "skipped-not-opted-in" not in dispatch_accepted
    assert "claude-review" in dispatch_accepted

    # Refused manual dispatch runs only resolve-target and skipped-not-opted-in.
    dispatch_refused = _reachable_jobs(
        jobs,
        event_name="workflow_dispatch",
        outputs_by_job={"resolve-target": {"should_run": "false"}},
    )
    assert dispatch_refused == ["resolve-target", "skipped-not-opted-in"]


def test_labeled_pull_request_keeps_review_and_skip_diagnostics_working() -> None:
    jobs = _load_jobs()

    # Configured secret and unchanged workflow -> runs Claude review (even alongside other labels).
    for labels in (["claude-review"], ["bug", "claude-review"]):
        full_review = _reachable_jobs(
            jobs,
            event_name="pull_request",
            labels=labels,
            outputs_by_job={
                "resolve-target": {"should_run": "true"},
                "detect-secret": {
                    "has_token": "true",
                    "token_reason": "configured",
                    "workflow_unchanged": "true",
                },
            },
        )
        assert full_review == ["resolve-target", "detect-secret", "claude-review"]

    # Missing secret -> runs skipped-missing-secret and skips claude-review.
    missing_secret = _reachable_jobs(
        jobs,
        event_name="pull_request",
        labels=["claude-review"],
        outputs_by_job={
            "resolve-target": {"should_run": "true"},
            "detect-secret": {
                "has_token": "false",
                "token_reason": "missing",
                "workflow_unchanged": "true",
            },
        },
    )
    assert missing_secret == ["resolve-target", "detect-secret", "skipped-missing-secret"]

    # Workflow modified -> runs skipped-workflow-modified and skips claude-review.
    workflow_modified = _reachable_jobs(
        jobs,
        event_name="pull_request",
        labels=["claude-review"],
        outputs_by_job={
            "resolve-target": {"should_run": "true"},
            "detect-secret": {
                "has_token": "true",
                "token_reason": "configured",
                "workflow_unchanged": "false",
            },
        },
    )
    assert workflow_modified == ["resolve-target", "detect-secret", "skipped-workflow-modified"]
