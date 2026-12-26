#!/usr/bin/env python3
"""
Generate properly structured follow-up issues from verification feedback.

This script takes verification data (from verify:evaluate or verify:compare)
along with the original issue and agent execution history, then produces
a well-structured follow-up issue ready for a new keepalive cycle.

The output follows AGENT_ISSUE_TEMPLATE format with:
- Clear Why section explaining the follow-up context
- Specific, actionable tasks derived from verification concerns
- Testable acceptance criteria (subset of original unmet criteria)
- Background context in collapsible sections

Run with:
    python scripts/langchain/followup_issue_generator.py \
        --original-issue issue.md \
        --verification-data verify.json \
        --agent-log codex.jsonl \
        --output followup.md
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from scripts.langchain import verdict_policy
from scripts.langchain.issue_pr_context import estimate_tokens
from scripts.langchain.verifier_config import EVAL_FOLLOW_UP_BUDGET_TOKENS

try:
    from scripts.langchain._llm_client import build_client
except ImportError:  # pragma: no cover - fallback for direct invocation
    from _llm_client import build_client

try:
    from scripts.langchain.checklist_utils import is_placeholder_checklist_text
except ImportError:  # pragma: no cover - fallback for direct invocation
    from checklist_utils import is_placeholder_checklist_text

try:
    from scripts.langchain.injection_guard import check_prompt_injection
except ImportError:  # pragma: no cover - fallback for direct invocation
    from injection_guard import check_prompt_injection

# Section alias handling aligned with issue_formatter/issue_optimizer.
SECTION_ALIASES = {
    "why": ["why", "motivation", "summary", "goals"],
    "scope": ["scope", "context", "background", "overview"],
    "non_goals": ["non-goals", "nongoals", "out of scope", "constraints", "exclusions"],
    "tasks": ["tasks", "task list", "tasklist", "todo", "to do", "implementation"],
    "acceptance": [
        "acceptance criteria",
        "acceptance",
        "definition of done",
        "done criteria",
        "success criteria",
    ],
    "implementation": [
        "implementation notes",
        "implementation note",
        "notes",
        "details",
        "technical notes",
    ],
}

SECTION_TITLES = {
    "why": "Why",
    "scope": "Scope",
    "non_goals": "Non-Goals",
    "tasks": "Tasks",
    "acceptance": "Acceptance Criteria",
    "implementation": "Implementation Notes",
}

LIST_ITEM_REGEX = re.compile(r"^\s*([-*+]|\d+[.)]|[A-Za-z][.)])\s+(.*)$")
CHECKBOX_REGEX = re.compile(r"^\[([ xX])\]\s*(.*)$")
MISSING_CONCERNS_MESSAGE = (
    "Verification output did not include extractable concerns; "
    "re-run verification to capture verifier-context.md and verifier-diff-summary.md."
)
MISSING_CONCERNS_VERDICTS = {
    "unknown",
    "concerns",
    "error",
    "fail",
    "needs work",
    "not ready",
}
NON_PASS_DETAIL_LIMIT = 10

LOGGER = logging.getLogger(__name__)


def _guard_payloads(
    *,
    verification_text: str,
    original_issue_text: str,
    codex_log: str | None,
) -> dict[str, str | bool]:
    """Run prompt-injection guard checks for all user-controlled payloads."""

    payloads = [
        ("verification_comment", verification_text),
        ("original_issue", original_issue_text),
    ]
    if codex_log:
        payloads.append(("codex_log", codex_log))

    for label, text in payloads:
        result = check_prompt_injection(text)
        if result["blocked"]:
            reason = str(result["reason"])
            if label:
                reason = f"{reason} (source: {label})"
            return {"blocked": True, "reason": reason}

    return {"blocked": False, "reason": ""}


def _generate_guard_blocked_followup(
    *,
    pr_number: int,
    original_issue_number: int | None,
    original_issue_title: str | None,
    guard_reason: str,
) -> FollowupIssue:
    """Generate a minimal follow-up issue that routes to human review."""

    title = f"[Follow-up] Human review required for PR #{pr_number}"
    issue_number_text = str(original_issue_number) if original_issue_number else "unknown"
    issue_title_text = original_issue_title or "unknown"

    body_parts = [
        "## Why",
        "",
        "Automated follow-up generation was blocked by the prompt-injection guard.",
        f"Reason: {guard_reason}",
        "",
        "## Source",
        "",
        f"- Original PR: #{pr_number}",
        f"- Parent issue: #{issue_number_text}",
        "",
        "## Tasks",
        "",
        "- [ ] Human review required to triage the blocked input and determine next steps.",
        "",
        "## Acceptance Criteria",
        "",
        "- [ ] A human has reviewed the blocked content and determined"
        " the appropriate follow-up actions.",
        "",
        "## Implementation Notes",
        "",
        f"Original issue title: {issue_title_text}",
        "",
        "---",
        "*Auto-generated by followup-issue-generator (guarded)*",
    ]

    return FollowupIssue(
        title=title,
        body="\n".join(body_parts),
        labels=["needs-human", "agents:auto-pilot-pause"],
    )


def _normalize_heading(text: str) -> str:
    """Normalize heading text for comparison (lowercase, stripped of markdown)."""
    cleaned = re.sub(r"[#*_:]+", " ", text).strip().lower()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned


def _normalize_provider_key(provider: str) -> str:
    """Normalize provider labels to stable keys (e.g., openai/gpt-5.2 -> openai)."""  # model-pin: not-a-pin
    cleaned = provider.strip()
    if "/" in cleaned:
        cleaned = cleaned.split("/", 1)[0]
    cleaned = re.sub(r"\s*\(.*\)$", "", cleaned).strip().lower()
    return cleaned or provider.strip().lower()


_CONFIDENCE_NUMBER_PATTERN = r"[+-]?(?:(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|inf(?:inity)?|nan)"


def _compact_confidence_percent(value: float) -> int | float:
    """Keep exact sub-percent precision while retaining integer-shaped output."""
    return int(value) if value.is_integer() else value


def _parse_confidence_value(text: str) -> int | float:
    """Parse confidence text into percentage points without threshold rounding."""
    if not text:
        return 0
    # Match a complete signed/scientific token: reading only the leading 1 in
    # 1e999 would fabricate 100% confidence before policy normalization.
    # Do not absorb a sentence-ending period into the token, and do not accept a
    # partial decimal such as the leading 1.2 from 1.2.3.
    number = _CONFIDENCE_NUMBER_PATTERN
    percent_match = re.search(rf"(?<![\w.])({number})\s*%", text, re.IGNORECASE)
    if percent_match:
        value = verdict_policy._coerce_confidence(percent_match.group(1))
        # A percent sign makes the token percentage points, even below one:
        # 0.9% is 0.9%, while an unmarked 0.9 is fractional confidence (90%).
        return _compact_confidence_percent(min(100.0, max(0.0, value)))
    match = re.search(rf"(?<![\w.])({number})(?![\w]|\.\d)", text, re.IGNORECASE)
    if not match:
        return 0
    value = verdict_policy._coerce_confidence(match.group(1))
    percentage = min(1.0, verdict_policy._normalize_confidence(value)) * 100
    return _compact_confidence_percent(percentage)


def _coerce_confidence_percent(value: Any) -> int | float:
    """Coerce stored confidence into a percent without rescaling integer percentages."""
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return 0
        if 0 < value < 1:
            return _compact_confidence_percent(value * 100)
        return _compact_confidence_percent(value)
    return _parse_confidence_value(str(value or "0"))


def _coerce_policy_confidence(value: Any) -> float:
    """Coerce direct verdict-policy confidence inputs without fabricating precision."""
    if isinstance(value, int):
        return min(1.0, max(0.0, float(value) / 100.0))
    if isinstance(value, float):
        return max(0.0, value) if math.isfinite(value) else 0.0
    text = str(value or "0").strip()
    return max(0.0, verdict_policy._coerce_confidence(text))


def _provider_confidence_percent(
    verification_data: VerificationData, provider: str, value: Any
) -> int | float:
    """Render parsed percentage points without reinterpreting fractional values."""
    if provider in verification_data.confidence_percent_providers:
        try:
            percentage = float(value)
        except (TypeError, ValueError):
            return 0
        if not math.isfinite(percentage):
            return 0
        return _compact_confidence_percent(min(100.0, max(0.0, percentage)))
    return _coerce_confidence_percent(value)


ADVISORY_PATTERNS = [
    r"\bnit\b",
    r"\bnitpick\b",
    r"\bstyle\b",
    r"\boptional\b",
    r"\bconsider\b",
    r"\bcould\b",
    r"\bwould be nice\b",
    r"\bminor\b",
    r"\bprefer\b",
    r"\bsuggestion\b",
    r"\bclarify\b",
    r"\bcomment\b",
]

UNFALSIFIABLE_PATTERNS = [
    r"not shown in diff",
    r"diff context",
    r"cannot confirm",
    r"can't confirm",
    r"from code review alone",
    r"cannot verify",
    r"can't verify",
]

BLOCKING_HINTS = [
    r"\bmissing\b",
    r"\bfail\b",
    r"\berror\b",
    r"\bincorrect\b",
    r"\bbug\b",
    r"\bcrash\b",
    r"\bregression\b",
    r"\bsecurity\b",
    r"\bvulnerab",
    r"\btest\b",
    r"\bcoverage\b",
    r"\bmodule not found\b",
    r"\bimport\b",
]


def _is_advisory_concern(concern: str) -> bool:
    text = (concern or "").strip().lower()
    if not text or concern == MISSING_CONCERNS_MESSAGE:
        return False
    if any(re.search(pattern, text) for pattern in UNFALSIFIABLE_PATTERNS):
        return True
    if any(re.search(pattern, text) for pattern in BLOCKING_HINTS):
        return False
    return any(re.search(pattern, text) for pattern in ADVISORY_PATTERNS)


def _split_concerns(concerns: list[str]) -> tuple[list[str], list[str]]:
    blocking: list[str] = []
    advisory: list[str] = []
    for concern in concerns:
        if _is_advisory_concern(concern):
            advisory.append(concern)
        else:
            blocking.append(concern)
    return blocking, advisory


def _resolve_verdict_policy(
    verification_data: VerificationData,
) -> verdict_policy.VerdictPolicyResult:
    verdicts: list[verdict_policy.ProviderVerdict] = []
    for provider, payload in verification_data.provider_verdicts.items():
        confidence = payload.get("confidence", 0)
        if provider in verification_data.confidence_percent_providers:
            try:
                confidence = min(1.0, max(0.0, float(confidence) / 100.0))
            except (TypeError, ValueError):
                confidence = 0.0
        verdicts.append(
            verdict_policy.ProviderVerdict(
                provider=provider,
                model=payload.get("model", "") or "",
                verdict=payload.get("verdict", "") or "",
                confidence=_coerce_policy_confidence(confidence),
            )
        )
    return verdict_policy.evaluate_verdict_policy(verdicts, policy="worst")


# Pre-computed normalized aliases for efficient section resolution.
# Maps normalized alias string -> section key
_NORMALIZED_ALIAS_MAP: dict[str, str] = {
    _normalize_heading(alias): key for key, aliases in SECTION_ALIASES.items() for alias in aliases
}

# Prompts for multi-round LLM interaction
# NOTE: We use a reasoning model (o1/o3-mini) for ANALYZE_VERIFICATION_PROMPT
# because this step requires deep analysis to produce useful follow-up tasks.

ANALYZE_VERIFICATION_PROMPT = """
You are a senior engineer analyzing why a coding agent's work didn't fully meet acceptance criteria.
Your analysis will be used to create a follow-up issue for another agent attempt.

## Critical Distinction
Your analysis should separate:
1. **Actionable tasks** - concrete code changes an agent can make
2. **Planning artifacts** - insights useful for you to reason but NOT included in the final issue

## Verification Feedback
{provider_verdicts}

## Specific Concerns Raised by Verifiers
{concerns}

## Low Scores (areas needing improvement)
{low_scores}

## Original Acceptance Criteria (from the issue the agent worked on)
{original_acceptance_criteria}

## Agent Execution History
- Iterations run: {iteration_count}
- Tasks attempted: {tasks_attempted}
- Tasks completed: {tasks_completed}
- Items the agent couldn't make progress on: {non_actionable_items}

## Previous Iteration Details (if useful)
{iteration_details}

## Your Task
Analyze what went wrong and what SPECIFICALLY needs to change. Focus on:

1. **Which original acceptance criteria are actually still unmet?**
   - Don't assume all criteria need rework. Only include criteria that the
     verification shows are genuinely incomplete.
   - Rewrite criteria that were unclear or unmeasurable as clear, testable statements.

2. **What concrete code changes are needed?**
   - Convert verification concerns into specific tasks (add test X, fix function Y, update config Z)
   - Verification concerns are NOT tasks themselves - they describe problems, not solutions
   - Each task must be something a coding agent can complete in code

3. **Did previous iterations reveal blockers the next agent should avoid?**
   - Only include if there's specific, detailed information about what didn't work and why
   - "Iteration 3 failed" is NOT useful. "Iteration 3 attempted X approach but
     failed because Y, so try Z instead" IS useful

Output JSON:
{{
  "rewritten_acceptance_criteria": [
    {{"original": "...", "rewritten": "...", "why_changed": "..."}}
  ],
  "concrete_tasks": [
    {{"task": "...", "why_needed": "...", "estimated_complexity": "small|medium|large"}}
  ],
  "blockers_to_avoid": [
    {{"what_failed": "...", "why_it_failed": "...", "what_to_try_instead": "..."}}
  ],
  "items_requiring_human_action": [
    {{"item": "...", "why_human_needed": "..."}}
  ]
}}
""".strip()

GENERATE_TASKS_PROMPT = """
Convert the analysis into a final task list for the follow-up issue.

## Analysis Results
{analysis_json}

## Original Tasks (for context only - do NOT copy these directly)
{original_tasks}

## Critical Guidelines

**Tasks MUST be:**
- Concrete code changes: "Add test for X", "Implement Y in file Z", "Fix bug where A happens"
- Completable by an automated coding agent (no manual steps, no external services, no UI testing)
- Sized appropriately: not too big ("fix everything") or too small ("add a comma")

**Tasks MUST NOT be:**
- Verification concerns restated as tasks (e.g., "The safety rules section
  is incomplete" is NOT a task)
- Original acceptance criteria restated as tasks
- Vague actions like "improve", "ensure", "address concerns about"

**Deferred items:** Anything requiring credentials, external APIs, manual
testing, or human decisions

Output JSON:
{{
  "tasks": [
    {{"task": "...", "why": "...", "files_affected": ["..."]}}
  ],
  "deferred": [
    {{"item": "...", "reason_deferred": "..."}}
  ]
}}
""".strip()

GENERATE_ACCEPTANCE_CRITERIA_PROMPT = """
Generate SPECIFIC, TESTABLE acceptance criteria for the follow-up issue.

## Tasks That Will Be Completed
{tasks_json}

## Original Acceptance Criteria (rewritten/refined)
{unmet_criteria}

## Critical Requirements

**Each criterion MUST be:**
- Objectively verifiable by an automated system or code review
- Specific enough to pass/fail without subjective judgment
- Tied to a concrete task or original requirement

**GOOD acceptance criteria examples:**
- "The `calculateTax()` function returns correct values for all test cases in `test_tax.py`"
- "All Python files pass `ruff check` with no errors"
- "The README.md contains installation instructions with at least 3 steps"
- "API endpoint `/users/{{id}}` returns 404 status code when user doesn't exist"

**BAD acceptance criteria (NEVER write these):**
- "All verification concerns are addressed" (not specific)
- "Code quality is improved" (subjective)
- "Tests pass" (too vague - which tests?)
- "Documentation is updated" (not testable - updated how?)

Output JSON:
{{
  "acceptance_criteria": [
    {{
      "criterion": "[Specific testable condition]",
      "verification_method": "[How to verify: run command X, check file Y, etc.]",
      "related_task": "[Which task this validates]"
    }}
  ]
}}
""".strip()

FORMAT_FOLLOWUP_ISSUE_PROMPT = """
Format the final follow-up issue for a coding agent to work on.

## Context
Original PR: #{pr_number}
Original Issue: #{original_issue_number}
Verification Verdict: {verdict}

## Content to Include
Why Section: {why_section}
Tasks: {tasks_json}
Acceptance Criteria: {acceptance_criteria_json}
Deferred Items: {deferred_tasks_json}
Background (failures to avoid): {background_analysis}
Advisory Notes (non-blocking concerns): {advisory_notes}

## Issue Structure

Use this exact structure (do NOT wrap in code fences):

## Why
[Brief explanation of what needs to happen and why]

## Source
- Original PR: #{pr_number}
- Parent issue: #{original_issue_number}

## Tasks
- [ ] Task 1
- [ ] Task 2
...

## Acceptance Criteria
- [ ] Criterion 1
- [ ] Criterion 2
...

## Implementation Notes
[Specific guidance about files, approaches, or patterns to use]

## Notes
<details>
<summary>Advisory items (non-blocking)</summary>

- Advisory item 1
- Advisory item 2

</details>

<details>
<summary>Background (previous attempt context)</summary>

[Only include if there are specific failures to avoid. Do NOT include generic iteration summaries.]

</details>

## Critical Rules
1. Do NOT include "Remaining Unchecked Items" or "Iteration Details" sections
   unless they contain specific, useful failure context
2. Tasks should be concrete actions, not verification concerns restated
3. Acceptance criteria must be testable (not "all concerns addressed")
4. Keep the main body focused - hide background/history in the collapsible section
5. Do NOT include the entire analysis object - only include specific failure
   contexts from `blockers_to_avoid`
6. Omit the Notes section entirely if no advisory notes are provided

Output the complete markdown issue body.
Never wrap the body in code fences.
""".strip()


@dataclass
class VerificationData:
    """Data extracted from verification comments."""

    provider_verdicts: dict[str, dict[str, Any]] = field(default_factory=dict)
    confidence_percent_providers: set[str] = field(default_factory=set)
    concerns: list[str] = field(default_factory=list)
    non_pass_output: list[str] = field(default_factory=list)
    non_pass_findings: list[str] = field(default_factory=list)
    low_scores: dict[str, int] = field(default_factory=dict)
    iteration_count: int = 0
    tasks_attempted: int = 0
    tasks_completed: int = 0
    non_actionable_items: list[str] = field(default_factory=list)
    structural_issues: list[str] = field(default_factory=list)
    missing_concerns: bool = False


@dataclass
class OriginalIssueData:
    """Data extracted from the original issue."""

    title: str = ""
    number: int = 0
    why: str = ""
    scope: str = ""
    tasks: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)
    implementation_notes: str = ""


@dataclass
class FollowupIssue:
    """The generated follow-up issue."""

    title: str
    body: str
    labels: list[str] = field(default_factory=list)


def extract_verification_data(comment_body: str) -> VerificationData:
    """Extract structured data from verification comment(s)."""
    data = VerificationData()

    # Extract provider verdicts (from comparison reports)
    lines = comment_body.splitlines()
    in_provider_table = False
    provider_summary_concerns: list[str] = []
    for line in lines:
        if re.search(
            r"\|\s*Provider\s*\|\s*Model\s*\|\s*Verdict\s*\|\s*Confidence",
            line,
            re.IGNORECASE,
        ):
            in_provider_table = True
            continue
        if not in_provider_table:
            continue
        if not line.strip().startswith("|"):
            in_provider_table = False
            continue
        if re.match(r"^\|\s*-", line):
            continue
        cols = [col.strip() for col in line.strip().strip("|").split("|")]
        if len(cols) < 4:
            continue
        provider = _normalize_provider_key(cols[0])
        if provider.lower() == "provider":
            continue
        model = cols[1]
        verdict = cols[2]
        confidence_text = cols[3]
        confidence = _parse_confidence_value(confidence_text)
        summary_text = cols[4].strip() if len(cols) >= 5 else ""
        entry = {
            "model": model,
            "verdict": verdict.strip(),
            "confidence": confidence,
        }
        if summary_text:
            entry["summary"] = summary_text
            if verdict.strip().upper() != "PASS":
                provider_summary_concerns.append(summary_text)
        data.provider_verdicts[provider] = entry
        data.confidence_percent_providers.add(provider)

    # Extract verdicts from provider detail sections as a fallback.
    current_provider = None
    for line in lines:
        header_match = re.match(r"^####\s+(.+)$", line.strip())
        if header_match:
            current_provider = _normalize_provider_key(header_match.group(1))
            continue
        if not current_provider:
            continue
        verdict_match = re.search(r"-\s*\*\*Verdict:\*\*\s*([^\n]+)", line)
        if verdict_match:
            verdict = verdict_match.group(1).strip()
            entry = data.provider_verdicts.setdefault(
                current_provider, {"model": "", "verdict": verdict, "confidence": 0}
            )
            entry["verdict"] = verdict
            continue
        confidence_match = re.search(r"-\s*\*\*Confidence:\*\*\s*([^\n]+)", line)
        if confidence_match:
            confidence_text = confidence_match.group(1)
            confidence = _parse_confidence_value(confidence_text)
            entry = data.provider_verdicts.setdefault(
                current_provider, {"model": "", "verdict": "", "confidence": 0}
            )
            entry["confidence"] = confidence
            data.confidence_percent_providers.add(current_provider)

    # Also try single-provider format
    single_verdict = re.search(r"Verdict:\s*([^\n]+)", comment_body, re.IGNORECASE)
    if single_verdict and not data.provider_verdicts:
        content = single_verdict.group(1).strip()
        confidence_text = ""
        bold_match = re.fullmatch(r"\*\*(.+?)\*\*(?:\s*@?\s*(\S+))?", content)
        if bold_match:
            verdict = bold_match.group(1).strip()
            confidence_text = bold_match.group(2) or ""
        elif "@" in content:
            verdict, confidence_text = (part.strip() for part in content.rsplit("@", 1))
        else:
            # Historical verifier output omitted the @ separator. Split only a
            # complete trailing numeric/scientific confidence token so verdicts
            # such as "Not Ready" remain intact.
            number = _CONFIDENCE_NUMBER_PATTERN
            no_at_match = re.fullmatch(rf"(.+?)\s+({number}%?)(?:\.)?", content, re.IGNORECASE)
            if no_at_match:
                verdict = no_at_match.group(1).strip()
                confidence_text = no_at_match.group(2)
            else:
                verdict = content
        confidence = _parse_confidence_value(confidence_text)
        data.provider_verdicts["default"] = {
            "verdict": verdict,
            "confidence": confidence,
        }
        data.confidence_percent_providers.add("default")

    # Extract concerns - handle multiple formats
    # Format 1: ### Concerns heading (old format)
    # Format 2: - **Concerns:** bullet list (Provider Comparison Report format)
    all_concerns: list[str] = []

    # Try heading format first
    concerns_heading_match = re.search(
        r"^#{2,6}\s+(?:Specific\s+)?Concerns(?:\s+from\s+Verification)?\s*\n"
        r"([\s\S]*?)(?=^#{2,6}\s+|\Z)",
        comment_body,
        re.IGNORECASE | re.MULTILINE,
    )
    if concerns_heading_match:
        concerns_text = concerns_heading_match.group(1).strip()
        all_concerns.extend(
            c.strip().lstrip("- ").lstrip("* ")
            for c in concerns_text.split("\n")
            if c.strip() and not c.strip().startswith("#")
        )

    # Try Provider Comparison Report format: "- **Concerns:**\n  - concern1\n  - concern2"
    concerns_bullet_matches = re.findall(
        r"- \*\*Concerns:\*\*\s*\n((?:\s+-\s+[^\n]+\n?)+)", comment_body
    )
    for match in concerns_bullet_matches:
        # Extract individual concerns from the indented list
        for line in match.split("\n"):
            line = line.strip()
            if line.startswith("-"):
                concern = line.lstrip("- ").strip()
                if concern and len(concern) > 10:  # Skip tiny fragments
                    all_concerns.append(concern)

    # Try plain label format: "Concerns:" followed by bullets
    concerns_label_matches = re.findall(
        r"^Concerns:\s*\n((?:\s*-\s+[^\n]+\n?)+)", comment_body, re.IGNORECASE | re.MULTILINE
    )
    for match in concerns_label_matches:
        for line in match.split("\n"):
            line = line.strip()
            if line.startswith("-"):
                concern = line.lstrip("- ").strip()
                if concern and len(concern) > 10:
                    all_concerns.append(concern)

    # Also extract from "Unique Insights" section which often has good concerns
    unique_insights_match = re.search(
        r"### Unique Insights\s*\n([\s\S]*?)(?=\n##|\n---|\Z)", comment_body
    )
    if unique_insights_match:
        insights_text = unique_insights_match.group(1)
        # Format: "- provider: concern1; concern2; concern3"
        for line in insights_text.split("\n"):
            if line.strip().startswith("-"):
                # Remove provider prefix like "- github-models: "
                content = re.sub(r"^-\s*\w+(?:-\w+)?:\s*", "", line.strip())
                # Split on semicolons
                for concern in content.split(";"):
                    concern = concern.strip()
                    if concern and len(concern) > 15:
                        all_concerns.append(concern)

    all_concerns.extend(provider_summary_concerns)

    # Deduplicate while preserving order, and filter out spurious entries
    seen: set[str] = set()
    data.concerns = []
    spurious_patterns = [
        r"^\d+\s+verification concern",  # "10 verification concerns"
        r"^\d+\s+unchecked task",  # "5 unchecked tasks"
        r"^-\s*\d+\s",  # "- 10 ..."
    ]
    for c in all_concerns:
        c_lower = c.lower()
        # Skip spurious entries
        if any(re.match(p, c_lower) for p in spurious_patterns):
            continue
        if c_lower not in seen:
            seen.add(c_lower)
            data.concerns.append(c)

    if not data.concerns and _should_add_missing_concerns_note(
        comment_body, data.provider_verdicts
    ):
        data.missing_concerns = True
        data.concerns.append(MISSING_CONCERNS_MESSAGE)

    # Extract low scores (handle decimal scores like 6.0/10)
    score_pattern = re.compile(r"(\w+):\s*(\d+(?:\.\d+)?)/10", re.IGNORECASE)
    for match in score_pattern.finditer(comment_body):
        category, score = match.groups()
        score_float = float(score)
        if score_float < 7:
            data.low_scores[category] = int(score_float)

    # Extract iteration/task data from structural analysis
    iter_match = re.search(r"Agent ran (\d+) iterations?", comment_body)
    if iter_match:
        data.iteration_count = int(iter_match.group(1))

    remaining_match = re.search(r"Remaining unchecked items?:\s*(\d+)\s*of\s*(\d+)", comment_body)
    if remaining_match:
        unchecked, total = int(remaining_match.group(1)), int(remaining_match.group(2))
        data.tasks_attempted = total
        data.tasks_completed = total - unchecked

    # Extract non-actionable items
    non_actionable_match = re.search(
        r"Non-actionable items.*?:\s*\n([\s\S]*?)(?=\n\n|\n###|\n##|$)", comment_body, re.IGNORECASE
    )
    if non_actionable_match:
        items_text = non_actionable_match.group(1)
        data.non_actionable_items = [
            item.strip().lstrip("- `").rstrip("`")
            for item in items_text.split("\n")
            if item.strip() and item.strip().startswith("-")
        ]

    # Extract structural issues
    structural_match = re.search(
        r"### ⚠️ Issues Detected.*?\n([\s\S]*?)(?=\n##|\n---|\Z)", comment_body, re.IGNORECASE
    )
    if structural_match:
        issues_text = structural_match.group(1)
        problem_pattern = re.compile(r"\*\*Problem:\*\*\s*(.+?)(?=\n\*\*|\n-|\Z)", re.DOTALL)
        for match in problem_pattern.finditer(issues_text):
            data.structural_issues.append(match.group(1).strip())

    _refresh_non_pass_evidence(data)
    return data


def _refresh_non_pass_evidence(data: VerificationData) -> None:
    """Rebuild non-PASS evidence from final provider verdicts."""

    data.non_pass_output = []
    data.non_pass_findings = []
    for provider, payload in data.provider_verdicts.items():
        verdict = str(payload.get("verdict", "") or "").strip()
        if verdict.upper() == "PASS":
            continue
        model = str(payload.get("model", "") or "").strip()
        confidence = _provider_confidence_percent(data, provider, payload.get("confidence", 0))
        data.non_pass_output.append(
            f"Provider={provider}; Model={model}; Verdict={verdict}; Confidence={confidence:g}%"
        )
        summary = str(payload.get("summary", "") or "").strip()
        if summary:
            data.non_pass_findings.append(
                f"Provider={provider}; Verdict={verdict}; Difference={summary}"
            )


def _should_add_missing_concerns_note(
    comment_body: str, provider_verdicts: dict[str, dict[str, Any]]
) -> bool:
    if not comment_body:
        return True
    if not provider_verdicts:
        return True
    verdicts = []
    for payload in provider_verdicts.values():
        verdict = (payload.get("verdict") or "").strip().lower()
        if verdict:
            verdicts.append(verdict)
    if not verdicts:
        return True
    return any(verdict in MISSING_CONCERNS_VERDICTS for verdict in verdicts)


def extract_original_issue_data(
    issue_body: str, issue_number: int = 0, title: str = ""
) -> OriginalIssueData:
    """Extract structured data from the original issue."""
    data = OriginalIssueData(number=issue_number, title=title)

    sections = _parse_sections(issue_body)

    data.why = "\n".join(sections["why"]).strip()
    data.scope = "\n".join(sections["scope"]).strip()
    data.implementation_notes = "\n".join(sections["implementation"]).strip()

    # Extract tasks and acceptance criteria from checklist/bulleted items.
    data.tasks = _parse_checklist(sections["tasks"])
    data.acceptance_criteria = _parse_checklist(sections["acceptance"])

    return data


def _resolve_section(label: str) -> str | None:
    """Map a heading label to a known section key, or None if unrecognized.

    Uses pre-computed _NORMALIZED_ALIAS_MAP for efficient O(1) lookup.
    """
    normalized = _normalize_heading(label)
    return _NORMALIZED_ALIAS_MAP.get(normalized)


_BACKTICK_FENCE_OPEN_RE = re.compile(r"^\s*(`{3,})[^`]*$")
_TILDE_FENCE_OPEN_RE = re.compile(r"^\s*(~{3,})")


def _match_fence_toggle(line: str, active_fence: str | None) -> tuple[str | None, bool]:
    """Return ``(next_fence, is_fence_line)`` using CommonMark fenced-block rules.

    Opening requires at least three backticks (with no backticks in the info
    string, so inline code spans like `` ```code``` `` do not open a block) or
    at least three tildes. Closing requires the same marker character, at least
    the opening length, and no trailing info string.
    """
    if active_fence is not None:
        fence_char = active_fence[0]
        if re.fullmatch(rf"\s*{re.escape(fence_char)}{{{len(active_fence)},}}\s*", line):
            return None, True
        return active_fence, False

    match = _BACKTICK_FENCE_OPEN_RE.match(line) or _TILDE_FENCE_OPEN_RE.match(line)
    if match:
        return match.group(1), True
    return None, False


def _parse_sections(body: str) -> dict[str, list[str]]:
    """Parse issue body into recognized sections.

    Splits the body by headings (#, ##, ###) and maps content to known section keys.
    Unrecognized headings terminate the current section.
    Deeper subheadings (####, #####, etc.) within a section are preserved as content.
    """
    sections: dict[str, list[str]] = {key: [] for key in SECTION_TITLES}
    current: str | None = None
    fence: str | None = None
    for line in body.splitlines():
        fence, is_fence_line = _match_fence_toggle(line, fence)
        if is_fence_line:
            if current:
                sections[current].append(line)
            continue
        # Match section headings (#, ##, ###) - GitHub issue forms use ### for fields
        # Deeper headings (####, #####) are kept as content within the current section
        heading_match = None if fence is not None else re.match(r"^\s*#{1,3}\s+(.*)$", line)
        if heading_match:
            section_key = _resolve_section(heading_match.group(1))
            # Update current - set to None for unrecognized headings
            # This prevents content under "## Random Notes" etc. from being
            # appended to the previous recognized section
            current = section_key
            continue
        if current:
            sections[current].append(line)
    return sections


def _strip_checkbox(line: str, list_match: re.Match[str] | None = None) -> str:
    """Extract text content from a list item, stripping bullet and checkbox markers.

    Args:
        line: The line to process.
        list_match: Optional pre-computed LIST_ITEM_REGEX match to avoid re-matching.
    """
    stripped = line.strip()
    match = list_match or LIST_ITEM_REGEX.match(stripped)
    if not match:
        return stripped
    content = match.group(2).strip()
    checkbox = CHECKBOX_REGEX.match(content)
    if checkbox:
        return checkbox.group(2).strip()
    return content


def _parse_checklist(lines: list[str]) -> list[str]:
    """Extract checklist items from lines, handling both checkbox and plain list formats."""
    items: list[str] = []
    fence: str | None = None
    for line in lines:
        fence, is_fence_line = _match_fence_toggle(line, fence)
        if is_fence_line or fence is not None:
            continue
        stripped = line.strip()
        if not stripped:
            continue
        # First try direct checkbox at start of line (rare but possible)
        checkbox_match = CHECKBOX_REGEX.match(stripped)
        if checkbox_match:
            value = checkbox_match.group(2).strip()
            if value and len(value) > 3 and not is_placeholder_checklist_text(value):
                items.append(value)
            continue
        # Then try list item (with optional checkbox inside)
        list_match = LIST_ITEM_REGEX.match(stripped)
        if list_match:
            # Pass the match to avoid re-matching in _strip_checkbox
            value = _strip_checkbox(line, list_match)
            if value and len(value) > 3 and not is_placeholder_checklist_text(value):
                items.append(value)
    return items


def _get_followup_client(reasoning: bool = False) -> tuple[Any, str] | None:
    """Get LLM client using slot order with optional reasoning model override.

    The reasoning-model selection and diagnostics are followup-specific; the
    actual import-guarded construction is delegated to the shared
    :func:`build_client`. Returns ``(client, model)`` to preserve the prior
    behavior (this helper returns the *model* label, not the provider).
    """
    if reasoning:
        model = os.environ.get("FOLLOWUP_REASONING_MODEL", "gpt-6.2-sol")
        resolved = build_client(model=model, provider="openai")
        if not resolved:
            resolved = build_client()
    else:
        model = os.environ.get("FOLLOWUP_MODEL", "gpt-6.1-terra")
        resolved = build_client(model=model)

    if not resolved:
        # Shared build_client collapses both "langchain deps missing" and "no
        # credentials" to None. Re-probe the import in this (rare) failure path
        # so the diagnostic names the actual cause, restoring the distinct
        # import-failure signal the pre-refactor helper emitted.
        try:
            import tools.langchain_client  # noqa: F401
        except ImportError as exc:
            print(f"Warning: langchain_client not available: {exc}", file=sys.stderr)
        else:
            print("Warning: No LLM API keys found", file=sys.stderr)
        return None

    print(
        f"Using {resolved.provider} with model: {resolved.model}",
        file=sys.stderr,
    )
    return resolved.client, resolved.model


def _build_llm_config(
    *,
    operation: str,
    pr_number: int | None,
    issue_number: int | None,
) -> dict[str, object]:
    try:
        from tools.llm_provider import build_langsmith_metadata

        return build_langsmith_metadata(
            operation=operation,
            pr_number=pr_number,
            issue_number=issue_number,
        )
    except ImportError:
        pass

    # Inline fallback when tools.llm_provider is unavailable
    repo = os.environ.get("GITHUB_REPOSITORY", "unknown")
    run_id = os.environ.get("GITHUB_RUN_ID") or os.environ.get("RUN_ID") or "unknown"
    if pr_number is not None:
        issue_or_pr = str(pr_number)
    elif issue_number is not None:
        issue_or_pr = str(issue_number)
    else:
        env_pr = os.environ.get("PR_NUMBER", "")
        env_issue = os.environ.get("ISSUE_NUMBER", "")
        issue_or_pr = (
            env_pr if env_pr.isdigit() else env_issue if env_issue.isdigit() else "unknown"
        )
    metadata = {
        "repo": repo,
        "run_id": run_id,
        "issue_or_pr_number": issue_or_pr,
        "operation": operation,
        "pr_number": str(pr_number) if pr_number is not None else None,
        "issue_number": (str(issue_number) if issue_number is not None else None),
    }
    tags = [
        "workflows-agents",
        f"operation:{operation}",
        f"repo:{repo}",
        f"issue_or_pr:{issue_or_pr}",
        f"run_id:{run_id}",
    ]
    return {"metadata": metadata, "tags": tags}


def _prepare_iteration_details(codex_log: str) -> str:
    """Filter iteration details to only include useful failure information.

    We only want to include information that helps the next agent avoid mistakes.
    Information about successful iterations is not useful - we don't need to know
    what worked, only what failed and why.

    Returns filtered iteration details or a message indicating no useful details.
    """
    if not codex_log:
        return "No previous iteration details available."

    # Look for failure patterns in the log
    useful_patterns = [
        "error",
        "failed",
        "exception",
        "timeout",
        "could not",
        "unable to",
        "blocked by",
        "missing",
        "not found",
        "rejected",
        "invalid",
    ]

    lines = codex_log.split("\n")
    useful_lines = []

    for i, line in enumerate(lines):
        line_lower = line.lower()
        # Include lines with failure indicators and some context
        if any(pattern in line_lower for pattern in useful_patterns):
            # Include 2 lines before and after for context
            start = max(0, i - 2)
            end = min(len(lines), i + 3)
            context_block = "\n".join(lines[start:end])
            if context_block not in useful_lines:
                useful_lines.append(context_block)

    if not useful_lines:
        return (
            "Previous iterations completed without recorded failures. "
            "No specific blockers to avoid."
        )

    # Deduplicate and limit length
    unique_blocks = list(dict.fromkeys(useful_lines))[:5]  # Max 5 failure contexts

    result = "**Relevant failure contexts from previous iterations:**\n\n"
    for block in unique_blocks:
        result += f"```\n{block.strip()}\n```\n\n"

    return result.strip()


def _invoke_llm(
    prompt: str,
    client: Any,
    *,
    operation: str,
    pr_number: int | None,
    issue_number: int | None,
) -> tuple[str, str | None, str | None]:
    """Invoke LLM and return response text with trace information.

    Returns:
        Tuple of (response_text, trace_id, trace_url)
    """
    try:
        import langchain_core.messages as lc_messages
    except ModuleNotFoundError:
        human_message_cls = None
    else:
        human_message_cls = lc_messages.HumanMessage

    config = _build_llm_config(
        operation=operation,
        pr_number=pr_number,
        issue_number=issue_number,
    )

    def normalize_response_content(response: Any) -> str:
        content = getattr(response, "content", None)
        if content is None:
            return str(response)
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict):
                    text_value = item.get("text")
                    if isinstance(text_value, str):
                        parts.append(text_value)
                        continue
                    content_value = item.get("content")
                    if isinstance(content_value, str):
                        parts.append(content_value)
                        continue
                    parts.append(json.dumps(item, ensure_ascii=False, sort_keys=True))
                else:
                    parts.append(str(item))
            combined = "".join(parts).strip()
            return combined or str(content)
        if isinstance(content, dict):
            return json.dumps(content, ensure_ascii=False, sort_keys=True)
        return str(content)

    if human_message_cls is not None:
        messages: list[Any] = [human_message_cls(content=prompt)]
        try:
            response = client.invoke(messages, config=config)
        except TypeError as exc:
            LOGGER.warning(
                "LLM invoke failed with config/metadata; using config/metadata fallback. Error: %s",
                exc,
            )
            response = client.invoke(messages)
    else:
        # langchain_core isn't available. Prefer non-message invoke signatures first.
        try:
            response = client.invoke(prompt, config=config)
        except TypeError as exc:
            LOGGER.warning(
                "LLM invoke failed with config/metadata; using config/metadata fallback. Error: %s",
                exc,
            )
            try:
                response = client.invoke(prompt)
            except Exception as inner_exc:
                raise RuntimeError(
                    "Unable to invoke client without langchain_core installed. "
                    "Install langchain-core or provide a client that accepts plain string prompts."
                ) from inner_exc

    # Extract trace ID from response
    trace_id, trace_url = None, None
    try:
        from tools.llm_provider import derive_langsmith_trace_url, extract_trace_id

        trace_id = extract_trace_id(response)
        if trace_id:
            trace_url = derive_langsmith_trace_url(trace_id)
            LOGGER.info("LangSmith trace: %s", trace_url)
    except ImportError:
        LOGGER.debug("tools.llm_provider not available for trace extraction")
    except Exception as exc:
        LOGGER.debug("Failed to extract trace ID: %s", exc)

    return normalize_response_content(response), trace_id, trace_url


def _extract_json(text: str) -> dict[str, Any]:
    """Extract JSON from LLM response, handling markdown code blocks.

    Tries to find valid JSON by:
    1. First looking for a ```json or ``` fence and decoding from within
    2. Otherwise, trying all { positions to find a valid JSON object

    This preserves literal ``` inside JSON string values and handles prose
    containing {...} before the actual JSON block.
    """
    decoder = json.JSONDecoder()

    # Try to find a fenced JSON block first
    fence_match = re.search(r"^```(?:json)?\s*\n([\s\S]*?)\n```\s*$", text.strip(), re.MULTILINE)
    if fence_match:
        try:
            obj, _end = decoder.raw_decode(fence_match.group(1))
            if isinstance(obj, dict):
                return cast(dict[str, Any], obj)
        except json.JSONDecodeError as exc:
            LOGGER.warning("Failed to parse JSON from LLM response: %s", exc)

    # Search through all { positions to find a valid JSON object
    start = text.find("{")
    if start < 0:
        LOGGER.warning("No JSON object found in LLM response")
        return {}

    # Try each { position until we find a valid dict
    has_tried_decode = False
    while start >= 0:
        try:
            obj, _end = decoder.raw_decode(text, start)
            if isinstance(obj, dict):
                return cast(dict[str, Any], obj)
            has_tried_decode = True
        except json.JSONDecodeError as exc:
            if not has_tried_decode:
                LOGGER.warning("Failed to parse JSON from LLM response: %s", exc)
                has_tried_decode = True

        # Find the next {
        start = text.find("{", start + 1)

    if has_tried_decode:
        LOGGER.warning("No valid JSON object found in LLM response")
    return {}


def _strip_markdown_fence(text: str) -> str:
    """Remove surrounding markdown code fences from a string if present."""
    fence_match = re.match(r"^```(?:[a-zA-Z0-9_-]+)?\s*\n([\s\S]*?)\n```\s*$", text.strip())
    if fence_match:
        return fence_match.group(1).strip()
    return text.strip()


def _append_advisory_notes(body: str, advisory_concerns: list[str]) -> str:
    if not advisory_concerns:
        return body
    if "## Notes" in body:
        return body
    notes_lines = [
        "",
        "## Notes",
        "<details>",
        "<summary>Advisory items (non-blocking)</summary>",
        "",
    ]
    notes_lines.extend(f"- {concern}" for concern in advisory_concerns)
    notes_lines.extend(["", "</details>"])
    return body.rstrip() + "\n" + "\n".join(notes_lines) + "\n"


def _format_code_change_decision(verification_data: VerificationData) -> str:
    policy_result = _resolve_verdict_policy(verification_data)
    blocking_concerns, advisory_concerns = _split_concerns(verification_data.concerns)
    missing_concerns_only = verification_data.missing_concerns and all(
        concern == MISSING_CONCERNS_MESSAGE for concern in verification_data.concerns
    )
    if missing_concerns_only:
        blocking_concerns = []
    requires_code_change = policy_result.verdict.lower() in {"fail", "error"} or bool(
        blocking_concerns
    )
    if missing_concerns_only:
        requires_code_change = False
    if (
        policy_result.verdict_kind == "concerns"
        and policy_result.split_verdict
        and not policy_result.needs_human
    ):
        requires_code_change = False
    if policy_result.verdict.lower() == "concerns" and advisory_concerns and not blocking_concerns:
        requires_code_change = False

    rationale = policy_result.needs_human_reason
    if not rationale:
        if (
            policy_result.verdict_kind == "concerns"
            and policy_result.split_verdict
            and not policy_result.needs_human
        ):
            rationale = (
                "low-confidence and contradicted by high-confidence PASS provider(s); "
                "no code follow-up is required."
            )
        elif missing_concerns_only:
            rationale = (
                "verification output did not include extractable blocking concerns; "
                "rerun verification with complete context before deciding whether code "
                "changes are required."
            )
        elif requires_code_change:
            rationale = (
                "Difference describes a functional defect or regression signal that should be "
                "resolved in code."
            )
        else:
            rationale = (
                "Difference appears advisory or contradicted by higher-confidence PASS "
                "provider evidence; no code follow-up is required."
            )

    answer = "yes" if requires_code_change else "no"
    return f"non-PASS output requires code changes: **{answer}**; technical rationale: {rationale}"


def generate_disposition_comment(
    verification_data: VerificationData,
    pr_number: int,
    source_url: str | None = None,
) -> str:
    """Generate a durable issue/PR disposition comment for non-PASS verification output."""

    body_parts = [
        "## verify:compare Disposition",
        "",
        f"Source: verify:compare non-PASS output from PR #{pr_number}",
    ]
    if source_url:
        body_parts.append(f"Source link: {source_url}")

    body_parts.extend(["", "### Evidence", ""])
    if verification_data.non_pass_output:
        max_non_pass_output = NON_PASS_DETAIL_LIMIT
        for output in verification_data.non_pass_output[:max_non_pass_output]:
            body_parts.append(f"- `{output}`")
        remaining_non_pass_output = len(verification_data.non_pass_output) - max_non_pass_output
        if remaining_non_pass_output > 0:
            body_parts.append(f"- ... plus {remaining_non_pass_output} more evidence entries")
    else:
        body_parts.append("- No structured non-PASS provider output was extracted.")

    if verification_data.non_pass_findings:
        body_parts.extend(["", "### Findings", ""])
        max_non_pass_findings = NON_PASS_DETAIL_LIMIT
        for finding in verification_data.non_pass_findings[:max_non_pass_findings]:
            body_parts.append(f"- {finding}")
        remaining_non_pass_findings = (
            len(verification_data.non_pass_findings) - max_non_pass_findings
        )
        if remaining_non_pass_findings > 0:
            body_parts.append(f"- ... plus {remaining_non_pass_findings} more findings")

    body_parts.extend(["", "### Decision", "", _format_code_change_decision(verification_data)])
    return "\n".join(body_parts)


def generate_issue_disposition_link_comment(disposition_url: str) -> str:
    """Generate a short issue comment linking to the durable disposition evidence."""

    return f"Disposition documentation for verify:compare is recorded here: {disposition_url}"


def generate_followup_issue(
    verification_data: VerificationData,
    original_issue: OriginalIssueData,
    pr_number: int,
    codex_log: str | None = None,
    use_llm: bool = True,
) -> FollowupIssue:
    """
    Generate a properly structured follow-up issue.

    This uses multiple LLM rounds:
    1. Analyze verification feedback + original issue to understand gaps (reasoning model)
    2. Generate specific, actionable tasks
    3. Generate testable acceptance criteria
    4. Format the final issue
    """
    blocking_concerns, advisory_concerns = _split_concerns(verification_data.concerns)
    policy_result = _resolve_verdict_policy(verification_data)
    needs_human = policy_result.needs_human
    needs_human_reason = policy_result.needs_human_reason
    verdict = policy_result.verdict

    if needs_human:
        return _generate_without_llm(
            verification_data,
            original_issue,
            pr_number,
            blocking_concerns=blocking_concerns,
            advisory_concerns=advisory_concerns,
            verdict=verdict,
            needs_human_reason=needs_human_reason,
            needs_human=True,
        )

    if not use_llm:
        return _generate_without_llm(
            verification_data,
            original_issue,
            pr_number,
            blocking_concerns=blocking_concerns,
            advisory_concerns=advisory_concerns,
            verdict=verdict,
        )

    # Get reasoning model for analysis (gpt-6.2-sol)
    reasoning_client_info = _get_followup_client(reasoning=True)
    # Get standard model for follow-up generation/formatting (gpt-6.1-terra)
    standard_client_info = _get_followup_client(reasoning=False)

    # Handle partial availability: use whatever client(s) we have
    if reasoning_client_info and standard_client_info:
        # Best case: both clients available
        return _generate_with_llm(
            verification_data,
            original_issue,
            pr_number,
            codex_log,
            blocking_concerns=blocking_concerns,
            advisory_concerns=advisory_concerns,
            verdict=verdict,
            needs_human_reason=needs_human_reason,
            reasoning_client=reasoning_client_info[0],
            reasoning_model=reasoning_client_info[1],
            standard_client=standard_client_info[0],
            standard_model=standard_client_info[1],
        )
    elif reasoning_client_info:
        # Only reasoning client available - use it for all steps
        return _generate_with_llm(
            verification_data,
            original_issue,
            pr_number,
            codex_log,
            blocking_concerns=blocking_concerns,
            advisory_concerns=advisory_concerns,
            verdict=verdict,
            needs_human_reason=needs_human_reason,
            reasoning_client=reasoning_client_info[0],
            reasoning_model=reasoning_client_info[1],
            standard_client=reasoning_client_info[0],
            standard_model=reasoning_client_info[1],
        )
    elif standard_client_info:
        # Only standard client available - use it for all steps
        return _generate_with_llm(
            verification_data,
            original_issue,
            pr_number,
            codex_log,
            blocking_concerns=blocking_concerns,
            advisory_concerns=advisory_concerns,
            verdict=verdict,
            needs_human_reason=needs_human_reason,
            reasoning_client=standard_client_info[0],
            reasoning_model=standard_client_info[1],
            standard_client=standard_client_info[0],
            standard_model=standard_client_info[1],
        )
    else:
        # No LLM clients available
        return _generate_without_llm(
            verification_data,
            original_issue,
            pr_number,
            blocking_concerns=blocking_concerns,
            advisory_concerns=advisory_concerns,
            verdict=verdict,
        )


def _budget_followup_tasks(tasks: list[str]) -> list[str]:
    budget = max(1, min(1000, EVAL_FOLLOW_UP_BUDGET_TOKENS // 4))
    used = 0
    selected: list[str] = []
    for task in tasks[:20]:
        estimated = max(1, estimate_tokens(f"- [ ] {task}"))
        if estimated > budget:
            if not selected:
                truncated = _truncate_task_to_budget(task, budget)
                if truncated:
                    selected.append(truncated)
            break
        if selected and used + estimated > budget:
            break
        selected.append(task)
        used += estimated
    return selected


def _truncate_task_to_budget(task: str, budget: int) -> str:
    suffix = "..."
    if estimate_tokens(f"- [ ] {task}") <= budget:
        return task
    low = 0
    high = max(0, len(task))
    best = ""
    while low <= high:
        mid = (low + high) // 2
        candidate = f"{task[:mid].rstrip()}{suffix}"
        if estimate_tokens(f"- [ ] {candidate}") <= budget:
            best = candidate
            low = mid + 1
        else:
            high = mid - 1
    if best:
        return best
    return suffix if estimate_tokens(f"- [ ] {suffix}") <= budget else ""


def _generate_with_llm(
    verification_data: VerificationData,
    original_issue: OriginalIssueData,
    pr_number: int,
    codex_log: str | None,
    *,
    blocking_concerns: list[str],
    advisory_concerns: list[str],
    verdict: str,
    needs_human_reason: str,
    reasoning_client: Any,
    reasoning_model: str,  # noqa: ARG001 - kept for API compatibility
    standard_client: Any,
    standard_model: str,  # noqa: ARG001 - kept for API compatibility
) -> FollowupIssue:
    """Generate follow-up issue using multi-round LLM interaction.

    Uses reasoning model (gpt-6.2-sol) for analysis, standard model (gpt-6.1-terra) for follow-up
    generation and formatting.
    """

    # Prepare iteration details - only include if there's useful failure information
    iteration_details = (
        _prepare_iteration_details(codex_log)
        if codex_log
        else "No previous iteration details available."
    )

    # Round 1: Analyze verification feedback (use REASONING model for deep analysis)
    analyze_prompt = ANALYZE_VERIFICATION_PROMPT.format(
        provider_verdicts=json.dumps(verification_data.provider_verdicts, indent=2),
        concerns="\n".join(f"- {c}" for c in blocking_concerns),
        low_scores=json.dumps(verification_data.low_scores),
        original_acceptance_criteria="\n".join(
            f"- [ ] {ac}" for ac in original_issue.acceptance_criteria
        ),
        iteration_count=verification_data.iteration_count,
        tasks_attempted=verification_data.tasks_attempted,
        tasks_completed=verification_data.tasks_completed,
        non_actionable_items="\n".join(
            f"- {item}" for item in verification_data.non_actionable_items
        ),
        iteration_details=iteration_details,
    )

    analysis_response, trace_id_1, trace_url_1 = _invoke_llm(
        analyze_prompt,
        reasoning_client,
        operation="analyze_verification",
        pr_number=pr_number,
        issue_number=original_issue.number,
    )
    analysis = _extract_json(analysis_response)

    # Round 2: Generate tasks (use standard model - straightforward task)
    tasks_prompt = GENERATE_TASKS_PROMPT.format(
        analysis_json=json.dumps(analysis, indent=2),
        original_tasks="\n".join(
            f"- [ ] {t}" for t in _budget_followup_tasks(original_issue.tasks)
        ),
    )

    tasks_response, trace_id_2, trace_url_2 = _invoke_llm(
        tasks_prompt,
        standard_client,
        operation="generate_tasks",
        pr_number=pr_number,
        issue_number=original_issue.number,
    )
    tasks_data = _extract_json(tasks_response)

    # Round 3: Generate acceptance criteria (use standard model)
    ac_prompt = GENERATE_ACCEPTANCE_CRITERIA_PROMPT.format(
        tasks_json=json.dumps(tasks_data.get("tasks", []), indent=2),
        unmet_criteria=json.dumps(analysis.get("rewritten_acceptance_criteria", []), indent=2),
    )

    ac_response, trace_id_3, trace_url_3 = _invoke_llm(
        ac_prompt,
        standard_client,
        operation="generate_acceptance_criteria",
        pr_number=pr_number,
        issue_number=original_issue.number,
    )
    ac_data = _extract_json(ac_response)

    # Round 4: Format final issue (use standard model)
    why_section = _build_why_section(
        verification_data,
        original_issue,
        pr_number,
        verdict=verdict,
        needs_human_reason=needs_human_reason or None,
    )

    format_prompt = FORMAT_FOLLOWUP_ISSUE_PROMPT.format(
        pr_number=pr_number,
        original_issue_number=original_issue.number,
        verdict=verdict,
        why_section=why_section,
        tasks_json=json.dumps(tasks_data.get("tasks", []), indent=2),
        acceptance_criteria_json=json.dumps(ac_data.get("acceptance_criteria", []), indent=2),
        deferred_tasks_json=json.dumps(tasks_data.get("deferred", []), indent=2),
        background_analysis=json.dumps(
            {
                "structural_issues": verification_data.structural_issues,
                "blockers_to_avoid": analysis.get("blockers_to_avoid", []),
            },
            indent=2,
        ),
        advisory_notes=json.dumps(advisory_concerns, indent=2),
    )

    issue_body, trace_id_4, trace_url_4 = _invoke_llm(
        format_prompt,
        standard_client,
        operation="format_followup_issue",
        pr_number=pr_number,
        issue_number=original_issue.number,
    )
    issue_body = _strip_markdown_fence(issue_body)
    issue_body = _append_advisory_notes(issue_body, advisory_concerns)

    # Append LangSmith trace URLs for observability (as HTML comments)
    trace_info = [
        ("analyze_verification", trace_url_1),
        ("generate_tasks", trace_url_2),
        ("generate_acceptance_criteria", trace_url_3),
        ("format_followup_issue", trace_url_4),
    ]
    trace_comments = []
    for operation, trace_url in trace_info:
        if trace_url:
            trace_comments.append(f"<!-- LangSmith {operation}: {trace_url} -->")
    if trace_comments:
        issue_body = issue_body + "\n\n" + "\n".join(trace_comments)

    # Generate title from concrete tasks
    concrete_tasks = analysis.get("concrete_tasks", [])
    if concrete_tasks:
        title_focus = concrete_tasks[0].get("task", "verification concerns")[:50]
    else:
        title_focus = "verification concerns"
    title = f"[Follow-up] {title_focus} (PR #{pr_number})"

    return FollowupIssue(
        title=title,
        body=issue_body,
        labels=["follow-up", "agents:optimize"],
    )


def _generate_without_llm(
    verification_data: VerificationData,
    original_issue: OriginalIssueData,
    pr_number: int,
    *,
    blocking_concerns: list[str],
    advisory_concerns: list[str],
    verdict: str,
    needs_human_reason: str | None = None,
    needs_human: bool = False,
) -> FollowupIssue:
    """Generate follow-up issue without LLM (structured extraction only)."""

    why_section = _build_why_section(
        verification_data,
        original_issue,
        pr_number,
        verdict=verdict,
        needs_human_reason=needs_human_reason,
    )

    # Convert concerns to tasks
    tasks = []
    if verification_data.missing_concerns:
        tasks.append(
            "Re-run verification to capture verifier-context.md and verifier-diff-summary.md."
        )
    for concern in blocking_concerns[:10]:  # Limit
        if verification_data.missing_concerns and concern == MISSING_CONCERNS_MESSAGE:
            continue
        # Clean up concern to be task-like
        task = concern
        if not task.lower().startswith(("add", "fix", "implement", "update", "ensure")):
            task = f"Address: {task}"
        tasks.append(task)

    # Use original unmet acceptance criteria, but avoid pulling workflow-sync
    # rollout criteria into repo-local follow-ups when verifier concerns are
    # focused on the consumer repository behavior.
    acceptance_criteria = _select_followup_acceptance_criteria(
        original_issue,
        verification_data,
    )
    if not acceptance_criteria:
        acceptance_criteria = [_fallback_followup_acceptance_criterion(pr_number)]

    # Build body
    body_parts = [
        "## Why",
        "",
        why_section,
        "",
        "## Source",
        "",
        f"- Original PR: #{pr_number}",
        f"- Parent issue: #{original_issue.number}",
        "",
        "## Scope",
        "",
        f"Address verification concerns from PR #{pr_number} related to {original_issue.title}.",
        "",
        "## Tasks",
        "",
    ]

    if needs_human:
        body_parts.append(
            "- [ ] Human review required to reconcile split verdicts before automating another "
            "follow-up."
        )
    else:
        for task in tasks:
            body_parts.append(f"- [ ] {task}")

    body_parts.extend(
        [
            "",
            "## Acceptance Criteria",
            "",
        ]
    )

    for ac in acceptance_criteria:
        body_parts.append(f"- [ ] {ac}")

    if advisory_concerns:
        body_parts.extend(
            [
                "",
                "## Notes",
                "<details>",
                "<summary>Advisory items (non-blocking)</summary>",
                "",
            ]
        )
        for concern in advisory_concerns:
            body_parts.append(f"- {concern}")
        body_parts.extend(["", "</details>"])

    body_parts.extend(
        [
            "",
            "## verify:compare Analysis",
            "",
            f"- Resolved verdict: {verdict}",
        ]
    )
    for finding in verification_data.non_pass_findings[:NON_PASS_DETAIL_LIMIT]:
        body_parts.append(f"- {finding}")
    for concern in blocking_concerns[:NON_PASS_DETAIL_LIMIT]:
        body_parts.append(f"- Concern: {concern}")
    for concern in advisory_concerns[:NON_PASS_DETAIL_LIMIT]:
        body_parts.append(f"- Advisory: {concern}")
    body_parts.append(f"- {_format_code_change_decision(verification_data)}")

    body_parts.extend(
        [
            "",
            "## verify:compare Evidence",
            "",
        ]
    )
    max_non_pass_output = NON_PASS_DETAIL_LIMIT
    for output in verification_data.non_pass_output[:max_non_pass_output]:
        body_parts.append(f"- `{output}`")
    remaining_non_pass_output = len(verification_data.non_pass_output) - max_non_pass_output
    if remaining_non_pass_output > 0:
        body_parts.append(f"- ... plus {remaining_non_pass_output} more evidence entries")
    for provider, data in verification_data.provider_verdicts.items():
        confidence = _provider_confidence_percent(
            verification_data, provider, data.get("confidence", 0)
        )
        evidence = f"- {provider}: {data.get('verdict', 'Unknown')} @ {confidence:g}%"
        summary = data.get("summary")
        if summary:
            evidence += f" ({summary})"
        body_parts.append(evidence)

    # Add background context in collapsible section
    body_parts.extend(
        [
            "",
            "## Background Context",
            "",
            "<details>",
            "<summary>Verification analysis details</summary>",
            "",
            "### Provider Verdicts",
            "",
        ]
    )

    for provider, data in verification_data.provider_verdicts.items():
        confidence = _provider_confidence_percent(
            verification_data, provider, data.get("confidence", 0)
        )
        body_parts.append(f"- **{provider}**: {data.get('verdict', 'Unknown')} @ {confidence:g}%")

    if verification_data.structural_issues:
        body_parts.extend(
            [
                "",
                "### Structural Issues Detected",
                "",
            ]
        )
        for issue in verification_data.structural_issues:
            body_parts.append(f"- {issue}")

    if verification_data.non_actionable_items:
        body_parts.extend(
            [
                "",
                "### Non-actionable Items Encountered",
                "",
            ]
        )
        for item in verification_data.non_actionable_items[:5]:
            body_parts.append(f"- `{item}`")

    body_parts.extend(
        [
            "",
            "</details>",
            "",
            "---",
            "*Auto-generated by followup-issue-generator*",
        ]
    )

    title = f"[Follow-up] Address verification concerns from PR #{pr_number}"

    labels = ["follow-up", "agents:optimize"]
    if needs_human:
        labels = ["needs-human"]

    return FollowupIssue(
        title=title,
        body="\n".join(body_parts),
        labels=labels,
    )


def _build_why_section(
    verification_data: VerificationData,
    original_issue: OriginalIssueData,
    pr_number: int,
    *,
    verdict: str | None = None,
    needs_human_reason: str | None = None,
) -> str:
    """Build the Why section explaining the follow-up context."""
    if verdict is None:
        verdict = _resolve_verdict_policy(verification_data).verdict

    parts = [
        f"PR #{pr_number} addressed issue #{original_issue.number} but verification "
        f"identified concerns (verdict: **{verdict}**).",
    ]

    if verification_data.tasks_completed > 0:
        completion_rate = (
            verification_data.tasks_completed / verification_data.tasks_attempted * 100
            if verification_data.tasks_attempted > 0
            else 0
        )
        parts.append(
            f"The agent completed {verification_data.tasks_completed} of "
            f"{verification_data.tasks_attempted} tasks ({completion_rate:.0f}%) "
            f"over {verification_data.iteration_count} iterations."
        )

    if verification_data.structural_issues:
        parts.append("The original issue had structural problems that may have hindered progress.")

    if _has_mixed_repo_and_workflow_acceptance_criteria(
        original_issue
    ) and not _verification_feedback_mentions_workflow_sync(verification_data):
        parts.append(
            "Workflow-sync acceptance criteria were de-emphasized so this follow-up stays "
            "focused on the repo-local verifier concerns."
        )

    if needs_human_reason:
        parts.append(needs_human_reason)

    parts.append("This follow-up addresses the remaining gaps with improved task structure.")

    return " ".join(parts)


WORKFLOW_SYNC_PATH_MARKERS = (
    ".github/actions",
    ".github/scripts",
    ".github/sync-manifest.yml",
    ".github/workflows",
)

WORKFLOW_SYNC_ACCEPTANCE_MARKERS = (
    "workflow file",
    "workflow files",
    "workflow-owned",
    "workflows-owned",
    "workflows-owned scripts",
    "gate workflow",
    "maint-68",
    "synced automation",
    "synced script",
    "synced scripts",
    "synced workflow",
    "sync pr",
    "sync-generated",
    "sync workflow templates",
    "template sync",
    "workflow template sync",
    "workflow-template",
)

EXPLICIT_WORKFLOW_SYNC_ACCEPTANCE_MARKERS = (
    "workflow-owned",
    "workflows-owned",
    "maint-68",
    "synced automation",
    "synced script",
    "synced scripts",
    "synced workflow",
    "sync pr",
    "sync-generated",
    "sync workflow templates",
    "template sync",
    "workflow template sync",
    "workflow-template",
)

WORKFLOW_SYNC_CONTEXT_MARKERS = (
    *WORKFLOW_SYNC_ACCEPTANCE_MARKERS,
    "consumer sync",
    "consumer-sync",
    "consumer",
    "consumers",
    "from the template",
    "maint-68",
    "synced",
    "sync-generated",
    "template syncing",
    "workflow sync",
    "workflows sync",
)

WORKFLOW_SYNC_REPO_LOCAL_MARKERS = (
    "repo-local",
    "repository-local",
    "local-only",
    "project-specific",
    "this repository",
    "this repo",
)


def _acceptance_criteria_from_original_issue(
    original_issue: OriginalIssueData | list[str],
) -> list[str]:
    if isinstance(original_issue, OriginalIssueData):
        raw_criteria = original_issue.acceptance_criteria
    else:
        raw_criteria = original_issue
    return [criterion for criterion in raw_criteria if criterion]


def _is_workflow_sync_acceptance_criterion(criterion: str) -> bool:
    normalized = str(criterion or "").strip().lower()
    has_repo_local_marker = any(marker in normalized for marker in WORKFLOW_SYNC_REPO_LOCAL_MARKERS)
    if any(marker in normalized for marker in WORKFLOW_SYNC_PATH_MARKERS):
        return not has_repo_local_marker
    if any(marker in normalized for marker in WORKFLOW_SYNC_ACCEPTANCE_MARKERS):
        return not has_repo_local_marker or any(
            marker in normalized for marker in EXPLICIT_WORKFLOW_SYNC_ACCEPTANCE_MARKERS
        )
    return False


def _mentions_workflow_sync_context(value: str) -> bool:
    normalized = str(value or "").strip().lower()
    return _is_workflow_sync_acceptance_criterion(normalized) or any(
        marker in normalized for marker in WORKFLOW_SYNC_CONTEXT_MARKERS
    )


def _has_mixed_repo_and_workflow_acceptance_criteria(
    original_issue: OriginalIssueData | list[str],
) -> bool:
    criteria = _acceptance_criteria_from_original_issue(original_issue)
    if not criteria:
        return False
    has_workflow = any(_is_workflow_sync_acceptance_criterion(criterion) for criterion in criteria)
    has_repo_local = any(
        not _is_workflow_sync_acceptance_criterion(criterion) for criterion in criteria
    )
    return has_workflow and has_repo_local


def _verification_feedback_mentions_workflow_sync(verification_data: VerificationData) -> bool:
    parts = [
        *verification_data.concerns,
        *verification_data.non_pass_output,
        *verification_data.non_pass_findings,
        *verification_data.structural_issues,
    ]
    return any(_mentions_workflow_sync_context(part) for part in parts)


def _select_followup_acceptance_criteria(
    original_issue: OriginalIssueData | list[str],
    verification_data: VerificationData,
    *,
    limit: int = 10,
) -> list[str]:
    """Select acceptance criteria that keep fallback follow-ups scoped.

    Mixed Workflows/consumer issues can carry rollout criteria about synced
    workflows next to repo-local behavior checks. When verifier feedback is
    being converted into a consumer follow-up, keep the repo-local criteria and
    avoid restating workflow-sync rollout criteria as if they were local tasks.
    """

    criteria = _acceptance_criteria_from_original_issue(original_issue)
    if not criteria:
        return []

    if not _has_mixed_repo_and_workflow_acceptance_criteria(original_issue):
        return criteria[:limit]

    if _verification_feedback_mentions_workflow_sync(verification_data):
        return criteria[:limit]

    filtered = [
        criterion for criterion in criteria if not _is_workflow_sync_acceptance_criterion(criterion)
    ]
    if filtered:
        return filtered[:limit]
    return criteria[:limit]


def _fallback_followup_acceptance_criterion(pr_number: int) -> str:
    return (
        f"Verification concerns from PR #{pr_number} are addressed and follow-up "
        "verification passes."
    )


def _read_existing_file(value: str) -> str | None:
    """Return file contents when *value* names an existing file.

    Inline CLI payloads can exceed OS path-component limits. On Python 3.12/3.13,
    Path.is_file() can raise OSError (ENAMETOOLONG) instead of returning False;
    treat that as a non-file so callers can use the literal string.
    """
    try:
        path = Path(value)
        if path.is_file():
            return path.read_text()
    except OSError:
        return None
    return None


def _load_text_arg(value: str) -> str:
    """Load *value* as a file path when possible, otherwise return it literally."""
    contents = _read_existing_file(value)
    return value if contents is None else contents


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate follow-up issue from verification feedback."
    )
    parser.add_argument(
        "--verification-comment",
        type=str,
        help="Raw verification comment text (or path to file)",
    )
    parser.add_argument(
        "--original-issue",
        type=str,
        help="Original issue body (or path to file)",
    )
    parser.add_argument(
        "--original-issue-number",
        type=int,
        default=0,
        help="Original issue number",
    )
    parser.add_argument(
        "--original-issue-title",
        type=str,
        default="",
        help="Original issue title",
    )
    parser.add_argument(
        "--pr-number",
        type=int,
        required=True,
        help="PR number for the follow-up",
    )
    parser.add_argument(
        "--codex-log",
        type=str,
        help="Path to Codex JSONL log file",
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="Generate without LLM (structured extraction only)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output as JSON",
    )
    parser.add_argument(
        "--output",
        type=str,
        help="Output file path",
    )

    args = parser.parse_args()

    # Load verification comment
    if args.verification_comment:
        verification_text = _load_text_arg(args.verification_comment)
    else:
        verification_text = sys.stdin.read()

    # Load original issue
    original_text = ""
    if args.original_issue:
        original_text = _load_text_arg(args.original_issue)

    # Load codex log
    codex_log = None
    if args.codex_log:
        codex_log = _read_existing_file(args.codex_log)

    guard = _guard_payloads(
        verification_text=verification_text,
        original_issue_text=original_text,
        codex_log=codex_log,
    )
    if guard["blocked"]:
        followup = _generate_guard_blocked_followup(
            pr_number=args.pr_number,
            original_issue_number=args.original_issue_number,
            original_issue_title=args.original_issue_title,
            guard_reason=str(guard["reason"]),
        )
        if args.json:
            output = json.dumps(
                {
                    "title": followup.title,
                    "body": followup.body,
                    "labels": followup.labels,
                    "guard_blocked": True,
                    "guard_reason": guard["reason"],
                },
                indent=2,
            )
        else:
            output = f"# {followup.title}\n\n{followup.body}"

        if args.output:
            Path(args.output).write_text(output)
            print(f"Written to {args.output}", file=sys.stderr)
        else:
            print(output)
        return 0

    # Parse data
    verification_data = extract_verification_data(verification_text)
    original_issue = extract_original_issue_data(
        original_text,
        issue_number=args.original_issue_number,
        title=args.original_issue_title,
    )

    # Debug: show extracted data
    print(f"Extracted {len(verification_data.concerns)} concerns", file=sys.stderr)
    print(
        f"Extracted {len(verification_data.provider_verdicts)} provider verdicts", file=sys.stderr
    )
    print(
        f"Extracted {len(original_issue.acceptance_criteria)} acceptance criteria", file=sys.stderr
    )
    print(f"Extracted {len(original_issue.tasks)} tasks", file=sys.stderr)
    if verification_data.concerns:
        print("Sample concerns:", file=sys.stderr)
        for c in verification_data.concerns[:3]:
            print(f"  - {c[:80]}...", file=sys.stderr)

    # Generate follow-up
    followup = generate_followup_issue(
        verification_data=verification_data,
        original_issue=original_issue,
        pr_number=args.pr_number,
        codex_log=codex_log,
        use_llm=not args.no_llm,
    )

    # Output
    if args.json:
        output = json.dumps(
            {
                "title": followup.title,
                "body": followup.body,
                "labels": followup.labels,
            },
            indent=2,
        )
    else:
        output = f"# {followup.title}\n\n{followup.body}"

    if args.output:
        Path(args.output).write_text(output)
        print(f"Written to {args.output}", file=sys.stderr)
    else:
        print(output)

    return 0


if __name__ == "__main__":
    sys.exit(main())
