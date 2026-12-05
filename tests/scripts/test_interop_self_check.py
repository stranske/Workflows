from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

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


def test_producer_nonzero_exit_fails_with_exit_code_2_and_reports_diagnostics(
    tmp_path: Path,
) -> None:
    producer = tmp_path / "producer.json"
    fail_script = tmp_path / "fail_emit.sh"
    fail_script.write_text(
        "#!/usr/bin/env bash\necho 'diagnostic to stdout'\necho 'diagnostic to stderr' >&2\nexit 1\n",
        encoding="utf-8",
    )
    fail_script.chmod(0o755)
    producer.write_text(
        json.dumps(
            {
                "schema_version": "interop-producer/v1",
                "repo": "stranske/Fail-Fixture",
                "reference_run": {
                    "command": [
                        "bash",
                        str(fail_script),
                        "{output}",
                    ],
                    "timeout_seconds": 120,
                },
            }
        ),
        encoding="utf-8",
    )
    result = _run(
        "--producer",
        str(producer),
        "--workdir",
        str(tmp_path / "workdir"),
    )
    assert result.returncode == 2
    assert "diagnostic to stdout" in result.stderr
    assert "diagnostic to stderr" in result.stderr
    assert "failed with exit code 1" in result.stderr
    # The workdir and run-1 are created (by mkdir in _run_reference_command) but run-2 is not
    assert (tmp_path / "workdir" / "run-1").exists()
    assert not (tmp_path / "workdir" / "run-2").exists()


def test_producer_rejects_existing_run1_directory(tmp_path: Path) -> None:
    workdir = tmp_path / "workdir"
    workdir.mkdir()
    run1 = workdir / "run-1"
    run1.mkdir()
    (run1 / "sentinel.txt").write_text("must not be deleted", encoding="utf-8")
    producer = tmp_path / "producer.json"
    producer.write_text(
        json.dumps(
            {
                "schema_version": "interop-producer/v1",
                "repo": "stranske/Existing-Run-Fixture",
                "reference_run": {
                    "command": [
                        "bash",
                        str(FIX / "producer" / "emit_reference_run.sh"),
                        "{output}",
                    ],
                    "timeout_seconds": 120,
                },
            }
        ),
        encoding="utf-8",
    )
    result = _run(
        "--producer",
        str(producer),
        "--workdir",
        str(workdir),
    )
    assert result.returncode == 2
    assert "already exists" in result.stderr
    assert (run1 / "sentinel.txt").exists()
    assert (run1 / "sentinel.txt").read_text(encoding="utf-8") == "must not be deleted"


def test_subprocess_execution_uses_argv_without_shell_and_default_timeout_120(
    tmp_path: Path,
) -> None:
    # Mock subprocess.run to verify it's called with argv (list) not shell, and timeout=120
    # We need to import the module to patch it correctly
    from scripts import interop_self_check as isc_module

    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_result.stdout = ""
    mock_result.stderr = ""
    mock_result.check = MagicMock()

    with patch.object(isc_module.subprocess, "run", return_value=mock_result) as mock_run:
        producer = tmp_path / "producer.json"
        producer.write_text(
            json.dumps(
                {
                    "schema_version": "interop-producer/v1",
                    "repo": "stranske/Mock-Fixture",
                    "reference_run": {
                        "command": ["echo", "test", "{output}"],
                        "timeout_seconds": 120,
                    },
                }
            ),
            encoding="utf-8",
        )
        # Call _grade_producer directly
        report, text = isc_module._grade_producer(
            producer,
            workdir=tmp_path / "workdir",
            registry_path=None,
            as_json=False,
        )

        # Verify subprocess.run was called twice (once for run-1, once for run-2)
        assert mock_run.call_count == 2

        # Check both calls
        for call_args in mock_run.call_args_list:
            # Check that shell=False (not using shell) - it should not be in kwargs or be False
            assert call_args[1].get("shell") is False or "shell" not in call_args[1]

            # Check that timeout is passed
            assert "timeout" in call_args[1]
            assert call_args[1]["timeout"] == 120

            # Check that check=True
            assert call_args[1].get("check") is True

            # Check that capture_output=True
            assert call_args[1].get("capture_output") is True

            # Check that text=True
            assert call_args[1].get("text") is True


def test_producer_rejects_timeout_exceeding_120_seconds(tmp_path: Path) -> None:
    producer = tmp_path / "producer.json"
    producer.write_text(
        json.dumps(
            {
                "schema_version": "interop-producer/v1",
                "repo": "stranske/Timeout-Exceed-Fixture",
                "reference_run": {
                    "command": [
                        "bash",
                        str(FIX / "producer" / "emit_reference_run.sh"),
                        "{output}",
                    ],
                    "timeout_seconds": 121,
                },
            }
        ),
        encoding="utf-8",
    )
    result = _run("--producer", str(producer))
    assert result.returncode == 2
    assert "timeout_seconds must be 1..120" in result.stderr


def test_producer_rejects_existing_run2_directory(tmp_path: Path) -> None:
    workdir = tmp_path / "workdir"
    workdir.mkdir()
    run2 = workdir / "run-2"
    run2.mkdir()
    (run2 / "sentinel.txt").write_text("must not be deleted", encoding="utf-8")
    producer = tmp_path / "producer.json"
    producer.write_text(
        json.dumps(
            {
                "schema_version": "interop-producer/v1",
                "repo": "stranske/Existing-Run2-Fixture",
                "reference_run": {
                    "command": [
                        "bash",
                        str(FIX / "producer" / "emit_reference_run.sh"),
                        "{output}",
                    ],
                    "timeout_seconds": 120,
                },
            }
        ),
        encoding="utf-8",
    )
    result = _run(
        "--producer",
        str(producer),
        "--workdir",
        str(workdir),
    )
    assert result.returncode == 2
    assert "already exists" in result.stderr
    assert (run2 / "sentinel.txt").exists()
    assert (run2 / "sentinel.txt").read_text(encoding="utf-8") == "must not be deleted"


def test_repository_relative_expected_pages_path_reaches_level_2(tmp_path: Path) -> None:
    # Test that repository-relative expected_pages path works
    # producer.json has expected_pages pointing to a repo-relative path
    result = _run(
        "--producer",
        str(FIX / "repo_relative" / "producer.json"),
        "--workdir",
        str(tmp_path / "workdir"),
    )
    assert result.returncode == 0, result.stderr
    assert "level: 2" in result.stdout
    assert "next: none" in result.stdout


def test_status_file_writes_and_round_trips_from_cli(tmp_path: Path) -> None:
    status_file = tmp_path / "status.txt"
    result = _run(
        str(FIX / "level2"),
        "--second-run",
        str(FIX / "level2"),
        "--expected-pages",
        str(FIX / "expected_pages.json"),
        "--status-file",
        str(status_file),
    )
    assert result.returncode == 0, result.stderr
    status_line = status_file.read_text(encoding="utf-8").strip()
    parsed = isc.parse_status(status_line)
    assert parsed["level"] == "2"
    assert parsed["next"] == "none"
    assert isc.format_status(overall="2", next_token="none") == status_line


def test_status_file_with_unmatched_expected_entry_preserves_rule_token(tmp_path: Path) -> None:
    shifted = tmp_path / "pages.json"
    payload = json.loads((FIX / "expected_pages.json").read_text(encoding="utf-8"))
    payload["facts"][0]["page_index"] = 999
    shifted.write_text(json.dumps(payload), encoding="utf-8")
    status_file = tmp_path / "status.txt"
    result = _run(
        str(FIX / "level2"),
        "--second-run",
        str(FIX / "level2"),
        "--expected-pages",
        str(shifted),
        "--status-file",
        str(status_file),
    )
    assert result.returncode == 0, result.stderr
    assert "A12" in result.stdout
    status_line = status_file.read_text(encoding="utf-8").strip()
    parsed = isc.parse_status(status_line)
    assert parsed["level"] == "1"
    assert parsed["next"] == "A12"
