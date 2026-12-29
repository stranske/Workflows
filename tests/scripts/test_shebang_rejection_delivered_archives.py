"""Check the full delivered archive inventory against its own recorded hashes."""

import io
import json
import re
import runpy
import shutil
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence/issue-3743/shebang-rejection"
HISTORICAL = {
    Path("proof.tar.gz"),
    Path("path-lookup/proof.tar.gz"),
    Path("replay-validation/proof.tar.gz"),
}
# Discover archives independently of the verifier's curated summary list. A new
# validation archive must participate without changing this test's inventory.
ARCHIVES = sorted(path.relative_to(EVIDENCE) for path in EVIDENCE.rglob("*.tar.gz"))
REQUIRED_BINDINGS = {
    "scripts/check_deliberate_break.py",
    "templates/consumer-repo/scripts/check_deliberate_break.py",
    "tests/scripts/test_check_deliberate_break_shebang_rejection.py",
    "docs/evidence/issue-3743/shebang-rejection/replay.py",
}
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


@pytest.mark.parametrize("relative", ARCHIVES, ids=lambda path: path.as_posix())
def test_every_delivered_archive_and_current_binding_verifies(relative):
    verifier = runpy.run_path(str(EVIDENCE / "verify_archives.py"))
    archive = EVIDENCE / relative
    summary_path = archive.with_name("summary.json")
    kind = "historical" if relative in HISTORICAL else "current"
    report = verifier["verify_archive"](ROOT, summary_path.relative_to(ROOT), kind)
    assert report["archive"] == archive.relative_to(ROOT).as_posix()
    assert report["verified"], report
    assert report["members"] > 0

    if kind == "historical":
        return

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    bindings = summary["input_sha256"]
    retained_bindings = json.loads(
        archive.with_name("input-bindings.json").read_text(encoding="utf-8")
    )
    assert bindings == retained_bindings
    assert bindings.keys() >= REQUIRED_BINDINGS
    for path, spec in bindings.items():
        assert isinstance(spec["sha256"], str) and SHA256_RE.fullmatch(spec["sha256"]), path
        assert type(spec["bytes"]) is int and spec["bytes"] > 0, path


def test_changed_byte_inside_delivered_archive_fails_verification(tmp_path, monkeypatch):
    evidence_rel = EVIDENCE.relative_to(ROOT)
    copied_evidence = tmp_path / evidence_rel
    shutil.copytree(EVIDENCE, copied_evidence)
    target = Path("matched-comparison/proof.tar.gz")
    archive = copied_evidence / target
    with tarfile.open(archive, "r:gz") as tar:
        entries = [(m, tar.extractfile(m).read()) for m in tar.getmembers() if m.isfile()]
    with tarfile.open(archive, "w:gz") as tar:
        for member, data in entries:
            if member.name == "README.md":
                data = data[:-1] + (b"!" if data[-1:] != b"!" else b"?")
                member.size = len(data)
            tar.addfile(member, io.BytesIO(data))

    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    monkeypatch.setitem(globals(), "EVIDENCE", copied_evidence)
    with pytest.raises(AssertionError):
        test_every_delivered_archive_and_current_binding_verifies(target)
