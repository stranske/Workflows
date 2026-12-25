import datetime as dt
import importlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

# The allowlist is the observability EXEMPTION list; it grows whenever a consumer is registered
# without a traced runtime. Its membership is pinned on purpose in
# tests/workflows/test_langsmith_metrics_dashboard.py, so deriving the count here keeps that
# single visible guard and stops every legitimate registration from reddening these dashboards.
REGISTRY_SIZE = len(
    json.loads(
        (
            Path(__file__).resolve().parents[2] / "config" / "langsmith_fleet_registry.json"
        ).read_text(encoding="utf-8")
    )["repos"]
)
ALLOWLIST_SIZE = len(
    json.loads(
        (
            Path(__file__).resolve().parents[2] / "config" / "langsmith_fleet_allowlist.json"
        ).read_text(encoding="utf-8")
    )["repos"]
)

# Gate's deliberate-break job intentionally installs only pytest. Keep the pure
# dashboard-helper checks collectable there without weakening production imports.
if importlib.util.find_spec("jsonschema") is None:
    jsonschema_stub = ModuleType("jsonschema")
    jsonschema_stub.__dict__["Draft202012Validator"] = object
    sys.modules["jsonschema"] = jsonschema_stub

generator = importlib.import_module("scripts.metrics_dashboard_generator")

_FLEET_FIXTURE_NOW = dt.datetime(2026, 5, 25, tzinfo=dt.UTC)


def test_build_dashboard_includes_repo_sections() -> None:
    entries = [
        {
            "repo": "octo/alpha",
            "duration_ms": 10,
            "timestamp": "2024-01-01T00:00:00Z",
        },
        {
            "repo": "octo/alpha",
            "duration_ms": 20,
            "timestamp": "2024-01-02T00:00:00Z",
        },
        {
            "repo": "octo/beta",
            "duration_ms": 5,
            "timestamp": "2024-01-01T00:00:00Z",
        },
    ]

    output = generator.build_dashboard(entries, errors=1)

    assert "## Org Summary" in output
    assert "| Metric | Mean | P50 | P90 | P99 | Trend | Status |" in output
    assert "## Per-Repo Summary" in output
    assert "| Repo | Entries | Metrics tracked | Last update |" in output
    assert "| octo/alpha | 2 | 1 | 2024-01-02T00:00:00Z |" in output
    assert "| octo/beta | 1 | 1 | 2024-01-01T00:00:00Z |" in output
    assert "## Repo Details" in output
    assert "### octo/alpha" in output
    assert "### octo/beta" in output
    assert "| Metric | Mean | P50 | P90 | P99 | Trend | Status |" in output
    assert "Entries: 2" in output
    assert "Entries: 1" in output


def test_build_dashboard_handles_missing_fields() -> None:
    output = generator.build_dashboard([], errors=0)

    assert "No repo metrics found." in output


def test_build_dashboard_reports_no_numeric_metrics() -> None:
    entries = [
        {"repo": "octo/alpha", "status": "ok", "timestamp": "2024-01-01T00:00:00Z"},
        {"repo": "octo/alpha", "status": "warn", "timestamp": "2024-01-02T00:00:00Z"},
    ]

    output = generator.build_dashboard(entries, errors=0)

    assert "No numeric metrics found." in output


def test_parse_field_list_splits_commas() -> None:
    fields = generator._parse_field_list(["duration_ms,coverage", "failures"])

    assert fields == ["duration_ms", "coverage", "failures"]


def test_load_config_validates_fields(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        (
            "{"
            '"metrics_path": "metrics.ndjson", '
            '"output_path": "out.md", '
            '"numeric_fields": ["a", "b"], '
            '"thresholds": {"duration_ms": {"ok": 10, "warn": 20, "higher_is_better": false}}'
            "}"
        ),
        encoding="utf-8",
    )

    config = generator._validate_config(generator._load_config(config_path))

    assert config["metrics_path"] == "metrics.ndjson"
    assert config["output_path"] == "out.md"
    assert config["numeric_fields"] == ["a", "b"]
    assert config["thresholds"]["duration_ms"]["ok"] == 10.0
    assert config["thresholds"]["duration_ms"]["warn"] == 20.0
    assert config["thresholds"]["duration_ms"]["higher_is_better"] is False


def test_main_uses_config_defaults(tmp_path: Path) -> None:
    metrics_path = tmp_path / "metrics.ndjson"
    metrics_path.write_text(
        "\n".join(
            [
                '{"repo": "octo/alpha", "duration_ms": 10, "timestamp": "2024-01-01T00:00:00Z"}',
                '{"repo": "octo/alpha", "duration_ms": 20, "timestamp": "2024-01-02T00:00:00Z"}',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "dashboard.md"
    config_path = tmp_path / "config.json"
    config_path.write_text(
        (
            "{"
            f'"metrics_path": "{metrics_path}", '
            f'"output_path": "{output_path}", '
            '"numeric_fields": ["duration_ms"]'
            "}"
        ),
        encoding="utf-8",
    )

    exit_code = generator.main(["--config", str(config_path)])

    assert exit_code == 0
    content = output_path.read_text(encoding="utf-8")
    assert "| duration_ms |" in content


def test_main_resolves_relative_config_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    metrics_path = config_dir / "metrics.ndjson"
    metrics_path.write_text(
        "\n".join(
            [
                '{"repo": "octo/alpha", "duration_ms": 10, "timestamp": "2024-01-01T00:00:00Z"}',
                '{"repo": "octo/alpha", "duration_ms": 20, "timestamp": "2024-01-02T00:00:00Z"}',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    config_path = config_dir / "config.json"
    config_path.write_text(
        (
            "{"
            '"metrics_path": "metrics.ndjson", '
            '"output_path": "dashboard.md", '
            '"numeric_fields": ["duration_ms"]'
            "}"
        ),
        encoding="utf-8",
    )
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.chdir(run_dir)

    exit_code = generator.main(["--config", str(config_path)])

    assert exit_code == 0
    output_path = config_dir / "dashboard.md"
    assert output_path.exists()
    content = output_path.read_text(encoding="utf-8")
    assert "| duration_ms |" in content


def test_build_dashboard_includes_status_thresholds() -> None:
    entries = [
        {"repo": "octo/alpha", "duration_ms": 10, "timestamp": "2024-01-01T00:00:00Z"},
        {"repo": "octo/alpha", "duration_ms": 20, "timestamp": "2024-01-02T00:00:00Z"},
    ]
    thresholds = {"duration_ms": {"ok": 15, "warn": 25, "higher_is_better": False}}

    output = generator.build_dashboard(entries, errors=0, thresholds=thresholds)

    assert "| duration_ms |" in output
    assert "| WARN |" in output


def test_load_config_rejects_thresholds_with_bad_order(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        (
            "{"
            '"metrics_path": "metrics.ndjson", '
            '"output_path": "out.md", '
            '"thresholds": {"duration_ms": {"ok": 10, "warn": 20, "higher_is_better": true}}'
            "}"
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="ok >= warn"):
        generator._validate_config(generator._load_config(config_path))


def test_load_config_rejects_lower_is_better_order(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        (
            "{"
            '"metrics_path": "metrics.ndjson", '
            '"output_path": "out.md", '
            '"thresholds": {"duration_ms": {"ok": 30, "warn": 20, "higher_is_better": false}}'
            "}"
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="ok <= warn"):
        generator._validate_config(generator._load_config(config_path))


def test_main_writes_output(tmp_path: Path) -> None:
    metrics_path = tmp_path / "metrics.ndjson"
    metrics_path.write_text(
        "\n".join(
            [
                '{"repo": "octo/alpha", "duration_ms": 10, "timestamp": "2024-01-01T00:00:00Z"}',
                '{"repo": "octo/alpha", "duration_ms": 20, "timestamp": "2024-01-02T00:00:00Z"}',
            ]
        ),
        encoding="utf-8",
    )
    output_path = tmp_path / "dashboard.md"

    exit_code = generator.main(
        ["--path", str(metrics_path), "--output", str(output_path), "--fields", "duration_ms"]
    )

    assert exit_code == 0
    assert output_path.exists()
    content = output_path.read_text(encoding="utf-8")
    assert "# Weekly Metrics Dashboard" in content


def test_build_dashboard_from_path_includes_langsmith_fleet_status(tmp_path: Path) -> None:
    metrics_path = tmp_path / "metrics.ndjson"
    metrics_path.write_text(
        '{"repo": "octo/alpha", "duration_ms": 10, "timestamp": "2024-01-01T00:00:00Z"}\n',
        encoding="utf-8",
    )

    fleet_src = Path("tests/fixtures/langsmith_fleet/valid.ndjson")
    fleet_path = tmp_path / "langsmith-fleet.ndjson"
    fleet_path.write_text(fleet_src.read_text(encoding="utf-8"), encoding="utf-8")

    dashboard, errors = generator.build_dashboard_from_path(
        metrics_path,
        numeric_fields=["duration_ms"],
        fleet_records_path=fleet_path,
        fleet_registry_path=Path("config/langsmith_fleet_registry.json"),
        fleet_now=_FLEET_FIXTURE_NOW,
    )

    assert errors == 0
    assert "## LangSmith Fleet Artifact Status" in dashboard
    assert "- Valid: 8" in dashboard
    assert "- Missing: 0" in dashboard
    assert "- Stale: 0" in dashboard
    assert "- Invalid: 0" in dashboard
    assert "- Direct evidence: 3" in dashboard
    assert f"- Not applicable: {ALLOWLIST_SIZE}" in dashboard
    assert (
        "| stranske/trip-planner | planner-runtime | artifact | "
        "stranske/trip-planner#1208 | valid |" in dashboard
    )


def test_build_dashboard_from_path_marks_invalid_langsmith_fleet_records(tmp_path: Path) -> None:
    metrics_path = tmp_path / "metrics.ndjson"
    metrics_path.write_text(
        '{"repo": "octo/alpha", "duration_ms": 10, "timestamp": "2024-01-01T00:00:00Z"}\n',
        encoding="utf-8",
    )

    fleet_src = Path("tests/fixtures/langsmith_fleet/invalid.ndjson")
    fleet_path = tmp_path / "langsmith-fleet-invalid.ndjson"
    fleet_path.write_text(fleet_src.read_text(encoding="utf-8"), encoding="utf-8")

    dashboard, _ = generator.build_dashboard_from_path(
        metrics_path,
        numeric_fields=["duration_ms"],
        fleet_records_path=fleet_path,
        fleet_registry_path=Path("config/langsmith_fleet_registry.json"),
        fleet_now=_FLEET_FIXTURE_NOW,
    )

    assert "## LangSmith Fleet Artifact Status" in dashboard
    assert "- Invalid: 1" in dashboard
    assert (
        "| stranske/trip-planner | planner-runtime | artifact | "
        "stranske/trip-planner#1208 | invalid |" in dashboard
    )


def test_main_langsmith_fleet_noops_without_langsmith_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    metrics_path = tmp_path / "metrics.ndjson"
    metrics_path.write_text(
        '{"repo": "octo/alpha", "duration_ms": 10, "timestamp": "2024-01-01T00:00:00Z"}\n',
        encoding="utf-8",
    )
    output_path = tmp_path / "dashboard.md"
    fleet_src = Path("tests/fixtures/langsmith_fleet/valid.ndjson")
    fleet_path = tmp_path / "langsmith-fleet.ndjson"
    fleet_path.write_text(fleet_src.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    original_summarize = generator.langsmith_fleet.summarize_fleet_records

    def summarize_with_fixed_now(*args: object, **kwargs: object) -> dict[str, object]:
        if kwargs.get("now") is None:
            kwargs["now"] = _FLEET_FIXTURE_NOW
        return original_summarize(*args, **kwargs)

    monkeypatch.setattr(
        generator.langsmith_fleet,
        "summarize_fleet_records",
        summarize_with_fixed_now,
    )

    exit_code = generator.main(
        [
            "--path",
            str(metrics_path),
            "--output",
            str(output_path),
            "--fields",
            "duration_ms",
            "--langsmith-fleet-records-path",
            str(fleet_path),
            "--langsmith-fleet-registry-path",
            "config/langsmith_fleet_registry.json",
        ]
    )

    assert exit_code == 0
    content = output_path.read_text(encoding="utf-8")
    assert "## LangSmith Fleet Artifact Status" in content
    assert "- Valid: 8" in content
    assert "- Direct evidence: 3" in content
    assert f"- Not applicable: {ALLOWLIST_SIZE}" in content


def test_build_dashboard_from_path_mixed_fleet_status(tmp_path: Path) -> None:
    """Mixed records keep artifact, direct, and not-applicable states separate."""
    metrics_path = tmp_path / "metrics.ndjson"
    metrics_path.write_text(
        '{"repo": "octo/alpha", "duration_ms": 10, "timestamp": "2024-01-01T00:00:00Z"}\n',
        encoding="utf-8",
    )

    fixture_dir = Path(__file__).resolve().parents[1] / "fixtures" / "langsmith_fleet"
    (workflows_record,) = (
        line
        for line in (fixture_dir / "valid.ndjson").read_text(encoding="utf-8").splitlines()
        if json.loads(line)["run_id"] == "workflows-run-123"
    )
    invalid_record = (fixture_dir / "invalid.ndjson").read_text(encoding="utf-8")
    fleet_path = tmp_path / "langsmith-fleet-mixed.ndjson"
    fleet_path.write_text(f"{workflows_record}\n{invalid_record}", encoding="utf-8")

    dashboard, errors = generator.build_dashboard_from_path(
        metrics_path,
        numeric_fields=["duration_ms"],
        fleet_records_path=fleet_path,
        fleet_registry_path=Path("config/langsmith_fleet_registry.json"),
        fleet_now=_FLEET_FIXTURE_NOW,
    )

    assert errors == 0
    assert "## LangSmith Fleet Artifact Status" in dashboard
    assert "- Valid: 1" in dashboard
    assert "- Invalid: 1" in dashboard
    assert "- Missing: 6" in dashboard
    assert "- Direct evidence: 3" in dashboard
    assert f"- Not applicable: {ALLOWLIST_SIZE}" in dashboard
    assert (
        "| stranske/Workflows | agent-automation | artifact | "
        "stranske/Workflows#2150 | valid |" in dashboard
    )
    assert (
        "| stranske/trip-planner | planner-runtime | artifact | "
        "stranske/trip-planner#1208 | invalid |" in dashboard
    )
    assert (
        "| stranske/Pension-Data | nl-to-sql | artifact | "
        "stranske/Pension-Data#445 | missing |" in dashboard
    )
    fleet_section = dashboard.split("## LangSmith Fleet Artifact Status", maxsplit=1)[1]
    status_rows = [
        line
        for line in fleet_section.splitlines()
        if line.startswith("| stranske/") and line.endswith(" |")
    ]
    # One row per registry entry plus one per allowlisted exemption; both grow with legitimate
    # registrations, so the total is derived rather than pinned.
    assert len(status_rows) == REGISTRY_SIZE + ALLOWLIST_SIZE


def test_numeric_coercion_rejects_nonfinite_overflow_and_non_scalars() -> None:
    invalid_values = (
        None,
        True,
        "",
        "not-a-number",
        object(),
        float("nan"),
        float("inf"),
        float("-inf"),
        10**400,
    )

    assert all(generator._as_number(value) is None for value in invalid_values)
    assert generator._as_number(3) == 3.0
    assert generator._as_number(" 2.5 ") == 2.5


def test_timestamp_parsing_normalizes_valid_values_and_rejects_corruption() -> None:
    midnight = dt.datetime(2024, 1, 1, tzinfo=dt.UTC).timestamp()
    invalid_values = (
        None,
        True,
        "",
        "not-a-timestamp",
        [],
        float("nan"),
        float("inf"),
        1e308,
        10**400,
    )

    assert all(generator._parse_timestamp(value) is None for value in invalid_values)
    assert generator._parse_timestamp(midnight) == midnight
    assert generator._parse_timestamp("2024-01-01T00:00:00Z") == midnight
    assert generator._parse_timestamp("2024-01-01T00:00:00") == midnight
    assert generator._parse_timestamp("2024-01-01T01:00:00+01:00") == midnight


def test_timestamp_extraction_and_metric_inference_keep_metadata_separate() -> None:
    entry = {
        "repo": "octo/alpha",
        "timestamp": "invalid",
        "recorded_at": "2024-01-01T00:00:00Z",
        "created_at": 1_704_067_200,
        "time": 1_704_067_200,
        "run_started_at": 1_704_067_200,
        "duration_ms": "2.5",
        "success": True,
        "status": "ok",
    }

    assert generator._extract_timestamp(entry) == 1_704_067_200.0
    assert generator._extract_timestamp({"timestamp": "invalid"}) is None
    assert generator._infer_numeric_fields([entry]) == ["duration_ms"]


def test_collect_series_skips_invalid_values_and_orders_missing_timestamps() -> None:
    entries = [
        {"metric": "invalid", "timestamp": "1970-01-01T00:00:00Z"},
        {"metric": 20},
        {"metric": 10, "timestamp": "1970-01-01T00:00:02Z"},
        {"metric": 30, "timestamp": "1970-01-01T00:00:00Z"},
    ]

    assert generator._collect_series(entries, "metric") == [30.0, 20.0, 10.0]


def test_dashboard_renders_explicit_missing_metrics_without_counting_them() -> None:
    output = generator.build_dashboard(
        [{"repo": "octo/alpha", "duration_ms": 5}],
        errors=0,
        numeric_fields=["missing_metric", "duration_ms"],
    )

    assert "| missing_metric | n/a | n/a | n/a | n/a | n/a | n/a |" in output
    assert "| octo/alpha | 1 | 1 | n/a |" in output


def test_threshold_statuses_pin_both_directions_and_boundaries() -> None:
    assert generator._status_from_threshold(None, 10, 5) == "n/a"
    assert generator._status_from_threshold(10, 10, 5) == "OK"
    assert generator._status_from_threshold(5, 10, 5) == "WARN"
    assert generator._status_from_threshold(4, 10, 5) == "FAIL"
    assert generator._status_from_threshold(5, 5, 10, higher_is_better=False) == "OK"
    assert generator._status_from_threshold(10, 5, 10, higher_is_better=False) == "WARN"
    assert generator._status_from_threshold(11, 5, 10, higher_is_better=False) == "FAIL"


def test_status_for_field_handles_missing_and_untrusted_rules() -> None:
    assert generator._status_for_field("latency", 12, None) == "n/a"
    assert generator._status_for_field("latency", 12, {}) == "n/a"
    assert generator._status_for_field("latency", 12, {"other": {}}) == "n/a"
    assert generator._status_for_field("latency", 12, {"latency": {"ok": 10}}) == "n/a"
    assert (
        generator._status_for_field(
            "latency",
            12,
            {"latency": {"ok": 10, "warn": 5, "higher_is_better": "invalid"}},
        )
        == "OK"
    )


def test_fleet_error_overlay_matches_source_lines_without_overwriting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    metrics_path = tmp_path / "metrics.ndjson"
    metrics_path.write_text('{"repo":"octo/alpha","duration_ms":1}\n', encoding="utf-8")
    records = [
        generator.langsmith_fleet.FleetRecord(
            {"repo": "octo/alpha", "surface": "agent"}, source_line=2
        ),
        generator.langsmith_fleet.FleetRecord(
            {"repo": "octo/beta", "surface": "agent"}, source_line=3
        ),
    ]
    errors = generator.langsmith_fleet.ValidationError
    fleet_summary = {
        "status_counts": {"invalid": 1},
        "total_registry_entries": 1,
        "total_allowlisted_repos": 0,
        "rows": [
            {
                "repo": "octo/alpha",
                "surface": "agent",
                "evidence_mode": "artifact",
                "issue": "octo/alpha#1",
                "status": "invalid",
                "record_count": 1,
                "latest_recorded_at": "",
                "reason": "",
            }
        ],
    }
    monkeypatch.setattr(
        generator.langsmith_fleet,
        "load_ndjson",
        lambda _path: (records, [errors(1, "unmatched parse error")]),
    )
    monkeypatch.setattr(generator.langsmith_fleet, "load_registry", lambda _path: {})
    monkeypatch.setattr(generator.langsmith_fleet, "load_record_schema", lambda: {})
    monkeypatch.setattr(
        generator.langsmith_fleet,
        "validate_records",
        lambda *_args, **_kwargs: [
            errors(2, "first matching error"),
            errors(2, "later matching error"),
            errors(3, "matching record without summary row"),
        ],
    )
    monkeypatch.setattr(
        generator.langsmith_fleet,
        "summarize_fleet_records",
        lambda *_args, **_kwargs: fleet_summary,
    )

    dashboard, parse_errors = generator.build_dashboard_from_path(
        metrics_path,
        fleet_records_path=tmp_path / "fleet.ndjson",
        fleet_registry_path=tmp_path / "registry.json",
    )

    assert parse_errors == 0
    assert "first matching error" in dashboard
    assert "later matching error" not in dashboard
    assert "matching record without summary row" not in dashboard


def test_fleet_error_overlay_resolves_registered_surface_aliases(tmp_path: Path) -> None:
    metrics_path = tmp_path / "metrics.ndjson"
    metrics_path.write_text('{"repo":"octo/alpha","duration_ms":1}\n', encoding="utf-8")
    fleet_path = tmp_path / "fleet.ndjson"
    fleet_path.write_text(
        json.dumps(
            {
                "schema_version": "langsmith-fleet/v1",
                "repo": "stranske/Manager-Database",
                "surface": "chat-api",
                "operation": "chat-turn",
                "run_id": "manager-chat-schema-err-1",
                "status": "success",
                "github_issue": "stranske/Manager-Database#1048",
                "recorded_at": "2026-05-24T02:03:00Z",
                "provider": 123,
                "domain": {
                    "endpoint": "/api/chat",
                    "chain": "nl_query",
                    "workflow": "nl-query",
                    "request_id_hash": "a1b2c3d4e5f60718",
                    "latency_ms": 120,
                    "http_status": 200,
                    "rate_limited": False,
                    "fallback_state": "none",
                    "error_state": "none",
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )

    dashboard, parse_errors = generator.build_dashboard_from_path(
        metrics_path,
        numeric_fields=["duration_ms"],
        fleet_records_path=fleet_path,
        fleet_registry_path=Path("config/langsmith_fleet_registry.json"),
        fleet_now=_FLEET_FIXTURE_NOW,
    )

    assert parse_errors == 0
    assert (
        "| stranske/Manager-Database | ai-api | artifact | "
        "stranske/Manager-Database#1048 |" in dashboard
    )
    assert "schema violation: provider:" in dashboard


def test_parse_field_list_handles_absent_and_blank_values() -> None:
    assert generator._parse_field_list(None) is None
    assert generator._parse_field_list([]) is None
    assert generator._parse_field_list([" , ", ""]) is None
    assert generator._parse_field_list([" duration_ms, ", " success_rate "]) == [
        "duration_ms",
        "success_rate",
    ]


def test_load_config_handles_absent_missing_and_nonobject_files(tmp_path: Path) -> None:
    assert generator._load_config(None) == {}

    missing_path = tmp_path / "missing.json"
    with pytest.raises(FileNotFoundError, match="Config file not found"):
        generator._load_config(missing_path)

    list_path = tmp_path / "list.json"
    list_path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="Config must be a JSON object"):
        generator._load_config(list_path)


def test_validate_config_rejects_unknown_keys_and_invalid_paths() -> None:
    with pytest.raises(ValueError, match="Unsupported config keys: alpha, zeta"):
        generator._validate_config({"zeta": 1, "alpha": 2})

    path_keys = (
        "metrics_path",
        "output_path",
        "langsmith_fleet_records_path",
        "langsmith_fleet_registry_path",
    )
    for key in path_keys:
        with pytest.raises(ValueError, match=key):
            generator._validate_config({key: 1})
        with pytest.raises(ValueError, match=key):
            generator._validate_config({key: " "})

    validated = generator._validate_config({key: f" {key}.json " for key in path_keys})
    assert validated == {key: f"{key}.json" for key in path_keys}


def test_validate_config_numeric_fields_are_names_not_coerced_objects() -> None:
    assert generator._validate_config({"numeric_fields": " a, , b "}) == {
        "numeric_fields": ["a", "b"]
    }
    assert generator._validate_config({"numeric_fields": [" a ", "", "b"]}) == {
        "numeric_fields": ["a", "b"]
    }
    with pytest.raises(ValueError, match="contain only strings"):
        generator._validate_config({"numeric_fields": ["a", True]})
    with pytest.raises(ValueError, match="list of strings or a string"):
        generator._validate_config({"numeric_fields": ("a",)})


def test_validate_config_rejects_invalid_threshold_shapes_and_values() -> None:
    invalid_configs = [
        ({"thresholds": []}, "object mapping"),
        ({"thresholds": {"": {"ok": 1, "warn": 0}}}, "keys"),
        ({"thresholds": {1: {"ok": 1, "warn": 0}}}, "keys"),
        ({"thresholds": {"metric": []}}, "must be an object"),
        ({"thresholds": {"metric": {"ok": 1}}}, "include ok and warn"),
        (
            {"thresholds": {"metric": {"ok": "nan", "warn": 0}}},
            "include ok and warn",
        ),
        (
            {"thresholds": {"metric": {"ok": 1, "warn": 0, "higher_is_better": "yes"}}},
            "must be boolean",
        ),
    ]
    for config, message in invalid_configs:
        with pytest.raises(ValueError, match=message):
            generator._validate_config(config)

    assert generator._validate_config({"thresholds": {" metric ": {"ok": "10", "warn": 5}}}) == {
        "thresholds": {"metric": {"ok": 10.0, "warn": 5.0, "higher_is_better": True}}
    }


def test_resolve_config_paths_resolves_only_relative_nonempty_values(tmp_path: Path) -> None:
    config_path = tmp_path / "config" / "settings.json"
    absolute_output = tmp_path / "dashboard.md"
    config = {
        "metrics_path": "metrics.ndjson",
        "output_path": str(absolute_output),
        "langsmith_fleet_records_path": "",
    }

    resolved = generator._resolve_config_paths(config, config_path)

    assert resolved["metrics_path"] == str((config_path.parent / "metrics.ndjson").resolve())
    assert resolved["output_path"] == str(absolute_output)
    assert resolved["langsmith_fleet_records_path"] == ""
    assert config["metrics_path"] == "metrics.ndjson"


def test_main_reports_config_and_missing_metrics_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing_config = tmp_path / "missing-config.json"
    assert generator.main(["--config", str(missing_config)]) == 1
    assert "Config file not found" in capsys.readouterr().err

    missing_metrics = tmp_path / "missing-metrics.ndjson"
    assert generator.main(["--path", str(missing_metrics)]) == 1
    assert "metrics file not found" in capsys.readouterr().err


def test_main_reports_parse_errors_but_writes_valid_entries(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    metrics_path = tmp_path / "metrics.ndjson"
    metrics_path.write_text('not-json\n{"repo":"octo/alpha","duration_ms":1}\n', encoding="utf-8")
    output_path = tmp_path / "dashboard.md"

    assert generator.main(["--path", str(metrics_path), "--output", str(output_path)]) == 0

    assert "parse errors: 1" in capsys.readouterr().err
    assert "Parse errors: 1" in output_path.read_text(encoding="utf-8")
