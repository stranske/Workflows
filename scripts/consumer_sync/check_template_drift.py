#!/usr/bin/env python3
"""Enforce drift checks between Workflows agent workflows and templates."""

from __future__ import annotations

import argparse
import configparser
import difflib
import hashlib
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import yaml

WORKFLOW_ALIAS_MAPPINGS = {
    "agents-63-issue-intake.yml": "agents-issue-intake.yml",
}


@dataclass(frozen=True)
class WorkflowPair:
    main_path: Path
    template_path: Path


@dataclass(frozen=True)
class AllowlistEntry:
    main_path: str
    template_path: str
    diff_sha256: str
    reason: str
    divergence_reviewed: str = ""
    fingerprint_refreshed: str = ""

    def allows(
        self,
        *,
        main_path: str,
        template_path: str,
        main_text: str,
        template_text: str,
    ) -> bool:
        return (
            self.main_path == main_path
            and self.template_path == template_path
            and self.diff_sha256 == normalized_diff_sha256(main_text, template_text)
        )


@dataclass(frozen=True)
class TemplateDriftAllowlist:
    entries: tuple[AllowlistEntry, ...] = ()

    def allows(
        self,
        *,
        main_path: str,
        template_path: str,
        main_text: str,
        template_text: str,
    ) -> bool:
        return any(
            entry.allows(
                main_path=main_path,
                template_path=template_path,
                main_text=main_text,
                template_text=template_text,
            )
            for entry in self.entries
        )


@dataclass(frozen=True)
class PairResult:
    main_path: str
    template_path: str
    status: str
    diff_sha256: str
    reason: str = ""
    divergence_reviewed: str = ""
    fingerprint_refreshed: str = ""
    diff_lines: tuple[str, ...] = ()


# Matches a GitHub Actions `uses:` line and captures the action path (owner/repo,
# owner/repo/subpath, or a reusable-workflow path) separately from its `@<ref>`
# pin and any trailing `# vX.Y.Z` comment. Optional surrounding quotes on the
# value are tolerated. Local `./path` actions have no `@ref` and never match.
_USES_REF_RE = re.compile(
    r"""^(?P<prefix>\s*(?:-\s*)?uses:\s*['"]?)
        (?P<action>[^@'"\s]+)
        @(?P<ref>[^\s'"#]+)
        (?P<rest>['"]?\s*(?:\#.*)?)$""",
    re.VERBOSE,
)

# Canonical placeholder that a pinned/floating action ref collapses to, so that a
# Renovate SHA bump or a pinned-vs-floating difference is not seen as drift.
_PINNED_REF = "<pinned>"


def _canonicalize_action_refs(line: str) -> str:
    """Collapse a `uses: <action>@<ref>` pin to `<action>@<pinned>`.

    The action PATH is preserved (so swapping to a different action is still
    drift); only the mutable `@<ref>` + trailing version comment is canonicalized.
    This makes action-pin bumps (Renovate) and the intentional pinned-vs-floating
    divergence between root and consumer templates invisible to the drift check,
    while genuine logic changes still register.
    """

    match = _USES_REF_RE.match(line)
    if not match:
        return line
    return f"{match.group('prefix')}{match.group('action')}@{_PINNED_REF}"


def normalize_text(text: str) -> str:
    """Normalize text before drift comparison.

    The old shell guard counted unified-diff header lines and raw line counts.
    This checker compares actual content after stabilizing line endings and
    trailing whitespace, and after canonicalizing GitHub Actions `uses:` pins so
    that action-version bumps do not read as functional drift.
    """

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [_canonicalize_action_refs(line.rstrip()) for line in normalized.split("\n")]
    while lines and lines[-1] == "":
        lines.pop()
    if not lines:
        return ""
    return "\n".join(lines) + "\n"


def _normalized_diff_hunks(main_text: str, template_text: str) -> tuple[tuple[str, ...], ...]:
    """Return changed line hunks between normalized main and template texts.

    Line numbers and unchanged context lines are excluded so identical edits in
    both files — including directly beside an existing difference — leave the
    hunks unchanged.
    """
    main_lines = normalize_text(main_text).splitlines()
    template_lines = normalize_text(template_text).splitlines()
    matcher = difflib.SequenceMatcher(None, main_lines, template_lines, autojunk=False)
    hunks: list[tuple[str, ...]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        hunk = [f"-{line}" for line in main_lines[i1:i2]]
        hunk.extend(f"+{line}" for line in template_lines[j1:j2])
        hunks.append(tuple(hunk))
    return tuple(hunks)


def normalized_diff_lines(main_text: str, template_text: str) -> tuple[str, ...]:
    """Return normalized `-`/`+` diff lines without line numbers or context."""
    return tuple(line for hunk in _normalized_diff_hunks(main_text, template_text) for line in hunk)


def _hash_diff_hunks(hunks: tuple[tuple[str, ...], ...]) -> str:
    payload = "\x00".join("\n".join(hunk) for hunk in hunks)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def normalized_diff_sha256(main_text: str, template_text: str) -> str:
    """Fingerprint the normalized line-level difference between two texts."""
    return _hash_diff_hunks(_normalized_diff_hunks(main_text, template_text))


def drift_between(
    main_text: str,
    template_text: str,
    allowlist: TemplateDriftAllowlist | tuple[AllowlistEntry, ...] | None = None,
    *,
    main_path: str = "",
    template_path: str = "",
) -> bool:
    """Return True when unallowlisted functional drift exists."""

    if normalize_text(main_text) == normalize_text(template_text):
        return False

    if allowlist is None:
        return True

    entries = (
        allowlist.entries if isinstance(allowlist, TemplateDriftAllowlist) else tuple(allowlist)
    )
    allowed = TemplateDriftAllowlist(entries)
    return not allowed.allows(
        main_path=main_path,
        template_path=template_path,
        main_text=main_text,
        template_text=template_text,
    )


def read_allowlist(path: Path) -> TemplateDriftAllowlist:
    if not path.exists():
        return TemplateDriftAllowlist()

    parser = configparser.ConfigParser(interpolation=None)
    parser.read(path, encoding="utf-8")
    entries: list[AllowlistEntry] = []
    for section in parser.sections():
        entries.append(
            AllowlistEntry(
                main_path=parser.get(section, "main"),
                template_path=parser.get(section, "template"),
                diff_sha256=parser.get(section, "diff_sha256").strip(),
                reason=parser.get(
                    section,
                    "divergence",
                    fallback=parser.get(section, "reason", fallback=""),
                ),
                divergence_reviewed=parser.get(section, "divergence_reviewed", fallback="").strip(),
                fingerprint_refreshed=parser.get(
                    section, "fingerprint_refreshed", fallback=""
                ).strip(),
            )
        )
    return TemplateDriftAllowlist(tuple(entries))


def read_manifest_workflow_names(repo_root: Path) -> set[str]:
    """Return manifest workflow sources that require a template counterpart."""
    manifest_path = repo_root / ".github" / "sync-manifest.yml"
    if not manifest_path.exists():
        return set()

    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
    workflow_names: set[str] = set()
    for entry in manifest.get("workflows", []) or []:
        if not isinstance(entry, dict) or entry.get("source_tree") == "root":
            continue
        source = str(entry.get("source", ""))
        if source.startswith(".github/workflows/"):
            workflow_names.add(source.removeprefix(".github/workflows/"))
    return workflow_names


def discover_workflow_pairs(repo_root: Path) -> list[WorkflowPair]:
    main_dir = repo_root / ".github" / "workflows"
    template_dir = repo_root / "templates" / "consumer-repo" / ".github" / "workflows"
    manifest_workflow_names = read_manifest_workflow_names(repo_root)

    pairs: dict[tuple[str, str], WorkflowPair] = {}

    for main_path in sorted(main_dir.glob("*.yml")):
        template_name = WORKFLOW_ALIAS_MAPPINGS.get(main_path.name, main_path.name)
        template_path = template_dir / template_name
        if (
            not template_path.exists()
            and main_path.name not in WORKFLOW_ALIAS_MAPPINGS
            and template_name not in manifest_workflow_names
        ):
            continue
        rel_main = main_path.relative_to(repo_root).as_posix()
        rel_template = template_path.relative_to(repo_root).as_posix()
        pairs[(rel_main, rel_template)] = WorkflowPair(main_path, template_path)

    return [pairs[key] for key in sorted(pairs)]


def check_pairs(
    repo_root: Path,
    pairs: list[WorkflowPair],
    allowlist: TemplateDriftAllowlist,
) -> list[PairResult]:
    results: list[PairResult] = []
    for pair in pairs:
        main_text = pair.main_path.read_text(encoding="utf-8")
        main_rel = pair.main_path.relative_to(repo_root).as_posix()
        template_rel = pair.template_path.relative_to(repo_root).as_posix()

        if not pair.template_path.exists():
            results.append(
                PairResult(
                    main_path=main_rel,
                    template_path=template_rel,
                    status="drift",
                    diff_sha256="",
                    reason="template counterpart is missing",
                )
            )
            continue

        template_text = pair.template_path.read_text(encoding="utf-8")
        hunks = _normalized_diff_hunks(main_text, template_text)
        diff_hash = _hash_diff_hunks(hunks)
        diff_lines = tuple(line for hunk in hunks for line in hunk)

        reviewed = ""
        refreshed = ""
        if not hunks:
            status = "in_sync"
            reason = ""
        else:
            matched = next(
                (
                    entry
                    for entry in allowlist.entries
                    if entry.main_path == main_rel
                    and entry.template_path == template_rel
                    and entry.diff_sha256 == diff_hash
                ),
                None,
            )
            if matched is not None:
                status = "allowlisted"
                reason = matched.reason
                reviewed = matched.divergence_reviewed
                refreshed = matched.fingerprint_refreshed
            else:
                status = "drift"
                reason = "unallowlisted content differs"

        results.append(
            PairResult(
                main_path=main_rel,
                template_path=template_rel,
                status=status,
                diff_sha256=diff_hash,
                reason=reason,
                divergence_reviewed=reviewed,
                fingerprint_refreshed=refreshed,
                diff_lines=diff_lines if status == "drift" else (),
            )
        )
    return results


def _days_since(iso_date: str, *, today: date | None = None) -> int | None:
    """Whole days since ``iso_date``, or None when it does not parse.

    None is returned rather than 0 so an unparseable date reads as "unknown" and
    not as "reviewed today".
    """
    try:
        parsed = datetime.strptime(iso_date.strip(), "%Y-%m-%d").date()
    except (ValueError, AttributeError):
        return None
    return ((today or date.today()) - parsed).days


def render_summary(results: list[PairResult]) -> str:
    lines = ["# Template Drift Report", ""]
    counts = {
        "in_sync": sum(1 for result in results if result.status == "in_sync"),
        "allowlisted": sum(1 for result in results if result.status == "allowlisted"),
        "drift": sum(1 for result in results if result.status == "drift"),
    }
    lines.append(
        f"- in sync: {counts['in_sync']}\n"
        f"- allowlisted baseline drift: {counts['allowlisted']}\n"
        f"- unallowlisted drift: {counts['drift']}"
    )
    lines.append("")

    if counts["drift"]:
        lines.extend(["## Unallowlisted Drift", ""])
        for result in results:
            if result.status == "drift":
                lines.append(f"- `{result.main_path}` -> `{result.template_path}`")
                lines.append(f"  - diff sha256: `{result.diff_sha256}`")
                if result.reason:
                    lines.append(f"  - reason: {result.reason}")
                if result.diff_lines:
                    lines.append("  - normalized diff lines:")
                    lines.append("    ```diff")
                    for diff_line in result.diff_lines:
                        lines.append(f"    {diff_line}")
                    lines.append("    ```")
        lines.append("")

    if counts["allowlisted"]:
        allowlisted = [result for result in results if result.status == "allowlisted"]
        # THE COUPLED-BUMP COUNT, REPORTED WHERE THE PAIRS ARE READ.
        # `divergence_reviewed` is a judgement that two files SHOULD differ;
        # `fingerprint_refreshed` is a mechanical hash bump. Equal dates on many pairs
        # is the signature of the second being copied into the first, which is the
        # false claim the field split existed to remove. Reported, never enforced: a
        # stale review date must not block a fingerprint refresh, or the gate blocks
        # its own drain.
        coupled = [
            result
            for result in allowlisted
            if result.divergence_reviewed
            and result.divergence_reviewed == result.fingerprint_refreshed
        ]
        lines.extend(["## Allowlisted Baseline Drift", ""])
        lines.append(
            f"- pairs where divergence_reviewed == fingerprint_refreshed: "
            f"{len(coupled)} of {len(allowlisted)}"
        )
        lines.append("")
        for result in allowlisted:
            lines.append(f"- `{result.main_path}` -> `{result.template_path}`")
            if result.divergence_reviewed:
                age = _days_since(result.divergence_reviewed)
                age_text = f"{age}d ago" if age is not None else "unparseable date"
                marker = (
                    " (same date as fingerprint_refreshed)"
                    if result.divergence_reviewed == result.fingerprint_refreshed
                    else ""
                )
                lines.append(
                    f"  - divergence reviewed: {result.divergence_reviewed} "
                    f"({age_text}); fingerprint refreshed: "
                    f"{result.fingerprint_refreshed or 'unset'}{marker}"
                )
            if result.reason:
                lines.append(f"  - reason: {result.reason}")
        lines.append("")

    return "\n".join(lines)


def print_allowlist_template(results: list[PairResult]) -> None:
    for index, result in enumerate(
        (result for result in results if result.status == "drift"),
        start=1,
    ):
        print(f"[pair.{index}]")
        print(f"main = {result.main_path}")
        print(f"template = {result.template_path}")
        print(f"diff_sha256 = {result.diff_sha256}")
        print("divergence = Explain why these files intentionally differ.")
        print("divergence_reviewed = YYYY-MM-DD  # date that rationale was reviewed")
        print("fingerprint_refreshed = YYYY-MM-DD  # date hashes were refreshed")
        print()


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--allowlist",
        type=Path,
        default=Path("config/template-drift-allowlist.txt"),
    )
    parser.add_argument("--summary", type=Path)
    parser.add_argument(
        "--print-allowlist-template",
        action="store_true",
        help="Print INI entries for currently unallowlisted drift.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    repo_root = args.repo_root.resolve()
    allowlist_path = args.allowlist if args.allowlist.is_absolute() else repo_root / args.allowlist
    allowlist = read_allowlist(allowlist_path)
    results = check_pairs(repo_root, discover_workflow_pairs(repo_root), allowlist)

    if args.print_allowlist_template:
        print_allowlist_template(results)
        return 0

    summary = render_summary(results)
    print(summary)
    if args.summary:
        args.summary.write_text(summary + "\n", encoding="utf-8")

    if any(result.status == "drift" for result in results):
        print(
            "::error::Unallowlisted template drift detected. "
            "Align the template or update config/template-drift-allowlist.txt.",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
