"""Product edits in copied consumer files survive the template sync (#6134)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from scripts.consumer_sync import detect_product_edits as dpe

SOURCE = "docs/contracts/example.md"

V1 = """# Example contract

## Identity

Records are keyed by fact_key and entity_ref.

## Delivery

Artifacts ship in the manifest.
"""

V2 = V1.replace(
    "Artifacts ship in the manifest.\n",
    "Artifacts ship in the manifest.\nEach manifest names its source commit.\n",
)

PRODUCT_PARAGRAPH = """
### Canonical discrepancy identity

A discrepancy ID is compact JSON of fact_key, entity_ref and period_key.
"""


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True
    ).stdout


def _workflows_repo(tmp_path: Path) -> Path:
    """A Workflows checkout whose source path has versions V1 then V2."""
    repo = tmp_path / "workflows"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "test")
    source = repo / SOURCE
    source.parent.mkdir(parents=True)
    for message, text in (("v1", V1), ("v2", V2)):
        source.write_text(text, encoding="utf-8")
        _git(repo, "add", SOURCE)
        _git(repo, "commit", "-q", "-m", message)
    return repo


def _product_copy(tmp_path: Path, text: str) -> Path:
    target = tmp_path / "consumer" / SOURCE
    target.parent.mkdir(parents=True)
    target.write_text(text, encoding="utf-8")
    return target


def test_product_edit_survives_template_copy(tmp_path: Path) -> None:
    repo = _workflows_repo(tmp_path)
    # The product took V1 and added its own paragraph to the identity section.
    product_text = V1.replace(
        "Records are keyed by fact_key and entity_ref.\n",
        "Records are keyed by fact_key and entity_ref.\n" + PRODUCT_PARAGRAPH,
    )
    target = _product_copy(tmp_path, product_text)

    detection = dpe.detect(repo, SOURCE, target)
    assert detection.status == dpe.EDITED

    outcome = dpe.reconcile(repo, SOURCE, repo / SOURCE, target)

    synced = target.read_text(encoding="utf-8")
    assert outcome.action == dpe.ACTION_MERGED
    assert "A discrepancy ID is compact JSON of fact_key" in synced
    assert "Each manifest names its source commit." in synced
    assert "Canonical discrepancy identity" in outcome.upstream_diff

    # A second sync is stable: the merged file is re-checked and left alone.
    again = dpe.reconcile(repo, SOURCE, repo / SOURCE, target)
    assert again.action == dpe.ACTION_UNCHANGED
    assert target.read_text(encoding="utf-8") == synced


def test_conflicting_product_edit_is_kept(tmp_path: Path) -> None:
    repo = _workflows_repo(tmp_path)
    product_text = V1.replace(
        "Artifacts ship in the manifest.\n", "Artifacts ship in the product bundle.\n"
    )
    target = _product_copy(tmp_path, product_text)

    outcome = dpe.reconcile(repo, SOURCE, repo / SOURCE, target)

    assert outcome.action == dpe.ACTION_KEPT
    assert target.read_text(encoding="utf-8") == product_text


def test_unchanged_copy_is_updated_and_unknown_is_reported(tmp_path: Path) -> None:
    repo = _workflows_repo(tmp_path)

    # An unedited older copy (re-wrapped, which does not count) is updated normally.
    rewrapped = V1.replace(
        "Records are keyed by fact_key and entity_ref.",
        "Records are keyed by\nfact_key and entity_ref.",
    )
    target = _product_copy(tmp_path, rewrapped)
    outcome = dpe.reconcile(repo, SOURCE, repo / SOURCE, target)
    assert outcome.detection == dpe.NOT_EDITED
    assert outcome.action == dpe.ACTION_COPIED
    assert target.read_text(encoding="utf-8") == V2

    # A shallow checkout cannot tell; the copy proceeds and says so.
    shallow = tmp_path / "shallow"
    subprocess.run(
        ["git", "clone", "-q", "--depth", "1", repo.resolve().as_uri(), str(shallow)],
        check=True,
        capture_output=True,
    )
    product_text = V1 + PRODUCT_PARAGRAPH
    shallow_target = tmp_path / "other" / SOURCE
    shallow_target.parent.mkdir(parents=True)
    shallow_target.write_text(product_text, encoding="utf-8")

    detection = dpe.detect(shallow, SOURCE, shallow_target)
    assert detection.status == dpe.UNKNOWN
    assert detection.reason == "shallow checkout"

    outcome = dpe.reconcile(shallow, SOURCE, shallow / SOURCE, shallow_target)
    assert outcome.detection == dpe.UNKNOWN
    assert outcome.action == dpe.ACTION_COPIED
    assert shallow_target.read_text(encoding="utf-8") == V2


def test_todo_only_difference_is_not_an_edit(tmp_path: Path) -> None:
    repo = _workflows_repo(tmp_path)
    target = _product_copy(tmp_path, V1 + "\nTODO: fill in delivery owners\n")
    assert dpe.detect(repo, SOURCE, target).status == dpe.NOT_EDITED


def test_upstream_issue_plan_opens_and_closes_per_source() -> None:
    edit = {
        "source": SOURCE,
        "target": SOURCE,
        "action": dpe.ACTION_KEPT,
        "last_product_commit": "abc123",
        "upstream_diff": "+ product line\n",
    }
    held = [{"repo": "stranske/A", "product_edits": [edit], "product_edit_checked": [SOURCE]}]
    plan = dpe.plan_upstream_issues(held, [])
    assert [item["source"] for item in plan["upsert"]] == [SOURCE]
    assert plan["upsert"][0]["number"] is None
    body = plan["upsert"][0]["body"]
    assert "stranske/A" in body and "abc123" in body

    issue = {"number": 7, "title": plan["upsert"][0]["title"], "body": body}
    # Still held: update the same issue, do not close it.
    plan = dpe.plan_upstream_issues(held, [issue])
    assert plan["upsert"][0]["number"] == 7 and plan["close"] == []
    counts = dpe.held_summary(held, {SOURCE})
    assert counts["held"] == 1 and counts["held_with_open_issue"] == 1

    # A later sync evaluates the file and finds a Workflows version: close.
    cleared = [{"repo": "stranske/A", "product_edits": [], "product_edit_checked": [SOURCE]}]
    plan = dpe.plan_upstream_issues(cleared, [issue])
    assert plan["upsert"] == [] and plan["close"] == [{"source": SOURCE, "number": 7}]
    assert dpe.held_summary(cleared, set()) == {
        "held": 0,
        "held_with_open_issue": 0,
        "merged": 0,
        "unknown": 0,
    }

    # A run that did not evaluate that product leaves the issue open.
    other = [{"repo": "stranske/B", "product_edits": [], "product_edit_checked": [SOURCE]}]
    assert dpe.plan_upstream_issues(other, [issue])["close"] == []


def test_upstream_issue_keeps_products_this_run_did_not_evaluate() -> None:
    def edit(diff: str, commit: str) -> dict:
        return {
            "source": SOURCE,
            "target": SOURCE,
            "action": dpe.ACTION_KEPT,
            "last_product_commit": commit,
            "upstream_diff": diff,
        }

    both = [
        {
            "repo": "stranske/A",
            "product_edits": [edit("+ a line\n", "aaa")],
            "product_edit_checked": [SOURCE],
        },
        {
            "repo": "stranske/B",
            "product_edits": [edit("+ b line\n", "bbb")],
            "product_edit_checked": [SOURCE],
        },
    ]
    body = dpe.plan_upstream_issues(both, [])["upsert"][0]["body"]
    issue = {"number": 9, "title": dpe.ISSUE_TITLE_PREFIX + SOURCE, "body": body}

    # A sync of A alone, still edited, must not drop B's row, diff or marker entry.
    only_a = [both[0]]
    plan = dpe.plan_upstream_issues(only_a, [issue])
    updated = plan["upsert"][0]["body"]
    assert plan["close"] == []
    assert "+ b line" in updated and "bbb" in updated
    assert dpe._issue_meta({"body": updated})["products"] == ["stranske/A", "stranske/B"]

    # A clears in a run that never evaluated B: the issue stays open and still names B.
    a_cleared = [{"repo": "stranske/A", "product_edits": [], "product_edit_checked": [SOURCE]}]
    plan = dpe.plan_upstream_issues(a_cleared, [{**issue, "body": updated}])
    assert plan["close"] == []
    remaining = plan["upsert"][0]["body"]
    assert dpe._issue_meta({"body": remaining})["products"] == ["stranske/B"]
    assert "+ b line" in remaining and "+ a line" not in remaining

    # B is then evaluated and cleared: close.
    b_cleared = [{"repo": "stranske/B", "product_edits": [], "product_edit_checked": [SOURCE]}]
    plan = dpe.plan_upstream_issues(b_cleared, [{**issue, "body": remaining}])
    assert plan["close"] == [{"source": SOURCE, "number": 9}]
