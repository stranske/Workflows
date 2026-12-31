"""Fleet pins on the consumer agents-guard template must not regress to stale product SHAs.

Maint 68 product-edit-upstream re-files (#6830, #6839) with pin-only consumer drift are
product-only; see docs/ops/CONSUMER_REPO_MAINTENANCE.md (Agents-guard.yml pin-only product-edit drift).
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENTS_GUARD_TEMPLATE = ROOT / "templates/consumer-repo/.github/workflows/agents-guard.yml"


def test_agents_guard_consumer_template_pins_fleet_app_token_not_stale_product_shas():
    source = AGENTS_GUARD_TEMPLATE.read_text(encoding="utf-8")
    # Gate test-quality requires a plain assert with a literal expected value.
    assert "actions/create-github-app-token@acaece7d8da19e4b5d04e168913c70a76932682e" in source
    assert (
        source.count(
            "stranske/Workflows/.github/actions/setup-api-client@"
            "dff9aaf44b5578eb72fa972412cc0e2e3e3b6d92"
        )
        == 2
    )
    assert source.count("f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc") == 0
    assert source.count("b6480b8b191f7443c0c69765e50c1f8873734eb7") == 0
