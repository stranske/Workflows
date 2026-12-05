from __future__ import annotations

import json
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
    assert "L1 " in result.stdout or "level 1" in result.stdout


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


def test_producer_command_runs_twice_without_shell_and_times_out_at_120_seconds(
    tmp_path: Path,
) -> None:
    workdir = tmp_path / "fast-runs"
    fast = _run(
        "--producer",
        str(FIX / "producer" / "producer.json"),
        "--workdir",
        str(workdir),
        "--status-file",
        str(tmp_path / "status.txt"),
    )
    assert fast.returncode == 0, fast.stderr
    assert (workdir / "run-1" / "facts.json").is_file()
    assert (workdir / "run-2" / "facts.json").is_file()
    assert "level: 2" in fast.stdout

    producer = tmp_path / "producer.json"
    slow = tmp_path / "slow_emit.sh"
    slow.write_text("#!/usr/bin/env bash\nsleep 5\n", encoding="utf-8")
    slow.chmod(0o755)
    producer.write_text(
        json.dumps(
            {
                "schema_version": "interop-producer/v1",
                "repo": "stranske/Slow-Fixture",
                "reference_run": {
                    "command": ["bash", str(slow), "{output}"],
                    "timeout_seconds": 2,
                },
            }
        ),
        encoding="utf-8",
    )
    result = subprocess.run(
        [PYTHON, str(ROOT / "scripts/interop_self_check.py"), "--producer", str(producer)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 2
    assert "timeout" in result.stderr.lower()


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
    assert "next: none" in result.stdout
