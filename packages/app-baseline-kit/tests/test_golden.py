"""Tests for baseline_kit.golden (num_regression modality)."""

from __future__ import annotations

import importlib.metadata

import pytest
from baseline_kit import check_metrics


def test_golden_extra_declares_numpy() -> None:
    requires = importlib.metadata.requires("app-baseline-kit") or []
    golden_reqs = [
        req.split(";")[0].strip()
        for req in requires
        if 'extra=="golden"' in req.replace(" ", "") or "extra=='golden'" in req.replace(" ", "")
    ]
    assert any(req.lower().startswith("numpy") for req in golden_reqs)


def test_check_metrics_equal_passes(num_regression: object) -> None:
    check_metrics(num_regression, {"sharpe": 1.25, "max_drawdown": -0.08})


def test_check_metrics_changed_fails(num_regression: object) -> None:
    with pytest.raises(AssertionError):
        check_metrics(num_regression, {"sharpe": 9.99, "max_drawdown": -0.08})
