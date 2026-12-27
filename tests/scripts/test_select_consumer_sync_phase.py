from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from scripts.select_consumer_sync_phase import (
    PhaseSelectionError,
    _review_debt_is_clear,
    select_phase,
    validate_registered_scopes,
)
from scripts.sync_manifest_compiler import compile_manifest

ROOT = Path(__file__).parents[2]


def test_promotion_consumes_the_shared_finding_contract_and_fails_closed(monkeypatch) -> None:
    fixture = ROOT / ".github/scripts/__tests__/helpers/sync_finding_disposition.js"
    program = (
        "const p=require(process.argv[1]).findingPacket();"
        "console.log(JSON.stringify({repo:p.binding.repository,pr:p.binding.pr,"
        "head_sha:p.binding.head_sha,source_commit:p.binding.source_commit,"
        "plan_id:p.binding.plan_id,delivery_generation:p.binding.delivery_generation,"
        "active_review_thread_count:1,required_check_state:'success',review_disposition:p}));"
    )
    row = json.loads(
        subprocess.run(
            ["node", "-e", program, str(fixture)], capture_output=True, text=True, check=True
        ).stdout
    )
    assert _review_debt_is_clear(row)
    row["head_sha"] = "f" * 40
    assert not _review_debt_is_clear(row)
    row["head_sha"] = "a" * 40
    row["review_disposition"]["handoffs"] = []
    assert not _review_debt_is_clear(row)
    monkeypatch.setenv("PATH", "")
    assert not _review_debt_is_clear(row)


REGISTERED = [
    "stranske/Travel-Plan-Permission",
    "stranske/trip-planner",
    "stranske/Manager-Database",
    "stranske/Ready",
    "stranske/Deliverable-Render",
    "stranske/Manager-Mosaic",
    "stranske/Trend_Model_Project",
    "stranske/learning-management-system",
]
CANARIES = [
    {"repo": "stranske/Travel-Plan-Permission", "capabilities": ["custom-gate"]},
    {"repo": "stranske/trip-planner", "capabilities": ["lock-heavy"]},
]


def plan() -> dict:
    return compile_manifest(ROOT / ".github" / "sync-manifest.yml", repo_root=ROOT).to_plan()


def green_evidence(plan_id: str) -> list[dict]:
    return [
        {
            "repo": canary["repo"],
            "plan_id": plan_id,
            "pr": 100 + index,
            "required_check_state": "success",
            "active_review_thread_count": 0,
        }
        for index, canary in enumerate(CANARIES)
    ]


def test_canary_phase_selects_only_representative_repos() -> None:
    result = select_phase(plan(), phase="canary", registered_repos=REGISTERED, canaries=CANARIES)

    assert result["selected_repos"] == [item["repo"] for item in CANARIES]
    assert len(result["prospective_diffs"]) == len(REGISTERED)
    assert result["matrix"] == {"repo": result["selected_repos"]}
    assert all(item["desired_hash"] == result["plan_id"] for item in result["prospective_diffs"])


def test_owner_excluded_repositories_never_enter_phase_matrix_or_canaries() -> None:
    excluded = "STRANSKE/cOLLAB-aDMIN"
    result = select_phase(
        plan(),
        phase="canary",
        registered_repos=[*REGISTERED, excluded],
        canaries=[*CANARIES, {"repo": excluded, "capabilities": ["manual"]}],
        selected_repos=[*(item["repo"] for item in CANARIES), excluded],
    )
    assert result["selected_repos"] == [item["repo"] for item in CANARIES]
    assert all("collab-admin" not in item.casefold() for item in result["matrix"]["repo"])


def test_preview_never_constructs_a_write_matrix() -> None:
    result = select_phase(plan(), phase="preview", registered_repos=REGISTERED, canaries=CANARIES)

    assert result["selected_repos"] == []
    assert len(result["prospective_diffs"]) == len(REGISTERED)


def test_preview_paths_respect_scoped_packaged_schema_ownership() -> None:
    repos = REGISTERED
    result = select_phase(plan(), phase="preview", registered_repos=repos, canaries=CANARIES)
    paths = {row["repo"]: set(row["affected_paths"]) for row in result["prospective_diffs"]}
    render_path = "src/deliverable_render/store/evidence-object-v1.schema.json"
    mosaic_path = "src/manager_mosaic/schemas/evidence-object-v1.schema.json"

    assert render_path in paths["stranske/Deliverable-Render"]
    assert mosaic_path not in paths["stranske/Deliverable-Render"]
    assert mosaic_path in paths["stranske/Manager-Mosaic"]
    assert render_path not in paths["stranske/Manager-Mosaic"]
    assert all(
        render_path not in paths[repo] and mosaic_path not in paths[repo]
        for repo in REGISTERED
        if repo not in {"stranske/Deliverable-Render", "stranske/Manager-Mosaic"}
    )


def test_preview_rejects_unregistered_include_repo_before_plan_publication() -> None:
    compiled = plan()
    scoped = next(entry for entry in compiled["entries"] if entry["include_repos"])
    scoped["include_repos"] = ["stranske/Manager-Mosia"]

    with pytest.raises(
        PhaseSelectionError,
        match="include_repos_contains_unregistered_repository:stranske/Manager-Mosia",
    ):
        select_phase(compiled, phase="preview", registered_repos=REGISTERED, canaries=CANARIES)


def test_full_plan_scope_validation_precedes_source_delta_filtering() -> None:
    full_plan = plan()
    scoped = next(entry for entry in full_plan["entries"] if entry["include_repos"])
    scoped["include_repos"] = ["stranske/Manager-Mosia"]
    delta_plan = {
        **full_plan,
        "entries": [entry for entry in full_plan["entries"] if entry is not scoped],
    }

    with pytest.raises(
        PhaseSelectionError,
        match="include_repos_contains_unregistered_repository:stranske/Manager-Mosia",
    ):
        validate_registered_scopes(full_plan, REGISTERED)
    validate_registered_scopes(delta_plan, REGISTERED)

    workflow = (ROOT / ".github/workflows/maint-68-sync-consumer-repos.yml").read_text(
        encoding="utf-8"
    )
    assert workflow.index("- name: Validate full plan repository scopes") < workflow.index(
        "- name: Select full or exact source-delta plan"
    )


def test_promotion_rejects_stale_canary_evidence() -> None:
    compiled = plan()
    stale = green_evidence("sha256:" + "0" * 64)

    with pytest.raises(PhaseSelectionError, match="stale_or_mixed_plan"):
        select_phase(
            compiled,
            phase="promote",
            registered_repos=REGISTERED,
            canaries=CANARIES,
            evidence=stale,
        )


def test_promotion_requires_green_review_clear_evidence_for_each_canary() -> None:
    compiled = plan()
    evidence = green_evidence(compiled["plan_id"])
    evidence[0]["required_check_state"] = "failure"
    evidence[1]["active_review_thread_count"] = 1

    with pytest.raises(PhaseSelectionError, match="required_checks_not_green"):
        select_phase(
            compiled,
            phase="promote",
            registered_repos=REGISTERED,
            canaries=CANARIES,
            evidence=evidence,
        )


@pytest.mark.parametrize(
    "packet",
    [
        None,
        {},
        {"evidenceComplete": False, "reviewThreads": []},
        {
            "evidenceComplete": True,
            "reviewThreads": [{"isResolved": False, "isOutdated": False}],
        },
    ],
)
def test_promotion_rejects_zero_count_with_attached_invalid_finding_evidence(packet) -> None:
    compiled = plan()
    evidence = green_evidence(compiled["plan_id"])
    evidence[0]["review_disposition"] = packet

    with pytest.raises(PhaseSelectionError, match="active_review_debt"):
        select_phase(
            compiled,
            phase="promote",
            registered_repos=REGISTERED,
            canaries=CANARIES,
            evidence=evidence,
        )


def test_promotion_rejects_missing_or_duplicate_canary_evidence() -> None:
    compiled = plan()
    evidence = green_evidence(compiled["plan_id"])

    with pytest.raises(PhaseSelectionError, match="missing_canary_evidence"):
        select_phase(
            compiled,
            phase="promote",
            registered_repos=REGISTERED,
            canaries=CANARIES,
            evidence=evidence[:-1],
        )

    with pytest.raises(PhaseSelectionError, match="duplicate_canary_evidence"):
        select_phase(
            compiled,
            phase="promote",
            registered_repos=REGISTERED,
            canaries=CANARIES,
            evidence=[*evidence, evidence[0]],
        )


def test_promotion_targets_only_non_canary_repos() -> None:
    compiled = plan()
    result = select_phase(
        compiled,
        phase="promote",
        registered_repos=REGISTERED,
        canaries=CANARIES,
        evidence=green_evidence(compiled["plan_id"]),
    )

    assert result["selected_repos"] == [
        "stranske/Manager-Database",
        "stranske/Ready",
        "stranske/Deliverable-Render",
        "stranske/Manager-Mosaic",
        "stranske/Trend_Model_Project",
        "stranske/learning-management-system",
    ]


def test_filtered_manual_canary_run_can_narrow_the_configured_canaries() -> None:
    result = select_phase(
        plan(),
        phase="canary",
        registered_repos=REGISTERED,
        selected_repos=["stranske/Travel-Plan-Permission"],
        canaries=CANARIES,
    )

    assert result["selected_repos"] == ["stranske/Travel-Plan-Permission"]


def test_filtered_manual_canary_run_cannot_expand_into_the_fleet() -> None:
    with pytest.raises(PhaseSelectionError, match="canary_selection_contains_non_canary"):
        select_phase(
            plan(),
            phase="canary",
            registered_repos=REGISTERED,
            selected_repos=["stranske/Travel-Plan-Permission", "stranske/Ready"],
            canaries=CANARIES,
        )


def test_manual_selection_cannot_target_an_unregistered_repository() -> None:
    # A manual filtered run must not become a fan-out escape hatch: one unregistered
    # entry alongside valid ones has to reject the whole selection, not silently drop it.
    with pytest.raises(PhaseSelectionError, match="selected_repos_must_be_registered"):
        select_phase(
            plan(),
            phase="canary",
            registered_repos=REGISTERED,
            selected_repos=["stranske/Ready", "stranske/Not-A-Consumer"],
            canaries=CANARIES,
        )


def test_checked_in_canary_config_covers_distinct_consumer_shapes() -> None:
    config = json.loads((ROOT / "config" / "consumer_sync_canaries.json").read_text())
    covered = {tag for canary in config["canaries"] for tag in canary["capabilities"]}

    assert {
        "standard",
        "custom-gate",
        "lock-heavy",
        "python-consumer",
        "codex-review",
        "legacy-precommit",
    } <= covered
    assert any(
        "codex-review" in canary["capabilities"] for canary in config["canaries"]
    ), "At least one canary must exercise the fleet's Codex review profile before promotion"


@pytest.mark.parametrize("phase", ["preview", "canary", "promote"])
def test_owner_exclusion_applies_to_implicit_registered_targets(phase):
    compiled = plan()
    result = select_phase(
        compiled,
        phase=phase,
        registered_repos=[*REGISTERED, "STRANSKE/cOLLAB-aDMIN"],
        canaries=CANARIES,
        evidence=green_evidence(compiled["plan_id"]),
    )
    assert all("collab-admin" not in repo.casefold() for repo in result["selected_repos"])
    assert all("collab-admin" not in row["repo"].casefold() for row in result["prospective_diffs"])


def test_scoped_removals_preview_only_the_applicable_paths() -> None:
    compiled = plan()
    trend = "stranske/Trend_Model_Project"
    remove = next(item for item in compiled["removals"] if trend in item.get("skip_repos", []))
    result = select_phase(compiled, phase="preview", registered_repos=REGISTERED, canaries=CANARIES)
    for row in result["prospective_diffs"]:
        assert (remove["target"] in row["affected_paths"]) == (row["repo"] != trend)

    remove["skip_repos"] = ["stranske/Trend_Mode_Project"]
    with pytest.raises(
        PhaseSelectionError, match="removal_skip_repos_contains_unregistered_repository"
    ):
        select_phase(compiled, phase="preview", registered_repos=REGISTERED, canaries=CANARIES)


# Tests for uncovered helper functions


def test_read_json_valid(tmp_path) -> None:
    """Test _read_json with valid JSON."""
    from scripts.select_consumer_sync_phase import _read_json

    path = tmp_path / "test.json"
    path.write_text('{"key": "value"}', encoding="utf-8")
    result = _read_json(path)
    assert result == {"key": "value"}


def test_read_json_invalid_json(tmp_path) -> None:
    """Test _read_json with invalid JSON."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, _read_json

    path = tmp_path / "test.json"
    path.write_text("{invalid}", encoding="utf-8")
    with pytest.raises(PhaseSelectionError, match="invalid_json"):
        _read_json(path)


def test_read_json_missing_file(tmp_path) -> None:
    """Test _read_json with missing file."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, _read_json

    path = tmp_path / "missing.json"
    with pytest.raises(PhaseSelectionError, match="invalid_json"):
        _read_json(path)


def test_parse_repos_valid() -> None:
    """Test _parse_repos with valid repos."""
    from scripts.select_consumer_sync_phase import _parse_repos

    result = _parse_repos("stranske/Repo1,stranske/Repo2")
    assert result == ["stranske/Repo1", "stranske/Repo2"]


def test_parse_repos_with_excluded() -> None:
    """Test _parse_repos filters out excluded repos."""
    from scripts.select_consumer_sync_phase import _parse_repos

    result = _parse_repos("stranske/Repo1,STRANSKE/cOLLAB-aDMIN,stranske/Repo2")
    assert result == ["stranske/Repo1", "stranske/Repo2"]


def test_parse_repos_empty() -> None:
    """Test _parse_repos with empty string."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, _parse_repos

    with pytest.raises(PhaseSelectionError, match="registered_repos_must_be_nonempty_and_unique"):
        _parse_repos("")


def test_parse_repos_duplicate() -> None:
    """Test _parse_repos with duplicates."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, _parse_repos

    with pytest.raises(PhaseSelectionError, match="registered_repos_must_be_nonempty_and_unique"):
        _parse_repos("stranske/Repo1,stranske/Repo1")


def test_parse_repos_whitespace() -> None:
    """Test _parse_repos handles whitespace."""
    from scripts.select_consumer_sync_phase import _parse_repos

    result = _parse_repos("  stranske/Repo1  ,  stranske/Repo2  ")
    assert result == ["stranske/Repo1", "stranske/Repo2"]


def test_load_canaries_valid(tmp_path) -> None:
    """Test _load_canaries with valid config."""
    from scripts.select_consumer_sync_phase import _load_canaries

    config = {
        "schema": "workflows.consumer-sync-canaries/v1",
        "canaries": [
            {"repo": "stranske/Repo1", "capabilities": ["cap1"]},
            {"repo": "stranske/Repo2", "capabilities": ["cap2"]},
        ],
    }
    path = tmp_path / "canaries.json"
    path.write_text(json.dumps(config), encoding="utf-8")

    result = _load_canaries(path, ["stranske/Repo1", "stranske/Repo2"])
    assert len(result) == 2
    assert result[0]["repo"] == "stranske/Repo1"
    assert result[1]["repo"] == "stranske/Repo2"


def test_load_canaries_invalid_schema(tmp_path) -> None:
    """Test _load_canaries with invalid schema."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, _load_canaries

    config = {"schema": "wrong", "canaries": []}
    path = tmp_path / "canaries.json"
    path.write_text(json.dumps(config), encoding="utf-8")

    with pytest.raises(PhaseSelectionError, match="unsupported_canary_config_schema"):
        _load_canaries(path, ["stranske/Repo1"])


def test_load_canaries_not_list(tmp_path) -> None:
    """Test _load_canaries when canaries is not a list."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, _load_canaries

    config = {"schema": "workflows.consumer-sync-canaries/v1", "canaries": "not a list"}
    path = tmp_path / "canaries.json"
    path.write_text(json.dumps(config), encoding="utf-8")

    with pytest.raises(PhaseSelectionError, match="canary_config_requires_two_or_three_repos"):
        _load_canaries(path, ["stranske/Repo1"])


def test_load_canaries_invalid_entry(tmp_path) -> None:
    """Test _load_canaries with invalid canary entry."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, _load_canaries

    config = {
        "schema": "workflows.consumer-sync-canaries/v1",
        "canaries": ["not a dict"],
    }
    path = tmp_path / "canaries.json"
    path.write_text(json.dumps(config), encoding="utf-8")

    with pytest.raises(PhaseSelectionError, match="invalid_canary_entry"):
        _load_canaries(path, ["stranske/Repo1"])


def test_load_canaries_repo_not_in_registered(tmp_path) -> None:
    """Test _load_canaries when canary repo is not in registered repos."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, _load_canaries

    config = {
        "schema": "workflows.consumer-sync-canaries/v1",
        "canaries": [
            {"repo": "stranske/Repo1", "capabilities": ["cap1"]},
            {"repo": "stranske/Unregistered", "capabilities": ["cap2"]},
        ],
    }
    path = tmp_path / "canaries.json"
    path.write_text(json.dumps(config), encoding="utf-8")

    with pytest.raises(PhaseSelectionError, match="invalid_canary_entry"):
        _load_canaries(path, ["stranske/Repo1"])


def test_load_canaries_duplicate_repo(tmp_path) -> None:
    """Test _load_canaries with duplicate repos."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, _load_canaries

    config = {
        "schema": "workflows.consumer-sync-canaries/v1",
        "canaries": [
            {"repo": "stranske/Repo1", "capabilities": ["cap1"]},
            {"repo": "stranske/Repo1", "capabilities": ["cap2"]},
        ],
    }
    path = tmp_path / "canaries.json"
    path.write_text(json.dumps(config), encoding="utf-8")

    with pytest.raises(PhaseSelectionError, match="duplicate_canary_repo"):
        _load_canaries(path, ["stranske/Repo1", "stranske/Repo2"])


def test_load_canaries_less_than_two(tmp_path) -> None:
    """Test _load_canaries with less than 2 canaries."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, _load_canaries

    config = {
        "schema": "workflows.consumer-sync-canaries/v1",
        "canaries": [
            {"repo": "stranske/Repo1", "capabilities": ["cap1"]},
        ],
    }
    path = tmp_path / "canaries.json"
    path.write_text(json.dumps(config), encoding="utf-8")

    with pytest.raises(PhaseSelectionError, match="canary_config_requires_two_or_three_repos"):
        _load_canaries(path, ["stranske/Repo1"])


def test_load_canaries_filters_excluded_repos(tmp_path) -> None:
    """Test _load_canaries filters out owner-excluded repos."""
    from scripts.select_consumer_sync_phase import _load_canaries

    config = {
        "schema": "workflows.consumer-sync-canaries/v1",
        "canaries": [
            {"repo": "stranske/Repo1", "capabilities": ["cap1"]},
            {"repo": "STRANSKE/cOLLAB-aDMIN", "capabilities": ["cap2"]},
            {"repo": "stranske/Repo2", "capabilities": ["cap3"]},
        ],
    }
    path = tmp_path / "canaries.json"
    path.write_text(json.dumps(config), encoding="utf-8")

    result = _load_canaries(path, ["stranske/Repo1", "stranske/Repo2"])
    # Should filter out STRANSKE/cOLLAB-aDMIN and only have 2 repos
    assert len(result) == 2
    assert result[0]["repo"] == "stranske/Repo1"
    assert result[1]["repo"] == "stranske/Repo2"


def test_validate_plan_invalid_schema() -> None:
    """Test _validate_plan with invalid schema."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, select_phase

    test_plan = {"schema": "wrong", "plan_id": "sha256:abc", "entries": [], "removals": []}
    with pytest.raises(PhaseSelectionError, match="unsupported_consumer_sync_plan"):
        select_phase(test_plan, phase="preview", registered_repos=REGISTERED, canaries=CANARIES)


def test_validate_plan_invalid_plan_id() -> None:
    """Test _validate_plan with invalid plan_id."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, select_phase

    test_plan = {
        "schema": "workflows.consumer-sync-plan/v1",
        "plan_id": "invalid",
        "entries": [],
        "removals": [],
    }
    with pytest.raises(PhaseSelectionError, match="invalid_consumer_sync_plan_id"):
        select_phase(test_plan, phase="preview", registered_repos=REGISTERED, canaries=CANARIES)


def test_validate_plan_invalid_collections() -> None:
    """Test _validate_plan with invalid entries/removals collections."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, select_phase

    test_plan = {
        "schema": "workflows.consumer-sync-plan/v1",
        "plan_id": "sha256:abc",
        "entries": "not a list",
        "removals": [],
    }
    with pytest.raises(PhaseSelectionError, match="invalid_consumer_sync_plan_collections"):
        select_phase(test_plan, phase="preview", registered_repos=REGISTERED, canaries=CANARIES)


def test_select_phase_invalid_phase() -> None:
    """Test select_phase with invalid phase."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, select_phase

    test_plan = plan()
    with pytest.raises(PhaseSelectionError, match="unsupported_sync_phase"):
        select_phase(test_plan, phase="invalid", registered_repos=REGISTERED, canaries=CANARIES)


def test_select_phase_canaries_filtered_to_less_than_two() -> None:
    """Test select_phase when canaries are filtered to less than 2."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, select_phase

    test_plan = plan()
    # All canaries are owner-excluded, so after filtering there are 0
    excluded_canaries = [
        {"repo": "STRANSKE/cOLLAB-aDMIN", "capabilities": ["manual"]},
    ]
    with pytest.raises(PhaseSelectionError, match="canary_config_requires_two_or_three_repos"):
        select_phase(
            test_plan,
            phase="preview",
            registered_repos=REGISTERED,
            canaries=excluded_canaries,
        )


def test_evidence_rows_valid() -> None:
    """Test _evidence_rows with valid JSON."""
    from scripts.select_consumer_sync_phase import _evidence_rows

    raw = '{"results": [{"repo": "r1", "plan_id": "p1"}, {"repo": "r2", "plan_id": "p2"}]}'
    result = _evidence_rows(raw)
    assert len(result) == 2
    assert result[0]["repo"] == "r1"


def test_evidence_rows_list() -> None:
    """Test _evidence_rows with list input."""
    from scripts.select_consumer_sync_phase import _evidence_rows

    raw = '[{"repo": "r1", "plan_id": "p1"}, {"repo": "r2", "plan_id": "p2"}]'
    result = _evidence_rows(raw)
    assert len(result) == 2


def test_evidence_rows_invalid_json() -> None:
    """Test _evidence_rows with invalid JSON."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, _evidence_rows

    with pytest.raises(PhaseSelectionError, match="invalid_canary_evidence_json"):
        _evidence_rows("{invalid")


def test_evidence_rows_not_list() -> None:
    """Test _evidence_rows when parsed JSON is not a list."""
    from scripts.select_consumer_sync_phase import PhaseSelectionError, _evidence_rows

    with pytest.raises(PhaseSelectionError, match="invalid_canary_evidence_json"):
        _evidence_rows('{"repo": "r1"}')


def test_evidence_rows_empty() -> None:
    """Test _evidence_rows with empty input."""
    from scripts.select_consumer_sync_phase import _evidence_rows

    result = _evidence_rows("")
    assert result == []


def test_evidence_rows_whitespace() -> None:
    """Test _evidence_rows with whitespace only."""
    from scripts.select_consumer_sync_phase import _evidence_rows

    result = _evidence_rows("   ")
    assert result == []


def test_cli_main(tmp_path) -> None:
    """Test main function."""
    from scripts.select_consumer_sync_phase import main

    compiled_plan = plan()
    canaries_config = {
        "schema": "workflows.consumer-sync-canaries/v1",
        "canaries": [
            {"repo": "stranske/Travel-Plan-Permission", "capabilities": ["custom-gate"]},
            {"repo": "stranske/trip-planner", "capabilities": ["lock-heavy"]},
        ],
    }

    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(compiled_plan), encoding="utf-8")
    canaries_path = tmp_path / "canaries.json"
    canaries_path.write_text(json.dumps(canaries_config), encoding="utf-8")
    output_path = tmp_path / "output.json"

    # Use all REGISTERED repos to avoid validation errors
    registered_repos_str = ",".join(REGISTERED)

    result = main(
        [
            "--plan",
            str(plan_path),
            "--phase",
            "preview",
            "--registered-repos",
            registered_repos_str,
            "--canaries",
            str(canaries_path),
            "--output",
            str(output_path),
        ]
    )

    assert result == 0
    assert output_path.exists()
    output = json.loads(output_path.read_text())
    assert output["phase"] == "preview"
