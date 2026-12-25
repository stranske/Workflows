#!/usr/bin/env python3
"""Build bounded docs-drift repair plans from existing drift detectors.

This is the missing "fix-agent" layer for docs drift: it does not perform a
new semantic scan and it does not edit files. It composes the deterministic
docs-drift check plus an optional weekly ``docs-drift-scan.json`` export into
small repair batches with:

- an agent prompt for opening a focused fix PR
- an agent-ready GitHub issue body
- a local verification checklist

Default mode is read-only. ``--apply`` creates one issue per repair batch and
never edits repository files. ``--worst-page`` makes one batch per page, the page
with the most findings first, and ``--apply`` then files only that page's repair,
and only while the repository has no docs-drift repair issue open.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import check_docs_drift  # noqa: E402

_OSERROR_VALUE_RUNTIME_JSON_ERRORS = (OSError, ValueError, RuntimeError, json.JSONDecodeError)
_OSERROR_SUBPROCESS_ERRORS = (OSError, subprocess.TimeoutExpired)
_TYPE_VALUE_ERRORS = (TypeError, ValueError)


DEFAULT_REPO = "stranske/Workflows"
DEFAULT_MAX_PER_BATCH = 8
DEFAULT_DOCS_CONFIG = Path("config/source_of_truth_docs.yml")
REPAIR_TITLE_PREFIX = "[Docs Drift] Repair "


@dataclass(frozen=True)
class Finding:
    source: str
    kind: str
    doc_path: str
    target: str
    detail: str
    classification: str = ""
    authoritative_source: str = ""


@dataclass(frozen=True)
class RepairBatch:
    batch_id: str
    findings: tuple[Finding, ...]


def detect_repo_root(cwd: Path | None = None) -> Path:
    """Find the git root, falling back to the current directory."""
    probe = cwd or Path.cwd()
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            check=False,
            cwd=probe,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except _OSERROR_SUBPROCESS_ERRORS:
        result = None
    if result and result.returncode == 0 and result.stdout.strip():
        return Path(result.stdout.strip()).resolve()
    return probe.resolve()


def detect_repo_slug(repo_root: Path) -> str | None:
    """Return the GitHub origin slug when available."""
    try:
        result = subprocess.run(
            ["git", "config", "--get", "remote.origin.url"],
            check=False,
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except _OSERROR_SUBPROCESS_ERRORS:
        return None
    match = re.search(r"github\.com[/:]([^/]+)/([^/]+?)(?:\.git)?$", result.stdout.strip())
    return f"{match.group(1)}/{match.group(2)}" if match else None


def detect_configured_repo(repo_root: Path) -> str | None:
    """Infer a registered repo from its configured local checkout name.

    Consumer checkouts occasionally use a non-GitHub origin (for example, a
    local mirror), so remote parsing alone must not silently fall back to the
    Workflows default configuration.
    """
    config_path = repo_root / DEFAULT_DOCS_CONFIG
    if not config_path.is_file():
        return None
    try:
        data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid docs config YAML: {exc}") from exc
    repos = data.get("repos", {}) if isinstance(data, Mapping) else {}
    if not isinstance(repos, Mapping):
        return None
    matches = [
        str(slug)
        for slug, entry in repos.items()
        if isinstance(entry, Mapping) and str(entry.get("local_path") or "") == repo_root.name
    ]
    return matches[0] if len(matches) == 1 else None


def _doc_from_detail(detail: str) -> str:
    match = re.search(r"Referenced in ([^`]+)$", detail or "")
    if match:
        return match.group(1).strip()
    return "docs/ci/WORKFLOWS.md"


def findings_from_deterministic_report(report: dict[str, Any]) -> list[Finding]:
    """Map ``check_docs_drift.build_report`` output into repair findings."""
    findings: list[Finding] = []
    for row in report.get("drift") or []:
        if not isinstance(row, dict):
            continue
        kind = str(row.get("type") or "")
        path = str(row.get("path") or "")
        detail = str(row.get("detail") or "")
        doc_path = (
            _doc_from_detail(detail) if kind == "dangling_reference" else "docs/ci/WORKFLOWS.md"
        )
        findings.append(
            Finding(
                source="deterministic",
                kind=kind,
                doc_path=doc_path,
                target=path,
                detail=detail,
                classification=kind,
                authoritative_source=path,
            )
        )
    return findings


def findings_from_scan_json(payload: dict[str, Any], *, repo: str) -> list[Finding]:
    """Extract stale/contradictory semantic drift from docs-drift-scan JSON."""
    if not isinstance(payload, Mapping):
        raise ValueError("scan JSON must contain a top-level mapping")
    findings: list[Finding] = []
    for bucket in payload.get("by_repo") or []:
        if not isinstance(bucket, dict) or bucket.get("repo") != repo:
            continue
        for row in bucket.get("drift_instances") or []:
            if not isinstance(row, dict):
                continue
            classification = str(row.get("classification") or "")
            if classification not in {"stale", "contradictory"}:
                continue
            claim = str(row.get("claim") or "").strip()
            doc_path = str(row.get("doc_path") or "").strip() or "<unknown-doc>"
            findings.append(
                Finding(
                    source="semantic-scan",
                    kind="semantic_drift",
                    doc_path=doc_path,
                    target=claim[:160] or doc_path,
                    detail=claim,
                    classification=classification,
                    authoritative_source=str(row.get("authoritative_source") or "").strip(),
                )
            )
    return findings


def _finding_identity(finding: Finding) -> str:
    """Return the full stable identity while allowing bounded display targets."""
    if finding.source == "semantic-scan":
        return finding.detail.strip() or finding.target.strip()
    return finding.target.strip()


def dedupe_findings(findings: Sequence[Finding]) -> list[Finding]:
    """Collapse obvious duplicates while preferring deterministic findings."""
    priority = {"deterministic": 0, "semantic-scan": 1}
    ordered = sorted(
        findings, key=lambda f: (priority.get(f.source, 9), f.doc_path, f.kind, f.target)
    )
    seen: set[tuple[str, str, str]] = set()
    deterministic_targets: set[tuple[str, str, str]] = set()
    out: list[Finding] = []
    for finding in ordered:
        target_key = (
            finding.doc_path.strip().lower(),
            finding.kind.strip().lower(),
            finding.target.strip().lower(),
        )
        if finding.source == "semantic-scan" and target_key in deterministic_targets:
            continue
        key = (
            finding.doc_path.strip().lower(),
            finding.kind.strip().lower(),
            _finding_identity(finding).lower(),
        )
        if key in seen:
            continue
        seen.add(key)
        if finding.source == "deterministic":
            deterministic_targets.add(target_key)
        out.append(finding)
    return sorted(out, key=lambda f: (f.doc_path, f.source, f.kind, f.target))


def batch_findings(
    findings: Sequence[Finding],
    *,
    max_per_batch: int = DEFAULT_MAX_PER_BATCH,
) -> list[RepairBatch]:
    if max_per_batch <= 0:
        raise ValueError("max_per_batch must be positive")
    unique = dedupe_findings(findings)
    # ``check_docs_drift --only`` selects deterministic findings by target path.
    # Keep every occurrence of one deterministic target atomic so a bounded
    # batch never fails because the same target is still cited by another doc
    # assigned to a different batch.
    groups: list[list[Finding]] = []
    group_indexes: dict[tuple[str, str], int] = {}
    for finding in unique:
        key = (
            ("deterministic-target", finding.target.strip().lower())
            if finding.source == "deterministic"
            else (
                "finding",
                "\0".join(
                    (
                        finding.source,
                        finding.kind,
                        finding.doc_path,
                        _finding_identity(finding),
                    )
                ).lower(),
            )
        )
        if key not in group_indexes:
            group_indexes[key] = len(groups)
            groups.append([])
        groups[group_indexes[key]].append(finding)

    batches: list[RepairBatch] = []
    chunk: list[Finding] = []
    for group in groups:
        if chunk and len(chunk) + len(group) > max_per_batch:
            batches.append(
                RepairBatch(batch_id=f"docs-drift-{len(batches) + 1:02d}", findings=tuple(chunk))
            )
            chunk = []
        chunk.extend(group)
    if chunk:
        batches.append(
            RepairBatch(batch_id=f"docs-drift-{len(batches) + 1:02d}", findings=tuple(chunk))
        )
    return batches


# A file name that says the page records one moment (a PR's evaluation, an issue's plan, a dated
# test note, a progress log): it cites files as they were, so "repairing" it would rewrite history.
# The same rule HISTORICAL_DOC_DIRS applies to whole directories.
DATED_RECORD_NAME = re.compile(
    r"(?:^|[_-])(?:PR[_-]?\d+|issue[_-]?\d+|round[_-]?\d+)(?=[_.-])"
    r"|20\d\d-\d\d|progress[_-]?log",
    re.IGNORECASE,
)


def split_dated_records(findings: Sequence[Finding]) -> tuple[list[Finding], list[Finding]]:
    """(findings on living pages, findings on pages whose name marks a dated record)."""
    living: list[Finding] = []
    dated: list[Finding] = []
    for finding in findings:
        name = Path(finding.doc_path).name
        (dated if DATED_RECORD_NAME.search(name) else living).append(finding)
    return living, dated


def page_batches(findings: Sequence[Finding]) -> list[RepairBatch]:
    """One batch per page, the page with the most findings first (ties by path)."""
    pages: dict[str, list[Finding]] = {}
    for finding in dedupe_findings(findings):
        pages.setdefault(finding.doc_path, []).append(finding)
    ordered = sorted(pages.items(), key=lambda item: (-len(item[1]), item[0]))
    return [
        RepairBatch(batch_id=f"docs-drift-{index:02d}", findings=tuple(rows))
        for index, (_, rows) in enumerate(ordered, start=1)
    ]


def _docs_arg(docs: Sequence[str] | None) -> str:
    if not docs:
        return ""
    return " --docs " + " ".join(shlex.quote(doc) for doc in docs)


def _only_arg(findings: Sequence[Finding] | None) -> str:
    if not findings:
        return ""
    targets = sorted({finding.target for finding in findings if finding.source == "deterministic"})
    if not targets:
        return ""
    return " --only " + " ".join(shlex.quote(target) for target in targets)


def verification_commands(
    docs: Sequence[str] | None = None, findings: Sequence[Finding] | None = None
) -> tuple[str, ...]:
    """Commands that must pass after a single repair batch."""
    docs_arg = _docs_arg(docs)
    only_arg = _only_arg(findings)
    commands: list[str] = []
    if findings is None or any(finding.source == "deterministic" for finding in findings):
        commands.append(f"python3 scripts/check_docs_drift.py --json{docs_arg}{only_arg}")
    commands.append(
        "python3 -m py_compile scripts/check_docs_drift.py scripts/docs_drift_fix_agent.py"
    )
    return tuple(commands)


def semantic_verification_requirements(
    findings: Sequence[Finding] | None = None,
) -> tuple[str, ...]:
    """Return required human evidence for semantic-only drift findings.

    The deterministic checker cannot prove that a stale or contradictory claim
    was repaired. Keep that limitation explicit in every generated artifact so
    a green deterministic command cannot satisfy a semantic repair by itself.
    """
    requirements: list[str] = []
    for finding in findings or ():
        if finding.source != "semantic-scan":
            continue
        source = finding.authoritative_source or "the authoritative implementation"
        requirement = (
            f"Manually compare `{finding.doc_path}` claim `{finding.target}` against "
            f"`{source}` and record the before/after evidence in the pull request body."
        )
        if requirement not in requirements:
            requirements.append(requirement)
    return tuple(requirements)


def informational_commands(docs: Sequence[str] | None = None) -> tuple[str, ...]:
    """Commands that refresh full-plan context but may still report other batches."""
    docs_arg = _docs_arg(docs)
    return (f"python3 scripts/docs_drift_fix_agent.py --repo-root . --json{docs_arg}",)


def _finding_line(finding: Finding) -> str:
    suffix = f" ({finding.classification})" if finding.classification else ""
    source = f"; source={finding.authoritative_source}" if finding.authoritative_source else ""
    return (
        f"- `{finding.doc_path}`: {finding.kind}{suffix}; target `{finding.target}`; "
        f"{finding.detail}{source}"
    )


def build_repair_prompt(
    batch: RepairBatch,
    *,
    repo: str = DEFAULT_REPO,
    checks: Sequence[str] | None = None,
    informational_checks: Sequence[str] | None = None,
) -> str:
    finding_lines = "\n".join(_finding_line(finding) for finding in batch.findings)
    check_lines = "\n".join(
        f"- `{cmd}`" for cmd in (checks or verification_commands(findings=batch.findings))
    )
    info_lines = "\n".join(
        f"- `{cmd}`" for cmd in (informational_checks or informational_commands())
    )
    semantic_lines = "\n".join(
        f"- {requirement}" for requirement in semantic_verification_requirements(batch.findings)
    )
    semantic_section = (
        f"\nRequired semantic evidence:\n{semantic_lines}\n" if semantic_lines else ""
    )
    return f"""You are repairing documentation drift in {repo}.

Goal: open one focused docs-only fix PR for repair batch `{batch.batch_id}`.

Findings to repair:
{finding_lines}

Rules:
- Fix the documentation to match the current repository tree unless the finding names a stronger source of truth.
- Keep edits narrow. Do not rewrite whole documents or introduce new design content.
- Do not change workflows, scripts, templates, generated files, or consumer repositories in this batch.
- Cite exact file paths in the PR body and include the verification commands you ran.

Required verification before opening the PR:
{check_lines}
{semantic_section}

Informational full-plan refresh:
{info_lines}

Deliverable:
- Commit the docs-only changes.
- Push a branch.
- Open a PR titled `[Docs Drift] Repair {batch.batch_id}`.
"""


def build_pr_plan(
    batch: RepairBatch,
    *,
    checks: Sequence[str] | None = None,
    informational_checks: Sequence[str] | None = None,
) -> str:
    doc_paths = sorted({finding.doc_path for finding in batch.findings})
    check_lines = "\n".join(
        f"- [ ] `{cmd}`" for cmd in (checks or verification_commands(findings=batch.findings))
    )
    info_lines = "\n".join(
        f"- [ ] `{cmd}`" for cmd in (informational_checks or informational_commands())
    )
    semantic_lines = "\n".join(
        f"- [ ] {requirement}" for requirement in semantic_verification_requirements(batch.findings)
    )
    semantic_section = f"\n## Semantic Evidence\n{semantic_lines}\n" if semantic_lines else ""
    findings = "\n".join(_finding_line(finding) for finding in batch.findings)
    docs = "\n".join(f"- [ ] `{doc}`" for doc in doc_paths)
    return f"""# Docs Drift Repair Plan: {batch.batch_id}

## Scope
{docs}

## Findings
{findings}

## Verification
{check_lines}
{semantic_section}

## Informational Refresh
{info_lines}
"""


def build_issue_body(
    batch: RepairBatch,
    *,
    repo: str = DEFAULT_REPO,
    checks: Sequence[str] | None = None,
    informational_checks: Sequence[str] | None = None,
) -> str:
    findings = "\n".join(_finding_line(finding) for finding in batch.findings)
    docs = sorted({finding.doc_path for finding in batch.findings})
    docs_tasks = "\n".join(
        f"- [ ] Update `{doc}` so its cited claims match the current tree." for doc in docs
    )
    edited_docs = ", ".join(f"`{doc}`" for doc in docs)
    check_items = "\n".join(
        f"- [ ] `{cmd}` passes after the repair."
        for cmd in (checks or verification_commands(findings=batch.findings))
    )
    semantic_items = "\n".join(
        f"- [ ] {requirement}" for requirement in semantic_verification_requirements(batch.findings)
    )
    info_items = "\n".join(
        f"- [ ] `{cmd}` was reviewed for remaining non-batch findings."
        for cmd in (informational_checks or informational_commands())
    )
    evidence = "\n".join(
        f"- `{finding.doc_path}` -> `{finding.target}` ({finding.source}/{finding.kind})"
        for finding in batch.findings
    )
    return f"""## Why
The docs-drift fix-agent found source-of-truth documentation claims that no longer match current repository state in `{repo}`. Stale operational docs mislead agents and humans during workflow maintenance.

## Scope
Repair only the docs named in this issue for batch `{batch.batch_id}`:

{findings}

## Non-Goals
- Do not change workflow YAML, scripts, templates, generated artifacts, or consumer repositories.
- Do not broaden the docs or rewrite unrelated sections.
- Do not resolve findings outside this batch.

## Tasks
{docs_tasks}
- [ ] Tie every edit in {edited_docs} to one listed finding and preserve unrelated wording.
- [ ] Include the relevant before/after claim in the pull request body.
- [ ] Run `scripts/check_docs_drift.py` and the compile check exactly as the Acceptance Criteria give them.
- [ ] Rerun `scripts/docs_drift_fix_agent.py` without `--apply` and read its plan as informational context.

## Acceptance Criteria
{check_items}
{semantic_items}
- [ ] The pull request changes only documentation files for this batch.
- [ ] The PR body lists each repaired finding and the source used to verify it.

## Informational Checks
These commands may still report findings for other batches and should not block this batch once the required checks pass:

{info_items}

## Implementation Notes
Use `scripts/docs_drift_fix_agent.py` output for the repair prompt and plan. Evidence trace:

{evidence}
"""


def load_scan_json(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"by_repo": []}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError("scan JSON must contain a top-level mapping")
    return dict(payload)


def default_docs_from_config(repo_root: Path, *, repo: str = DEFAULT_REPO) -> list[str]:
    config_path = repo_root / DEFAULT_DOCS_CONFIG
    if not config_path.is_file():
        return [doc for doc in check_docs_drift.DEFAULT_DOCS if (repo_root / doc).is_file()]
    try:
        data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid docs config YAML: {exc}") from exc
    if not isinstance(data, Mapping):
        raise ValueError("docs config must contain a top-level mapping")
    repos = data.get("repos", {})
    if repos is None:
        repos = {}
    if not isinstance(repos, Mapping):
        raise ValueError("docs config 'repos' must be a mapping")
    repo_config = repos.get(repo, {})
    if repo_config is None:
        repo_config = {}
    if not isinstance(repo_config, Mapping):
        raise ValueError(f"docs config entry for {repo!r} must be a mapping")
    consumer_config = data.get("consumer", {})
    if consumer_config is None:
        consumer_config = {}
    if not isinstance(consumer_config, Mapping):
        raise ValueError("docs config 'consumer' must be a mapping")
    raw_docs = repo_config.get("docs") or consumer_config.get("docs") or []
    if not isinstance(raw_docs, list):
        raise ValueError("docs config 'docs' must be a list")
    docs: list[str] = []
    missing: list[str] = []
    for item in raw_docs:
        if not isinstance(item, Mapping) or not item.get("path"):
            continue
        configured = Path(str(item["path"]))
        resolved = configured
        if item.get("case_insensitive") is True:
            parent = repo_root / configured.parent
            matches = (
                [
                    candidate
                    for candidate in parent.iterdir()
                    if candidate.name.casefold() == configured.name.casefold()
                ]
                if parent.is_dir()
                else []
            )
            if len(matches) == 1 and matches[0].is_file():
                resolved = configured.parent / matches[0].name
        if (repo_root / resolved).is_file():
            docs.append(resolved.as_posix())
        else:
            missing.append(configured.as_posix())
    candidates = docs or list(check_docs_drift.DEFAULT_DOCS)
    if raw_docs and missing:
        raise FileNotFoundError(f"configured docs not found for {repo}: {', '.join(missing)}")
    return [doc for doc in candidates if (repo_root / doc).is_file()]


def all_markdown_docs(repo_root: Path, *, repo: str = DEFAULT_REPO) -> list[str]:
    """The configured docs plus every living Markdown file under docs/ (see HISTORICAL_DOC_DIRS).

    The configured list names the operational entry points; drift elsewhere under docs/ (guides,
    contracts, plans) is just as real and was invisible to a configured-only scan (Maint 87 planned
    0 findings for three weeks while 8 removed files were still cited, 2026-12-09).
    """
    docs = list(default_docs_from_config(repo_root, repo=repo))
    docs_dir = repo_root / "docs"
    if docs_dir.is_dir():
        for path in sorted(docs_dir.rglob("*.md")):
            rel = path.relative_to(repo_root)
            if HISTORICAL_DOC_DIRS.intersection(rel.parts[1:-1]):
                continue
            if rel.as_posix() not in docs:
                docs.append(rel.as_posix())
    return docs


# Directories under docs/ that hold dated records rather than living documentation: archives,
# per-issue evidence and verification snapshots, analyses, reports and design proposals. They cite
# files as they were when written, and the source-of-truth config excludes them for that reason, so
# "repairing" them would rewrite history. (A first whole-tree scan, 2026-12-09, found 44 dangling
# references, most in docs/evidence/issue-*/ snapshots.)
HISTORICAL_DOC_DIRS = frozenset(
    {
        "archive",
        "evidence",
        "reverification",
        "verification",
        "validation",
        "reports",
        "analysis",
        "plans",
    }
)

HISTORY_FILTER_REASON = "target never existed in this repository's git history"


def filter_by_history(
    findings: Sequence[Finding], repo_root: Path
) -> tuple[list[Finding], list[Finding]]:
    """Keep a dangling reference only if its target once existed in this repository.

    A target that existed and was removed is drift: the doc cites something that is gone. A target
    that never existed here is usually a path in another repository or a planned file, which a
    docs repair inside this repository cannot settle. Other finding kinds pass through unchanged.

    A shallow clone cannot answer, and "cannot answer" must never read as "never existed", so it
    raises instead of dropping every finding.
    """
    shallow = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--is-shallow-repository"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if shallow.returncode != 0:
        raise RuntimeError(f"git history unavailable: {shallow.stderr.strip()}")
    if shallow.stdout.strip() == "true":
        raise RuntimeError("git history unavailable: shallow clone (check out with fetch-depth 0)")
    kept: list[Finding] = []
    dropped: list[Finding] = []
    for finding in findings:
        if finding.kind != "dangling_reference":
            kept.append(finding)
            continue
        result = subprocess.run(
            [
                "git",
                "-C",
                str(repo_root),
                "log",
                "--all",
                "-1",
                "--format=%H",
                "--",
                finding.target,
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        if result.returncode != 0:
            raise RuntimeError(f"git log failed for {finding.target}: {result.stderr.strip()}")
        (kept if result.stdout.strip() else dropped).append(finding)
    return kept, dropped


def collect_findings(
    *,
    repo_root: Path,
    repo: str,
    docs: Sequence[str] | None = None,
    scan_json: Path | None = None,
) -> list[Finding]:
    docs_to_scan = (
        list(docs) if docs is not None else default_docs_from_config(repo_root, repo=repo)
    )
    deterministic = check_docs_drift.build_report(
        check_docs_drift.check_docs_drift(repo_root, docs_to_scan)
    )
    findings = findings_from_deterministic_report(deterministic)
    if scan_json is not None:
        findings.extend(findings_from_scan_json(load_scan_json(scan_json), repo=repo))
    return dedupe_findings(findings)


def build_plan(
    *,
    repo_root: Path,
    repo: str,
    docs: Sequence[str] | None = None,
    scan_json: Path | None = None,
    max_per_batch: int = DEFAULT_MAX_PER_BATCH,
    all_docs: bool = False,
    require_history: bool = False,
    worst_page: bool = False,
) -> dict[str, Any]:
    if docs is not None:
        docs_to_scan = list(docs)
    elif all_docs:
        docs_to_scan = all_markdown_docs(repo_root, repo=repo)
    else:
        docs_to_scan = default_docs_from_config(repo_root, repo=repo)
    findings = collect_findings(
        repo_root=repo_root, repo=repo, docs=docs_to_scan, scan_json=scan_json
    )
    history_filtered: list[Finding] = []
    if require_history:
        findings, history_filtered = filter_by_history(findings, repo_root)
    dated: list[Finding] = []
    if worst_page:
        living, dated = split_dated_records(findings)
        batches = page_batches(living)
    else:
        batches = batch_findings(findings, max_per_batch=max_per_batch)

    def issue_title(batch: RepairBatch) -> str:
        what = batch.findings[0].doc_path if worst_page else batch.batch_id
        return f"{REPAIR_TITLE_PREFIX}{what}"

    def batch_docs(batch: Any) -> list[str]:
        # A whole-docs scan would otherwise paste every scanned doc into each batch's commands, and
        # a page's repair is judged on that page alone.
        if not all_docs and not worst_page:
            return docs_to_scan
        return sorted({finding.doc_path for finding in batch.findings})

    return {
        "repo": repo,
        "repo_root": str(repo_root),
        "scope": "all-docs" if all_docs and docs is None else "configured",
        "history_filtered_count": len(history_filtered),
        "history_filtered": [
            {**asdict(finding), "reason": HISTORY_FILTER_REASON} for finding in history_filtered
        ],
        # Counted in finding_count and never filed: skipping a page must not read as repairing it.
        "dated_record_count": len(dated),
        "dated_records": [asdict(finding) for finding in dated],
        "worst_page": worst_page,
        "docs": docs_to_scan,
        "max_per_batch": max_per_batch,
        "finding_count": len(findings),
        "batch_count": len(batches),
        "checks": list(verification_commands(docs_to_scan)),
        "findings": [asdict(finding) for finding in findings],
        "batches": [
            {
                "batch_id": batch.batch_id,
                "findings": [asdict(finding) for finding in batch.findings],
                "semantic_verification": list(semantic_verification_requirements(batch.findings)),
                "repair_prompt": build_repair_prompt(
                    batch,
                    repo=repo,
                    checks=verification_commands(batch_docs(batch), batch.findings),
                    informational_checks=informational_commands(batch_docs(batch)),
                ),
                "issue_title": issue_title(batch),
                "issue_body": build_issue_body(
                    batch,
                    repo=repo,
                    checks=verification_commands(batch_docs(batch), batch.findings),
                    informational_checks=informational_commands(batch_docs(batch)),
                ),
                "pr_plan": build_pr_plan(
                    batch,
                    checks=verification_commands(batch_docs(batch), batch.findings),
                    informational_checks=informational_commands(batch_docs(batch)),
                ),
            }
            for batch in batches
        ],
    }


def write_plan_outputs(plan: dict[str, Any], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    for batch in plan["batches"]:
        batch_id = batch["batch_id"]
        (out_dir / f"{batch_id}-repair-prompt.md").write_text(
            batch["repair_prompt"], encoding="utf-8"
        )
        (out_dir / f"{batch_id}-issue-body.md").write_text(batch["issue_body"], encoding="utf-8")
        (out_dir / f"{batch_id}-pr-plan.md").write_text(batch["pr_plan"], encoding="utf-8")


def open_repairs(repo: str) -> list[dict[str, Any]]:
    """The repository's open docs-drift repair issues, by title. Raises when the read fails:
    "cannot tell" must never read as "none open"."""
    result = subprocess.run(
        ["gh", "issue", "list", "--repo", repo, "--state", "open", "--label", "documentation"]
        + ["--limit", "200", "--json", "number,title,url,createdAt"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"gh issue list failed: {result.stderr.strip()}")
    rows = json.loads(result.stdout or "[]")
    if not isinstance(rows, list):
        raise ValueError("gh issue list returned a non-list payload")
    return [row for row in rows if str(row.get("title") or "").startswith(REPAIR_TITLE_PREFIX)]


def apply_worst_page(
    plan: dict[str, Any], *, priority_label: str | None = None
) -> list[dict[str, Any]]:
    """File the first page's repair, unless a repair is already open here (one at a time).

    What clears the hold is that issue closing: its merged PR, or the lanes' own closing of an
    untouched parked item after 30 days. Neither needs this job. The result names the open issue,
    since when, and how many pages wait behind it."""
    if not plan["batches"]:
        return []
    waiting = open_repairs(plan["repo"])
    if waiting:
        oldest = min(waiting, key=lambda row: str(row.get("createdAt") or ""))
        return [
            {
                "batch_id": batch["batch_id"],
                "disposition": "waiting-for-open-repair",
                "returncode": 0,
                "stdout": str(oldest.get("url") or ""),
                "open_since": str(oldest.get("createdAt") or ""),
                "pages_waiting": len(plan["batches"]),
                "stderr": "",
            }
            for batch in plan["batches"][:1]
        ]
    return apply_issues({**plan, "batches": plan["batches"][:1]}, priority_label=priority_label)


def apply_issues(
    plan: dict[str, Any], *, priority_label: str | None = None
) -> list[dict[str, Any]]:
    created: list[dict[str, Any]] = []
    existing_by_marker: dict[str, tuple[str, str]] = {}
    legacy_markers = _legacy_markers_by_finding(plan)
    for batch in plan["batches"]:
        serialized_findings = batch.get("findings") or []
        findings = tuple(Finding(**finding) for finding in serialized_findings)
        legacy_issue_body = str(batch["issue_body"])
        legacy_marker = _legacy_batch_marker(str(batch["issue_title"]), legacy_issue_body)
        markers = [_finding_marker(finding) for finding in findings]
        marker_indexes: dict[str, set[int]] = {legacy_marker: set(range(len(findings)))}
        legacy_finding_markers: set[str] = set()
        for index, finding in enumerate(findings):
            marker_indexes.setdefault(markers[index], set()).add(index)
            legacy_finding_marker = _legacy_v1_finding_marker(finding)
            marker_indexes.setdefault(legacy_finding_marker, set()).add(index)
            if legacy_finding_marker != markers[index]:
                legacy_finding_markers.add(legacy_finding_marker)
            old_marker = legacy_markers.get(finding)
            if old_marker:
                marker_indexes.setdefault(old_marker, set()).add(index)
        if not findings:
            marker_indexes = {legacy_marker: set()}

        covered_markers: dict[str, str] = {}
        covered_indexes: set[int] = set()
        # In worst-page mode apply_worst_page has just read that no repair is open, so no finding can
        # be covered; one search per finding would spend about 100 calls on a 47-finding page.
        for marker, indexes in () if plan.get("worst_page") else marker_indexes.items():
            if marker in existing_by_marker:
                body, url = existing_by_marker[marker]
                matched_indexes = indexes
                if marker in legacy_finding_markers:
                    matched_indexes = {
                        index
                        for index in indexes
                        if _legacy_v1_issue_body_contains_finding(body, findings[index])
                    }
                if matched_indexes or marker not in legacy_finding_markers:
                    covered_markers[marker] = url
                    covered_indexes.update(matched_indexes)
                    continue
            list_result = subprocess.run(
                [
                    "gh",
                    "issue",
                    "list",
                    "--repo",
                    plan["repo"],
                    "--state",
                    "open",
                    "--label",
                    "documentation",
                    "--search",
                    f'"{marker}" in:body',
                    "--limit",
                    "1",
                    "--json",
                    "body,url",
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
            if list_result.returncode != 0:
                raise RuntimeError(f"gh issue list failed: {list_result.stderr.strip()}")
            matches = json.loads(list_result.stdout or "[]")
            if not isinstance(matches, list):
                raise ValueError("gh issue list returned a non-list payload")
            for row in matches:
                body = str(row.get("body") or "") if isinstance(row, Mapping) else ""
                if isinstance(row, Mapping) and marker in body:
                    url = str(row.get("url") or "")
                    matched_indexes = indexes
                    if marker in legacy_finding_markers:
                        matched_indexes = {
                            index
                            for index in indexes
                            if _legacy_v1_issue_body_contains_finding(body, findings[index])
                        }
                    if not matched_indexes and marker in legacy_finding_markers:
                        continue
                    existing_by_marker[marker] = (body, url)
                    covered_markers[marker] = url
                    covered_indexes.update(matched_indexes)
                    break

        uncovered_findings = tuple(
            finding for index, finding in enumerate(findings) if index not in covered_indexes
        )

        if not uncovered_findings and covered_markers:
            created.append(
                {
                    "batch_id": batch["batch_id"],
                    "disposition": "already-open",
                    "returncode": 0,
                    "stdout": "\n".join(sorted(set(covered_markers.values()))),
                    "stderr": "",
                }
            )
            continue

        if findings:
            issue_batch = RepairBatch(
                batch_id=str(batch["batch_id"]),
                findings=uncovered_findings,
            )
            if plan.get("scope") == "all-docs" or plan.get("worst_page"):
                docs = sorted({finding.doc_path for finding in uncovered_findings})
            else:
                docs = plan.get("docs") or sorted(
                    {finding.doc_path for finding in uncovered_findings}
                )
            issue_body = build_issue_body(
                issue_batch,
                repo=plan["repo"],
                checks=verification_commands(docs, uncovered_findings),
                informational_checks=informational_commands(docs),
            )
            issue_markers = [_finding_marker(finding) for finding in uncovered_findings]
        else:
            issue_body = legacy_issue_body
            issue_markers = [legacy_marker]
        result = subprocess.run(
            [
                "gh",
                "issue",
                "create",
                "--repo",
                plan["repo"],
                "--title",
                batch["issue_title"],
                "--body",
                f"{issue_body.rstrip()}\n\n{' '.join(issue_markers)}\n",
                "--label",
                "documentation",
                # The opener orders work by priority:* labels; an issue filed without one is
                # never selected, so a filed repair batch would sit untouched.
                *(["--label", priority_label] if priority_label else []),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        created.append(
            {
                "batch_id": batch["batch_id"],
                "disposition": "created",
                "returncode": result.returncode,
                "stdout": result.stdout.strip(),
                "stderr": result.stderr.strip(),
            }
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"gh issue create failed for {batch['batch_id']}: {result.stderr.strip()}"
            )
    return created


def _finding_marker(finding: Finding) -> str:
    """Return a stable issue marker independent of mutable batch ordering/body text."""
    identity = "\0".join(
        value.strip().lower()
        for value in (
            finding.source,
            finding.kind,
            finding.doc_path,
            _finding_identity(finding),
        )
    )
    digest = hashlib.sha256(identity.encode()).hexdigest()[:16]
    return f"<!-- docs-drift-finding:{digest} -->"


def _legacy_v1_finding_marker(finding: Finding) -> str:
    """Return the target-truncated per-finding marker emitted by the prior release."""
    identity = "\0".join(
        value.strip().lower()
        for value in (finding.source, finding.kind, finding.doc_path, finding.target)
    )
    digest = hashlib.sha256(identity.encode()).hexdigest()[:16]
    return f"<!-- docs-drift-finding:{digest} -->"


def _legacy_v1_issue_body_contains_finding(body: str, finding: Finding) -> bool:
    """Match a shared legacy marker to the exact finding serialized in its issue body."""
    pattern = (
        rf"^- `{re.escape(finding.doc_path)}`: {re.escape(finding.kind)}"
        rf"(?: \([^\r\n]*\))?; target `{re.escape(finding.target)}`; "
        rf"{re.escape(finding.detail)}(?:; source=[^\r\n]*)?$"
    )
    return re.search(pattern, body, flags=re.MULTILINE) is not None


def _legacy_batch_marker(issue_title: str, issue_body: str) -> str:
    """Return the body-derived marker emitted before per-finding identities existed."""
    digest = hashlib.sha256(f"{issue_title}\0{issue_body}".encode()).hexdigest()[:16]
    return f"<!-- docs-drift-fix-agent:{digest} -->"


def _legacy_v1_dedupe_findings(findings: Sequence[Finding]) -> list[Finding]:
    """Reproduce target-truncated dedupe used by legacy body-hash issues."""
    priority = {"deterministic": 0, "semantic-scan": 1}
    ordered = sorted(
        findings, key=lambda f: (priority.get(f.source, 9), f.doc_path, f.kind, f.target)
    )
    seen: set[tuple[str, str, str]] = set()
    out: list[Finding] = []
    for finding in ordered:
        key = (
            finding.doc_path.strip().lower(),
            finding.kind.strip().lower(),
            finding.target.strip().lower(),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(finding)
    return sorted(out, key=lambda f: (f.doc_path, f.source, f.kind, f.target))


def _legacy_v1_issue_body(batch: RepairBatch, *, repo: str, docs: Sequence[str]) -> str:
    """Freeze the pre-per-finding body renderer used to derive legacy markers."""
    finding_lines: list[str] = []
    for finding in batch.findings:
        suffix = f" ({finding.classification})" if finding.classification else ""
        source = f"; source={finding.authoritative_source}" if finding.authoritative_source else ""
        finding_lines.append(
            f"- `{finding.doc_path}`: {finding.kind}{suffix}; target `{finding.target}`; "
            f"{finding.detail}{source}"
        )
    findings = "\n".join(finding_lines)
    doc_paths = sorted({finding.doc_path for finding in batch.findings})
    docs_tasks = "\n".join(
        f"- [ ] Update `{doc}` so its cited claims match the current tree." for doc in doc_paths
    )
    docs_arg = _docs_arg(docs)
    only_arg = _only_arg(batch.findings)
    legacy_checks = (
        f"python3 scripts/check_docs_drift.py --json{docs_arg}{only_arg}",
        "python3 -m py_compile scripts/check_docs_drift.py scripts/docs_drift_fix_agent.py",
    )
    check_items = "\n".join(
        f"- [ ] `{command}` passes after the repair." for command in legacy_checks
    )
    semantic_requirements: list[str] = []
    for finding in batch.findings:
        if finding.source != "semantic-scan":
            continue
        source = finding.authoritative_source or "the authoritative implementation"
        requirement = (
            f"Manually compare `{finding.doc_path}` claim `{finding.target}` against "
            f"`{source}` and record the before/after evidence in the pull request body."
        )
        if requirement not in semantic_requirements:
            semantic_requirements.append(requirement)
    semantic_items = "\n".join(f"- [ ] {requirement}" for requirement in semantic_requirements)
    info_command = f"python3 scripts/docs_drift_fix_agent.py --repo-root . --json{docs_arg}"
    info_items = f"- [ ] `{info_command}` was reviewed for remaining non-batch findings."
    evidence = "\n".join(
        f"- `{finding.doc_path}` -> `{finding.target}` ({finding.source}/{finding.kind})"
        for finding in batch.findings
    )
    return f"""## Why
The docs-drift fix-agent found source-of-truth documentation claims that no longer match current repository state in `{repo}`. Stale operational docs mislead agents and humans during workflow maintenance.

## Scope
Repair only the docs named in this issue for batch `{batch.batch_id}`:

{findings}

## Non-Goals
- Do not change workflow YAML, scripts, templates, generated artifacts, or consumer repositories.
- Do not broaden the docs or rewrite unrelated sections.
- Do not resolve findings outside this batch.

## Tasks
{docs_tasks}
- [ ] Keep each edit tied to one listed finding and preserve unrelated wording.
- [ ] Include the relevant before/after claim in the pull request body.
- [ ] Run the bounded docs-drift and Python compile verification commands.
- [ ] Refresh the full fix-agent plan as informational context.

## Acceptance Criteria
{check_items}
{semantic_items}
- [ ] The pull request changes only documentation files for this batch.
- [ ] The PR body lists each repaired finding and the source used to verify it.

## Informational Checks
These commands may still report findings for other batches and should not block this batch once the required checks pass:

{info_items}

## Implementation Notes
Use `scripts/docs_drift_fix_agent.py` output for the repair prompt and plan. Evidence trace:

{evidence}
"""


def _legacy_markers_by_finding(plan: Mapping[str, Any]) -> dict[Finding, str]:
    """Reconstruct pre-atomic batch markers so existing issues survive the migration."""
    serialized = plan.get("findings") or []
    if not serialized:
        serialized = [
            finding
            for batch in plan.get("batches") or []
            for finding in (batch.get("findings") or [])
        ]
    findings = _legacy_v1_dedupe_findings(
        [Finding(**finding) for finding in serialized if isinstance(finding, Mapping)]
    )
    try:
        max_per_batch = int(plan.get("max_per_batch") or DEFAULT_MAX_PER_BATCH)
    except _TYPE_VALUE_ERRORS:
        max_per_batch = DEFAULT_MAX_PER_BATCH
    if max_per_batch <= 0:
        max_per_batch = DEFAULT_MAX_PER_BATCH
    docs = plan.get("docs") or sorted({finding.doc_path for finding in findings})
    markers: dict[Finding, str] = {}
    for offset in range(0, len(findings), max_per_batch):
        chunk = tuple(findings[offset : offset + max_per_batch])
        batch_id = f"docs-drift-{offset // max_per_batch + 1:02d}"
        legacy_batch = RepairBatch(batch_id=batch_id, findings=chunk)
        issue_title = f"[Docs Drift] Repair {batch_id}"
        issue_body = _legacy_v1_issue_body(legacy_batch, repo=str(plan["repo"]), docs=docs)
        marker = _legacy_batch_marker(issue_title, issue_body)
        for finding in chunk:
            markers[finding] = marker
    return markers


def format_summary(plan: dict[str, Any], out_dir: Path | None = None) -> str:
    lines = [
        f"Docs drift fix-agent: {plan['finding_count']} finding(s) in {plan['batch_count']} batch(es)"
    ]
    by_source: dict[str, int] = {}
    for finding in plan["findings"]:
        by_source[finding["source"]] = by_source.get(finding["source"], 0) + 1
    if by_source:
        lines.append("  " + " ".join(f"{key}={by_source[key]}" for key in sorted(by_source)))
    for batch in plan["batches"]:
        docs = sorted({finding["doc_path"] for finding in batch["findings"]})
        lines.append(f"  {batch['batch_id']}: {', '.join(docs)}")
    if plan.get("history_filtered_count"):
        lines.append(
            f"  filtered: {plan['history_filtered_count']} dangling reference(s) whose target "
            "never existed in this repository"
        )
    if plan.get("dated_record_count"):
        lines.append(
            f"  not filed: {plan['dated_record_count']} finding(s) on pages that record one moment"
        )
    for row in plan.get("created_issues") or []:
        if row.get("disposition") == "waiting-for-open-repair":
            lines.append(
                f"  apply: nothing filed; {row['stdout']} is still open since {row['open_since']}, "
                f"{row['pages_waiting']} page(s) waiting"
            )
        elif row.get("returncode"):
            lines.append(
                f"  apply: FAILED for {row['batch_id']}: {row.get('stderr') or 'no reason'}"
            )
        else:
            lines.append(f"  apply: {row['batch_id']} -> {row.get('stdout')}")
    if out_dir is not None:
        lines.append(f"Outputs: {out_dir}")
    return "\n".join(lines)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build bounded docs-drift repair prompts and issue bodies."
    )
    parser.add_argument("--repo-root", type=Path, help="repository root to scan")
    parser.add_argument("--repo", help="GitHub repo name for issue/prompt output")
    parser.add_argument("--docs", nargs="+", help="repo-relative docs to scan for dangling refs")
    parser.add_argument("--scan-json", type=Path, help="optional repo_review docs-drift-scan.json")
    parser.add_argument("--out-dir", type=Path, help="write plan and per-batch prompt files")
    parser.add_argument("--max-per-batch", type=int, default=DEFAULT_MAX_PER_BATCH)
    parser.add_argument("--json", action="store_true", help="print plan JSON")
    parser.add_argument(
        "--apply", action="store_true", help="create one GitHub issue per repair batch"
    )
    parser.add_argument(
        "--all-docs",
        action="store_true",
        help="scan the configured docs plus every Markdown file under docs/ (archives excluded)",
    )
    parser.add_argument(
        "--worst-page",
        action="store_true",
        help="one batch per page, most findings first; --apply files only the first page's repair, "
        "and only while no docs-drift repair issue is open",
    )
    parser.add_argument(
        "--require-history",
        action="store_true",
        help="keep a dangling reference only if its target once existed in this repo's git history",
    )
    parser.add_argument(
        "--priority-label",
        help="also label each created issue (e.g. priority:normal) so the opener can rank it",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        repo_root = (args.repo_root or detect_repo_root()).expanduser().resolve()
        if not repo_root.is_dir():
            raise FileNotFoundError(f"repo root not found: {repo_root}")
        scan_json = args.scan_json.expanduser().resolve() if args.scan_json else None
        if scan_json is not None and not scan_json.is_file():
            raise FileNotFoundError(f"scan json not found: {scan_json}")
        repo = args.repo or detect_repo_slug(repo_root) or detect_configured_repo(repo_root)
        if repo is None:
            raise ValueError("could not determine GitHub repo from origin; pass --repo")
        plan = build_plan(
            repo_root=repo_root,
            repo=repo,
            docs=args.docs,
            scan_json=scan_json,
            max_per_batch=args.max_per_batch,
            all_docs=args.all_docs,
            require_history=args.require_history,
            worst_page=args.worst_page,
        )
        out_dir = args.out_dir.expanduser().resolve() if args.out_dir else None
        if out_dir is not None:
            write_plan_outputs(plan, out_dir)
        if args.apply:
            apply = apply_worst_page if args.worst_page else apply_issues
            plan["created_issues"] = apply(plan, priority_label=args.priority_label)
        if args.json:
            print(json.dumps(plan, indent=2))
        else:
            print(format_summary(plan, out_dir))
        if any(row.get("returncode") for row in plan.get("created_issues") or []):
            return 2  # a repair that was not filed must not look like a clean run
        return 0 if args.apply else 1 if plan["finding_count"] else 0
    except _OSERROR_VALUE_RUNTIME_JSON_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
