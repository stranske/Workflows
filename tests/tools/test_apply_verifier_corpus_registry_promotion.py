"""Registry promotion after a corpus trial MEETS report."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from tools import apply_verifier_corpus_registry_promotion as promo


def _meets_report(**row_overrides):
    row = _meets_row(**row_overrides)
    return {
        "candidates": [row],
        "labels": {
            "production:openai:gpt-6.2-sol": {"usable": 1},
            "production:anthropic:claude-sonnet-5-5": {"usable": 1},
            "candidate:anthropic:claude-sonnet-5-6": {"usable": 1},
        },
    }


def _meets_row(**overrides):
    base = {
        "candidate": "anthropic:claude-sonnet-5-6",
        "status": "MEETS",
        "adjudicated_runs": 18,
        "inaccurate_share": 0.083,
        "incumbent_inaccurate_share": 0.083,
        "criteria_coverage": 0.62,
        "incumbent_criteria_coverage": 0.62,
        "usefulness": 3.6,
        "incumbent_usefulness": 3.6,
        "warnings": [],
        "failed_criteria": [],
        "inaccurate_runs": [],
    }
    base.update(overrides)
    return base


def _registry() -> dict:
    return {
        "selections": [
            {
                "profile": "verifier-balanced",
                "provider": "openai",
                "model_id": "gpt-6.2-sol",
                "evidence_ids": [],
            },
            {
                "profile": "verifier-balanced",
                "provider": "anthropic",
                "model_id": "claude-sonnet-5-5",
                "status": "provisional",
                "decided_at": "2026-10-31",
                "review_by": "2026-11-30",
                "evidence_ids": ["verifier-corpus-pairs-2026-10-31"],
                "rationale": "incumbent",
            },
        ],
        "selection_history": [],
        "evidence": [],
    }


def test_apply_advances_anthropic_selection_on_meets():
    report = _meets_report()
    out = promo.apply_corpus_promotion(
        _registry(),
        report,
        profile="verifier-balanced",
        provider="anthropic",
        model_id="claude-sonnet-5-6",
        run_id="52540827258",
        today=date(2026, 12, 29),
        corpus_candidates="anthropic:claude-sonnet-5-6",
    )
    sel = promo._selection(out, profile="verifier-balanced", provider="anthropic")
    assert sel is not None
    assert sel["model_id"] == "claude-sonnet-5-6"
    assert sel["decided_at"] == "2026-12-29"
    assert sel["review_by"] == "2027-01-28"
    assert any(
        e.startswith("verifier-corpus-trial-2026-12-29-anthropic-") for e in sel["evidence_ids"]
    )
    assert out["selection_history"][0]["model_id"] == "claude-sonnet-5-5"
    assert out["selection_history"][0]["superseded_by"] == "claude-sonnet-5-6"
    evidence = [e for e in out["evidence"] if e["evidence_id"].startswith("verifier-corpus-trial-")]
    assert len(evidence) == 1
    assert "52540827258" in evidence[0]["notes"]
    assert "blind session adjudication" in evidence[0]["notes"]
    assert evidence[0]["kind"] == "verifier-corpus-trial"
    assert "stranske/Workflows#5356" in sel["rationale"]
    assert "same list price" not in sel["rationale"]


def test_rationale_uses_custom_issue_ref():
    report = _meets_report()
    out = promo.apply_corpus_promotion(
        _registry(),
        report,
        profile="verifier-balanced",
        provider="anthropic",
        model_id="claude-sonnet-5-6",
        run_id="1",
        today=date(2026, 12, 29),
        corpus_candidates="anthropic:claude-sonnet-5-6",
        issue_ref="stranske/Workflows#6490",
    )
    sel = promo._selection(out, profile="verifier-balanced", provider="anthropic")
    assert sel is not None
    assert "stranske/Workflows#6490" in sel["rationale"]


def test_refuses_when_adjudicated_runs_is_zero():
    report = _meets_report(adjudicated_runs=0)
    with pytest.raises(ValueError, match="no adjudicated runs"):
        promo.apply_corpus_promotion(
            _registry(),
            report,
            profile="verifier-balanced",
            provider="anthropic",
            model_id="claude-sonnet-5-6",
            run_id="1",
            today=date(2026, 12, 29),
            corpus_candidates="anthropic:claude-sonnet-5-6",
        )


def test_main_write_refuses_zero_report_runs_despite_applied_count(tmp_path: Path, capsys):
    reg = tmp_path / "model_registry.json"
    tpl = tmp_path / "template_registry.json"
    report_path = tmp_path / "report.json"
    reg.write_text(json.dumps(_registry()), encoding="utf-8")
    tpl.write_text(json.dumps(_registry()), encoding="utf-8")
    report_path.write_text(json.dumps(_meets_report(adjudicated_runs=0)), encoding="utf-8")
    reg_before = reg.read_text(encoding="utf-8")
    tpl_before = tpl.read_text(encoding="utf-8")
    rc = promo.main(
        [
            "--report-json",
            str(report_path),
            "--run-id",
            "99",
            "--provider",
            "anthropic",
            "--model-id",
            "claude-sonnet-5-6",
            "--registry",
            str(reg),
            "--template-registry",
            str(tpl),
            "--applied-count",
            "1",
            "--write",
        ]
    )
    assert rc == 2
    captured = capsys.readouterr()
    assert "updated" not in captured.out
    assert reg.read_text(encoding="utf-8") == reg_before
    assert tpl.read_text(encoding="utf-8") == tpl_before


def test_refuses_noop_when_selection_already_promoted():
    report = _meets_report()
    promoted = _registry()
    promoted["selections"][1]["model_id"] = "claude-sonnet-5-6"
    report["labels"]["production:anthropic:claude-sonnet-5-6"] = {"usable": 1}
    with pytest.raises(ValueError, match="already at model_id"):
        promo.apply_corpus_promotion(
            promoted,
            report,
            profile="verifier-balanced",
            provider="anthropic",
            model_id="claude-sonnet-5-6",
            run_id="1",
            today=date(2026, 12, 29),
            corpus_candidates="anthropic:claude-sonnet-5-6",
        )


def test_refuses_when_status_is_not_meets():
    report = _meets_report(status="DOES NOT MEET", failed_criteria=["inaccuracy"])
    with pytest.raises(ValueError, match="not MEETS"):
        promo.apply_corpus_promotion(
            _registry(),
            report,
            profile="verifier-balanced",
            provider="anthropic",
            model_id="claude-sonnet-5-6",
            run_id="1",
            today=date(2026, 12, 29),
            corpus_candidates="anthropic:claude-sonnet-5-6",
        )


def test_refuses_when_report_labels_use_stale_openai_production_partner():
    report = _meets_report()
    report["labels"] = {
        "production:openai:gpt-6.1-sol": {"usable": 1},
        "production:anthropic:claude-sonnet-5-5": {"usable": 1},
        "candidate:anthropic:claude-sonnet-5-6": {"usable": 1},
    }
    with pytest.raises(ValueError, match="production:openai:gpt-6.2-sol"):
        promo.apply_corpus_promotion(
            _registry(),
            report,
            profile="verifier-balanced",
            provider="anthropic",
            model_id="claude-sonnet-5-6",
            run_id="52540827258",
            today=date(2026, 12, 29),
            corpus_candidates="anthropic:claude-sonnet-5-6",
        )


def test_incumbent_label_check_scoped_to_matching_profile():
    registry = _registry()
    registry["selections"].append(
        {
            "profile": "other-profile",
            "provider": "openai",
            "model_id": "gpt-other",
            "evidence_ids": [],
        }
    )
    out = promo.apply_corpus_promotion(
        registry,
        _meets_report(),
        profile="verifier-balanced",
        provider="anthropic",
        model_id="claude-sonnet-5-6",
        run_id="52540827258",
        today=date(2026, 12, 29),
        corpus_candidates="anthropic:claude-sonnet-5-6",
    )
    sel = promo._selection(out, profile="verifier-balanced", provider="anthropic")
    assert sel is not None
    assert sel["model_id"] == "claude-sonnet-5-6"


def test_api_adjudicator_wording_in_evidence():
    report = _meets_report()
    out = promo.apply_corpus_promotion(
        _registry(),
        report,
        profile="verifier-balanced",
        provider="anthropic",
        model_id="claude-sonnet-5-6",
        run_id="99",
        today=date(2026, 12, 29),
        corpus_candidates="anthropic:claude-sonnet-5-6",
        corpus_adjudicator="api",
    )
    notes = out["evidence"][-1]["notes"]
    assert "blind API adjudication" in notes


def test_main_write_refuses_when_registry_already_promoted(tmp_path: Path, capsys):
    reg = tmp_path / "model_registry.json"
    tpl = tmp_path / "template_registry.json"
    report_path = tmp_path / "report.json"
    promoted = _registry()
    promoted["selections"][1]["model_id"] = "claude-sonnet-5-6"
    reg.write_text(json.dumps(promoted), encoding="utf-8")
    tpl.write_text(json.dumps(_registry()), encoding="utf-8")
    promoted_report = _meets_report()
    promoted_report["labels"]["production:anthropic:claude-sonnet-5-6"] = {"usable": 1}
    report_path.write_text(json.dumps(promoted_report), encoding="utf-8")
    rc = promo.main(
        [
            "--report-json",
            str(report_path),
            "--run-id",
            "99",
            "--provider",
            "anthropic",
            "--model-id",
            "claude-sonnet-5-6",
            "--registry",
            str(reg),
            "--template-registry",
            str(tpl),
            "--write",
        ]
    )
    assert rc == 2
    captured = capsys.readouterr()
    assert "updated" not in captured.out
    assert (
        json.loads(tpl.read_text(encoding="utf-8"))["selections"][1]["model_id"]
        == "claude-sonnet-5-5"
    )


def test_main_write_updates_registry_paths(tmp_path: Path):
    reg = tmp_path / "model_registry.json"
    tpl = tmp_path / "template_registry.json"
    report_path = tmp_path / "report.json"
    reg.write_text(json.dumps(_registry()), encoding="utf-8")
    tpl.write_text(json.dumps(_registry()), encoding="utf-8")
    report_path.write_text(json.dumps(_meets_report()), encoding="utf-8")

    rc = promo.main(
        [
            "--report-json",
            str(report_path),
            "--run-id",
            "99",
            "--provider",
            "anthropic",
            "--model-id",
            "claude-sonnet-5-6",
            "--registry",
            str(reg),
            "--template-registry",
            str(tpl),
            "--date",
            "2026-12-29",
            "--write",
        ]
    )
    assert rc == 0
    loaded = json.loads(reg.read_text(encoding="utf-8"))
    assert loaded["selections"][1]["model_id"] == "claude-sonnet-5-6"
    assert (
        json.loads(tpl.read_text(encoding="utf-8"))["selections"][1]["model_id"]
        == "claude-sonnet-5-6"
    )
