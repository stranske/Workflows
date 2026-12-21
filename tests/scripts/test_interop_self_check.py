from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from scripts import interop_self_check as isc

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests/fixtures/interop_self_check"
PYTHON = sys.executable


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [PYTHON, str(ROOT / "scripts/interop_self_check.py"), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def test_level2_fixture_prints_level_2_and_no_next_rule() -> None:
    result = _run(
        str(FIX / "level2"),
        "--second-run",
        str(FIX / "level2"),
        "--expected-pages",
        str(FIX / "expected_pages.json"),
    )
    assert result.returncode == 0, result.stderr
    assert "level: 2" in result.stdout
    assert "next: none" in result.stdout


def test_dictionary_term_missing_gives_level_1_and_names_rule_a1() -> None:
    result = _run(
        str(FIX / "level1"),
        "--second-run",
        str(FIX / "level1"),
        "--expected-pages",
        str(FIX / "expected_pages.json"),
    )
    assert result.returncode == 0, result.stderr
    assert "level: 1" in result.stdout
    assert "rule A1" in result.stdout or "A1 " in result.stdout


def test_missing_manifest_ref_gives_level_0_and_names_level_1_rule() -> None:
    result = _run(
        str(FIX / "level0"),
        "--second-run",
        str(FIX / "level0"),
        "--expected-pages",
        str(FIX / "expected_pages.json"),
    )
    assert result.returncode == 0, result.stderr
    assert "level: 0" in result.stdout
    assert "level 1 envelope: fail" in result.stdout
    assert "next: L1" in result.stdout
    assert "manifest_ref" in result.stdout


def test_differing_second_run_fails_level_0_and_names_rule_d6() -> None:
    result = _run(
        str(FIX / "nondeterministic/run-1"),
        "--second-run",
        str(FIX / "nondeterministic/run-2"),
        "--expected-pages",
        str(FIX / "expected_pages.json"),
    )
    assert result.returncode == 0, result.stderr
    assert "level 0 determinism: fail" in result.stdout
    assert "D6" in result.stdout


def test_single_folder_without_second_run_prints_unmeasured_not_zero() -> None:
    result = _run(
        str(FIX / "level2"),
        "--expected-pages",
        str(FIX / "expected_pages.json"),
    )
    assert result.returncode == 0, result.stderr
    assert "not measured" in result.stdout
    assert "level: unmeasured" in result.stdout
    assert "level: none" not in result.stdout


def test_expected_page_shifted_by_one_fails_level_2_and_names_rule_a12(tmp_path: Path) -> None:
    shifted = tmp_path / "pages.json"
    payload = json.loads((FIX / "expected_pages.json").read_text(encoding="utf-8"))
    payload["facts"][0]["page_index"] = 1
    shifted.write_text(json.dumps(payload), encoding="utf-8")
    result = _run(
        str(FIX / "level2"),
        "--second-run",
        str(FIX / "level2"),
        "--expected-pages",
        str(shifted),
    )
    assert result.returncode == 0, result.stderr
    assert "level 2 profiles: fail" in result.stdout
    assert "A12" in result.stdout


def test_exit_code_is_zero_for_every_graded_result_and_two_for_unreadable_input() -> None:
    ok = _run(
        str(FIX / "level2"),
        "--second-run",
        str(FIX / "level2"),
        "--expected-pages",
        str(FIX / "expected_pages.json"),
    )
    assert ok.returncode == 0
    bad = _run("/no/such/run", "--second-run", str(FIX / "level2"))
    assert bad.returncode == 2


@pytest.mark.parametrize(
    ("overall", "next_token"),
    [
        ("0", "D6"),
        ("1", "A1"),
        ("1", "A17"),
        ("2", "none"),
        ("none", "L1"),
        ("unmeasured", "F7"),
    ],
)
def test_status_line_round_trips_and_is_at_most_140_characters(
    overall: str, next_token: str
) -> None:
    line = isc.format_status(overall=overall, next_token=next_token)  # type: ignore[arg-type]
    assert len(line) <= 140
    assert isc.parse_status(line) == {"level": overall, "next": next_token}


def test_expected_pages_entry_not_object_fails_level_2(tmp_path: Path) -> None:
    bad_pages = tmp_path / "bad_pages.json"
    bad_pages.write_text(
        json.dumps(
            {
                "schema_version": "interop-expected-pages/v1",
                "facts": ["not a dict"],
            }
        ),
        encoding="utf-8",
    )
    result = _run(
        str(FIX / "level2"),
        "--second-run",
        str(FIX / "level2"),
        "--expected-pages",
        str(bad_pages),
    )
    assert result.returncode == 0, result.stderr
    assert "level 2 profiles: fail" in result.stdout
    assert "expected-pages entry must be a dict" in result.stdout


def test_expected_pages_entry_ontology_key_not_string_fails_level_2(tmp_path: Path) -> None:
    bad_pages = tmp_path / "bad_pages.json"
    bad_pages.write_text(
        json.dumps(
            {
                "schema_version": "interop-expected-pages/v1",
                "facts": [{"ontology_key": 123, "step": 1, "page_index": 1, "entity_ref": "e1"}],
            }
        ),
        encoding="utf-8",
    )
    result = _run(
        str(FIX / "level2"),
        "--second-run",
        str(FIX / "level2"),
        "--expected-pages",
        str(bad_pages),
    )
    assert result.returncode == 0, result.stderr
    assert "level 2 profiles: fail" in result.stdout
    assert "ontology_key must be a string" in result.stdout


def test_expected_pages_entry_missing_ontology_key_fails_level_2(tmp_path: Path) -> None:
    bad_pages = tmp_path / "bad_pages.json"
    bad_pages.write_text(
        json.dumps(
            {
                "schema_version": "interop-expected-pages/v1",
                "facts": [{"step": 1, "page_index": 1, "entity_ref": "e1"}],
            }
        ),
        encoding="utf-8",
    )
    result = _run(
        str(FIX / "level2"),
        "--second-run",
        str(FIX / "level2"),
        "--expected-pages",
        str(bad_pages),
    )
    assert result.returncode == 0, result.stderr
    assert "level 2 profiles: fail" in result.stdout
    assert "ontology_key must be a string" in result.stdout


def test_producer_command_runs_twice_without_shell_and_times_out_at_120_seconds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = FIX / "producer" / "producer.json"
    runs = tmp_path / "real runs"
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"participants": []}))
    status_file = tmp_path / "status.txt"
    result = _run(
        "--producer",
        str(fixture),
        "--workdir",
        str(runs),
        "--registry",
        str(registry),
        "--status-file",
        str(status_file),
    )
    assert result.returncode == 0, result.stderr
    assert "level: 2" in result.stdout
    assert (runs / "run-1" / "facts.json").is_file()
    assert (runs / "run-2" / "facts.json").is_file()
    assert isc.parse_status(status_file.read_text()) == {"level": "2", "next": "none"}

    payload = json.loads(fixture.read_text())
    payload["reference_run"] = {"command": ["emitter", "{output}/a; b", "{output}"]}
    producer = tmp_path / "producer.json"
    producer.write_text(json.dumps(payload))
    invocations = []

    def expire(argv: list[str], *, shell: bool, timeout: int, **kwargs: object) -> None:
        invocations.append((argv, shell, timeout))
        raise subprocess.TimeoutExpired(argv, timeout)

    monkeypatch.setattr(isc.subprocess, "run", expire)
    timed = tmp_path / "timed runs"
    assert isc.main(["--producer", str(producer), "--workdir", str(timed)]) == 0
    assert invocations == [
        (["emitter", str(timed / run / "a; b"), str(timed / run)], False, 120)
        for run in ("run-1", "run-2")
    ]
    assert "timed out after 120s" in capsys.readouterr().out


@pytest.mark.parametrize("manifest", [b"{", b"\xff"], ids=["invalid-json", "invalid-utf8"])
def test_malformed_producer_manifest_still_writes_report_and_status(
    tmp_path: Path, manifest: bytes
) -> None:
    fixture = FIX / "producer"
    payload = json.loads((fixture / "producer.json").read_text(encoding="utf-8"))
    payload["reference_run"]["command"] = [
        PYTHON,
        "-c",
        "from pathlib import Path\n"
        "from shutil import copytree\n"
        "from sys import argv\n"
        "output = Path(argv[2])\n"
        "copytree(argv[1], output, dirs_exist_ok=True)\n"
        "(output / 'manifest.json').write_bytes(bytes.fromhex(argv[3]))\n",
        str(fixture / "payload"),
        "{output}",
        manifest.hex(),
    ]
    producer = tmp_path / "producer.json"
    producer.write_text(json.dumps(payload), encoding="utf-8")
    status_file = tmp_path / "status.txt"

    args = ("--producer", str(producer), "--status-file", str(status_file))
    result = _run(*args)

    assert result.returncode == 0, result.stderr
    assert "level 1 envelope: fail (cannot read manifest.json:" in result.stdout
    assert "level 2 profiles: fail (cannot read manifest.json:" in result.stdout
    assert "level: 0\nnext: L1 " in result.stdout
    assert isc.parse_status(status_file.read_text(encoding="utf-8")) == {"level": "0", "next": "L1"}
    status_file.unlink()

    result = _run(*args, "--json")

    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["level"] == "0"
    assert [level["status"] for level in report["levels"]] == ["pass", "fail", "fail"]
    for level in report["levels"][1:]:
        assert level["reason"].startswith("cannot read manifest.json:")
    assert isc.parse_status(status_file.read_text(encoding="utf-8")) == {"level": "0", "next": "L1"}


def test_unreadable_producer_manifest_still_writes_report_and_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    producer = FIX / "producer" / "producer.json"
    runs = tmp_path / "runs"
    manifest = runs / "run-1" / "manifest.json"
    status_file = tmp_path / "status.txt"
    load_json = isc._load_json

    def deny_manifest_read(path: Path) -> object:
        if path == manifest:
            raise PermissionError("fixture manifest is unreadable")
        return load_json(path)

    monkeypatch.setattr(isc, "_load_json", deny_manifest_read)
    args = ["--producer", str(producer), "--workdir", str(runs), "--status-file", str(status_file)]
    result = isc.main(args)
    output, errors = capsys.readouterr()
    assert result == 0, errors
    assert (
        "level 1 envelope: fail (cannot read manifest.json: fixture manifest is unreadable)"
        in output
    )
    assert (
        "level 2 profiles: fail (cannot read manifest.json: fixture manifest is unreadable)"
        in output
    )
    assert "level: 0\nnext: L1 " in output
    assert isc.parse_status(status_file.read_text(encoding="utf-8")) == {"level": "0", "next": "L1"}


def test_missing_producer_executable_is_reported_as_level_zero_failure(tmp_path: Path) -> None:
    producer = tmp_path / "producer.json"
    producer.write_text(
        json.dumps(
            {
                "schema_version": "interop-producer/v1",
                "repo": "stranske/Interop-Fixture",
                "reference_run": {"command": [str(tmp_path / "missing-emitter"), "{output}"]},
            }
        )
    )
    status_file = tmp_path / "status.txt"
    result = _run("--producer", str(producer), "--status-file", str(status_file), "--json")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["level"] == "none"
    assert report["levels"][0]["status"] == "fail"
    assert "reference command could not start" in report["levels"][0]["reason"]
    assert report["next"].startswith("F1 ")
    assert isc.parse_status(status_file.read_text()) == {"level": "none", "next": "F1"}


@pytest.mark.parametrize("occupied", ["run-1", "run-2"])
def test_producer_preserves_occupied_output_without_invocation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, occupied: str
) -> None:
    directory = tmp_path / occupied
    directory.mkdir()
    sentinel = directory / "original.txt"
    sentinel.write_text("original")

    def unexpected_run(*args: object, **kwargs: object) -> None:
        pytest.fail("producer started with an occupied output directory")

    monkeypatch.setattr(isc.subprocess, "run", unexpected_run)
    fixture = FIX / "producer" / "producer.json"
    assert isc.main(["--producer", str(fixture), "--workdir", str(tmp_path)]) == 2
    assert sentinel.read_text() == "original"


def test_expected_pages_split_across_two_tracked_variables_artifacts_passes_level_2() -> None:
    result = _run(
        str(FIX / "level2_split"),
        "--second-run",
        str(FIX / "level2_split"),
        "--expected-pages",
        str(FIX / "level2_split_expected_pages.json"),
    )
    assert result.returncode == 0, result.stderr
    assert "level: 2" in result.stdout


@pytest.mark.parametrize(
    ("scenario", "level", "token", "diagnostic"),
    [
        ("determinism-and-envelope", "none", "D6", "content hash mismatch"),
        ("missing-expected-pages", "1", "expected-pages", "expected-pages file not provided"),
        ("unmatched-fact", "1", "expected-fact", "expected-pages entry not found"),
    ],
)
def test_status_file_records_first_failing_rule(
    tmp_path: Path, scenario: str, level: str, token: str, diagnostic: str
) -> None:
    status_file = tmp_path / "status.txt"
    args = [str(FIX / "level2"), "--second-run", str(FIX / "level2")]
    if scenario == "determinism-and-envelope":
        args = [
            str(FIX / "level0"),
            "--second-run",
            str(FIX / "nondeterministic" / "run-2"),
        ]
    elif scenario == "unmatched-fact":
        pages = json.loads((FIX / "expected_pages.json").read_text())
        pages["facts"][0]["ontology_key"] = "unmatched"
        expected = tmp_path / "expected.json"
        expected.write_text(json.dumps(pages))
        args.extend(["--expected-pages", str(expected)])

    result = _run(*args, "--status-file", str(status_file), "--json")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert any(diagnostic in entry["reason"] for entry in report["levels"])
    if scenario == "determinism-and-envelope":
        assert report["levels"][1]["status"] == "fail"
        assert report["next"].startswith("D6 ")
    else:
        assert diagnostic in report["next"]
    assert isc.parse_status(status_file.read_text()) == {"level": level, "next": token}


def _build_computed_run(
    tmp_path: Path,
    *,
    fact_refs: list[str] | None = None,
    evidence_method: str = "computed",
) -> tuple[Path, Path, Path]:
    run_dir = tmp_path / "computed-run"
    shutil.copytree(FIX / "level2", run_dir)

    inputs_dir = run_dir / "inputs"
    inputs_dir.mkdir()
    input_path = inputs_dir / "returns-facts.json"
    source_hash = "a" * 64
    returns_payload = {
        "schema_version": "fact-set/v1",
        "producer": "stranske/Interop-Fixture",
        "dictionary_version": "1",
        "facts": [
            {
                "schema_version": "tracked-variable/v1",
                "variable_id": "var:ret_2025_01",
                "ontology_key": "perf.period_return",
                "entity_ref": "fund:summit_arc_special_situations",
                "document_id": f"document:{source_hash}",
                "period_end": "2025-01-31",
                "frequency": "M",
                "return_basis": "net",
                "currency": "USD",
                "value": 0.01,
                "unit": "ratio_per_period",
                "provenance": {
                    "document": {"source_id": source_hash, "locator": {"page": 0}},
                    "mirror": {},
                },
                "evidence": {
                    "schema_version": "evidence-object/v1",
                    "evidence_id": "ev:ret_2025_01",
                    "fact_ref": "var:ret_2025_01",
                    "source_id": source_hash,
                    "method": "table",
                    "excerpt": "1.00%",
                    "locator": {"page": 0},
                },
            },
            {
                "schema_version": "tracked-variable/v1",
                "variable_id": "var:ret_2025_02",
                "ontology_key": "perf.period_return",
                "entity_ref": "fund:summit_arc_special_situations",
                "document_id": f"document:{source_hash}",
                "period_end": "2025-02-28",
                "frequency": "M",
                "return_basis": "net",
                "currency": "USD",
                "value": 0.02,
                "unit": "ratio_per_period",
                "provenance": {
                    "document": {"source_id": source_hash, "locator": {"page": 0}},
                    "mirror": {},
                },
                "evidence": {
                    "schema_version": "evidence-object/v1",
                    "evidence_id": "ev:ret_2025_02",
                    "fact_ref": "var:ret_2025_02",
                    "source_id": source_hash,
                    "method": "table",
                    "excerpt": "2.00%",
                    "locator": {"page": 0},
                },
            },
        ],
    }
    input_bytes = (json.dumps(returns_payload, indent=2) + "\n").encode("utf-8")
    input_path.write_bytes(input_bytes)
    input_sha = hashlib.sha256(input_bytes).hexdigest()

    refs = ["var:ret_2025_01", "var:ret_2025_02"] if fact_refs is None else fact_refs
    facts_payload = {
        "schema_version": "fact-set/v1",
        "producer": "stranske/Interop-Fixture",
        "dictionary_version": "1",
        "facts": [
            {
                "schema_version": "tracked-variable/v1",
                "variable_id": "var:annual_return_2025",
                "ontology_key": "perf.annual_return",
                "entity_ref": "fund:summit_arc_special_situations",
                "document_id": f"document:{input_sha}",
                "window_start": "2025-01-31",
                "window_end": "2025-02-28",
                "frequency": "M",
                "value": 0.1956,
                "unit": "ratio_per_year",
                "provenance": {
                    "document": {"source_id": input_sha},
                    "mirror": {},
                },
                "evidence": {
                    "schema_version": "evidence-object/v1",
                    "evidence_id": "ev:annual_return_2025",
                    "fact_ref": "var:annual_return_2025",
                    "source_id": input_sha,
                    "method": evidence_method,
                    "excerpt": None,
                    "locator": {"fact_refs": refs},
                },
            }
        ],
    }
    facts_path = run_dir / "facts.json"
    facts_bytes = (json.dumps(facts_payload, indent=2) + "\n").encode("utf-8")
    facts_path.write_bytes(facts_bytes)

    manifest_path = run_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifacts"][0]["sha256"] = hashlib.sha256(facts_bytes).hexdigest()
    manifest["artifacts"][0]["bytes"] = len(facts_bytes)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    expected_pages = tmp_path / "expected_pages.json"
    expected_pages.write_text(
        json.dumps(
            {
                "schema_version": "interop-expected-pages/v1",
                "facts": [
                    {
                        "ontology_key": "perf.annual_return",
                        "computed_from": "inputs/returns-facts.json",
                    }
                ],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return run_dir, expected_pages, input_path


def test_computed_fact_traced_to_its_input_file_passes_level_2(tmp_path: Path) -> None:
    run_dir, expected_pages, _ = _build_computed_run(tmp_path)
    status_file = tmp_path / "status.txt"
    result = _run(
        str(run_dir),
        "--second-run",
        str(run_dir),
        "--expected-pages",
        str(expected_pages),
        "--status-file",
        str(status_file),
        "--json",
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["level"] == "2"
    assert report["next"].startswith("none")
    assert isc.parse_status(status_file.read_text(encoding="utf-8")) == {
        "level": "2",
        "next": "none",
    }


def test_computed_fact_with_unknown_fact_ref_fails_and_names_rule_a17(tmp_path: Path) -> None:
    run_dir, expected_pages, _ = _build_computed_run(
        tmp_path,
        fact_refs=["var:ret_2025_01", "var:unknown_return"],
    )
    status_file = tmp_path / "status.txt"
    result = _run(
        str(run_dir),
        "--second-run",
        str(run_dir),
        "--expected-pages",
        str(expected_pages),
        "--status-file",
        str(status_file),
        "--json",
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["level"] == "1"
    assert report["next"].startswith("A17")
    assert isc.parse_status(status_file.read_text(encoding="utf-8")) == {
        "level": "1",
        "next": "A17",
    }


def test_computed_fact_document_id_mismatch_fails_and_names_rule_a17(tmp_path: Path) -> None:
    run_dir, expected_pages, input_path = _build_computed_run(tmp_path)
    original = input_path.read_bytes()
    mutated = original.replace(b"1.00%", b"1.01%", 1)
    assert len(mutated) == len(original)
    assert sum(a != b for a, b in zip(original, mutated, strict=True)) == 1
    input_path.write_bytes(mutated)

    status_file = tmp_path / "status.txt"
    result = _run(
        str(run_dir),
        "--second-run",
        str(run_dir),
        "--expected-pages",
        str(expected_pages),
        "--status-file",
        str(status_file),
        "--json",
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["level"] == "1"
    assert report["next"].startswith("A17")
    assert isc.parse_status(status_file.read_text(encoding="utf-8")) == {
        "level": "1",
        "next": "A17",
    }


def test_empty_expected_pages_list_fails_level_2(tmp_path: Path) -> None:
    empty_pages = tmp_path / "empty_pages.json"
    empty_pages.write_text(
        json.dumps({"schema_version": "interop-expected-pages/v1", "facts": []}),
        encoding="utf-8",
    )
    status_file = tmp_path / "status.txt"
    result = _run(
        str(FIX / "level2"),
        "--second-run",
        str(FIX / "level2"),
        "--expected-pages",
        str(empty_pages),
        "--status-file",
        str(status_file),
        "--json",
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["level"] == "1"
    assert report["levels"][2]["status"] == "fail"
    assert report["levels"][2]["reason"] == "expected-pages must name at least one fact"
    assert isc.parse_status(status_file.read_text(encoding="utf-8")) == {
        "level": "1",
        "next": "expected-pages",
    }


@pytest.mark.parametrize(
    "entry",
    [
        pytest.param(
            {
                "ontology_key": "fees.management_fee_rate",
                "page_index": 2,
                "computed_from": "inputs/returns-facts.json",
            },
            id="both-page-index-and-computed-from",
        ),
        pytest.param(
            {"ontology_key": "fees.management_fee_rate"},
            id="neither-page-index-nor-computed-from",
        ),
        pytest.param(
            {
                "ontology_key": "fees.management_fee_rate",
                "computed_from": "/etc/passwd",
            },
            id="absolute-computed-from",
        ),
        pytest.param(
            {
                "ontology_key": "fees.management_fee_rate",
                "computed_from": "../outside.json",
            },
            id="parent-traversal-computed-from",
        ),
        pytest.param(
            {
                "ontology_key": "fees.management_fee_rate",
                "computed_from": "inputs/../returns-facts.json",
            },
            id="nested-parent-traversal-computed-from",
        ),
    ],
)
def test_expected_pages_entry_locator_validation_fails_level_2(
    tmp_path: Path, entry: dict[str, object]
) -> None:
    bad_pages = tmp_path / "bad_pages.json"
    bad_pages.write_text(
        json.dumps({"schema_version": "interop-expected-pages/v1", "facts": [entry]}),
        encoding="utf-8",
    )
    result = _run(
        str(FIX / "level2"),
        "--second-run",
        str(FIX / "level2"),
        "--expected-pages",
        str(bad_pages),
        "--json",
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["level"] == "1"
    assert report["levels"][2]["status"] == "fail"


def test_computed_from_missing_or_non_fact_set_input_fails_with_rule_a17(tmp_path: Path) -> None:
    run_dir, expected_pages, input_path = _build_computed_run(tmp_path)
    input_path.unlink()
    missing = _run(
        str(run_dir),
        "--second-run",
        str(run_dir),
        "--expected-pages",
        str(expected_pages),
        "--json",
    )
    assert missing.returncode == 0, missing.stderr
    missing_report = json.loads(missing.stdout)
    assert missing_report["level"] == "1"
    assert missing_report["next"].startswith("A17")

    input_path.write_text(json.dumps({"schema_version": "other/v1", "facts": []}), encoding="utf-8")
    wrong_schema = _run(
        str(run_dir),
        "--second-run",
        str(run_dir),
        "--expected-pages",
        str(expected_pages),
        "--json",
    )
    assert wrong_schema.returncode == 0, wrong_schema.stderr
    wrong_report = json.loads(wrong_schema.stdout)
    assert wrong_report["level"] == "1"
    assert wrong_report["next"].startswith("A17")


def test_computed_from_with_non_computed_evidence_method_fails_with_rule_a17(
    tmp_path: Path,
) -> None:
    run_dir = tmp_path / "non-computed-run"
    shutil.copytree(FIX / "level2", run_dir)
    inputs_dir = run_dir / "inputs"
    inputs_dir.mkdir()
    input_path = inputs_dir / "source-facts.json"
    input_bytes = (FIX / "level2" / "facts.json").read_bytes()
    input_path.write_bytes(input_bytes)
    input_sha = hashlib.sha256(input_bytes).hexdigest()

    facts_path = run_dir / "facts.json"
    facts_payload = json.loads(facts_path.read_text(encoding="utf-8"))
    facts_payload["facts"][0]["document_id"] = f"document:{input_sha}"
    facts_payload["facts"][0]["evidence"]["source_id"] = input_sha
    facts_payload["facts"][0]["evidence"]["locator"]["fact_refs"] = ["var:step0"]
    facts_bytes = (json.dumps(facts_payload, indent=2) + "\n").encode("utf-8")
    facts_path.write_bytes(facts_bytes)

    manifest_path = run_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifacts"][0]["sha256"] = hashlib.sha256(facts_bytes).hexdigest()
    manifest["artifacts"][0]["bytes"] = len(facts_bytes)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    expected_pages = tmp_path / "expected_pages.json"
    expected_pages.write_text(
        json.dumps(
            {
                "schema_version": "interop-expected-pages/v1",
                "facts": [
                    {
                        "ontology_key": "fees.management_fee_rate",
                        "step": 0,
                        "computed_from": "inputs/source-facts.json",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    result = _run(
        str(run_dir),
        "--second-run",
        str(run_dir),
        "--expected-pages",
        str(expected_pages),
        "--json",
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["level"] == "1"
    assert report["next"].startswith("A17")
