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
