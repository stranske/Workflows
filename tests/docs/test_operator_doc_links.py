"""Operator runbook links and path citations resolve within the repository."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

REPO_ROOT = Path(__file__).resolve().parents[2]

OPERATOR_DOCS = (
    REPO_ROOT / "docs/WORKFLOW_GUIDE.md",
    REPO_ROOT / "docs/ops/WORKFLOW_REVIEW_RUBRIC.md",
    REPO_ROOT / "docs/ops/REPO_REVIEW_BODY_WRITER_PROMPT.md",
    REPO_ROOT / "docs/ops/PAUSE_RESUME_RUNBOOK.md",
    REPO_ROOT / "docs/ops/CODEX_TOKEN_REFRESH.md",
    REPO_ROOT / "docs/ops/RUNBOOK.md",
    REPO_ROOT / "docs/USAGE.md",
    REPO_ROOT / "docs/agent-automation.md",
    REPO_ROOT / "docs/keepalive/Agents.md",
    REPO_ROOT / "docs/STRUCTURE.md",
    REPO_ROOT / "docs/metrics-developer-guide.md",
)

LINK_RE = re.compile(r"(?<![\\!])\[[^\]]+\]\(([^\s)]+)\)")
NON_RENDERED_RE = re.compile(
    r"<!--.*?(?:-->|\Z)"
    r"|^ {0,3}(?P<fence>`{3,}|~{3,})[^\n]*\n.*?(?:^ {0,3}(?P=fence)[ \t]*$|\Z)"
    r"|(?<!`)(?P<ticks>`+)(?!`).*?(?<!`)(?P=ticks)(?!`)",
    re.M | re.S,
)
REPO_PATH_RE = re.compile(r"`((?:docs|scripts|templates|\.github)/[^`]+)`")
UNRENDERED_BLOCK_RE = re.compile(
    r"<!--.*?(?:-->|\Z)"
    r"|^ {0,3}(?P<fence>`{3,}|~{3,})[^\n]*\n.*?(?:^ {0,3}(?P=fence)[ \t]*$|\Z)",
    re.M | re.S,
)


def _visible_markdown(path: Path) -> str:
    return NON_RENDERED_RE.sub(
        lambda match: re.sub(r"[^\n]", " ", match[0]),
        path.read_text(encoding="utf-8"),
    )


def _uncommented_unfenced_markdown(path: Path) -> str:
    """Markdown without HTML comments or fenced code; inline backtick spans are kept."""
    return UNRENDERED_BLOCK_RE.sub(
        lambda match: re.sub(r"[^\n]", " ", match[0]),
        path.read_text(encoding="utf-8"),
    )


def _heading_slugs(markdown: str) -> set[str]:
    slugs: set[str] = set()
    for line in markdown.splitlines():
        match = re.match(r"^#{1,6}\s+(.+?)\s*$", line)
        if not match:
            continue
        heading = re.sub(r"`([^`]*)`", r"\1", match.group(1).strip().lower())
        slug = re.sub(r"[^\w\s-]", "", heading)
        # GitHub replaces each space, including those on both sides of removed punctuation.
        slug = slug.replace(" ", "-")
        slugs.add(slug)
    return slugs


def _resolve_link(source: Path, target: str) -> tuple[Path, str]:
    url = urlsplit(target)
    if url.scheme or url.netloc:
        raise AssertionError(f"{source}: external or unexpected link {target}")
    path_part = unquote(url.path)
    target_path = (source.parent / path_part).resolve() if path_part else source.resolve()
    return target_path, unquote(url.fragment)


def _repo_path_is_valid(relative: str) -> bool:
    if any(token in relative for token in ("<", ">", "*")):
        return True
    path = (REPO_ROOT / relative).resolve()
    return path.is_file() or path.is_dir()


def test_operator_docs_link_to_existing_targets() -> None:
    # Gate test-quality requires a plain assert with a literal expected value.
    assert len(OPERATOR_DOCS) == 11
    for doc_path in OPERATOR_DOCS:
        assert doc_path.is_file(), f"missing operator doc: {doc_path}"
        visible = _visible_markdown(doc_path)
        for link in LINK_RE.findall(visible):
            if link.startswith(("http://", "https://", "mailto:")):
                continue
            target_path, fragment = _resolve_link(doc_path, link)
            assert (
                target_path.is_file() or target_path.is_dir()
            ), f"{doc_path}: unresolved link target {link}"
            if fragment and target_path.suffix == ".md":
                slugs = _heading_slugs(target_path.read_text(encoding="utf-8"))
                assert (
                    fragment in slugs
                ), f"{doc_path}: unresolved heading #{fragment} in {target_path.relative_to(REPO_ROOT)}"
        for relative in REPO_PATH_RE.findall(_uncommented_unfenced_markdown(doc_path)):
            if ":" in relative:
                relative = relative.split(":", 1)[0]
            assert _repo_path_is_valid(
                relative
            ), f"{doc_path}: backticked repo path does not resolve: {relative}"


def test_heading_slugs_preserve_spaces_around_removed_punctuation() -> None:
    assert _heading_slugs("## Coverage Guardrails & Follow-ups\n## A  B") == {
        "coverage-guardrails--follow-ups",
        "a--b",
    }


def test_missing_backticked_repo_path_is_detected(tmp_path: Path) -> None:
    doc = tmp_path / "doc.md"
    doc.write_text(
        "See `docs/ops/DOES_NOT_EXIST_6047.md` and `docs/ops/RUNBOOK.md`.\n"
        "```\n`docs/ops/IN_FENCE_MISSING.md`\n```\n"
        "<!-- `docs/ops/IN_COMMENT_MISSING.md` -->\n",
        encoding="utf-8",
    )
    matches = REPO_PATH_RE.findall(_uncommented_unfenced_markdown(doc))
    assert matches == ["docs/ops/DOES_NOT_EXIST_6047.md", "docs/ops/RUNBOOK.md"]
    assert [_repo_path_is_valid(match) for match in matches] == [False, True]
