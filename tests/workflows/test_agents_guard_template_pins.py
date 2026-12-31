"""Fleet pins on the consumer agents-guard template must not regress to stale product SHAs."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENTS_GUARD_TEMPLATE = ROOT / "templates/consumer-repo/.github/workflows/agents-guard.yml"

CANONICAL_APP_TOKEN_SHA = "acaece7d8da19e4b5d04e168913c70a76932682e"
STALE_APP_TOKEN_SHA = "f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc"
STALE_SETUP_API_CLIENT_SHA = "b6480b8b191f7443c0c69765e50c1f8873734eb7"


def test_agents_guard_consumer_template_pins_fleet_app_token_not_stale_product_shas():
    source = AGENTS_GUARD_TEMPLATE.read_text(encoding="utf-8")
    assert CANONICAL_APP_TOKEN_SHA in source
    assert STALE_APP_TOKEN_SHA not in source
    assert STALE_SETUP_API_CLIENT_SHA not in source
