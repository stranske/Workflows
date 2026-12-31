"""Consumer ARG002 regression for synced scripts/api_client.py (Workflows#6779 / TPP#1899)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
API_CLIENT = ROOT / "scripts" / "api_client.py"

_UNUSED_MSG_NEEDLE = (
    "        code: int,\n"
    "        msg: str,\n"
    "        headers: Any,\n"
    "        newurl: str,\n"
    "    ) -> urllib.request.Request | None:\n"
    "        raise urllib.error.HTTPError(\n"
)

_FIXED_MSG_NEEDLE = _UNUSED_MSG_NEEDLE.replace("        msg: str,\n", "        _msg: str,\n")


def _ruff_arg002(path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--select", "ARG002", str(path)],
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_api_client_passes_consumer_arg002_selection() -> None:
    """Shipped api_client must pass the ARG002 rule consumers apply in lint-ruff."""
    result = _ruff_arg002(API_CLIENT)
    assert result.returncode == 0, result.stdout + result.stderr


def test_reintroducing_unused_redirect_msg_fails_arg002(tmp_path: Path) -> None:
    """Deliberate-break: urllib override msg must stay underscore-prefixed when unused."""
    original = API_CLIENT.read_text(encoding="utf-8")
    assert _FIXED_MSG_NEEDLE in original
    broken = original.replace(_FIXED_MSG_NEEDLE, _UNUSED_MSG_NEEDLE, 1)
    assert broken != original

    mutant = tmp_path / "api_client.py"
    mutant.write_text(broken, encoding="utf-8")
    failed = _ruff_arg002(mutant)
    output = failed.stdout + failed.stderr
    assert failed.returncode != 0, output
    assert "ARG002" in output
    assert "msg" in output

    restored = _ruff_arg002(API_CLIENT)
    assert restored.returncode == 0, restored.stdout + restored.stderr
