#!/usr/bin/env python3
"""Report-only Level 0–2 interoperability self-check for producer repositories."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Literal

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import validate_run_contract as vrc  # noqa: E402

SCHEMA_DIR = ROOT / "docs" / "contracts" / "schemas"
DICTIONARY_PATH = ROOT / "docs" / "contracts" / "dictionary" / "terms.json"

MAX_TIMEOUT_SECONDS = 120
PRODUCER_ALLOWED_KEYS = frozenset({"schema_version", "repo", "reference_run", "expected_pages"})
REFERENCE_RUN_ALLOWED_KEYS = frozenset({"command", "timeout_seconds"})
_COMPUTED_FACT_READ_ERRORS = (OSError, UnicodeDecodeError, json.JSONDecodeError)

STATUS_CONTEXT = "interop/self-check"
STATUS_PREFIX = "interop-self-check/v1"

LevelOverall = Literal["0", "1", "2", "none", "unmeasured"]
LevelLineStatus = Literal["pass", "fail", "not measured"]

RULE_D6 = (
    "D6 Two reference runs must write the same relative paths and SHA-256 bytes "
    "for every file except run.json and manifest.json."
)
RULE_F1 = "F1 Each reference command must exit successfully within its timeout."
RULE_F7 = "F7 Level 0 requires two reference runs with a second output folder."
RULE_A1 = "A1 Each fact ontology_key must be admitted in the shared term dictionary."
RULE_A12 = (
    "A12 Each expected page_index must match the fact evidence.locator.page "
    "for the same ontology_key, step, and entity_ref when given."
)
RULE_A17 = (
    "A17 A computed fact must cite, by fact_refs, facts in the input file "
    "whose SHA-256 is its document_id."
)
RULE_L1_ENVELOPE = (
    "L1 run.json and manifest.json must conform to run-contract/v1 via validate_envelope."
)


@dataclass(frozen=True)
class LevelResult:
    number: int
    name: str
    status: LevelLineStatus
    reason: str


@dataclass(frozen=True)
class GradeReport:
    repo: str
    levels: tuple[LevelResult, LevelResult, LevelResult]
    overall: LevelOverall
    next_rule: str


def format_status(*, overall: LevelOverall, next_token: str) -> str:
    if len(next_token) > 80:
        msg = f"{STATUS_PREFIX} level={overall} next={next_token[:77]}..."
        if len(msg) > 140:
            raise ValueError("status line exceeds 140 characters")
        return msg
    line = f"{STATUS_PREFIX} level={overall} next={next_token}"
    if len(line) > 140:
        raise ValueError("status line exceeds 140 characters")
    return line


def parse_status(line: str) -> dict[str, str]:
    text = line.strip()
    if not text.startswith(STATUS_PREFIX + " "):
        raise ValueError(f"unexpected status prefix in {line!r}")
    parts = text.split()
    if len(parts) != 3:
        raise ValueError(f"expected three tokens in status line {line!r}")
    level_part, next_part = parts[1], parts[2]
    if not level_part.startswith("level="):
        raise ValueError(f"missing level= in {line!r}")
    if not next_part.startswith("next="):
        raise ValueError(f"missing next= in {line!r}")
    return {"level": level_part.split("=", 1)[1], "next": next_part.split("=", 1)[1]}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _relative_files(run_dir: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}
    for path in sorted(run_dir.rglob("*")):
        if path.is_file():
            rel = path.relative_to(run_dir).as_posix()
            files[rel] = path
    return files


def _check_level0(run1: Path, run2: Path | None) -> LevelResult:
    name = "determinism"
    if run2 is None:
        return LevelResult(0, name, "not measured", "no second run")
    if not run1.is_dir():
        return LevelResult(0, name, "fail", f"missing run folder {run1}")
    if not run2.is_dir():
        return LevelResult(0, name, "fail", f"missing second run folder {run2}")
    files1 = _relative_files(run1)
    files2 = _relative_files(run2)
    if not files1:
        return LevelResult(0, name, "fail", "first run wrote no files")
    if not files2:
        return LevelResult(0, name, "fail", "second run wrote no files")
    skip = {"run.json", "manifest.json"}
    rels1 = set(files1) - skip
    rels2 = set(files2) - skip
    if rels1 != rels2:
        missing = sorted(rels1 - rels2)
        extra = sorted(rels2 - rels1)
        detail = []
        if missing:
            detail.append(f"missing in second run: {', '.join(missing)}")
        if extra:
            detail.append(f"extra in second run: {', '.join(extra)}")
        return LevelResult(0, name, "fail", "; ".join(detail))
    for rel in sorted(rels1):
        if _sha256_file(files1[rel]) != _sha256_file(files2[rel]):
            return LevelResult(0, name, "fail", f"content hash mismatch for {rel} ({RULE_D6})")
    return LevelResult(
        0, name, "pass", "two runs are byte-identical except run.json and manifest.json"
    )


def _default_registry(repo: str) -> dict[str, Any]:
    return {
        "schema_version": "backplane-participants/v1",
        "contract": "run-contract/v1",
        "participants": [
            {
                "repo": repo,
                "role": "producer",
                "status": "emitting",
                "required_sections": [],
                "emitted_evidence_policy": vrc.EMITTED_EVIDENCE_POLICY,
                "contract_version": "run-contract/v1",
            }
        ],
    }


def _load_registry(path: Path | None, repo: str) -> dict[str, Any]:
    if path is None:
        return _default_registry(repo)
    registry = _load_json(path)
    if not isinstance(registry, dict):
        raise ValueError("registry must be a JSON object")
    if not any(
        isinstance(entry, dict) and entry.get("repo") == repo
        for entry in registry.get("participants", [])
    ):
        return _default_registry(repo)
    return registry


def _check_level1(run_dir: Path, repo: str, registry: dict[str, Any]) -> LevelResult:
    name = "envelope"
    run_json_path = run_dir / "run.json"
    manifest_path = run_dir / "manifest.json"
    if not run_json_path.is_file():
        return LevelResult(1, name, "fail", "missing run.json")
    try:
        envelope = _load_json(run_json_path)
    except (OSError, json.JSONDecodeError) as exc:
        return LevelResult(1, name, "fail", f"cannot read run.json: {exc}")
    if not isinstance(envelope, dict):
        return LevelResult(1, name, "fail", "run.json must be a JSON object")
    manifest = None
    if manifest_path.is_file():
        try:
            manifest = _load_json(manifest_path)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            return LevelResult(1, name, "fail", f"cannot read manifest.json: {exc}")
    report = vrc.validate_envelope(
        envelope=envelope,
        schema_dir=SCHEMA_DIR,
        registry=registry,
        repo=repo,
        manifest=manifest if isinstance(manifest, dict) else None,
        run_json=run_json_path,
    )
    if report.skipped:
        return LevelResult(
            1, name, "fail", "validate_envelope skipped (registry status none/candidate)"
        )
    if report.conformant:
        return LevelResult(1, name, "pass", "run.json and manifest.json conform")
    first = report.violations[0] if report.violations else None
    detail = first.message if first else "validate_envelope failed"
    return LevelResult(1, name, "fail", f"{RULE_L1_ENVELOPE} ({detail})")


def _find_fact(
    facts: list[Any],
    *,
    ontology_key: str,
    step: int | None,
    entity_ref: str | None,
) -> dict[str, Any] | None:
    for fact in facts:
        if not isinstance(fact, dict):
            continue
        if fact.get("ontology_key") != ontology_key:
            continue
        if step is not None and fact.get("step") != step:
            continue
        if entity_ref is not None and fact.get("entity_ref") != entity_ref:
            continue
        return fact
    return None


def _resolve_computed_from(run_dir: Path, raw_path: Any) -> Path | None:
    """Resolve a computed_from relative path inside run_dir, rejecting escapes."""
    if (
        not isinstance(raw_path, str)
        or not raw_path
        or raw_path.endswith("/")
        or "\x00" in raw_path
        or "\\" in raw_path
    ):
        return None
    posix_path = PurePosixPath(raw_path)
    win_path = PureWindowsPath(raw_path)
    if (
        posix_path.is_absolute()
        or win_path.is_absolute()
        or bool(win_path.drive)
        or not posix_path.parts
        or ".." in posix_path.parts
    ):
        return None
    run_root = run_dir.resolve()
    candidate = (run_root / Path(*posix_path.parts)).resolve()
    if not candidate.is_relative_to(run_root) or candidate == run_root:
        return None
    return candidate


def _check_computed_fact(fact: dict[str, Any], input_path: Path) -> bool:
    """Check Rule A17 for a computed fact against its input fact-set/v1 file."""
    if not input_path.is_file():
        return False
    try:
        raw_bytes = input_path.read_bytes()
        input_payload = json.loads(raw_bytes.decode("utf-8"))
    except _COMPUTED_FACT_READ_ERRORS:
        return False
    if not isinstance(input_payload, dict):
        return False
    if input_payload.get("schema_version") != "fact-set/v1":
        return False
    input_facts = input_payload.get("facts")
    if not isinstance(input_facts, list) or not all(isinstance(item, dict) for item in input_facts):
        return False

    input_report = vrc.validate_fact_sets(
        paths=[input_path], schema_dir=SCHEMA_DIR, dictionary_path=DICTIONARY_PATH
    )
    if not input_report.conformant:
        return False

    input_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    if fact.get("document_id") != f"document:{input_sha256}":
        return False

    evidence = fact.get("evidence")
    if not isinstance(evidence, dict) or evidence.get("method") != "computed":
        return False

    locator = evidence.get("locator")
    fact_refs = locator.get("fact_refs") if isinstance(locator, dict) else None
    if not isinstance(fact_refs, list) or not fact_refs:
        return False

    input_var_ids = {
        item["variable_id"]
        for item in input_facts
        if isinstance(item.get("variable_id"), str) and item["variable_id"]
    }
    return all(isinstance(ref, str) and ref in input_var_ids for ref in fact_refs)


def _check_level2(
    run_dir: Path,
    *,
    expected_pages_path: Path | None,
) -> LevelResult:
    name = "profiles"
    manifest_path = run_dir / "manifest.json"
    if not manifest_path.is_file():
        return LevelResult(2, name, "fail", "missing manifest.json for tracked_variables")
    try:
        manifest = _load_json(manifest_path)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return LevelResult(2, name, "fail", f"cannot read manifest.json: {exc}")
    if not isinstance(manifest, dict):
        return LevelResult(2, name, "fail", "manifest.json must be an object")
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list):
        return LevelResult(2, name, "fail", "manifest artifacts must be a list")

    tracked_paths: list[Path] = []
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            continue
        kind = artifact.get("kind")
        if kind in {"data", "report", "other"}:
            print(f"not graded: no admitted profile ({kind})", file=sys.stderr)
        elif kind == "tracked_variables":
            rel = artifact.get("path")
            if isinstance(rel, str):
                tracked_paths.append(run_dir / rel)

    if not tracked_paths:
        return LevelResult(2, name, "fail", "manifest has no tracked_variables artifact")

    for path in tracked_paths:
        if not path.is_file():
            return LevelResult(2, name, "fail", f"missing tracked_variables file {path.name}")
        report = vrc.validate_fact_sets(
            paths=[path], schema_dir=SCHEMA_DIR, dictionary_path=DICTIONARY_PATH
        )
        if not report.conformant:
            first = report.violations[0] if report.violations else None
            if first and "unknown ontology_key" in first.message:
                return LevelResult(2, name, "fail", RULE_A1)
            detail = first.message if first else "fact-set validation failed"
            return LevelResult(2, name, "fail", detail)

    if expected_pages_path is None:
        return LevelResult(2, name, "fail", "expected-pages file not provided")

    if not expected_pages_path.is_file():
        return LevelResult(2, name, "fail", f"missing expected-pages file {expected_pages_path}")

    try:
        expected_payload = _load_json(expected_pages_path)
    except (OSError, json.JSONDecodeError) as exc:
        return LevelResult(2, name, "fail", f"cannot read expected-pages: {exc}")

    if not isinstance(expected_payload, dict):
        return LevelResult(2, name, "fail", "expected-pages must be a JSON object")
    if expected_payload.get("schema_version") != "interop-expected-pages/v1":
        return LevelResult(
            2, name, "fail", "expected-pages schema_version must be interop-expected-pages/v1"
        )
    entries = expected_payload.get("facts")
    if not isinstance(entries, list):
        return LevelResult(2, name, "fail", "expected-pages facts must be a list")
    if not entries:
        return LevelResult(2, name, "fail", "expected-pages must name at least one fact")

    # Validate each entry before matching - reject malformed entries
    validated_entries: list[tuple[dict[str, Any], Path | None]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            return LevelResult(
                2, name, "fail", f"expected-pages entry must be a dict, got {type(entry).__name__}"
            )
        ontology_key = entry.get("ontology_key")
        if not isinstance(ontology_key, str):
            return LevelResult(
                2,
                name,
                "fail",
                f"expected-pages entry ontology_key must be a string, got {type(ontology_key).__name__ if ontology_key is not None else 'null'}",
            )
        has_page = "page_index" in entry
        has_computed = "computed_from" in entry
        if has_page and has_computed:
            return LevelResult(
                2,
                name,
                "fail",
                "expected-pages entry cannot set both page_index and computed_from",
            )
        if not has_page and not has_computed:
            return LevelResult(
                2,
                name,
                "fail",
                "expected-pages entry must set either page_index or computed_from",
            )
        resolved_input: Path | None = None
        if has_page:
            page_index = entry["page_index"]
            if type(page_index) is not int or page_index < 0:
                return LevelResult(
                    2,
                    name,
                    "fail",
                    "expected-pages entry page_index must be a non-negative integer",
                )
        else:
            resolved_input = _resolve_computed_from(run_dir, entry["computed_from"])
            if resolved_input is None:
                return LevelResult(
                    2,
                    name,
                    "fail",
                    "expected-pages entry computed_from must be a relative path inside the run folder",
                )
        validated_entries.append((entry, resolved_input))

    # Collect all facts from all tracked_variables artifacts
    all_facts: list[Any] = []
    for path in tracked_paths:
        fact_set = _load_json(path)
        facts = fact_set.get("facts") if isinstance(fact_set, dict) else None
        if not isinstance(facts, list):
            return LevelResult(2, name, "fail", "tracked_variables file has no facts list")
        all_facts.extend(facts)

    # Check all entries against the combined facts
    for entry, resolved_input in validated_entries:
        ontology_key = entry.get("ontology_key")
        step = entry.get("step") if "step" in entry else None
        entity_ref = entry.get("entity_ref") if "entity_ref" in entry else None
        if not isinstance(ontology_key, str):
            return LevelResult(
                2,
                name,
                "fail",
                f"expected-pages entry ontology_key must be a string, got {type(ontology_key).__name__ if ontology_key is not None else 'null'}",
            )
        fact = _find_fact(
            all_facts,
            ontology_key=ontology_key,
            step=step if isinstance(step, int) else None,
            entity_ref=entity_ref if isinstance(entity_ref, str) else None,
        )
        if fact is None:
            return LevelResult(
                2,
                name,
                "fail",
                f"expected-pages entry not found for ontology_key={ontology_key!r}",
            )
        if resolved_input is not None:
            if not _check_computed_fact(fact, resolved_input):
                return LevelResult(2, name, "fail", RULE_A17)
            continue
        page_index = entry.get("page_index")
        evidence = fact.get("evidence")
        locator = evidence.get("locator") if isinstance(evidence, dict) else None
        page = locator.get("page") if isinstance(locator, dict) else None
        if page != page_index:
            return LevelResult(2, name, "fail", RULE_A12)

    return LevelResult(2, name, "pass", "fact-sets and expected pages conform")


def _overall_level(levels: tuple[LevelResult, LevelResult, LevelResult]) -> LevelOverall:
    l0, l1, l2 = levels
    if l0.status == "not measured":
        return "unmeasured"
    if l0.status != "pass":
        return "none"
    if l1.status != "pass":
        return "0"
    if l2.status != "pass":
        return "1"
    return "2"


def _next_rule(levels: tuple[LevelResult, LevelResult, LevelResult], overall: LevelOverall) -> str:
    l0, l1, l2 = levels
    if overall == "2":
        return "none (Level 3 is a reader join test; see scripts/interop_status.py)"
    if overall == "unmeasured":
        return RULE_F7
    if overall == "none":
        if l0.status != "pass":
            if l0.status == "not measured":
                return RULE_F7
            return RULE_D6
        return RULE_L1_ENVELOPE
    if overall == "0":
        return RULE_L1_ENVELOPE
    if overall == "1":
        if l2.status == "fail":
            if RULE_A1 in l2.reason and "unknown ontology_key" in l2.reason:
                return RULE_A1
            if RULE_A12 in l2.reason:
                return RULE_A12
            if RULE_A17 in l2.reason:
                return RULE_A17
            return l2.reason
        return RULE_A12
    return "none"


def grade_run_dirs(
    run_dir: Path,
    *,
    second_run: Path | None,
    repo: str,
    registry_path: Path | None,
    expected_pages_path: Path | None,
) -> GradeReport:
    registry = _load_registry(registry_path, repo)
    l0 = _check_level0(run_dir, second_run)
    l1 = _check_level1(run_dir, repo, registry)
    l2 = _check_level2(run_dir, expected_pages_path=expected_pages_path)
    levels = (l0, l1, l2)
    overall = _overall_level(levels)
    return GradeReport(
        repo=repo,
        levels=levels,
        overall=overall,
        next_rule=_next_rule(levels, overall),
    )


def _render_report(report: GradeReport, *, as_json: bool) -> str:
    if as_json:
        payload = {
            "repo": report.repo,
            "levels": [
                {
                    "level": level.number,
                    "name": level.name,
                    "status": level.status,
                    "reason": level.reason,
                }
                for level in report.levels
            ],
            "level": report.overall,
            "next": report.next_rule,
        }
        return json.dumps(payload, indent=2, sort_keys=True) + "\n"
    lines = [f"interop self-check: {report.repo}"]
    for level in report.levels:
        lines.append(f"level {level.number} {level.name}: {level.status} ({level.reason})")
    lines.append(f"level: {report.overall}")
    lines.append(f"next: {report.next_rule}")
    return "\n".join(lines) + "\n"


def _read_producer(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"missing producer config {path}")
    payload = _load_json(path)
    if not isinstance(payload, dict):
        raise ValueError("producer.json must be a JSON object")
    unknown = set(payload) - PRODUCER_ALLOWED_KEYS
    if unknown:
        raise ValueError(f"unknown producer keys: {', '.join(sorted(unknown))}")
    if payload.get("schema_version") != "interop-producer/v1":
        raise ValueError("producer schema_version must be interop-producer/v1")
    repo = payload.get("repo")
    if not isinstance(repo, str) or "/" not in repo:
        raise ValueError("producer repo must be OWNER/NAME")
    reference = payload.get("reference_run")
    if not isinstance(reference, dict):
        raise ValueError("reference_run must be an object")
    ref_unknown = set(reference) - REFERENCE_RUN_ALLOWED_KEYS
    if ref_unknown:
        raise ValueError(f"unknown reference_run keys: {', '.join(sorted(ref_unknown))}")
    command = reference.get("command")
    if not isinstance(command, list) or not command or not all(isinstance(x, str) for x in command):
        raise ValueError("reference_run.command must be a non-empty string list")
    timeout = reference.get("timeout_seconds", MAX_TIMEOUT_SECONDS)
    if type(timeout) is not int or timeout < 1 or timeout > MAX_TIMEOUT_SECONDS:
        raise ValueError("reference_run.timeout_seconds must be 1..120")
    expected_pages = payload.get("expected_pages")
    if expected_pages is not None and not isinstance(expected_pages, str):
        raise ValueError("expected_pages must be a path string when present")
    return payload


def _run_reference_command(
    command: list[str], output_dir: Path, timeout_seconds: int
) -> str | None:
    argv = [part.replace("{output}", output_dir.as_posix()) for part in command]
    try:
        result = subprocess.run(
            argv,
            shell=False,
            timeout=timeout_seconds,
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
    except subprocess.TimeoutExpired:
        return f"reference command timed out after {timeout_seconds}s"
    except OSError as exc:
        return f"reference command could not start: {exc}"
    if result.stdout:
        print(result.stdout, end="", file=sys.stderr)
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    if result.returncode != 0:
        return f"reference command exited with code {result.returncode}"
    return None


def _grade_producer(
    producer_path: Path,
    *,
    workdir: Path | None,
    registry_path: Path | None,
) -> GradeReport:
    producer = _read_producer(producer_path)
    repo = producer["repo"]
    reference = producer["reference_run"]
    timeout = reference.get("timeout_seconds", MAX_TIMEOUT_SECONDS)
    expected_pages = producer.get("expected_pages")
    expected_pages_path = Path(expected_pages) if expected_pages is not None else None
    if expected_pages_path is not None and not expected_pages_path.is_absolute():
        # Configs typically use repo-relative paths. Keep config-relative fixture support.
        repo_relative = ROOT / expected_pages_path
        expected_pages_path = (
            repo_relative if repo_relative.is_file() else producer_path.parent / expected_pages_path
        )

    with (
        tempfile.TemporaryDirectory(prefix="interop-self-check-")
        if workdir is None
        else nullcontext(workdir)
    ) as base:
        run1 = Path(base).resolve() / "run-1"
        run2 = run1.with_name("run-2")
        for output in (run1, run2):
            if output.exists() or output.is_symlink():
                raise ValueError(f"output directory {output} already exists; use a fresh --workdir")
        for output in (run1, run2):
            output.mkdir(parents=True)

        errors = [
            f"{output.name}: {error}"
            for output in (run1, run2)
            if (error := _run_reference_command(reference["command"], output, timeout)) is not None
        ]
        if errors:
            levels = (
                LevelResult(0, "determinism", "fail", "; ".join(errors)),
                LevelResult(1, "envelope", "not measured", "reference command failed"),
                LevelResult(2, "profiles", "not measured", "reference command failed"),
            )
            return GradeReport(repo, levels, "none", RULE_F1)
        return grade_run_dirs(
            run1,
            second_run=run2,
            repo=repo,
            registry_path=registry_path,
            expected_pages_path=expected_pages_path,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path, nargs="?", default=None)
    parser.add_argument("--producer", type=Path, default=None)
    parser.add_argument("--workdir", type=Path, default=None)
    parser.add_argument("--second-run", type=Path, default=None)
    parser.add_argument("--repo", default=None)
    parser.add_argument("--registry", type=Path, default=None)
    parser.add_argument("--expected-pages", type=Path, default=None)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--status-file", type=Path, default=None)
    args = parser.parse_args(argv)

    try:
        if args.producer is not None:
            if args.run_dir is not None:
                raise ValueError("pass either RUN_DIR or --producer, not both")
            report = _grade_producer(
                args.producer,
                workdir=args.workdir,
                registry_path=args.registry,
            )
        else:
            if args.run_dir is None:
                raise ValueError("RUN_DIR or --producer is required")
            if not args.run_dir.is_dir():
                raise FileNotFoundError(f"missing run folder {args.run_dir}")
            if args.second_run is not None and not args.second_run.is_dir():
                raise FileNotFoundError(f"missing second run folder {args.second_run}")
            repo = args.repo
            if repo is None:
                run_json = args.run_dir / "run.json"
                if run_json.is_file():
                    envelope = _load_json(run_json)
                    if isinstance(envelope, dict) and isinstance(envelope.get("repo"), str):
                        repo = envelope["repo"]
                if repo is None:
                    repo = "unknown/unknown"
            report = grade_run_dirs(
                args.run_dir,
                second_run=args.second_run,
                repo=repo,
                registry_path=args.registry,
                expected_pages_path=args.expected_pages,
            )
        if args.status_file is not None:
            rule_token = report.next_rule.split()[0]
            if report.overall == "1" and rule_token not in {"A1", "A12", "A17"}:
                # Use stable tokens for prerequisites and other unnumbered diagnostics.
                if report.next_rule.startswith("expected-pages entry not found"):
                    rule_token = "expected-fact"
                elif "expected-pages" in report.next_rule:
                    rule_token = "expected-pages"
                else:
                    rule_token = "profiles"
            status_line = format_status(overall=report.overall, next_token=rule_token)
            args.status_file.write_text(status_line + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    sys.stdout.write(_render_report(report, as_json=args.json))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
