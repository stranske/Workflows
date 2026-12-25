#!/usr/bin/env python3
"""Refuse review repairs that weaken existing Python test assertions between two commits."""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

TEST_FILE_RE = re.compile(r"(^|/)(test_[^/]+\.py|[^/]+_test\.py)$")
_WHITESPACE_RE = re.compile(r"\s+")


@dataclass
class TestFunction:
    qualname: str
    assertions: list[str]
    body_fingerprint: str


@dataclass
class AssertionChange:
    test: str
    before: str
    after: str | None


@dataclass
class ComparisonResult:
    total_assertions: int
    changed_assertions: int
    removed_tests: list[str] = field(default_factory=list)
    assertion_changes: list[AssertionChange] = field(default_factory=list)
    parse_errors: list[str] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        if self.parse_errors:
            return 2
        if self.changed_assertions or self.removed_tests:
            return 1
        return 0


def is_test_file(path: str) -> bool:
    return bool(TEST_FILE_RE.search(path)) and path.endswith(".py")


def _git_output(args: list[str]) -> str:
    completed = subprocess.run(
        ["git", *args],
        check=True,
        text=True,
        capture_output=True,
    )
    return completed.stdout


def list_test_files(ref: str) -> list[str]:
    output = _git_output(["ls-tree", "-r", "--name-only", ref])
    return sorted(path for path in output.splitlines() if is_test_file(path))


def read_file_at(ref: str, path: str) -> str | None:
    exists = subprocess.run(
        ["git", "cat-file", "-e", f"{ref}:{path}"],
        capture_output=True,
        text=True,
    )
    if exists.returncode != 0:
        return None
    return _git_output(["show", f"{ref}:{path}"])


def _normalize_expr(node: ast.AST) -> str:
    return _WHITESPACE_RE.sub(" ", ast.unparse(node)).strip()


def _is_pytest_raises_or_warns(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return func.value.id == "pytest" and func.attr in {"raises", "warns"}
    if isinstance(func, ast.Name):
        return func.id in {"raises", "warns"}
    return False


def _extract_assertions(func_node: ast.FunctionDef) -> list[str]:
    assertions: list[str] = []
    for node in ast.walk(func_node):
        if isinstance(node, ast.Assert):
            assertions.append(_normalize_expr(node))
            continue
        if isinstance(node, ast.With):
            for item in node.items:
                if _is_pytest_raises_or_warns(item.context_expr):
                    assertions.append(_normalize_expr(item.context_expr))
    return assertions


def _body_fingerprint(func_node: ast.FunctionDef) -> str:
    return ast.dump(
        ast.Module(body=list(func_node.body), type_ignores=[]),
        annotate_fields=False,
    )


def _iter_test_functions(tree: ast.Module, path: str) -> Iterable[tuple[str, ast.FunctionDef]]:
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            yield f"{path}::{node.name}", node
        if isinstance(node, ast.ClassDef):
            for child in node.body:
                if isinstance(child, ast.FunctionDef) and child.name.startswith("test_"):
                    yield f"{path}::{node.name}::{child.name}", child


def _parse_test_functions(ref: str, path: str, source: str) -> dict[str, TestFunction]:
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as exc:
        raise ValueError(f"{path}@{ref}: {exc}") from exc
    if not isinstance(tree, ast.Module):
        raise ValueError(f"{path}@{ref}: expected module")
    tests: dict[str, TestFunction] = {}
    for qualname, func_node in _iter_test_functions(tree, path):
        tests[qualname] = TestFunction(
            qualname=qualname,
            assertions=_extract_assertions(func_node),
            body_fingerprint=_body_fingerprint(func_node),
        )
    return tests


def collect_tests(ref: str) -> tuple[dict[str, TestFunction], list[str]]:
    tests: dict[str, TestFunction] = {}
    errors: list[str] = []
    for path in list_test_files(ref):
        source = read_file_at(ref, path)
        if source is None:
            continue
        try:
            tests.update(_parse_test_functions(ref, path, source))
        except ValueError as exc:
            errors.append(str(exc))
    return tests, errors


def _resolve_head_match(
    base_test: TestFunction,
    head_tests: dict[str, TestFunction],
    head_by_fingerprint: dict[str, str],
) -> str | None:
    if base_test.qualname in head_tests:
        return base_test.qualname
    return head_by_fingerprint.get(base_test.body_fingerprint)


def compare_test_assertions(base_ref: str, head_ref: str) -> ComparisonResult:
    base_tests, base_errors = collect_tests(base_ref)
    head_tests, head_errors = collect_tests(head_ref)
    parse_errors = base_errors + head_errors
    if parse_errors:
        return ComparisonResult(
            total_assertions=0,
            changed_assertions=0,
            parse_errors=parse_errors,
        )

    head_by_fingerprint = {test.body_fingerprint: qualname for qualname, test in head_tests.items()}

    assertion_changes: list[AssertionChange] = []
    removed_tests: list[str] = []
    total_assertions = 0
    changed_assertions = 0
    used_head: set[str] = set()

    for base_test in base_tests.values():
        head_qualname = _resolve_head_match(base_test, head_tests, head_by_fingerprint)
        if head_qualname is None:
            removed_tests.append(base_test.qualname)
            total_assertions += len(base_test.assertions)
            changed_assertions += len(base_test.assertions)
            continue

        used_head.add(head_qualname)
        head_test = head_tests[head_qualname]
        head_counter = Counter(head_test.assertions)
        matched_counter = Counter()

        for index, before in enumerate(base_test.assertions):
            total_assertions += 1
            if head_counter[before] > matched_counter[before]:
                matched_counter[before] += 1
                continue

            after: str | None = None
            if index < len(head_test.assertions):
                candidate = head_test.assertions[index]
                if candidate != before:
                    after = candidate
            changed_assertions += 1
            assertion_changes.append(
                AssertionChange(test=base_test.qualname, before=before, after=after)
            )

    return ComparisonResult(
        total_assertions=total_assertions,
        changed_assertions=changed_assertions,
        removed_tests=removed_tests,
        assertion_changes=assertion_changes,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", help="Base git ref (reviewed commit)")
    parser.add_argument("head", help="Head git ref to compare")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable findings")
    args = parser.parse_args(argv)

    try:
        result = compare_test_assertions(args.base, args.head)
    except subprocess.CalledProcessError as exc:
        print(f"git read error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        payload = {
            "summary": f"{result.changed_assertions} of {result.total_assertions} assertions changed",
            "total_assertions": result.total_assertions,
            "changed_assertions": result.changed_assertions,
            "removed_tests": result.removed_tests,
            "assertion_changes": [
                {"test": change.test, "before": change.before, "after": change.after}
                for change in result.assertion_changes
            ],
            "parse_errors": result.parse_errors,
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
        return result.exit_code

    if result.parse_errors:
        for error in result.parse_errors:
            print(error, file=sys.stderr)
        return 2

    for removed in result.removed_tests:
        print(f"removed test: {removed}", file=sys.stderr)
    for change in result.assertion_changes:
        if change.after is None:
            print(
                f"altered assertion in {change.test}: {change.before} -> (gone)",
                file=sys.stderr,
            )
        else:
            print(
                f"altered assertion in {change.test}: {change.before} -> {change.after}",
                file=sys.stderr,
            )

    print(f"{result.changed_assertions} of {result.total_assertions} assertions changed")
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
