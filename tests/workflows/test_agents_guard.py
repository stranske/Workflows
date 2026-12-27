import json
import re
import shutil
import subprocess
from pathlib import Path
from textwrap import dedent

import pytest
from scripts.consumer_sync.check_template_drift import read_allowlist

REPO_ROOT = Path(__file__).resolve().parents[2]

# Check if Node.js is available
NODE_AVAILABLE = shutil.which("node") is not None
skip_if_no_node = pytest.mark.skipif(
    not NODE_AVAILABLE,
    reason="Node.js not available (required for agents-guard.js tests)",
)


def get_default_marker():
    script = """
const path = require('path');
const { DEFAULT_MARKER } = require(path.resolve(process.cwd(), '.github/scripts/agents-guard.js'));
process.stdout.write(DEFAULT_MARKER);
"""

    completed = subprocess.run(
        ["node", "-e", script],
        text=True,
        capture_output=True,
        cwd=REPO_ROOT,
        check=True,
    )
    return completed.stdout


# Lazy evaluation: only compute DEFAULT_MARKER when tests actually run
_DEFAULT_MARKER_CACHE = None


def get_default_marker_cached():
    global _DEFAULT_MARKER_CACHE
    if _DEFAULT_MARKER_CACHE is None:
        _DEFAULT_MARKER_CACHE = get_default_marker()
    return _DEFAULT_MARKER_CACHE


def run_guard(
    files=None,
    labels=None,
    reviews=None,
    codeowners=None,
    protected=None,
    author=None,
    author_association=None,
    marker=None,
    repository=None,
    guard_path=".github/scripts/agents-guard.js",
):
    payload = {
        "files": files or [],
        "labels": labels or [],
        "reviews": reviews or [],
        "codeownersContent": codeowners or "",
    }
    if protected is not None:
        payload["protectedPaths"] = protected
    if author is not None:
        payload["authorLogin"] = author
    if author_association is not None:
        payload["authorAssociation"] = author_association
    if marker is not None:
        payload["marker"] = marker
    if repository is not None:
        payload["repository"] = repository

    script = """
const fs = require('fs');
const path = require('path');
const input = JSON.parse(fs.readFileSync(0, 'utf-8'));
const { evaluateGuard } = require(path.resolve(process.cwd(), process.argv[1]));
const result = evaluateGuard(input);
process.stdout.write(JSON.stringify(result));
"""

    completed = subprocess.run(
        ["node", "-e", script, guard_path],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        cwd=REPO_ROOT,
        check=True,
    )
    return json.loads(completed.stdout)


def detect_pull_request_target_violations(source: str):
    payload = {"source": source}
    script = """
const fs = require('fs');
const path = require('path');
const input = JSON.parse(fs.readFileSync(0, 'utf-8'));
const { detectPullRequestTargetViolations } = require(path.resolve(process.cwd(), '.github/scripts/agents-guard.js'));
const result = detectPullRequestTargetViolations(input.source);
process.stdout.write(JSON.stringify(result));
"""

    completed = subprocess.run(
        ["node", "-e", script],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        cwd=REPO_ROOT,
        check=True,
    )
    return json.loads(completed.stdout)


def validate_pull_request_target_safety(**params):
    script = """
const fs = require('fs');
const path = require('path');
const input = JSON.parse(fs.readFileSync(0, 'utf-8'));
const { validatePullRequestTargetSafety } = require(path.resolve(process.cwd(), '.github/scripts/agents-guard.js'));
const response = { ok: true };

try {
  response.result = validatePullRequestTargetSafety(input);
} catch (error) {
  response.ok = false;
  response.message = error && error.message ? String(error.message) : String(error);
}

process.stdout.write(JSON.stringify(response));
"""

    completed = subprocess.run(
        ["node", "-e", script],
        input=json.dumps(params),
        text=True,
        capture_output=True,
        cwd=REPO_ROOT,
        check=True,
    )
    return json.loads(completed.stdout)


CODEOWNERS_SAMPLE = """
# Example CODEOWNERS entries
/.github/workflows/** @stranske
""".strip()

ACTION_VERSION_PATCH = "\n".join(
    [
        "@@ -1,3 +1,3 @@",
        " steps:",
        "   - name: Checkout",
        "-    uses: actions/checkout@v6",
        "+    uses: actions/checkout@v7",
    ]
)

WORKFLOW_LOGIC_PATCH = "\n".join(
    [
        "@@ -1,3 +1,3 @@",
        " steps:",
        "-  - run: echo old",
        "+  - run: echo new",
    ]
)

USES_COMMENT_ONLY_PATCH = "\n".join(
    [
        "@@ -1,3 +1,3 @@",
        " steps:",
        "-    uses: actions/checkout@v7 # old note",
        "+    uses: actions/checkout@v7 # new note",
    ]
)

SWAPPED_ACTION_PATCH = "\n".join(
    [
        "@@ -1,4 +1,4 @@",
        " steps:",
        "-    uses: actions/checkout@v6",
        "-    uses: actions/setup-node@v4",
        "+    uses: actions/setup-node@v4",
        "+    uses: actions/checkout@v7",
    ]
)


@skip_if_no_node
def test_deletion_blocks_with_comment():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-72-codex-belt-worker.yml",
                "status": "removed",
            }
        ],
        codeowners=CODEOWNERS_SAMPLE,
    )

    assert result["blocked"] is True
    assert any("was deleted" in reason for reason in result["failureReasons"])
    assert "Health 45 Agents Guard" in result["summary"]
    assert result["commentBody"].startswith(get_default_marker_cached())


@skip_if_no_node
def test_custom_marker_propagates_to_comment():
    custom_marker = "<!-- custom-guard-marker -->"
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-72-codex-belt-worker.yml",
                "status": "removed",
            }
        ],
        codeowners=CODEOWNERS_SAMPLE,
        marker=custom_marker,
    )

    assert result["marker"] == custom_marker
    assert result["commentBody"].startswith(custom_marker)


@skip_if_no_node
def test_default_marker_added_once():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-72-codex-belt-worker.yml",
                "status": "removed",
            }
        ],
        codeowners=CODEOWNERS_SAMPLE,
    )

    assert result["commentBody"].startswith(get_default_marker_cached())
    assert result["commentBody"].count(get_default_marker_cached()) == 1


@skip_if_no_node
def test_chatgpt_sync_deletion_allowed():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-63-chatgpt-issue-sync.yml",
                "status": "removed",
            }
        ],
        codeowners=CODEOWNERS_SAMPLE,
    )

    assert result["blocked"] is False
    assert not result["failureReasons"]


@skip_if_no_node
def test_issue_intake_deletion_allowed():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-63-issue-intake.yml",
                "status": "removed",
            }
        ],
        codeowners=CODEOWNERS_SAMPLE,
    )

    assert result["blocked"] is False
    assert not result["failureReasons"]
    assert result["commentBody"] is None


@skip_if_no_node
@pytest.mark.parametrize(
    "filename",
    [
        ".github/workflows/agents-autofix-loop.yml",
        ".github/workflows/agents-bot-comment-handler.yml",
        ".github/workflows/agents-keepalive-loop.yml",
        ".github/workflows/agents-verify-to-issue-v2.yml",
        ".github/workflows/agents-orchestrator.yml",
    ],
)
def test_consolidated_agent_workflow_deletions_allowed(filename):
    result = run_guard(
        files=[
            {
                "filename": filename,
                "status": "removed",
            }
        ],
        codeowners=CODEOWNERS_SAMPLE,
        repository="stranske/Template",
    )

    assert result["blocked"] is False
    assert not result["failureReasons"]
    assert result["commentBody"] is None


@skip_if_no_node
@pytest.mark.parametrize(
    "guard_path",
    [
        ".github/scripts/agents-guard.js",
        "templates/consumer-repo/.github/scripts/agents-guard.js",
    ],
    ids=["source", "consumer-template"],
)
def test_retired_auto_label_workflow_deletion_allowed(guard_path):
    filename = ".github/workflows/agents-auto-label.yml"
    for repository in ("stranske/Workflows", "stranske/Template"):
        result = run_guard(
            files=[{"filename": filename, "status": "removed"}],
            codeowners=CODEOWNERS_SAMPLE,
            repository=repository,
            guard_path=guard_path,
        )
        assert result["blocked"] is False, repository
        assert not result["failureReasons"], repository
        assert result["commentBody"] is None, repository


@skip_if_no_node
@pytest.mark.parametrize(
    "guard_path",
    [
        ".github/scripts/agents-guard.js",
        "templates/consumer-repo/.github/scripts/agents-guard.js",
    ],
    ids=["source", "consumer-template"],
)
def test_restored_agents_70_path_has_normal_removal_protection(guard_path):
    filename = ".github/workflows/agents-70-orchestrator.yml"
    archive = "archives/agents-70-orchestrator.yml"
    for repository in ("stranske/Workflows", "stranske/Template"):
        deleted = run_guard(
            files=[{"filename": filename, "status": "removed"}],
            repository=repository,
            guard_path=guard_path,
        )
        assert deleted["blocked"] is True, repository
        assert f"• {filename} was deleted." in deleted["failureReasons"]

        archived = run_guard(
            files=[{"filename": archive, "previous_filename": filename, "status": "renamed"}],
            repository=repository,
            guard_path=guard_path,
        )
        assert archived["blocked"] is True, repository
        assert f"• {filename} was renamed to {archive}." in archived["failureReasons"]


@skip_if_no_node
def test_consolidated_agent_workflow_deletion_blocks_in_workflows_repo():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-autofix-loop.yml",
                "status": "removed",
            }
        ],
        codeowners=CODEOWNERS_SAMPLE,
        repository="stranske/Workflows",
    )

    assert result["blocked"] is True
    assert any("was deleted" in reason for reason in result["failureReasons"])


@skip_if_no_node
def test_rename_blocks_with_guidance():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-keepalive-loop.yml",
                "previous_filename": ".github/workflows/agents-keepalive-loop.yml",
                "status": "renamed",
            }
        ],
        codeowners=CODEOWNERS_SAMPLE,
    )

    assert result["blocked"] is True
    assert any("was renamed" in reason for reason in result["failureReasons"])


@skip_if_no_node
def test_modification_without_label_or_approval_requires_both():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-keepalive-loop.yml",
                "status": "modified",
            }
        ],
        labels=[],
        reviews=[],
        codeowners=CODEOWNERS_SAMPLE,
    )

    assert result["blocked"] is True
    assert "Missing `agents:allow-change` label." in result["failureReasons"]
    assert any("Request approval" in reason for reason in result["failureReasons"])


@skip_if_no_node
def test_label_without_codeowner_still_blocks():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-63-issue-intake.yml",
                "status": "modified",
            }
        ],
        labels=[{"name": "agents:allow-change"}],
        reviews=[],
        codeowners=CODEOWNERS_SAMPLE,
    )

    assert result["blocked"] is True
    assert "Missing `agents:allow-change` label." not in result["failureReasons"]
    assert any("Request approval" in reason for reason in result["failureReasons"])


@skip_if_no_node
def test_dependency_bot_action_version_update_with_label_passes():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-63-issue-intake.yml",
                "status": "modified",
                "patch": ACTION_VERSION_PATCH,
            }
        ],
        labels=[{"name": "agents:allow-change"}],
        reviews=[],
        codeowners=".github/workflows/agents-63-issue-intake.yml @octo/security",
        author="renovate[bot]",
    )

    assert result["blocked"] is False
    assert result["hasDependencyUpgradeBypass"] is True
    assert result["protectedChangesAreDependencyOnly"] is True
    assert result["needsApproval"] is False


@skip_if_no_node
def test_owner_action_version_update_with_label_passes_without_personal_codeowner():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-63-issue-intake.yml",
                "status": "modified",
                "patch": ACTION_VERSION_PATCH,
            }
        ],
        labels=[{"name": "agents:allow-change"}],
        reviews=[],
        codeowners=".github/workflows/agents-63-issue-intake.yml @octo/security",
        author="stranske",
        author_association="OWNER",
    )

    assert result["blocked"] is False
    assert result["hasDependencyUpgradeBypass"] is True
    assert result["protectedChangesAreDependencyOnly"] is True
    assert result["needsApproval"] is False


@skip_if_no_node
def test_owner_label_does_not_bypass_non_dependency_workflow_edits():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-63-issue-intake.yml",
                "status": "modified",
                "patch": WORKFLOW_LOGIC_PATCH,
            }
        ],
        labels=[{"name": "agents:allow-change"}],
        reviews=[],
        codeowners=".github/workflows/agents-63-issue-intake.yml @octo/security",
        author="stranske",
        author_association="OWNER",
    )

    assert result["blocked"] is True
    assert result["hasDependencyUpgradeBypass"] is False
    assert result["protectedChangesAreDependencyOnly"] is False
    assert result["needsApproval"] is True
    assert any("Request approval" in reason for reason in result["failureReasons"])


@skip_if_no_node
def test_owner_label_does_not_bypass_uses_line_comment_only_edits():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-63-issue-intake.yml",
                "status": "modified",
                "patch": USES_COMMENT_ONLY_PATCH,
            }
        ],
        labels=[{"name": "agents:allow-change"}],
        reviews=[],
        codeowners=".github/workflows/agents-63-issue-intake.yml @octo/security",
        author="stranske",
        author_association="OWNER",
    )

    assert result["blocked"] is True
    assert result["hasDependencyUpgradeBypass"] is False
    assert result["protectedChangesAreDependencyOnly"] is False
    assert result["needsApproval"] is True


@skip_if_no_node
def test_owner_label_does_not_bypass_swapped_action_uses_edits():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-63-issue-intake.yml",
                "status": "modified",
                "patch": SWAPPED_ACTION_PATCH,
            }
        ],
        labels=[{"name": "agents:allow-change"}],
        reviews=[],
        codeowners=".github/workflows/agents-63-issue-intake.yml @octo/security",
        author="stranske",
        author_association="OWNER",
    )

    assert result["blocked"] is True
    assert result["hasDependencyUpgradeBypass"] is False
    assert result["protectedChangesAreDependencyOnly"] is False
    assert result["needsApproval"] is True


@skip_if_no_node
def test_label_and_codeowner_approval_passes():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-63-issue-intake.yml",
                "status": "modified",
            }
        ],
        labels=[{"name": "agents:allow-change"}],
        reviews=[
            {
                "user": {"login": "stranske"},
                "state": "APPROVED",
            }
        ],
        codeowners=CODEOWNERS_SAMPLE,
    )

    assert result["blocked"] is False
    assert result["summary"] == "Health 45 Agents Guard passed."


@skip_if_no_node
def test_codeowner_author_counts_as_approval():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-63-issue-intake.yml",
                "status": "modified",
            }
        ],
        reviews=[],
        codeowners=CODEOWNERS_SAMPLE,
        author="stranske",
    )

    assert result["blocked"] is False
    assert result["hasCodeownerApproval"] is True
    assert result["authorIsCodeowner"] is True
    assert result["hasAllowLabel"] is False


@skip_if_no_node
def test_codeowner_review_without_label_passes():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-keepalive-loop.yml",
                "status": "modified",
            }
        ],
        labels=[],
        reviews=[
            {
                "user": {"login": "stranske"},
                "state": "APPROVED",
            }
        ],
        codeowners=CODEOWNERS_SAMPLE,
    )

    assert result["blocked"] is False
    assert result["hasCodeownerApproval"] is True
    assert result["hasAllowLabel"] is False


@skip_if_no_node
def test_codeowner_approval_without_label_passes():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-63-issue-intake.yml",
                "status": "modified",
            }
        ],
        labels=[],
        reviews=[
            {
                "user": {"login": "stranske"},
                "state": "APPROVED",
            }
        ],
        codeowners=CODEOWNERS_SAMPLE,
    )

    assert result["blocked"] is False
    assert result["hasCodeownerApproval"] is True
    assert result["hasAllowLabel"] is False


@skip_if_no_node
def test_unprotected_file_is_ignored():
    result = run_guard(
        files=[
            {
                "filename": ".github/workflows/agents-64-verify-agent-assignment.yml",
                "status": "modified",
            }
        ],
        labels=[],
        reviews=[],
        codeowners=CODEOWNERS_SAMPLE,
    )

    assert result["blocked"] is False
    assert result["failureReasons"] == []


@skip_if_no_node
def test_detect_no_violations_for_clean_workflow():
    source = dedent("""
        jobs:
          guard:
            steps:
              - uses: actions/checkout@v6
                with:
                  ref: main
              - run: echo "safe"
        """)

    assert detect_pull_request_target_violations(source) == []


@skip_if_no_node
def test_detect_flags_head_sha_checkout():
    source = dedent("""
        jobs:
          guard:
            steps:
              - uses: actions/checkout@v6
                with:
                  ref: ${{ github.event.pull_request.head.sha }}
        """)

    violations = detect_pull_request_target_violations(source)
    assert any(item.get("type") == "checkout-head-sha" for item in violations)


@skip_if_no_node
def test_detect_flags_secrets_in_run_block():
    source = dedent("""
        jobs:
          guard:
            steps:
              - run: |
                  echo "${{ secrets.DEPLOY_TOKEN }}"
        """)

    violations = detect_pull_request_target_violations(source)
    assert any(item.get("type") == "secrets-run" for item in violations)


@skip_if_no_node
def test_detect_ignores_secrets_in_comments():
    source = dedent("""
        # run: echo "${{ secrets.IGNORED }}"
        jobs:
          guard:
            steps:
              - run: echo "safe"
        """)

    assert detect_pull_request_target_violations(source) == []


@skip_if_no_node
def test_validate_skips_non_target_event(tmp_path):
    result = validate_pull_request_target_safety(
        eventName="pull_request",
        workflowPath="agents-guard.yml",
        workspaceRoot=str(tmp_path),
    )

    assert result["ok"] is True
    assert result["result"]["checked"] is False
    assert result["result"]["violations"] == []


@skip_if_no_node
def test_validate_accepts_clean_workflow(tmp_path):
    workflow = dedent("""
        jobs:
          guard:
            steps:
              - uses: actions/checkout@v6
                with:
                  ref: main
              - run: echo "safe"
        """)
    workflow_path = tmp_path / "workflow.yml"
    workflow_path.write_text(workflow)

    result = validate_pull_request_target_safety(
        eventName="pull_request_target",
        workflowPath="workflow.yml",
        workspaceRoot=str(tmp_path),
    )

    assert result["ok"] is True
    assert result["result"]["checked"] is True
    assert result["result"]["violations"] == []


@skip_if_no_node
def test_validate_blocks_unsafe_workflow(tmp_path):
    workflow = dedent("""
        jobs:
          guard:
            steps:
              - uses: actions/checkout@v6
                with:
                  ref: ${{ github.event.pull_request.head.sha }}
        """)
    workflow_path = tmp_path / "workflow.yml"
    workflow_path.write_text(workflow)

    result = validate_pull_request_target_safety(
        eventName="pull_request_target",
        workflowPath="workflow.yml",
        workspaceRoot=str(tmp_path),
    )

    assert result["ok"] is False
    assert "Unsafe pull_request_target usage detected" in result["message"]


def _heading_slugs(markdown: str) -> set[str]:
    slugs: set[str] = set()
    for line in markdown.splitlines():
        match = re.match(r"^#{1,6}\s+(.+?)\s*$", line)
        if not match:
            continue
        heading = re.sub(r"`([^`]*)`", r"\1", match.group(1).strip().lower())
        slug = re.sub(r"[^a-z0-9\s-]", "", heading)
        slug = re.sub(r"\s+", "-", slug).strip("-")
        slugs.add(slug)
    return slugs


def test_agents_policy_pointer_and_links_resolve():
    authoritative_policy = REPO_ROOT / "docs" / "AGENTS_POLICY.md"
    pointer_policy = REPO_ROOT / "docs" / "ci" / "AGENTS_POLICY.md"
    workflow_system = REPO_ROOT / "docs" / "ci" / "WORKFLOW_SYSTEM.md"

    policy_text = authoritative_policy.read_text(encoding="utf-8")
    pointer_text = pointer_policy.read_text(encoding="utf-8")
    workflow_system_text = workflow_system.read_text(encoding="utf-8")

    # Authoritative policy retains protection, override, and required-check sections.
    for expected in (
        "agents-63-issue-intake.yml",
        "agents-keepalive-loop.yml",
        "agents-guard.yml",
        "agents:allow-change",
        "uses: owner/action@ref",
        "Dependabot",
        "Renovate",
        "## Protection layers",
        "## Required checks and status contexts",
        "## How to verify required checks",
        "## Allowlisted change reasons and label process",
        "## Emergency override procedure",
        "## Verification checklist",
    ):
        assert expected in policy_text

    # Pointer file resolves to authoritative policy and drops divergent text.
    assert "[`docs/AGENTS_POLICY.md`](../AGENTS_POLICY.md)" in pointer_text
    assert "single dispatch surface for all consumer" not in pointer_text
    assert "Agents 63 – ChatGPT issue sync" not in pointer_text

    link_re = re.compile(r"\]\(([^)]+)\)")
    for source_doc, source_text in (
        (pointer_policy, pointer_text),
        (authoritative_policy, policy_text),
    ):
        for target in link_re.findall(source_text):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            path_part, _, fragment = target.partition("#")
            target_path = (
                (source_doc.parent / path_part).resolve() if path_part else source_doc.resolve()
            )
            assert target_path.is_file(), f"{source_doc}: unresolved link target {target}"
            if fragment and target_path.suffix == ".md":
                slugs = _heading_slugs(target_path.read_text(encoding="utf-8"))
                assert (
                    fragment in slugs
                ), f"{source_doc}: unresolved heading #{fragment} in {target_path}"

    # Verify all AGENTS_POLICY links in docs/ci/WORKFLOW_SYSTEM.md resolve (file + fragment).
    policy_links = [
        target for target in link_re.findall(workflow_system_text) if "AGENTS_POLICY.md" in target
    ]
    assert policy_links
    for target in policy_links:
        path_part, _, fragment = target.partition("#")
        target_path = (workflow_system.parent / path_part).resolve()
        assert target_path == authoritative_policy.resolve()
        if fragment:
            assert fragment in _heading_slugs(policy_text)


def _run_attribution_eval(payload, guard_path=".github/scripts/agents-guard-readonly-eval.js"):
    script = """
const fs = require('fs');
const path = require('path');
const input = JSON.parse(fs.readFileSync(0, 'utf-8'));
const { evaluatePullRequestAttribution } = require(path.resolve(process.cwd(), process.argv[1]));
try {
  const result = evaluatePullRequestAttribution(input);
  process.stdout.write(JSON.stringify({ ok: true, result }));
} catch (error) {
  process.stdout.write(JSON.stringify({ ok: false, message: error.message }));
}
"""
    completed = subprocess.run(
        ["node", "-e", script, guard_path],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        cwd=REPO_ROOT,
        check=True,
    )
    return json.loads(completed.stdout)


@skip_if_no_node
def test_same_head_routing_label_attribution_and_controls():
    guard_path = ".github/scripts/agents-guard-readonly-eval.js"
    shared_guard = REPO_ROOT / ".github/scripts/agents-guard.js"
    template_guard = REPO_ROOT / "templates/consumer-repo/.github/scripts/agents-guard.js"
    assert shared_guard.read_bytes() == template_guard.read_bytes()
    registry_text = (REPO_ROOT / ".github/agents/registry.yml").read_text(encoding="utf-8")
    head_sha = "92590e3ea1d01c48c24b4f79cd2bf62304db44fe"
    base_sha = "3124550aefb1e4bcefc0c9df03c5c78cfd8ba697"
    pr = {
        "number": 5664,
        "state": "open",
        "changed_files": 1,
        "user": {"login": "stranske"},
        "author_association": "OWNER",
        "head": {
            "sha": head_sha,
            "repo": {"id": 1117447156, "full_name": "stranske/Workflows"},
        },
        "base": {
            "ref": "main",
            "sha": base_sha,
            "repo": {"id": 1117447156, "full_name": "stranske/Workflows", "default_branch": "main"},
        },
    }

    # Same-head routing-label change produces exact policy receipt.
    positive = _run_attribution_eval(
        {
            "pr": pr,
            "files": [{"filename": "docs/guide.md", "status": "modified"}],
            "labels": [{"name": "agent:codex"}],
            "reviews": [],
            "codeownersContent": CODEOWNERS_SAMPLE,
            "registryText": registry_text,
            "expectedPrNumber": 5664,
            "expectedHeadSha": head_sha,
            "expectedBaseSha": base_sha,
            "expectedRepository": "stranske/Workflows",
            "actor": "stranske",
            "requireActor": True,
        },
        guard_path=guard_path,
    )
    assert positive["ok"] is True
    assert positive["result"]["eligible"] is True
    assert positive["result"]["blocked"] is False
    assert positive["result"]["state"] == "success"
    assert "[guard-pr:5664]" in positive["result"]["description"]
    assert (
        "[guard-policy-sha256:c452d2e1354da626e39606d53f8d0a7ed810181ce30d59b21051fed08695779b]"
        in positive["result"]["description"]
    )

    # Protected-file removal cannot produce a successful current verdict.
    removed = _run_attribution_eval(
        {
            "pr": pr,
            "files": [{"filename": ".github/workflows/agents-guard.yml", "status": "removed"}],
            "labels": [{"name": "agent:codex"}],
            "reviews": [{"user": {"login": "stranske"}, "state": "APPROVED"}],
            "codeownersContent": CODEOWNERS_SAMPLE,
            "registryText": registry_text,
            "expectedHeadSha": head_sha,
            "actor": "stranske",
            "requireActor": True,
        },
        guard_path=guard_path,
    )
    assert removed["ok"] is True
    assert removed["result"]["blocked"] is True
    assert removed["result"]["state"] == "failure"
    assert "guard-policy-sha256" not in removed["result"]["description"]

    # Closed PR, superseded head, and stale label snapshot are rejected.
    for mutation, expected_error in (
        ({"pr": {**pr, "state": "closed"}}, "not open"),
        ({"expectedHeadSha": "a" * 40}, "superseded"),
        ({"expectedLabels": []}, "stale input"),
        ({"files": []}, "incomplete"),
    ):
        rejected = _run_attribution_eval(
            {
                "pr": pr,
                "files": [{"filename": "docs/guide.md", "status": "modified"}],
                "labels": [{"name": "agent:codex"}],
                "registryText": registry_text,
                "expectedHeadSha": head_sha,
                "actor": "stranske",
                "requireActor": True,
                **mutation,
            },
            guard_path=guard_path,
        )
        assert rejected["ok"] is False
        assert expected_error in rejected["message"]

    # Fork PR attribution stays distinguishable and enforces CODEOWNER approval on control files.
    fork_pr = {
        **pr,
        "user": {"login": "contributor"},
        "author_association": "NONE",
        "head": {"sha": head_sha, "repo": {"id": 999, "full_name": "contributor/Workflows"}},
    }
    fork_result = _run_attribution_eval(
        {
            "pr": fork_pr,
            "files": [{"filename": "docs/guide.md", "status": "modified"}],
            "labels": [{"name": "agent:gemini"}],
            "registryText": registry_text,
            "expectedHeadSha": head_sha,
            "actor": "stranske",
            "requireActor": True,
        },
        guard_path=guard_path,
    )
    assert fork_result["ok"] is True
    assert fork_result["result"]["eligible"] is True
    assert fork_result["result"]["attribution"]["sameRepository"] is False
    assert fork_result["result"]["state"] == "success"

    unapproved_fork_control = _run_attribution_eval(
        {
            "pr": fork_pr,
            "files": [{"filename": ".github/scripts/helper.js", "status": "modified"}],
            "labels": [{"name": "agent:gemini"}],
            "reviews": [],
            "codeownersContent": ".github/workflows/** @stranske\n.github/scripts/** @stranske\n",
            "registryText": registry_text,
            "expectedHeadSha": head_sha,
            "actor": "stranske",
            "requireActor": True,
        },
        guard_path=guard_path,
    )
    assert unapproved_fork_control["ok"] is True
    assert unapproved_fork_control["result"]["blocked"] is True
    assert unapproved_fork_control["result"]["state"] == "failure"

    approved_fork_control = _run_attribution_eval(
        {
            "pr": fork_pr,
            "files": [{"filename": ".github/scripts/helper.js", "status": "modified"}],
            "labels": [{"name": "agent:gemini"}],
            "reviews": [
                {"user": {"login": "stranske"}, "state": "APPROVED", "commit_id": head_sha}
            ],
            "codeownersContent": ".github/workflows/** @stranske\n.github/scripts/** @stranske\n",
            "registryText": registry_text,
            "expectedHeadSha": head_sha,
            "actor": "stranske",
            "requireActor": True,
        },
        guard_path=guard_path,
    )
    assert approved_fork_control["ok"] is True
    assert approved_fork_control["result"]["blocked"] is False
    assert approved_fork_control["result"]["state"] == "success"

    # Both ordinary Guard definitions must match their reviewed, checked-in fingerprints.
    workflow_name = ".github/workflows/agents-guard.yml"
    template_name = f"templates/consumer-repo/{workflow_name}"
    allowlist = read_allowlist(REPO_ROOT / "config/template-drift-allowlist.txt")
    assert allowlist.allows(
        main_path=workflow_name,
        template_path=template_name,
        main_text=(REPO_ROOT / workflow_name).read_text(encoding="utf-8"),
        template_text=(REPO_ROOT / template_name).read_text(encoding="utf-8"),
    )

    protected_reviews = _run_attribution_eval(
        {
            "pr": {
                **pr,
                "user": {"login": "contributor"},
                "author_association": "NONE",
                "changed_files": 1,
            },
            "files": [{"filename": ".github/workflows/agents-foo.yml", "status": "modified"}],
            "labels": [],
            "reviews": [
                {"user": {"login": "stranske"}, "state": "APPROVED"},
                {"user": {"login": "stranske"}, "state": "COMMENTED"},
            ],
            "codeownersContent": ".github/workflows/agents-foo.yml @stranske\n",
            "registryText": registry_text,
            "expectedHeadSha": head_sha,
            "actor": "stranske",
            "requireActor": True,
        },
        guard_path=guard_path,
    )
    assert protected_reviews["ok"] is True
    assert protected_reviews["result"]["blocked"] is False
    assert protected_reviews["result"]["state"] == "success"

    for revoking_state in ("CHANGES_REQUESTED", "DISMISSED"):
        revoked = _run_attribution_eval(
            {
                "pr": {
                    **pr,
                    "user": {"login": "contributor"},
                    "author_association": "NONE",
                    "changed_files": 1,
                },
                "files": [{"filename": ".github/workflows/agents-foo.yml", "status": "modified"}],
                "labels": [],
                "reviews": [
                    {"user": {"login": "stranske"}, "state": "APPROVED"},
                    {"user": {"login": "stranske"}, "state": revoking_state},
                ],
                "codeownersContent": ".github/workflows/agents-foo.yml @stranske\n",
                "registryText": registry_text,
                "expectedHeadSha": head_sha,
                "actor": "stranske",
                "requireActor": True,
            },
            guard_path=guard_path,
        )
        assert revoked["ok"] is True
        assert revoked["result"]["blocked"] is True
        assert revoked["result"]["state"] == "failure"
