"""Keep the consumer label guide bound to its consumer-specific source."""

import re
import subprocess
from pathlib import Path

import yaml


def test_consumer_template_labels_doc_is_the_manifest_source() -> None:
    manifest = yaml.safe_load(Path(".github/sync-manifest.yml").read_text(encoding="utf-8"))
    entries = manifest.get("docs") or []
    labels_entry = [entry for entry in entries if entry.get("target") == "docs/LABELS.md"]

    assert labels_entry == [
        {
            "source": "docs/LABELS.md",
            "source_tree": "template",
            "target": "docs/LABELS.md",
            "description": "Label definitions and usage",
        }
    ]


# The consumer guide is a deliberate SUBSET of the Workflows guide: consumers receive
# templates/consumer-repo/docs/LABELS.md (manifest `source_tree: template`), and Health 68
# compares consumers against that copy, not against docs/LABELS.md. These are the labels
# only the Workflows copy documents. Adding a label to the Workflows copy alone requires
# adding it here, which makes the divergence a decision rather than drift. A label in the
# consumer copy that the Workflows copy lacks always fails.
WORKFLOWS_ONLY_LABELS = {
    "agent-high-privilege",
    "agent:copilot",
    "agent:paused",
    "agent:vibe",
    "agents",
    "agents:activated",
    "agents:auto-pilot",
    "agents:pause",
    "agents:tried-<agent>",
    "autofix:applied",
    "autofix:patch",
    "cross-repo",
    "do-not-merge",
    "epic",
    "goal-drift",
    "hold",
    "instrument-finding",
    "intake:held",
    "priority:high",
    "refactor",
    "reminder",
    "risk:low",
    "runtime-ac:reopened",
    "sync",
    "sync:delivery-ready",
    "sync:delivery-staging",
    "testgen",
    "tracker:durable",
}


def _documented_labels(path: str) -> set[str]:
    text = Path(path).read_text(encoding="utf-8")
    headings = re.findall(r"^### `([^`]+)`", text, re.M)
    rows = re.findall(r"^\| `([^`]+)` ", text, re.M)
    return set(headings) | set(rows)


def test_labels_divergence_between_workflows_and_consumer_copy_is_declared() -> None:
    root = _documented_labels("docs/LABELS.md")
    template = _documented_labels("templates/consumer-repo/docs/LABELS.md")

    assert template - root == set(), "consumer LABELS.md documents labels the Workflows copy lacks"
    assert root - template == WORKFLOWS_ONLY_LABELS


def test_agent_retry_docs_match_gate_followups_label_handler() -> None:
    root = Path("docs/LABELS.md").read_text(encoding="utf-8")
    quick = Path("docs/QUICK_REFERENCE.md").read_text(encoding="utf-8")
    workflow = Path(
        "templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml"
    ).read_text(encoding="utf-8")

    assert "pull_request_target" in workflow
    assert "github.event.label.name == 'agent:retry'" in workflow
    retry_section = root.split("### `agent:retry`", 1)[1].split("\n---", 1)[0]
    assert "USE_CONSOLIDATED_WORKFLOWS" in retry_section
    assert "filters `agent:retry` label events out" not in retry_section
    retry_row = next(line for line in quick.splitlines() if line.startswith("| `agent:retry`"))
    assert "consolidated" in retry_row.lower()


def test_consumer_template_labels_exclude_workflows_only_retry_surfaces() -> None:
    root = Path("docs/LABELS.md").read_text(encoding="utf-8")
    template = Path("templates/consumer-repo/docs/LABELS.md").read_text(encoding="utf-8")

    assert "agents-keepalive-loop.yml" in root
    assert "agents-keepalive-loop.yml" not in template
    assert "agents-pr-meta-v4.yml" not in template
    assert "agents-81-gate-followups.yml" in template
    assert "templates/consumer-repo/docs/LABELS.md` → `docs/LABELS.md" in template


MAINT_69 = Path(".github/workflows/maint-69-sync-integration-repo.yml")


def _maint_69_steps() -> dict:
    workflow = yaml.safe_load(MAINT_69.read_text(encoding="utf-8"))
    return {step.get("name"): step for step in workflow["jobs"]["sync"]["steps"]}


def test_direct_push_label_sync_is_retired() -> None:
    # Maint 65 pushed straight to default branches and failed on 20 of its last 20 runs
    # (branch protection). Consumers get the guide from the Maint 68 manifest entry above;
    # WIT gets it from the Maint 69 apply step below. One writer per receiver.
    assert not Path(".github/workflows/maint-65-sync-label-docs.yml").exists()
    assert not Path("scripts/sync_label_docs.py").exists()


def test_maint_69_delivers_the_consumer_label_guide_to_wit() -> None:
    workflow = yaml.safe_load(MAINT_69.read_text(encoding="utf-8"))
    source = "templates/consumer-repo/docs/LABELS.md"
    assert source in workflow[True]["push"]["paths"]
    steps = _maint_69_steps()
    assert source in str(steps["Checkout Workflows repo"]["with"]["sparse-checkout"])
    apply_script = str(steps["Apply template updates"]["run"])
    assert f'cp "../workflows/{source}" docs/LABELS.md' in apply_script
    assert "docs/LABELS.md" in str(steps["Commit and push changes"]["run"])


def test_maint_69_apply_step_copies_the_label_guide(tmp_path: Path) -> None:
    """Run the real label-guide lines of the apply heredoc against a scratch checkout."""
    apply_script = str(_maint_69_steps()["Apply template updates"]["run"])
    lines = apply_script.splitlines()
    begin = next(i for i, line in enumerate(lines) if "Sync the consumer label guide" in line)
    end = next(i for i in range(begin, len(lines)) if "Updated docs/LABELS.md" in lines[i])
    snippet = "\n".join(line.strip() for line in lines[begin : end + 1])

    source = tmp_path / "workflows" / "templates" / "consumer-repo" / "docs" / "LABELS.md"
    source.parent.mkdir(parents=True)
    source.write_text("# Labels\n\ncanonical\n", encoding="utf-8")
    receiver = tmp_path / "integration-tests"
    (receiver / "docs").mkdir(parents=True)
    (receiver / "docs" / "LABELS.md").write_text("# Labels\n\nstale\n", encoding="utf-8")

    subprocess.run(["bash", "-euo", "pipefail", "-c", snippet], cwd=receiver, check=True, timeout=5)

    assert (receiver / "docs" / "LABELS.md").read_bytes() == source.read_bytes()


def test_wit_publication_stages_the_label_guide() -> None:
    from scripts.consumer_sync import publish_integration_sync

    assert "docs/LABELS.md" in publish_integration_sync.DELIVERY_PATHS


def test_label_sync_inventory_docs_name_the_consumer_source() -> None:
    for path in (
        Path("docs/WORKFLOW_GUIDE.md"),
        Path("docs/ci/WORKFLOWS.md"),
        Path("docs/ci/WORKFLOW_SYSTEM.md"),
        Path("docs/orchestrator/consumer-sync-contract-map.md"),
        Path("docs/workflow-updates/maint-workflow-review-2026-02-22.md"),
        Path("templates/consumer-repo/docs/SETUP_CHECKLIST.md"),
        Path("templates/consumer-repo/WORKFLOW_USER_GUIDE.md"),
    ):
        text = path.read_text(encoding="utf-8")
        assert "templates/consumer-repo/docs/LABELS.md" in text, path


def test_consumer_maintenance_doc_names_maint68_scoped_receipt() -> None:
    doc = Path("docs/ops/CONSUMER_REPO_MAINTENANCE.md").read_text(encoding="utf-8")
    assert "maint68_scoped_receipt.js" in doc
    assert Path(".github/scripts/consumer_sync/maint68_scoped_receipt.js").exists()


_MAINT68_SCOPED_RECEIPT_HELPER = ".github/scripts/consumer_sync/maint68_scoped_receipt.js"
_MAINT68_SCOPED_RECEIPT_TEST = ".github/scripts/__tests__/maint68-scoped-receipt.test.js"


def _registration_table_lists_maint68_scoped_receipt(doc: str) -> bool:
    _, _, registration = doc.partition("\n#### Registration updates and checks\n")
    section = re.split(r"^#{1,4} ", registration, maxsplit=1, flags=re.MULTILINE)[0]
    path_cells = re.findall(r"^\|[^|\n]+\|([^|\n]+)\|", section, re.MULTILINE)
    return any(
        f"`{_MAINT68_SCOPED_RECEIPT_HELPER}`" in cell
        and f"`{_MAINT68_SCOPED_RECEIPT_TEST}`" in cell
        for cell in path_cells
    )


def test_registration_table_lists_maint68_scoped_receipt() -> None:
    doc = Path("docs/ops/CONSUMER_REPO_MAINTENANCE.md").read_text(encoding="utf-8")
    assert _registration_table_lists_maint68_scoped_receipt(doc)
    assert Path(_MAINT68_SCOPED_RECEIPT_HELPER).is_file()
    assert Path(_MAINT68_SCOPED_RECEIPT_TEST).is_file()


def test_registration_table_missing_maint68_row_is_reported() -> None:
    doc = Path("docs/ops/CONSUMER_REPO_MAINTENANCE.md").read_text(encoding="utf-8")
    broken, removed = re.subn(
        r"^\| Maint 68 scoped receipt \|[^\n]*\n",
        "",
        doc,
        flags=re.M,
    )
    assert removed == 1
    assert not _registration_table_lists_maint68_scoped_receipt(broken)
