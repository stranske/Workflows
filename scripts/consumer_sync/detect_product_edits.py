#!/usr/bin/env python3
"""Detect and preserve product edits in files the consumer template sync copies.

A consumer ("product") file is a *product edit* when its content, ignoring all
whitespace (so re-wrapped lines do not count), was never a version of its source
path in Workflows history. Lines that only add or remove ``TODO`` markers do not
count either.

The detector has three answers:

``not_edited``
    The target equals some Workflows version of the source; the copy may
    overwrite it.
``edited``
    The target holds content Workflows never had. The sync tries a three-way
    merge (``git merge-file``) with the closest Workflows version as the base;
    a clean merge is written, a conflict keeps the product file.
``unknown``
    History cannot answer (shallow checkout, no history for the path, git
    failure). The copy proceeds and the result says so.

The module is standard-library only: Maint 68 loads it straight from a sparse
checkout, next to an older frozen source payload.

Every sync re-checks every planned file, so a held file clears as soon as
Workflows carries the edit or the product drops it; there is no stored hold.
"""

from __future__ import annotations

import argparse
import ast
import difflib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tokenize
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path

NOT_EDITED = "not_edited"
EDITED = "edited"
UNKNOWN = "unknown"

# Sync actions recorded for each reconciled file.
ACTION_COPIED = "copied"
ACTION_MERGED = "merged"
ACTION_KEPT = "kept"
ACTION_UNCHANGED = "unchanged"
ACTION_REPLACED = "replaced"

_PROGRAM_ROOTS = (".github/", "scripts/", "tools/")
_JS_DYNAMIC_IMPORT_RE = re.compile(r"""(?:require|import)\s*\(\s*['"](\.[^'"]+)['"]\s*\)""")
_JS_STATIC_IMPORT_RE = re.compile(
    r"""^\s*import\s+(?:[\w*{}\s,]+\s+from\s+)?['"](\.[^'"]+)['"]\s*;?\s*(?://[^\n]*)?$""",
    re.MULTILINE,
)
_PENDING_UPSTREAM_UPSERTS = "pending_upstream_issue_upserts.json"
_JS_MODULE_SUFFIXES = (".js", ".mjs", ".cjs")

# Paths that Workflows once delivered to the same target. A copy of one is a Workflows
# version, not a product edit; without this, receivers of a removed variant keep it forever.
_LEGACY_PR46 = "templates/consumer-repo/overrides/pr46-legacy"
FORMER_SOURCES: dict[str, tuple[str, ...]] = {
    f"templates/consumer-repo/.github/workflows/{name}": (f"{_LEGACY_PR46}/{name}",)
    for name in ("agents-guard.yml", "pr-46-dependency-repair-contract.yml")
}

_TODO_LINE = re.compile(r"^\W*(TODO|FIXME|TBD)\b", re.IGNORECASE)


@dataclass
class Detection:
    status: str
    reason: str = ""
    # Closest Workflows version of the source (merge base) when status is EDITED.
    base_text: str | None = None
    base_blob: str = ""
    versions_checked: int = 0


@dataclass
class Reconciliation:
    action: str
    detection: str
    reason: str = ""
    base_blob: str = ""
    upstream_diff: str = ""
    extra: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data.update(data.pop("extra"))
        return data


def normalize(text: str) -> str:
    """Collapse all whitespace so wrapping-only differences compare equal."""
    return " ".join(text.split())


def _significant_lines(text: str) -> list[str]:
    return [line for line in (normalize(raw) for raw in text.splitlines()) if line]


def _only_todo_changes(base: str, target: str) -> bool:
    """Return True when every changed line between base and target is a TODO marker."""
    matcher = difflib.SequenceMatcher(
        a=_significant_lines(base), b=_significant_lines(target), autojunk=False
    )
    changed: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            changed.extend(matcher.a[i1:i2])
            changed.extend(matcher.b[j1:j2])
    return bool(changed) and all(_TODO_LINE.match(line) for line in changed)


def _python_comment_tokens(text: str) -> tuple[str, ...] | None:
    tokens: list[str] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                tokens.append(tok.string)
    except (tokenize.TokenError, IndentationError):
        return None
    return tuple(tokens)


def _python_ast_dump(text: str) -> str | None:
    try:
        return ast.dump(ast.parse(text))
    except SyntaxError:
        return None


def _python_semantic_signature(text: str) -> tuple[str, tuple[str, ...]] | None:
    dumped = _python_ast_dump(text)
    if dumped is None:
        return None
    comments = _python_comment_tokens(text)
    if comments is None:
        return None
    return dumped, comments


def _under_program_root(relative_path: str) -> bool:
    normalized = relative_path.replace("\\", "/")
    if normalized.startswith("templates/consumer-repo/"):
        normalized = normalized[len("templates/consumer-repo/") :]
    return any(normalized.startswith(root) for root in _PROGRAM_ROOTS)


def is_program_sync_path(relative_path: str) -> bool:
    """Return True for program files Maint 68 may replace after a recorded conflict."""
    normalized = relative_path.replace("\\", "/")
    if not _under_program_root(normalized):
        return False
    if normalized.endswith(".py"):
        return True
    if normalized.endswith((".js", ".sh")):
        return True
    return normalized.endswith((".yml", ".yaml"))


def _normalize_consumer_relative(path: Path) -> str:
    parts: list[str] = []
    for part in path.as_posix().split("/"):
        if part == "..":
            if parts:
                parts.pop()
        elif part and part != ".":
            parts.append(part)
    return "/".join(parts)


def _existing_py_dep_rel(root: Path, candidate: Path, *, self_rel: str = "") -> str | None:
    rel = _normalize_consumer_relative(candidate)
    if not rel or rel == self_rel:
        return None
    full = root / rel
    if not full.is_file():
        return None
    try:
        full.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return None
    return rel


def _append_existing_py_dep(
    deps: list[str],
    seen: set[str],
    root: Path,
    candidate: Path,
    *,
    self_rel: str = "",
) -> bool:
    rel = _existing_py_dep_rel(root, candidate, self_rel=self_rel)
    if rel is None:
        return False
    if rel not in seen:
        seen.add(rel)
        deps.append(rel)
    return True


def _python_search_roots(base_file: Path) -> list[Path]:
    roots: list[Path] = []
    seen_roots: set[str] = set()
    for parent in (base_file.parent, *base_file.parent.parents):
        key = parent.as_posix()
        if key not in seen_roots:
            seen_roots.add(key)
            roots.append(parent)
        if key == ".":
            break
    if "." not in seen_roots:
        roots.append(Path("."))
    return roots


def _append_module_chain(
    deps: list[str],
    seen: set[str],
    root: Path,
    search_base: Path,
    module: str,
    *,
    self_rel: str,
    allow_submodules: Iterable[str] = (),
) -> bool:
    parts = [part for part in module.split(".") if part]
    if not parts:
        return False
    pkg_path = search_base / Path(*parts)
    leaf_candidates = (pkg_path / "__init__.py", pkg_path.with_suffix(".py"))
    submodule_candidates = [
        candidate
        for name in allow_submodules
        if name and name != "*"
        for candidate in (pkg_path / f"{name}.py", pkg_path / name / "__init__.py")
    ]
    matched_targets = [
        candidate
        for candidate in (*leaf_candidates, *submodule_candidates)
        if _existing_py_dep_rel(root, candidate, self_rel=self_rel) is not None
    ]
    if not matched_targets:
        return False
    for idx in range(1, len(parts)):
        pkg_init = search_base / Path(*parts[:idx]) / "__init__.py"
        _append_existing_py_dep(deps, seen, root, pkg_init, self_rel=self_rel)
    for candidate in matched_targets:
        _append_existing_py_dep(deps, seen, root, candidate, self_rel=self_rel)
    return True


def _python_relative_import_deps(
    base_file: Path, text: str, consumer_root: Path | None
) -> list[str]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    root = consumer_root or Path(".")
    self_rel = _normalize_consumer_relative(base_file)
    search_roots = _python_search_roots(base_file)
    deps: list[str] = []
    seen: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                module = alias.name or ""
                if not module:
                    continue
                for search_base in search_roots:
                    _append_module_chain(deps, seen, root, search_base, module, self_rel=self_rel)
            continue
        if not isinstance(node, ast.ImportFrom):
            continue
        module = node.module or ""
        if node.level < 1:
            if not module:
                continue
            submodules = [alias.name for alias in node.names if alias.name and alias.name != "*"]
            for search_base in search_roots:
                _append_module_chain(
                    deps,
                    seen,
                    root,
                    search_base,
                    module,
                    self_rel=self_rel,
                    allow_submodules=submodules,
                )
            continue
        parts = list(base_file.parent.parts)
        climb = node.level - 1
        if climb > len(parts):
            continue
        base = Path(*parts[: len(parts) - climb]) if climb else base_file.parent
        if module:
            pkg_path = base / module.replace(".", "/")
            _append_existing_py_dep(deps, seen, root, pkg_path / "__init__.py", self_rel=self_rel)
            _append_existing_py_dep(
                deps, seen, root, pkg_path.with_suffix(".py"), self_rel=self_rel
            )
            for alias in node.names:
                if alias.name == "*":
                    continue
                _append_existing_py_dep(
                    deps, seen, root, pkg_path / f"{alias.name}.py", self_rel=self_rel
                )
                _append_existing_py_dep(
                    deps, seen, root, pkg_path / alias.name / "__init__.py", self_rel=self_rel
                )
        else:
            _append_existing_py_dep(deps, seen, root, base / "__init__.py", self_rel=self_rel)
            for alias in node.names:
                if alias.name == "*":
                    continue
                _append_existing_py_dep(
                    deps, seen, root, base / f"{alias.name}.py", self_rel=self_rel
                )
                _append_existing_py_dep(
                    deps, seen, root, base / alias.name / "__init__.py", self_rel=self_rel
                )
    return deps


def _resolve_js_module(base_file: Path, spec: str, consumer_root: Path) -> str | None:
    raw = base_file.parent / spec
    candidates: list[Path] = []
    if raw.suffix in _JS_MODULE_SUFFIXES:
        candidates.append(raw)
    else:
        if raw.suffix:
            candidates.append(raw)
        candidates.extend(raw.with_suffix(suffix) for suffix in _JS_MODULE_SUFFIXES)
        candidates.extend(raw / f"index{suffix}" for suffix in _JS_MODULE_SUFFIXES)
    for candidate in candidates:
        rel = _normalize_consumer_relative(candidate)
        full = consumer_root / rel
        if not full.is_file():
            continue
        try:
            full.resolve().relative_to(consumer_root.resolve())
        except (OSError, ValueError):
            continue
        return rel
    return None


def program_local_dependencies(
    relative_path: str, text: str, consumer_root: Path | None = None
) -> list[str]:
    """Relative consumer paths loaded by a kept program file."""
    normalized = relative_path.replace("\\", "/")
    base = Path(normalized)
    root = consumer_root or Path("consumer")
    deps: list[str] = []
    seen: set[str] = set()

    if normalized.endswith(_JS_MODULE_SUFFIXES):
        js_specs: list[str] = []
        js_specs.extend(m.group(1) for m in _JS_DYNAMIC_IMPORT_RE.finditer(text))
        js_specs.extend(m.group(1) for m in _JS_STATIC_IMPORT_RE.finditer(text))
        for spec in js_specs:
            target = _resolve_js_module(base, spec, root)
            if target and target not in seen:
                seen.add(target)
                deps.append(target)
    elif normalized.endswith(".py"):
        for target in _python_relative_import_deps(base, text, consumer_root):
            if target not in seen:
                seen.add(target)
                deps.append(target)
    return deps


def collect_local_dependencies(consumer_root: Path, relative_path: str) -> set[str]:
    """Return transitive consumer-local dependencies loaded by ``relative_path``."""
    collected: set[str] = set()
    queue: list[str] = [relative_path.replace("\\", "/")]
    visited: set[str] = set()
    while queue:
        current = queue.pop(0)
        if current in visited:
            continue
        visited.add(current)
        current_path = consumer_root / current
        if not current_path.is_file():
            continue
        try:
            text = current_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for dep in program_local_dependencies(current, text, consumer_root):
            if dep not in collected:
                collected.add(dep)
                queue.append(dep)
    return collected


def classify_co_kept_dependency(
    workflows_root: Path,
    source_rel: str,
    dst: Path,
) -> Reconciliation | None:
    """Classify a skipped co-kept dependency without overwriting consumer bytes."""
    if not dst.exists():
        return None
    detection = detect(workflows_root, source_rel, dst)
    if detection.status == UNKNOWN:
        return Reconciliation(
            ACTION_KEPT,
            UNKNOWN,
            detection.reason or "co-kept dependency of a held program file",
            detection.base_blob,
        )
    if detection.status != EDITED:
        return Reconciliation(
            ACTION_KEPT,
            NOT_EDITED,
            "co-kept dependency of a held program file",
            detection.base_blob,
        )
    product_text = dst.read_text(encoding="utf-8")
    diff = ""
    if detection.base_text is not None:
        diff = upstream_diff(detection.base_text, product_text, source_rel)
    return Reconciliation(
        ACTION_KEPT,
        EDITED,
        "co-kept dependency of a held program file",
        detection.base_blob,
        diff,
    )


def _git(root: Path, *args: str, binary: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        check=False,
        capture_output=True,
        text=not binary,
    )


# Default-branch refs searched besides HEAD. A campaign syncs a frozen source
# commit; a product may already hold a newer Workflows version from main, and
# that is Workflows content, not a product edit.
_DEFAULT_BRANCH_REFS = ("refs/remotes/origin/HEAD", "refs/remotes/origin/main")


def _history_revs(workflows_root: Path) -> list[str]:
    revs = ["HEAD"]
    for ref in _DEFAULT_BRANCH_REFS:
        if _git(workflows_root, "rev-parse", "--verify", "--quiet", ref).returncode == 0:
            revs.append(ref)
    return revs


def source_versions(workflows_root: Path, source_path: str) -> tuple[list[str], str]:
    """Return distinct blob IDs of ``source_path`` and its former sources, newest first."""
    shallow = _git(workflows_root, "rev-parse", "--is-shallow-repository")
    if shallow.returncode != 0:
        return [], "not a git checkout"
    if shallow.stdout.strip() == "true":
        return [], "shallow checkout"
    log = _git(
        workflows_root,
        "log",
        "--format=",
        "--raw",
        "--no-abbrev",
        "--no-renames",
        *_history_revs(workflows_root),
        "--",
        source_path,
        *FORMER_SOURCES.get(source_path, ()),
    )
    if log.returncode != 0:
        return [], f"git log failed: {log.stderr.strip()[:200]}"
    blobs: list[str] = []
    seen: set[str] = set()
    for line in log.stdout.splitlines():
        # ":100644 100644 <old> <new> M\tpath"
        parts = line.split("\t", 1)[0].split()
        if len(parts) < 5 or not line.startswith(":"):
            continue
        new_blob = parts[3]
        if set(new_blob) == {"0"} or new_blob in seen:
            continue
        seen.add(new_blob)
        blobs.append(new_blob)
    if not blobs:
        return [], "no Workflows history for source path"
    return blobs, ""


def _read_blob(workflows_root: Path, blob: str) -> str | None:
    shown = _git(workflows_root, "cat-file", "blob", blob, binary=True)
    if shown.returncode != 0:
        return None
    try:
        return shown.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None


def detect(workflows_root: Path, source_path: str, target_file: Path) -> Detection:
    """Classify ``target_file`` against the Workflows history of ``source_path``."""
    try:
        target_text = target_file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return Detection(UNKNOWN, f"target unreadable as text: {exc.__class__.__name__}")
    blobs, reason = source_versions(workflows_root, source_path)
    if not blobs:
        return Detection(UNKNOWN, reason)

    target_norm = normalize(target_text)
    target_lines = _significant_lines(target_text)
    target_py_sig = _python_semantic_signature(target_text) if source_path.endswith(".py") else None
    best: tuple[float, str, str] | None = None
    checked = 0
    for blob in blobs:
        text = _read_blob(workflows_root, blob)
        if text is None:
            continue
        checked += 1
        if target_py_sig is not None:
            other_sig = _python_semantic_signature(text)
            if other_sig is not None and other_sig == target_py_sig:
                return Detection(
                    NOT_EDITED,
                    "matches a Workflows version (python semantics)",
                    None,
                    blob,
                    checked,
                )
        if normalize(text) == target_norm:
            return Detection(NOT_EDITED, "matches a Workflows version", None, blob, checked)
        ratio = difflib.SequenceMatcher(
            a=_significant_lines(text), b=target_lines, autojunk=False
        ).ratio()
        # Newest first: ties keep the newer version as the merge base.
        if best is None or ratio > best[0]:
            best = (ratio, blob, text)
    if best is None:
        return Detection(UNKNOWN, "could not read any Workflows version", versions_checked=0)
    _, base_blob, base_text = best
    if _only_todo_changes(base_text, target_text):
        return Detection(NOT_EDITED, "TODO-only difference", None, base_blob, checked)
    return Detection(EDITED, "content was never a Workflows version", base_text, base_blob, checked)


def merge_three_way(current: str, base: str, other: str) -> tuple[str, bool]:
    """Run ``git merge-file``; return ``(merged_text, clean)``."""
    with tempfile.TemporaryDirectory(prefix="product-edit-merge-") as tmp:
        paths = []
        for name, text in (("product", current), ("base", base), ("workflows", other)):
            path = Path(tmp) / name
            path.write_text(text, encoding="utf-8")
            paths.append(str(path))
        result = subprocess.run(
            ["git", "merge-file", "-p", *paths],
            check=False,
            capture_output=True,
            text=True,
        )
    if result.returncode < 0 or result.returncode > 127:
        raise RuntimeError(f"git merge-file failed: {result.stderr.strip()[:200]}")
    return result.stdout, result.returncode == 0


def upstream_diff(base: str, target: str, source_path: str) -> str:
    return "".join(
        difflib.unified_diff(
            base.splitlines(keepends=True),
            target.splitlines(keepends=True),
            fromfile=f"a/{source_path} (Workflows)",
            tofile=f"b/{source_path} (product)",
        )
    )


def _gh_error_detail(exc: subprocess.CalledProcessError) -> str:
    return ((exc.stderr or "") or (exc.stdout or "") or str(exc)).strip()


def _diff_sha256(diff_text: str) -> str:
    return hashlib.sha256(diff_text.strip().encode("utf-8")).hexdigest()


def render_replacement_ack_comment(source: str, consumer_repo: str, upstream_diff_text: str) -> str:
    digest = _diff_sha256(upstream_diff_text)
    meta = json.dumps(
        {
            "consumer": consumer_repo,
            "diff_sha256": digest,
            "source": source,
        },
        sort_keys=True,
    )
    parts = [
        f"Maint 68 acknowledged replacement of `{source}` in `{consumer_repo}` "
        f"(diff `{digest[:12]}`). This issue stays open until the recorded product edit "
        "is carried upstream or closed with a reason.",
    ]
    if upstream_diff_text.strip():
        diff = upstream_diff_text
        if len(diff) > _DIFF_LIMIT:
            diff = diff[:_DIFF_LIMIT] + "\n... (truncated)\n"
        parts.append(
            f"<details><summary>{consumer_repo}: replaced diff ({digest[:12]})</summary>\n\n"
            "```diff\n"
            f"{diff.rstrip(chr(10))}\n"
            "```\n"
            "</details>"
        )
    parts.append(f"<!-- {REPLACEMENT_ACK_MARKER} {meta} -->")
    return "\n\n".join(parts) + "\n"


def _ack_comment_diff(text: str, consumer_repo: str) -> str:
    if not consumer_repo:
        return ""
    match = re.search(
        r"<details><summary>"
        + re.escape(consumer_repo)
        + r": replaced diff(?: \([^)\n]*\))?</summary>\n\n```diff\n(.*?)\n?```\n</details>",
        text,
        re.DOTALL,
    )
    return (match.group(1) + "\n") if match and match.group(1) else ""


def _issue_replacement_acks(issue: dict) -> list[dict]:
    texts: list[str] = []
    body = issue.get("body")
    if isinstance(body, str) and body:
        texts.append(body)
    for comment in issue.get("comments") or []:
        if isinstance(comment, dict):
            comment_body = comment.get("body")
            if isinstance(comment_body, str) and comment_body:
                texts.append(comment_body)
        elif isinstance(comment, str) and comment:
            texts.append(comment)
    acks: list[dict] = []
    for text in texts:
        for match in _REPLACEMENT_ACK_RE.finditer(text):
            try:
                parsed = json.loads(match.group(1))
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                consumer = parsed.get("consumer")
                if isinstance(consumer, str) and not parsed.get("upstream_diff"):
                    recovered = _ack_comment_diff(text, consumer)
                    if recovered:
                        parsed = {**parsed, "upstream_diff": recovered}
                acks.append(parsed)
    return acks


def _has_replacement_ack(
    issue: dict,
    source: str,
    consumer_repo: str,
    diff_text: str,
    *,
    diff_sha256: str = "",
) -> bool:
    digest = diff_sha256 or (_diff_sha256(diff_text) if diff_text.strip() else "")
    if not source or not consumer_repo or not digest:
        return False
    for ack in _issue_replacement_acks(issue):
        if (
            ack.get("source") == source
            and ack.get("consumer") == consumer_repo
            and ack.get("diff_sha256") == digest
        ):
            return True
    meta = issue.get("meta") if isinstance(issue.get("meta"), dict) else _issue_meta(issue)
    if meta and meta.get("source") == source:
        for entry in _recorded_entries({**issue, "meta": meta}):
            if entry.get("repo") != consumer_repo or entry.get("action") != ACTION_REPLACED:
                continue
            entry_sha = entry.get("diff_sha256") or ""
            entry_diff = entry.get("upstream_diff") or ""
            if entry_sha == digest or (
                diff_text.strip() and entry_diff.strip() == diff_text.strip()
            ):
                return True
    return False


def build_upstream_issue_index(open_issues: Iterable[dict]) -> dict[str, dict]:
    """Map a source path to its open upstream issue (with parsed ``meta``)."""
    indexed: dict[str, dict] = {}
    for issue in open_issues:
        meta = _issue_meta(issue)
        if not meta:
            continue
        source = meta.get("source")
        if isinstance(source, str) and source not in indexed:
            indexed[source] = {**issue, "meta": meta, "_raw": issue}
    return indexed


def open_upstream_program_sources(repo: str) -> list[str]:
    """Manifest source paths with open upstream issues that Maint 68 may replace."""
    try:
        issues = list_open_upstream_issues(repo)
    except subprocess.CalledProcessError as exc:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            detail = (exc.stderr or exc.stdout or str(exc)).strip()
            print(
                f"::warning::Could not list open upstream issues for source-delta holds"
                f"{f': {detail}' if detail else ''}",
                file=sys.stderr,
            )
        return []
    index = build_upstream_issue_index(issues)
    return sorted(source for source in index if is_program_sync_path(source))


class UpstreamIssueLookup:
    """Lazy upstream-issue listing with an injectable backend (tests use ``entries``)."""

    def __init__(
        self,
        *,
        repo: str = "",
        entries: Iterable[dict] | None = None,
        refused: bool = False,
        write_refused: bool = False,
        ack_writer: Callable[[dict, str], None] | None = None,
    ) -> None:
        self.repo = repo
        self._entries = list(entries) if entries is not None else None
        self._refused = refused
        self._write_refused = write_refused
        self._ack_writer = ack_writer
        self._loaded = entries is not None
        self._index: dict[str, dict] | None = None
        self._ack_results: dict[tuple[int, str, str, str], tuple[bool, str]] = {}
        self.refused = refused

    def index(self) -> dict[str, dict] | None:
        if self._refused:
            return None
        if self._index is not None:
            return self._index
        if not self._loaded:
            if not self.repo:
                self._refused = True
                self.refused = True
                return None
            try:
                self._entries = list_open_upstream_issues(self.repo)
            except subprocess.CalledProcessError:
                self._refused = True
                self.refused = True
                return None
            self._loaded = True
        self._index = build_upstream_issue_index(self._entries or [])
        return self._index

    def acknowledge_replacement(
        self,
        issue: dict,
        source_path: str,
        consumer_repo: str,
        upstream_diff_text: str,
    ) -> tuple[bool, str]:
        """Persist an idempotent per-consumer replacement ack on the open upstream issue."""
        number = issue.get("number")
        if not number:
            return False, "upstream issue update refused: missing issue number"
        cache_key = (
            int(number),
            source_path,
            consumer_repo,
            _diff_sha256(upstream_diff_text),
        )
        cached = self._ack_results.get(cache_key)
        if cached is not None:
            return cached
        if _has_replacement_ack(issue, source_path, consumer_repo, upstream_diff_text):
            result = (True, "")
            self._ack_results[cache_key] = result
            return result
        raw_issue = issue.get("_raw") if isinstance(issue.get("_raw"), dict) else None
        if "comments" not in issue and self.repo:
            try:
                loaded_comments = list_issue_comments(self.repo, int(number))
            except subprocess.CalledProcessError as exc:
                detail = _gh_error_detail(exc)
                reason = (
                    f"upstream issue update refused: {detail}"
                    if detail
                    else "upstream issue update refused"
                )
                result = (False, reason)
                self._ack_results[cache_key] = result
                return result
            issue["comments"] = loaded_comments
            if raw_issue is not None:
                raw_issue["comments"] = loaded_comments
            if _has_replacement_ack(issue, source_path, consumer_repo, upstream_diff_text):
                result = (True, "")
                self._ack_results[cache_key] = result
                return result
        if self._write_refused:
            result = (False, "upstream issue update refused")
            self._ack_results[cache_key] = result
            return result
        comment_body = render_replacement_ack_comment(
            source_path, consumer_repo, upstream_diff_text
        )
        if self._ack_writer is not None:
            try:
                self._ack_writer(raw_issue or issue, comment_body)
            except subprocess.CalledProcessError as exc:
                detail = _gh_error_detail(exc)
                reason = (
                    f"upstream issue update refused: {detail}"
                    if detail
                    else "upstream issue update refused"
                )
                result = (False, reason)
                self._ack_results[cache_key] = result
                return result
            except (RuntimeError, OSError) as exc:
                detail = str(exc).strip()
                reason = (
                    f"upstream issue update refused: {detail}"
                    if detail
                    else "upstream issue update refused"
                )
                result = (False, reason)
                self._ack_results[cache_key] = result
                return result
        elif self.repo:
            try:
                post_issue_comment(self.repo, int(number), comment_body)
            except subprocess.CalledProcessError as exc:
                detail = _gh_error_detail(exc)
                reason = (
                    f"upstream issue update refused: {detail}"
                    if detail
                    else "upstream issue update refused"
                )
                result = (False, reason)
                self._ack_results[cache_key] = result
                return result
        comment_entry = {"body": comment_body}
        comments = issue.setdefault("comments", [])
        comments.append(comment_entry)
        if raw_issue is not None and raw_issue.get("comments") is not comments:
            raw_issue.setdefault("comments", []).append(comment_entry)
        result = (True, "")
        self._ack_results[cache_key] = result
        return result


def _recorded_issue_for_conflict(
    lookup: UpstreamIssueLookup | None,
    source_path: str,
    consumer_repo: str,
    upstream_diff_text: str,
) -> tuple[dict | None, str]:
    if lookup is None:
        return None, "upstream issue lookup unavailable"
    if lookup.refused:
        return None, "upstream issue lookup refused"
    index = lookup.index()
    if index is None:
        return None, "upstream issue lookup refused"
    issue = index.get(source_path)
    if not issue:
        return None, "no open upstream issue for source"
    meta = issue.get("meta") or {}
    products = {str(product) for product in meta.get("products") or []}
    if not consumer_repo or consumer_repo not in products:
        return None, "open upstream issue does not name this consumer"
    recorded_diffs = _recorded_diffs(issue.get("body") or "", consumer_repo)
    if not any(
        recorded.strip() == upstream_diff_text.strip()
        for recorded in recorded_diffs
        if recorded.strip()
    ):
        return None, "open upstream issue does not record this difference"
    return issue, ""


def reconcile(
    workflows_root: Path,
    source_path: str,
    src_file: Path,
    dst_file: Path,
    *,
    dry_run: bool = False,
    consumer_repo: str = "",
    upstream_issue_lookup: UpstreamIssueLookup | None = None,
) -> Reconciliation:
    """Copy ``src_file`` to ``dst_file`` unless that would overwrite a product edit."""
    if not dst_file.exists():
        if not dry_run:
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)
        return Reconciliation(ACTION_COPIED, NOT_EDITED, "target absent")

    detection = detect(workflows_root, source_path, dst_file)
    if detection.status != EDITED:
        if not dry_run:
            shutil.copy2(src_file, dst_file)
        return Reconciliation(
            ACTION_COPIED, detection.status, detection.reason, detection.base_blob
        )

    assert detection.base_text is not None
    product_text = dst_file.read_text(encoding="utf-8")
    source_text = src_file.read_text(encoding="utf-8")
    diff = upstream_diff(detection.base_text, product_text, source_path)
    merged, clean = merge_three_way(product_text, detection.base_text, source_text)
    if not clean:
        if is_program_sync_path(source_path):
            issue, reason = _recorded_issue_for_conflict(
                upstream_issue_lookup, source_path, consumer_repo, diff
            )
            if issue:
                if not dry_run:
                    assert upstream_issue_lookup is not None
                    ack_ok, ack_reason = upstream_issue_lookup.acknowledge_replacement(
                        issue, source_path, consumer_repo, diff
                    )
                    if not ack_ok:
                        kept_reason = (
                            f"merge conflict; product version kept ({ack_reason})"
                            if ack_reason
                            else "merge conflict; product version kept "
                            "(upstream issue update refused)"
                        )
                        return Reconciliation(
                            ACTION_KEPT, EDITED, kept_reason, detection.base_blob, diff
                        )
                    dst_file.write_text(source_text, encoding="utf-8")
                    shutil.copymode(src_file, dst_file)
                return Reconciliation(
                    ACTION_REPLACED,
                    EDITED,
                    "merge conflict; Workflows version written (recorded upstream issue)",
                    detection.base_blob,
                    diff,
                    extra={"upstream_issue": str(issue.get("number", ""))},
                )
            kept_reason = "merge conflict; product version kept"
            if upstream_issue_lookup is not None and upstream_issue_lookup.refused:
                kept_reason = "merge conflict; product version kept (upstream issue lookup refused)"
            elif reason:
                kept_reason = f"merge conflict; product version kept ({reason})"
            return Reconciliation(ACTION_KEPT, EDITED, kept_reason, detection.base_blob, diff)
        return Reconciliation(
            ACTION_KEPT, EDITED, "merge conflict; product version kept", detection.base_blob, diff
        )
    if merged == product_text:
        return Reconciliation(
            ACTION_UNCHANGED,
            EDITED,
            "product edit already carries the Workflows version",
            detection.base_blob,
            diff,
        )
    if not dry_run:
        dst_file.write_text(merged, encoding="utf-8")
        shutil.copymode(src_file, dst_file)
    return Reconciliation(
        ACTION_MERGED, EDITED, "merged with product edit kept", detection.base_blob, diff
    )


def discover_co_keep_dependencies(
    workflows_root: Path,
    consumer_root: Path,
    pairs: Iterable[tuple[Path, Path]],
    *,
    consumer_repo: str = "",
    upstream_issue_lookup: UpstreamIssueLookup | None = None,
    pre_acknowledge: bool = False,
) -> set[str]:
    """Dry-run reconciliation to find local deps of program files that would be kept."""
    co_keep: set[str] = set()
    queue: list[str] = []
    for src, dst in pairs:
        if not src.exists() or not dst.exists():
            continue
        try:
            if src.read_bytes() == dst.read_bytes():
                continue
        except OSError:
            continue
        source_rel = src.relative_to(workflows_root).as_posix()
        target_rel = dst.relative_to(consumer_root).as_posix()
        if not is_program_sync_path(source_rel):
            continue
        outcome = reconcile(
            workflows_root,
            source_rel,
            src,
            dst,
            dry_run=True,
            consumer_repo=consumer_repo,
            upstream_issue_lookup=upstream_issue_lookup,
        )
        action = outcome.action
        diff_text = outcome.upstream_diff or ""
        if (
            action == ACTION_REPLACED
            and pre_acknowledge
            and upstream_issue_lookup is not None
            and diff_text.strip()
        ):
            issue, _reason = _recorded_issue_for_conflict(
                upstream_issue_lookup, source_rel, consumer_repo, diff_text
            )
            if issue:
                ack_ok, _ack_reason = upstream_issue_lookup.acknowledge_replacement(
                    issue, source_rel, consumer_repo, diff_text
                )
                if not ack_ok:
                    action = ACTION_KEPT
        if action != ACTION_KEPT:
            continue
        try:
            kept_text = dst.read_text(encoding="utf-8")
        except OSError:
            kept_text = ""
        for dep in program_local_dependencies(target_rel, kept_text, consumer_root):
            if dep not in co_keep:
                co_keep.add(dep)
                queue.append(dep)
    while queue:
        dep_rel = queue.pop(0)
        dep_path = consumer_root / dep_rel
        if not dep_path.is_file():
            continue
        try:
            dep_text = dep_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for nested in program_local_dependencies(dep_rel, dep_text, consumer_root):
            if nested not in co_keep:
                co_keep.add(nested)
                queue.append(nested)
    return co_keep


def last_commit(repo_root: Path, path: str) -> str:
    result = _git(repo_root, "log", "-1", "--format=%H", "--", path)
    return result.stdout.strip() if result.returncode == 0 else ""


# ---------------------------------------------------------------------------
# Upstream issue reconciliation (one Workflows issue per source file)
# ---------------------------------------------------------------------------

ISSUE_MARKER = "product-edit-upstream:v1"
ISSUE_TITLE_PREFIX = "Carry product edit upstream: "
_MARKER_RE = re.compile(r"<!-- " + re.escape(ISSUE_MARKER) + r" (\{.*?\}) -->")
REPLACEMENT_ACK_MARKER = "product-edit-replacement-ack:v1"
_REPLACEMENT_ACK_RE = re.compile(r"<!-- " + re.escape(REPLACEMENT_ACK_MARKER) + r" (\{.*?\}) -->")
_DIFF_LIMIT = 20000


def _issue_meta(issue: dict) -> dict | None:
    match = _MARKER_RE.search(issue.get("body") or "")
    if not match:
        return None
    try:
        meta = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    return meta if isinstance(meta, dict) else None


def plan_upstream_issues(
    results: Iterable[dict], open_issues: Iterable[dict]
) -> dict[str, list[dict]]:
    """Return ``{"upsert": [...], "close": [...]}`` from sync results and open issues.

    ``results`` are Maint 68 per-repo result artifacts carrying ``product_edits``
    (kept or merged edits) and ``product_edit_checked`` (sources the run evaluated,
    with the repos that evaluated them). An open issue closes only when every
    product it names was evaluated in this run and none still holds an edit.
    """
    edits_by_source: dict[str, list[dict]] = {}
    checked: dict[str, set[str]] = {}
    for result in results:
        repo = str(result.get("repo", ""))
        for source in result.get("product_edit_checked") or []:
            checked.setdefault(str(source), set()).add(repo)
        for edit in result.get("product_edits") or []:
            if edit.get("detection") == NOT_EDITED:
                continue
            if edit.get("action") in (
                ACTION_KEPT,
                ACTION_MERGED,
                ACTION_UNCHANGED,
                ACTION_REPLACED,
            ):
                edits_by_source.setdefault(str(edit["source"]), []).append({**edit, "repo": repo})

    existing: dict[str, dict] = {}
    for issue in open_issues:
        meta = _issue_meta(issue)
        if not meta:
            continue
        source = meta.get("source")
        if isinstance(source, str) and source not in existing:
            existing[source] = {**issue, "meta": meta}

    upsert = []
    close = []
    for source in sorted(set(edits_by_source) | set(existing)):
        current = edits_by_source.get(source, [])
        issue = existing.get(source)
        if issue and current:
            issue_body = issue.get("body") or ""
            recorded_entries = _recorded_entries(issue)
            current = [
                (
                    {
                        **edit,
                        "upstream_diff": _fallback_replaced_diff(
                            issue_body, recorded_entries, edit["repo"]
                        ),
                    }
                    if edit.get("action") == ACTION_REPLACED and not edit.get("upstream_diff")
                    else edit
                )
                for edit in current
            ]
        # A product this run did not evaluate keeps its recorded entry: only an
        # explicit clearing evaluation (the source was checked there) removes it.
        # Replaced entries stay recorded across later checked syncs and later edits
        # from the same consumer until the upstream issue itself is closed after
        # adoption or with a reason.
        carried = _carried_entries(issue, checked.get(source, set()), current)
        if current:
            upsert.append(_upsert(source, issue, current + carried))
            continue
        if not issue:
            continue
        existing_entries = _recorded_entries(issue)
        if not existing_entries:
            continue
        if not carried:
            close.append({"source": source, "number": issue["number"]})
        elif _entry_signatures(carried) != _entry_signatures(existing_entries):
            # Some entries cleared or were upgraded from kept to replaced via ack:
            # update the issue body while keeping all remaining / replaced entries.
            upsert.append(_upsert(source, issue, carried))
    return {"upsert": upsert, "close": close}


def _fallback_replaced_diff(issue_body: str, recorded_entries: list[dict], repo_name: str) -> str:
    for rec in recorded_entries:
        if (
            rec["repo"] == repo_name
            and rec["action"] != ACTION_REPLACED
            and rec["upstream_diff"].strip()
        ):
            return rec["upstream_diff"]
    return _recorded_diff(issue_body, repo_name)


def _upsert(source: str, issue: dict | None, edits: list[dict]) -> dict:
    return {
        "source": source,
        "number": (issue or {}).get("number"),
        "title": ISSUE_TITLE_PREFIX + source,
        "body": render_issue_body(source, edits),
    }


def _entry_digest(entry: dict) -> str:
    explicit = entry.get("diff_sha256")
    if isinstance(explicit, str) and explicit:
        return explicit
    diff_text = entry.get("upstream_diff") or ""
    return _diff_sha256(diff_text) if isinstance(diff_text, str) and diff_text.strip() else ""


def _entry_signatures(entries: Iterable[dict]) -> list[tuple[str, str, str]]:
    return sorted(
        (
            str(entry.get("repo") or ""),
            str(entry.get("action") or "unknown"),
            _entry_digest(entry),
        )
        for entry in entries
    )


def _recorded_entries(issue: dict) -> list[dict]:
    """Reconstruct recorded per-product entries paired with their diffs from an issue."""
    meta = issue.get("meta") if isinstance(issue.get("meta"), dict) else _issue_meta(issue)
    if not meta:
        return []
    source = str(meta.get("source") or "")
    body = issue.get("body") or ""
    by_repo: dict[str, list[dict]] = {}
    for raw_entry in meta.get("entries") or []:
        if isinstance(raw_entry, dict) and raw_entry.get("repo"):
            by_repo.setdefault(str(raw_entry["repo"]), []).append(raw_entry)
    repos = sorted({str(product) for product in meta.get("products") or []} | set(by_repo))
    reconstructed: list[dict] = []
    for repo in repos:
        repo_entries = by_repo.get(repo) or [{}]
        repo_diffs = _recorded_diffs(body, repo)
        used_indices: set[int] = set()
        for entry in repo_entries:
            diff_text = ""
            entry_sha = str(entry.get("diff_sha256") or "")
            matched_idx: int | None = None
            if entry_sha:
                for idx, candidate in enumerate(repo_diffs):
                    if (
                        idx not in used_indices
                        and candidate.strip()
                        and _diff_sha256(candidate) == entry_sha
                    ):
                        matched_idx = idx
                        break
            if matched_idx is None:
                for idx in range(len(repo_diffs)):
                    if idx not in used_indices:
                        matched_idx = idx
                        break
            if matched_idx is not None:
                used_indices.add(matched_idx)
                diff_text = repo_diffs[matched_idx]
            digest = entry_sha or (_diff_sha256(diff_text) if diff_text.strip() else "")
            reconstructed.append(
                {
                    "repo": repo,
                    "source": source,
                    "target": entry.get("target") or source,
                    "action": entry.get("action") or "unknown",
                    "last_product_commit": entry.get("last_product_commit") or "",
                    "upstream_diff": diff_text,
                    "diff_sha256": digest,
                }
            )
    return reconstructed


def _carried_entries(
    issue: dict | None, checked_repos: set[str], current: list[dict]
) -> list[dict]:
    """Entries of an open issue for products this run did not evaluate or previously replaced."""
    if not issue:
        return []
    meta = issue["meta"]
    source = str(meta.get("source") or "")
    current_repos = {edit["repo"] for edit in current}
    seen_replaced: set[tuple[str, str]] = {
        (edit["repo"], _entry_digest(edit))
        for edit in current
        if edit.get("action") == ACTION_REPLACED
    }
    carried: list[dict] = []
    for entry in _recorded_entries(issue):
        repo = entry["repo"]
        recorded_diff = entry["upstream_diff"]
        rec_sha = entry["diff_sha256"]
        acknowledged = _has_replacement_ack(issue, source, repo, recorded_diff, diff_sha256=rec_sha)
        is_replaced = entry["action"] == ACTION_REPLACED or acknowledged
        if repo in current_repos:
            if not is_replaced:
                continue
            if (repo, rec_sha) in seen_replaced:
                continue
            seen_replaced.add((repo, rec_sha))
            carried.append({**entry, "action": ACTION_REPLACED})
            continue
        if repo in checked_repos and not is_replaced:
            continue
        if is_replaced:
            if (repo, rec_sha) in seen_replaced:
                continue
            seen_replaced.add((repo, rec_sha))
        carried.append(
            {
                **entry,
                "action": ACTION_REPLACED if is_replaced else entry["action"],
            }
        )
    for ack in _issue_replacement_acks(issue):
        if ack.get("source") != source:
            continue
        ack_repo = str(ack.get("consumer") or "")
        ack_sha = str(ack.get("diff_sha256") or "")
        if not ack_repo or not ack_sha or (ack_repo, ack_sha) in seen_replaced:
            continue
        seen_replaced.add((ack_repo, ack_sha))
        carried.append(
            {
                "repo": ack_repo,
                "source": source,
                "target": source,
                "action": ACTION_REPLACED,
                "last_product_commit": "",
                "upstream_diff": str(ack.get("upstream_diff") or ""),
                "diff_sha256": ack_sha,
            }
        )
    return carried


def _recorded_diffs(body: str, repo: str) -> list[str]:
    matches = re.finditer(
        r"<details><summary>"
        + re.escape(repo)
        + r": upstream diff(?: \([^)\n]*\))?</summary>\n\n```diff\n(.*?)\n?```\n</details>",
        body,
        re.DOTALL,
    )
    return [(match.group(1) + "\n") if match.group(1) else "" for match in matches]


def _recorded_diff(body: str, repo: str) -> str:
    diffs = _recorded_diffs(body, repo)
    return diffs[0] if diffs else ""


def render_issue_body(source: str, edits: list[dict]) -> str:
    ordered = sorted(
        edits,
        key=lambda item: (
            item["repo"],
            0 if item.get("action") != ACTION_REPLACED else 1,
            item.get("last_product_commit") or "",
            _entry_digest(item),
        ),
    )
    products = sorted({edit["repo"] for edit in ordered})
    repo_counts: dict[str, int] = {}
    for edit in ordered:
        repo_counts[edit["repo"]] = repo_counts.get(edit["repo"], 0) + 1
    entries = []
    for edit in ordered:
        entry_meta = {
            "repo": edit["repo"],
            "target": edit.get("target") or source,
            "action": edit.get("action") or "unknown",
            "last_product_commit": edit.get("last_product_commit") or "",
        }
        digest = _entry_digest(edit)
        if digest:
            entry_meta["diff_sha256"] = digest
        entries.append(entry_meta)
    meta = json.dumps({"source": source, "products": products, "entries": entries}, sort_keys=True)
    lines = [
        f"The consumer template sync found product edits to `{source}` that Workflows does "
        "not carry. Carry them into the Workflows source (or decide they are product-only) "
        "so the next copy stops holding or merging them.",
        "",
        "Maint 68 re-checks this file on every sync and closes this issue once every product "
        "below holds a Workflows version again.",
        "",
        "| Product | File | Action | Last product commit |",
        "| --- | --- | --- | --- |",
    ]
    for edit in ordered:
        commit = edit.get("last_product_commit") or "unknown"
        lines.append(f"| {edit['repo']} | `{edit['target']}` | {edit['action']} | `{commit}` |")
    for edit in ordered:
        diff = edit.get("upstream_diff") or ""
        if len(diff) > _DIFF_LIMIT:
            diff = diff[:_DIFF_LIMIT] + "\n... (truncated)\n"
        digest = _entry_digest(edit)
        if repo_counts[edit["repo"]] > 1 and edit.get("action") == ACTION_REPLACED:
            summary_label = (
                f"{edit['repo']}: upstream diff (replaced {digest[:12]})"
                if digest
                else f"{edit['repo']}: upstream diff (replaced)"
            )
        else:
            summary_label = f"{edit['repo']}: upstream diff"
        lines += [
            "",
            f"<details><summary>{summary_label}</summary>",
            "",
            "```diff",
            diff.rstrip("\n"),
            "```",
            "</details>",
        ]
    lines += ["", f"<!-- {ISSUE_MARKER} {meta} -->"]
    return "\n".join(lines) + "\n"


def held_summary(results: Iterable[dict], open_sources: set[str]) -> dict[str, int]:
    """Count files held back by product edits and those with an open upstream issue."""
    held = merged = unknown = held_with_issue = 0
    for result in results:
        for edit in result.get("product_edits") or []:
            if edit.get("action") == ACTION_KEPT:
                held += 1
                if edit.get("source") in open_sources:
                    held_with_issue += 1
            elif edit.get("action") == ACTION_MERGED:
                merged += 1
        unknown += len(result.get("product_edit_unknown") or [])
    return {
        "held": held,
        "held_with_open_issue": held_with_issue,
        "merged": merged,
        "unknown": unknown,
    }


def _gh(*args: str, input_text: str | None = None) -> str:
    result = subprocess.run(
        ["gh", *args], check=True, capture_output=True, text=True, input=input_text
    )
    return result.stdout


def list_open_upstream_issues(repo: str) -> list[dict]:
    listed = json.loads(
        _gh(
            "issue",
            "list",
            "--repo",
            repo,
            "--state",
            "open",
            "--limit",
            "2000",
            "--json",
            "number,title,body,labels",
        )
        or "[]"
    )
    return [issue for issue in listed if str(issue.get("title", "")).startswith(ISSUE_TITLE_PREFIX)]


def list_issue_comments(repo: str, number: int) -> list[dict]:
    raw = _gh("issue", "view", str(number), "--repo", repo, "--json", "comments")
    parsed = json.loads(raw or "{}")
    comments = parsed.get("comments") if isinstance(parsed, dict) else []
    return comments if isinstance(comments, list) else []


def post_issue_comment(repo: str, number: int, body: str) -> None:
    _gh("issue", "comment", str(number), "--repo", repo, "--body-file", "-", input_text=body)


def _issue_labels(issue: dict) -> set[str]:
    labels = issue.get("labels") or []
    if labels and isinstance(labels[0], dict):
        return {str(item.get("name", "")) for item in labels}
    return {str(item) for item in labels}


def _ensure_priority_label(repo: str, number: int, issue: dict | None) -> None:
    labels = _issue_labels(issue or {})
    if any(label.startswith("priority:") for label in labels):
        return
    _gh("issue", "edit", str(number), "--repo", repo, "--add-label", "priority:normal")


def _load_results(results_dir: Path) -> list[dict]:
    results = []
    for path in sorted(results_dir.glob("*.json")) if results_dir.is_dir() else []:
        if path.name == _PENDING_UPSTREAM_UPSERTS:
            continue
        try:
            results.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"::warning::Unreadable sync result {path.name}: {exc}")
    return results


def _pending_upserts_path(results_dir: Path) -> Path:
    return results_dir / _PENDING_UPSTREAM_UPSERTS


def _load_pending_upserts(results_dir: Path) -> list[dict]:
    path = _pending_upserts_path(results_dir)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    if not isinstance(data, list):
        raise ValueError("expected a JSON list")
    return data


def _save_pending_upserts(results_dir: Path, items: list[dict]) -> None:
    path = _pending_upserts_path(results_dir)
    if not items:
        if path.is_file():
            path.unlink()
        return
    results_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=results_dir) as temp_dir:
        staged = Path(temp_dir) / path.name
        staged.write_text(json.dumps(items, sort_keys=True), encoding="utf-8")
        os.replace(staged, path)


def _merge_pending_into_plan(plan: dict[str, list], pending: list[dict]) -> None:
    upsert_sources = {str(item.get("source")) for item in plan["upsert"]}
    for item in pending:
        source = item.get("source")
        if not isinstance(source, str):
            continue
        plan["close"] = [entry for entry in plan["close"] if entry.get("source") != source]
        if source not in upsert_sources:
            plan["upsert"].append(item)
            upsert_sources.add(source)


def _record_pending_upsert(pending: list[dict], item: dict) -> list[dict]:
    source = item.get("source")
    updated = [entry for entry in pending if entry.get("source") != source]
    updated.append(item)
    return updated


def _drop_pending_upsert(pending: list[dict], source: str) -> list[dict]:
    return [entry for entry in pending if entry.get("source") != source]


def _append_summary(summary_path: str, text: str) -> None:
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")


def _hydrate_candidate_comments(
    results: list[dict],
    candidates: list[dict],
    repo: str,
) -> tuple[set[str], list[str]]:
    """Fetch comments for open issues whose products appear cleared without a body replaced entry."""
    checked_by_source: dict[str, set[str]] = {}
    current_by_source: dict[str, set[str]] = {}
    for result in results:
        repo_name = str(result.get("repo", ""))
        for source in result.get("product_edit_checked") or []:
            checked_by_source.setdefault(str(source), set()).add(repo_name)
        for edit in result.get("product_edits") or []:
            if edit.get("detection") == NOT_EDITED:
                continue
            if edit.get("action") in (
                ACTION_KEPT,
                ACTION_MERGED,
                ACTION_UNCHANGED,
                ACTION_REPLACED,
            ):
                current_by_source.setdefault(str(edit["source"]), set()).add(repo_name)

    unreadable_sources: set[str] = set()
    failure_messages: list[str] = []
    for issue in candidates:
        if "comments" in issue:
            continue
        meta = _issue_meta(issue)
        if not meta:
            continue
        source = meta.get("source")
        number = issue.get("number")
        if not isinstance(source, str) or not number:
            continue
        checked_repos = checked_by_source.get(source, set())
        current_repos = current_by_source.get(source, set())
        active_repos = checked_repos | current_repos
        if not active_repos:
            continue
        recorded_by_repo: dict[str, list[dict]] = {}
        for entry in meta.get("entries") or []:
            if isinstance(entry, dict) and entry.get("repo"):
                recorded_by_repo.setdefault(str(entry["repo"]), []).append(entry)
        needs_comments = any(
            str(product) in active_repos
            and any(
                entry.get("action") != ACTION_REPLACED
                for entry in recorded_by_repo.get(str(product), [{}])
            )
            for product in meta.get("products") or []
        )
        if not needs_comments:
            continue
        try:
            issue["comments"] = list_issue_comments(repo, int(number))
        except subprocess.CalledProcessError as exc:
            detail = _gh_error_detail(exc)
            message = f"Could not read comments for upstream issue #{number}: {detail}"
            failure_messages.append(message)
            unreadable_sources.add(source)
            print(f"::warning::{message}")
    return unreadable_sources, failure_messages


def run_upstream_issues(results_dir: Path, repo: str, dry_run: bool, summary_path: str) -> int:
    try:
        pending_upserts = _load_pending_upserts(results_dir)
    except (OSError, ValueError) as exc:
        message = f"Could not load {_PENDING_UPSTREAM_UPSERTS}: {exc}"
        print(f"::error::{message}")
        _append_summary(
            summary_path,
            f"## Product edits\n\n- Upstream issue reconciliation error: {message}\n",
        )
        return 1
    results = _load_results(results_dir)
    # A plain listing, not search: the search index lags and would open duplicates.
    try:
        candidates = list_open_upstream_issues(repo)
    except subprocess.CalledProcessError as exc:
        detail = _gh_error_detail(exc)
        message = f"Could not list upstream issues: {detail}"
        print(f"::error::{message}")
        _append_summary(
            summary_path,
            f"## Product edits\n\n- Upstream issue reconciliation error: {message}\n",
        )
        return 1
    unreadable_sources, comment_failures = _hydrate_candidate_comments(results, candidates, repo)
    plan_results = (
        [
            {
                **result,
                "product_edits": [
                    edit
                    for edit in result.get("product_edits") or []
                    if str(edit.get("source")) not in unreadable_sources
                ],
                "product_edit_checked": [
                    src
                    for src in result.get("product_edit_checked") or []
                    if str(src) not in unreadable_sources
                ],
            }
            for result in results
        ]
        if unreadable_sources
        else results
    )
    plan = plan_upstream_issues(plan_results, candidates)
    _merge_pending_into_plan(plan, pending_upserts)

    closing = {item["source"] for item in plan["close"]}
    open_sources = {
        str(meta["source"])
        for meta in (_issue_meta(issue) for issue in candidates)
        if meta and isinstance(meta.get("source"), str) and meta["source"] not in closing
    }
    failure_messages: list[str] = list(comment_failures)
    failures = len(comment_failures)
    upserted = 0
    for item in plan["upsert"]:
        if dry_run:
            print(f"[dry-run] would upsert upstream issue for {item['source']}")
            continue
        try:
            if item["number"]:
                _gh(
                    "issue",
                    "edit",
                    str(item["number"]),
                    "--repo",
                    repo,
                    "--body-file",
                    "-",
                    input_text=item["body"],
                )
            else:
                _gh(
                    "issue",
                    "create",
                    "--repo",
                    repo,
                    "--title",
                    item["title"],
                    "--label",
                    "priority:normal",
                    "--body-file",
                    "-",
                    input_text=item["body"],
                )
            open_sources.add(item["source"])
            upserted += 1
            pending_upserts = _drop_pending_upsert(pending_upserts, item["source"])
        except subprocess.CalledProcessError as exc:
            failures += 1
            detail = _gh_error_detail(exc)
            message = f"Could not upsert upstream issue for {item['source']}: {detail}"
            failure_messages.append(message)
            pending_upserts = _record_pending_upsert(pending_upserts, item)
            print(f"::warning::{message}")
    label_attempted: set[int] = set()
    for issue in candidates:
        meta = _issue_meta(issue)
        if not meta:
            continue
        source = meta.get("source")
        if not isinstance(source, str) or source in closing:
            continue
        number = issue.get("number")
        if not number:
            continue
        issue_number = int(number)
        if issue_number in label_attempted:
            continue
        label_attempted.add(issue_number)
        if dry_run:
            continue
        try:
            _ensure_priority_label(repo, issue_number, issue)
        except subprocess.CalledProcessError as exc:
            failures += 1
            detail = _gh_error_detail(exc)
            message = f"Could not label upstream issue #{issue_number}: {detail}"
            failure_messages.append(message)
            print(f"::warning::{message}")
    closed = 0
    for item in plan["close"]:
        if dry_run:
            print(f"[dry-run] would close upstream issue #{item['number']} for {item['source']}")
            continue
        try:
            _gh(
                "issue",
                "close",
                str(item["number"]),
                "--repo",
                repo,
                "--comment",
                "Every product named here now holds a Workflows version of "
                f"`{item['source']}` (the edit reached Workflows or the product removed it).",
            )
            closed += 1
        except subprocess.CalledProcessError as exc:
            failures += 1
            detail = _gh_error_detail(exc)
            message = f"Could not close upstream issue #{item['number']}: {detail}"
            failure_messages.append(message)
            print(f"::warning::{message}")

    counts = held_summary(results, open_sources)
    replaced_items = [
        (str(result.get("repo", "")), edit)
        for result in results
        for edit in result.get("product_edits") or []
        if edit.get("action") == ACTION_REPLACED
    ]
    lines = [
        "## Product edits",
        "",
        f"- Files held back by product edits: {counts['held']}",
        f"- Held files with an open upstream issue: {counts['held_with_open_issue']}",
        f"- Files replaced with Workflows version (recorded upstream issue): {len(replaced_items)}",
        f"- Files merged with a product edit kept: {counts['merged']}",
        f"- Files copied because history could not tell (cannot tell): {counts['unknown']}",
        f"- Upstream issues opened or updated: {upserted}; closed: {closed}; failures: {failures}",
        "",
    ]
    if replaced_items:
        lines.append("### Replaced files")
        lines.append("")
        for repo_name, edit in replaced_items:
            issue_ref = edit.get("upstream_issue") or "unknown"
            target_path = edit.get("target") or edit.get("source") or ""
            lines.append(f"- `{repo_name}` `{target_path}`: replaced (issue #{issue_ref})")
        lines.append("")
    if failure_messages:
        lines.append("### Upstream issue failures")
        lines.append("")
        for msg in failure_messages:
            lines.append(f"- {msg}")
        lines.append("")
    text = "\n".join(lines)
    print(text)
    _append_summary(summary_path, text)
    if not dry_run:
        _save_pending_upserts(results_dir, pending_upserts)
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    det = sub.add_parser("detect", help="classify one target file")
    det.add_argument("--workflows", type=Path, default=Path("."))
    det.add_argument("--source", required=True, help="source path inside Workflows")
    det.add_argument("--target", required=True, type=Path)
    iss = sub.add_parser("upstream-issues", help="open/update/close upstream issues")
    iss.add_argument("--results-dir", type=Path, required=True)
    iss.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    iss.add_argument("--dry-run", action="store_true")
    iss.add_argument("--summary", default=os.environ.get("GITHUB_STEP_SUMMARY", ""))
    args = parser.parse_args(argv)
    if args.command == "detect":
        detection = detect(args.workflows, args.source, args.target)
        payload = asdict(detection)
        payload.pop("base_text")
        print(json.dumps(payload, sort_keys=True))
        return 0
    return run_upstream_issues(args.results_dir, args.repo, args.dry_run, args.summary)


if __name__ == "__main__":
    sys.exit(main())
