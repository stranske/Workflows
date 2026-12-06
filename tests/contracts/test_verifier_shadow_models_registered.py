"""Every verifier shadow candidate of a registry provider must be a registered model.

The shadow evaluator resolves each candidate through the exact registry lookup
(`ComparisonRunner.run_single` -> `_legacy_capacity_route`), which raises for an
unregistered id before any generation, so an unregistered candidate silently
produces no evaluation. Found on Workflows#5764 (claude-haiku-5-5).
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_every_verifier_shadow_candidate_is_a_registered_model() -> None:
    shadow = json.loads((ROOT / "config" / "verifier_shadow.json").read_text())
    registry = json.loads((ROOT / "config" / "model_registry.json").read_text())
    registered = {model["model_id"] for model in registry["models"]}
    providers = {model["provider"] for model in registry["models"]}
    # Other providers (muse-api, gemini-api, mistral-api, cursor-cli) route outside the registry.
    candidates = [c["model"] for c in shadow["candidates"] if c["provider"] in providers]
    assert candidates, "verifier_shadow.json lists no registry-provider candidates"
    missing = [model for model in candidates if model not in registered]
    assert missing == [], f"shadow candidates missing from config/model_registry.json: {missing}"
