from pathlib import Path

import pytest
from scripts import repo_review_evaluator as evaluator

REAL_RESOLVE_ORCHESTRATOR_CLI = evaluator._resolve_orchestrator_cli


def _recording_keepalive_stub(orch_dir: Path) -> Path:
    orch_dir.mkdir(parents=True, exist_ok=True)
    cli = orch_dir / "keepalive_evidence.py"
    cli.write_text(
        "from pathlib import Path\n"
        "Path(__file__).with_name('started.txt').write_text('started', encoding='utf-8')\n",
        encoding="utf-8",
    )
    return orch_dir / "started.txt"


def test_evaluation_starts_no_orchestrator_program(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    orch_dir = tmp_path / "orch"
    record = _recording_keepalive_stub(orch_dir)
    monkeypatch.setenv("ORCH_DIR", str(orch_dir))
    assert REAL_RESOLVE_ORCHESTRATOR_CLI() == orch_dir / "keepalive_evidence.py"

    evidence = evaluator.build_dynamic_run_evidence({"repo": "stranske/Workflows"})

    assert record.name == "started.txt"
    assert evidence is None
    assert not record.exists()
