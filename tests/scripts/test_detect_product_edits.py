"""Product edits in copied consumer files survive the template sync (#6134)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from scripts.consumer_sync import detect_product_edits as dpe
from scripts.consumer_sync import verify_trip_planner_mypy_pin as verify_mypy_pin
from scripts.scope_consumer_sync_plan import changed_paths_for_range, select_plan
from scripts.sync_manifest_compiler import compile_manifest

SOURCE = "docs/contracts/example.md"
FIXTURE_FILE = "scripts/pef/example.md"
FIXTURE_DIR = "scripts/pef"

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


def _workflows_repo(
    tmp_path: Path,
    source_path: str = SOURCE,
    *,
    versions: tuple[str, str] = (V1, V2),
    seed_maint68: bool = False,
) -> Path:
    """A Workflows checkout with two committed versions of the source path."""
    repo = tmp_path / "workflows"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "test")
    if seed_maint68:
        _seed_maint68_workflows(repo)
    source = repo / source_path
    source.parent.mkdir(parents=True, exist_ok=True)
    for message, text in zip(("v1", "v2"), versions, strict=True):
        source.write_text(text, encoding="utf-8")
        _git(repo, "add", source_path)
        _git(repo, "commit", "-q", "-m", message)
    return repo


def _maint68_sync_script() -> str:
    root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load(
        (root / ".github/workflows/maint-68-sync-consumer-repos.yml").read_text(encoding="utf-8")
    )
    code = next(
        step["run"]
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
        if step.get("name") == "Detect and apply changes"
    )
    return code.split("<< 'SYNC_SCRIPT'\n", 1)[1].split("\nSYNC_SCRIPT", 1)[0]


def _seed_maint68_workflows(repo: Path) -> None:
    """Add manifest compiler inputs the inlined Maint 68 step expects."""
    root = Path(__file__).resolve().parents[2]
    for rel in (
        "scripts/__init__.py",
        "scripts/sync_status_file_ignores.py",
        "templates/consumer-repo/.gitignore",
    ):
        dest = repo / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text((root / rel).read_text(encoding="utf-8"), encoding="utf-8")
        _git(repo, "add", rel)
    _git(repo, "commit", "-q", "-m", "maint68 helpers")


def _run_maint68_copy(
    tmp_path: Path,
    plan: dict,
    *,
    repo: str = "stranske/Example",
    plan_scope: str = "full",
    dry_run: bool = False,
) -> Path:
    root = Path(__file__).resolve().parents[2]
    (tmp_path / "manifest.json").write_text(json.dumps(plan), encoding="utf-8")
    tools_checkout = tmp_path / ".product-edit-tools"
    if not tools_checkout.is_symlink():
        tools_checkout.symlink_to(root, target_is_directory=True)
    output = tmp_path / "github_output"
    output.write_text("", encoding="utf-8")
    completed = subprocess.run(
        [sys.executable, "-B", "-c", _maint68_sync_script()],
        cwd=tmp_path,
        env={
            **os.environ,
            "CURRENT_REPO": repo,
            "GITHUB_REPOSITORY": "stranske/Workflows",
            "DRY_RUN": str(dry_run).lower(),
            "FORCE": "false",
            "PLAN_SCOPE": plan_scope,
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(tmp_path / "step_summary"),
        },
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout
    return tmp_path / "consumer" / FIXTURE_FILE


def _product_copy(tmp_path: Path, text: str) -> Path:
    target = tmp_path / "consumer" / SOURCE
    target.parent.mkdir(parents=True)
    target.write_text(text, encoding="utf-8")
    return target


@pytest.mark.parametrize("via_directory", [False, True], ids=["sync_file", "sync_directory"])
def test_maint_68_copy_step_keeps_product_edit(tmp_path: Path, via_directory: bool) -> None:
    repo = _workflows_repo(tmp_path, FIXTURE_FILE)
    _seed_maint68_workflows(repo)
    product_text = V1.replace(
        "Records are keyed by fact_key and entity_ref.\n",
        "Records are keyed by fact_key and entity_ref.\n" + PRODUCT_PARAGRAPH,
    )
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _git(consumer, "init", "-q", "-b", "main")
    _git(consumer, "config", "user.email", "test@example.invalid")
    _git(consumer, "config", "user.name", "test")
    target = consumer / FIXTURE_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(product_text, encoding="utf-8")
    _git(consumer, "add", FIXTURE_FILE)
    _git(consumer, "commit", "-q", "-m", "product edit")

    if via_directory:
        manifest = {
            "version": 1,
            "scripts": [
                {
                    "source": FIXTURE_DIR,
                    "description": "Product-edit fixture directory",
                    "is_directory": True,
                }
            ],
        }
    else:
        manifest = {
            "version": 1,
            "scripts": [{"source": FIXTURE_FILE, "description": "Product-edit fixture file"}],
        }
    manifest_path = repo / ".github/sync-manifest.yml"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    _git(repo, "add", ".github/sync-manifest.yml")
    _git(repo, "commit", "-q", "-m", "manifest")
    plan = compile_manifest(manifest_path).to_plan()
    synced_path = _run_maint68_copy(tmp_path, plan)
    synced = synced_path.read_text(encoding="utf-8")
    assert "A discrepancy ID is compact JSON of fact_key" in synced
    assert "Each manifest names its source commit." in synced


@pytest.mark.parametrize("consumer_version", ["reported-edit", "previous-copy", "workflows-copy"])
def test_maint_68_dry_run_trip_planner_ledger_b007_edit(
    tmp_path: Path, consumer_version: str
) -> None:
    root = Path(__file__).resolve().parents[2]
    consumer_repo = "stranske/trip-planner"
    source = "scripts/ledger_validate.py"
    workflows_text = (root / source).read_text(encoding="utf-8")
    old_loop = "for ledger_key, problems in results.items():"
    previous_text = workflows_text.replace(
        "for problems in results.values():", f"{old_loop}  # noqa: B007", 1
    )
    product_text = previous_text.replace(f"{old_loop}  # noqa: B007", old_loop, 1)
    repo = _workflows_repo(
        tmp_path, source, versions=(previous_text, workflows_text), seed_maint68=True
    )
    consumer = tmp_path / "consumer"
    target = consumer / source
    target.parent.mkdir(parents=True)
    versions = {
        "reported-edit": product_text,
        "previous-copy": previous_text,
        "workflows-copy": workflows_text,
    }
    target.write_text(versions[consumer_version], encoding="utf-8")
    _git(consumer, "init", "-q", "-b", "main")
    _git(consumer, "config", "user.name", "test")
    _git(consumer, "config", "user.email", "test@example.invalid")
    _git(consumer, "add", source)
    _git(consumer, "commit", "-qm", "product edit")

    base, head, changed_paths = changed_paths_for_range(repo, "HEAD^", "HEAD")
    plan, scope = select_plan(
        compile_manifest(root / ".github/sync-manifest.yml").to_plan(),
        mode="source-delta",
        changed_paths=changed_paths,
        base_sha=base,
        source_commit=head,
    )
    assert scope["selected_targets"] == [source]
    _run_maint68_copy(tmp_path, plan, repo=consumer_repo, plan_scope="source-delta", dry_run=True)

    result = json.loads((tmp_path / "product_edits.json").read_text(encoding="utf-8"))
    assert result["product_edit_checked"] == [source]
    assert result["product_edit_unknown"] == []
    if consumer_version == "reported-edit":
        (edit,) = result["product_edits"]
        assert (edit["source"], edit["target"], edit["action"]) == (
            source,
            source,
            dpe.ACTION_UNCHANGED,
        )
    else:
        assert result["product_edits"] == []
    expects_copy = consumer_version == "previous-copy"
    assert (tmp_path / "github_output").read_text(encoding="utf-8").splitlines() == [
        f"changes_count={int(expects_copy)}",
        f"has_changes={str(expects_copy).lower()}",
    ]
    assert _git(consumer, "status", "--porcelain") == ""

    issue = {
        "number": 6925,
        "title": dpe.ISSUE_TITLE_PREFIX + source,
        "body": dpe.render_issue_body(
            source,
            [
                {
                    "repo": consumer_repo,
                    "target": source,
                    "action": dpe.ACTION_UNCHANGED,
                    "upstream_diff": dpe.upstream_diff(previous_text, product_text, source),
                }
            ],
        ),
    }
    issue_plan = dpe.plan_upstream_issues([{"repo": consumer_repo, **result}], [issue])
    closed_issue_plan = {"upsert": [], "close": [{"source": source, "number": 6925}]}
    if consumer_version == "reported-edit":
        assert issue_plan["close"] == []
        (updated_issue,) = issue_plan["upsert"]
        assert updated_issue["number"] == issue["number"]

        # Replay the next sync after the receiver adopts the canonical script.
        target.write_text(workflows_text, encoding="utf-8")
        _git(consumer, "commit", "-qam", "adopt Workflows ledger validator")
        _run_maint68_copy(
            tmp_path, plan, repo=consumer_repo, plan_scope="source-delta", dry_run=True
        )

        aligned = json.loads((tmp_path / "product_edits.json").read_text(encoding="utf-8"))
        assert aligned["product_edit_checked"] == [source]
        assert aligned["product_edits"] == aligned["product_edit_unknown"] == []
        assert (
            dpe.plan_upstream_issues([{"repo": consumer_repo, **aligned}], [updated_issue])
            == closed_issue_plan
        )
    else:
        assert issue_plan == closed_issue_plan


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


@pytest.mark.parametrize("name", ["agents-guard.yml", "pr-46-dependency-repair-contract.yml"])
def test_copy_of_a_removed_variant_is_replaced_not_kept(tmp_path: Path, name: str) -> None:
    """#6559: 15 receivers hold the variant that #6659 removed; it is no product edit."""
    source = f"templates/consumer-repo/.github/workflows/{name}"
    current = V1.replace("Artifacts ship", "Pinned artifacts ship")
    repo = _workflows_repo(tmp_path, source, versions=(V2, current))
    variant = repo / f"templates/consumer-repo/overrides/pr46-legacy/{name}"
    variant.parent.mkdir(parents=True)
    legacy = current.replace("fact_key and entity_ref", "an older pin")
    variant.write_text(legacy, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "variant")
    _git(repo, "rm", "-q", str(variant.relative_to(repo)))
    _git(repo, "commit", "-q", "-m", "remove variant")

    product = _product_copy(tmp_path, legacy)
    result = dpe.reconcile(repo, source, repo / source, product)
    assert (result.action, result.detection) == (dpe.ACTION_COPIED, dpe.NOT_EDITED)
    assert product.read_text(encoding="utf-8") == current

    product.write_text(legacy + "\nA real product line.\n", encoding="utf-8")
    assert dpe.detect(repo, source, product).status == dpe.EDITED


def test_todo_only_difference_is_not_an_edit(tmp_path: Path) -> None:
    repo = _workflows_repo(tmp_path)
    target = _product_copy(tmp_path, V1 + "\nTODO: fill in delivery owners\n")
    assert dpe.detect(repo, SOURCE, target).status == dpe.NOT_EDITED


def test_removed_noqa_is_an_unchanged_product_edit_until_restored(tmp_path: Path) -> None:
    source = "tools/pick.py"
    v1 = "if a:  # noqa: SIM108\n    b = a\nelse:\n    b = 1\n"
    v2 = v1 + "print(b)\n"
    repo = _workflows_repo(tmp_path, source, versions=(v1, v2))
    target = tmp_path / "consumer" / source
    target.parent.mkdir(parents=True)
    product_text = v2.replace("  # noqa: SIM108", "")
    target.write_text(product_text, encoding="utf-8")

    outcome = dpe.reconcile(repo, source, repo / source, target)
    assert outcome.detection == "edited"
    assert outcome.action == "unchanged"
    assert target.read_text(encoding="utf-8") == product_text

    # With no open issue (for example, closed by a merged PR), the next sync files one.
    edit = {"source": source, "target": source, "action": outcome.action}
    held = [{"repo": "stranske/A", "product_edits": [edit], "product_edit_checked": [source]}]
    plan = dpe.plan_upstream_issues(held, [])
    assert [(item["source"], item["number"]) for item in plan["upsert"]] == [(source, None)]

    target.write_text(v2, encoding="utf-8")
    restored = dpe.reconcile(repo, source, repo / source, target)
    assert restored.detection == "not_edited"
    assert restored.action == "copied"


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


def test_newer_workflows_version_on_main_is_not_a_product_edit(tmp_path: Path) -> None:
    upstream = _workflows_repo(tmp_path)
    frozen = _git(upstream, "rev-parse", "HEAD").strip()
    v3 = V2 + "\n## Retention\n\nManifests are kept for 90 days.\n"
    (upstream / SOURCE).write_text(v3, encoding="utf-8")
    _git(upstream, "commit", "-q", "-am", "v3")

    # Maint 68 checks out a frozen campaign source commit with full history.
    checkout = tmp_path / "checkout"
    subprocess.run(
        ["git", "clone", "-q", upstream.resolve().as_uri(), str(checkout)],
        check=True,
        capture_output=True,
    )
    _git(checkout, "checkout", "-q", "--detach", frozen)

    # The product already received V3 from a later main sync: Workflows content.
    target = _product_copy(tmp_path, v3)
    detection = dpe.detect(checkout, SOURCE, target)
    assert detection.status == dpe.NOT_EDITED


def test_upstream_issue_summary_counts_only_issues_this_run_touched(
    tmp_path: Path, monkeypatch
) -> None:
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    edit = {"source": SOURCE, "target": SOURCE, "action": dpe.ACTION_KEPT}
    (results_dir / "a.json").write_text(
        json.dumps({"repo": "stranske/A", "product_edits": [edit]}), encoding="utf-8"
    )
    untouched = dpe.render_issue_body(
        "docs/other.md", [{"repo": "stranske/B", "target": "docs/other.md", "action": "kept"}]
    )
    listed = [{"number": 3, "title": dpe.ISSUE_TITLE_PREFIX + "docs/other.md", "body": untouched}]
    calls: list[tuple[str, ...]] = []

    def fake_gh(*args: str, input_text: str | None = None) -> str:
        calls.append(args)
        return json.dumps(listed) if args[:2] == ("issue", "list") else ""

    monkeypatch.setattr(dpe, "_gh", fake_gh)
    summary = tmp_path / "summary.md"
    assert dpe.run_upstream_issues(results_dir, "stranske/Workflows", False, str(summary)) == 0

    text = summary.read_text(encoding="utf-8")
    assert [call[:2] for call in calls] == [
        ("issue", "list"),
        ("issue", "create"),
        ("issue", "edit"),
    ]
    assert any(call[:3] == ("issue", "edit", "3") and "--add-label" in call for call in calls)
    assert "Files held back by product edits: 1" in text
    assert "Held files with an open upstream issue: 1" in text
    assert "Upstream issues opened or updated: 1; closed: 0; failures: 0" in text


def _maint68_step_script(step_name: str, marker: str | None = None) -> str:
    root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load(
        (root / ".github/workflows/maint-68-sync-consumer-repos.yml").read_text(encoding="utf-8")
    )
    code = next(
        step["run"]
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
        if step.get("name") == step_name
    )
    if marker is None:
        return code
    return code.split(f"<< '{marker}'\n", 1)[1].split(f"\n{marker}", 1)[0]


def test_maint_68_records_checked_sources_and_unblocks_kept_with_other_changes(
    tmp_path: Path,
) -> None:
    repo = _workflows_repo(tmp_path, FIXTURE_FILE)
    _seed_maint68_workflows(repo)
    other_file = "scripts/pef/other.md"
    (repo / other_file).write_text("unchanged workflows content\n", encoding="utf-8")
    _git(repo, "add", other_file)
    _git(repo, "commit", "-q", "-m", "other")

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _git(consumer, "init", "-q", "-b", "main")
    _git(consumer, "config", "user.email", "test@example.invalid")
    _git(consumer, "config", "user.name", "test")
    # Conflicting edit on FIXTURE_FILE -> kept; identical copy on other_file -> checked.
    kept_text = V1.replace(
        "Artifacts ship in the manifest.\n", "Artifacts ship in the product bundle.\n"
    )
    (consumer / FIXTURE_FILE).parent.mkdir(parents=True, exist_ok=True)
    (consumer / FIXTURE_FILE).write_text(kept_text, encoding="utf-8")
    (consumer / other_file).write_text("unchanged workflows content\n", encoding="utf-8")
    _git(consumer, "add", FIXTURE_FILE, other_file)
    _git(consumer, "commit", "-q", "-m", "consumer files")

    manifest = {
        "version": 1,
        "scripts": [
            {"source": FIXTURE_FILE, "description": "Kept fixture"},
            {"source": other_file, "description": "Matching fixture"},
        ],
    }
    manifest_path = repo / ".github/sync-manifest.yml"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    _git(repo, "add", ".github/sync-manifest.yml")
    _git(repo, "commit", "-q", "-m", "manifest")
    plan = compile_manifest(manifest_path).to_plan()
    _run_maint68_copy(tmp_path, plan)

    record = json.loads((tmp_path / "product_edits.json").read_text(encoding="utf-8"))
    assert [e["action"] for e in record["product_edits"]] == [dpe.ACTION_KEPT]
    assert record["product_edit_checked"] == sorted([FIXTURE_FILE, other_file])

    # RESULT_SCRIPT keeps product_edit_hold only when no other files changed,
    # and records product_edit_checked in the per-repo artifact either way.
    result_script = _maint68_step_script("Write sync result artifact", "RESULT_SCRIPT")
    (tmp_path / "artifacts/consumer-sync-results").mkdir(parents=True)
    base_env = {
        **os.environ,
        "REPO": "stranske/Example",
        "SYNC_OUTCOME": "success",
        "LABELS_OUTCOME": "success",
        "CREATE_PR_OUTCOME": "success",
        "CREATE_PR_STATUS": "created_pr",
        "DRY_RUN": "false",
    }

    for has_changes, expected_status in (("true", "created_pr"), ("false", "product_edit_hold")):
        completed = subprocess.run(
            [sys.executable, "-B", "-c", result_script],
            cwd=tmp_path,
            env={**base_env, "HAS_CHANGES": has_changes},
            capture_output=True,
            text=True,
        )
        assert completed.returncode == 0, completed.stderr + completed.stdout
        artifact = json.loads(
            (tmp_path / "artifacts/consumer-sync-results/stranske-Example.json").read_text(
                encoding="utf-8"
            )
        )
        assert artifact["status"] == expected_status
        assert artifact["product_edit_checked"] == sorted([FIXTURE_FILE, other_file])
        assert len(artifact["product_edits"]) == 1


def test_maint_68_preview_does_not_consume_pending_upstream_issue_upserts() -> None:
    """Preview is read-only: no cross-run pending restore and reconcile stays dry-run."""
    root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load(
        (root / ".github/workflows/maint-68-sync-consumer-repos.yml").read_text(encoding="utf-8")
    )
    summary_steps = workflow["jobs"]["summary"]["steps"]
    restore = next(
        step
        for step in summary_steps
        if step.get("name") == "Restore pending upstream issue upserts"
    )
    reconcile = next(
        step
        for step in summary_steps
        if step.get("name") == "Reconcile product-edit upstream issues"
    )
    stage = next(
        step
        for step in summary_steps
        if step.get("name") == "Stage pending upstream issue upserts for cache"
    )
    save = next(
        step for step in summary_steps if step.get("name") == "Save pending upstream issue upserts"
    )
    preview_guard = "needs.prepare.outputs.phase != 'preview'"
    assert preview_guard in restore["if"]
    assert preview_guard in stage["if"]
    assert preview_guard in save["if"]
    dry_run_expr = reconcile["env"]["DRY_RUN"]
    assert "needs.prepare.outputs.phase == 'preview'" in dry_run_expr
    assert dry_run_expr.count("'true'") >= 1


def test_maint_68_summary_job_persists_pending_upstream_issue_upserts() -> None:
    root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load(
        (root / ".github/workflows/maint-68-sync-consumer-repos.yml").read_text(encoding="utf-8")
    )
    step_names = [step.get("name") for step in workflow["jobs"]["summary"]["steps"]]
    restore_idx = step_names.index("Restore pending upstream issue upserts")
    reconcile_idx = step_names.index("Reconcile product-edit upstream issues")
    save_idx = step_names.index("Save pending upstream issue upserts")
    assert restore_idx < reconcile_idx < save_idx
    restore = workflow["jobs"]["summary"]["steps"][restore_idx]
    save = workflow["jobs"]["summary"]["steps"][save_idx]
    pending_path = "artifacts/consumer-sync-results/pending_upstream_issue_upserts.json"
    assert pending_path in restore["with"]["path"]
    assert pending_path in save["with"]["path"]
    assert "maint-68-pending-upstream-upserts" in restore["with"]["key"]
    assert "github.run_attempt" in restore["with"]["key"]
    assert save["with"]["key"] == "${{ steps.pending_upserts_cache.outputs.cache-primary-key }}"
    build_report = next(
        step
        for step in workflow["jobs"]["summary"]["steps"]
        if step.get("name") == "Build sync run report"
    )
    assert "loadSyncResultArtifactsFromDir" in build_report["run"]


def test_fresh_results_without_restored_pending_queue_plans_issue_close() -> None:
    """Reproduce adversarial #6846 path: ephemeral pending loss lets a cleared sync close."""
    diff = "+ consumer-only line\n"
    kept_body = dpe.render_issue_body(
        SOURCE,
        [
            {
                "repo": "stranske/A",
                "target": SOURCE,
                "action": dpe.ACTION_KEPT,
                "last_product_commit": "abc",
                "upstream_diff": diff,
            }
        ],
    )
    issue = {"number": 22, "title": dpe.ISSUE_TITLE_PREFIX + SOURCE, "body": kept_body}
    cleared = [
        {
            "repo": "stranske/A",
            "product_edits": [],
            "product_edit_checked": [SOURCE],
        }
    ]
    plan = dpe.plan_upstream_issues(cleared, [issue])
    assert plan["close"] == [{"source": SOURCE, "number": 22}]


def test_maint_68_summary_job_wires_upstream_issues() -> None:
    root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load(
        (root / ".github/workflows/maint-68-sync-consumer-repos.yml").read_text(encoding="utf-8")
    )
    sync_job = workflow["jobs"]["sync"]
    assert sync_job["permissions"]["contents"] == "read"
    assert sync_job["permissions"]["issues"] == "write"
    summary = workflow["jobs"]["summary"]
    assert summary["permissions"]["issues"] == "write"
    checkout = next(step for step in summary["steps"] if step.get("name") == "Checkout")
    assert "scripts/consumer_sync/detect_product_edits.py" in checkout["with"]["sparse-checkout"]
    step = next(
        step
        for step in summary["steps"]
        if step.get("name") == "Reconcile product-edit upstream issues"
    )
    assert "upstream-issues" in step["run"]
    assert "--results-dir artifacts/consumer-sync-results" in step["run"]
    assert "--dry-run" in step["run"]
    assert "needs.prepare.outputs.phase == 'preview'" in step["env"]["DRY_RUN"]
    assert 'exit "$exit_code"' in step["run"]
    assert "Upstream issue reconciliation failed" in step["run"]
    assert "API call refused" not in step["run"]


def _issue_for_conflict(source: str, consumer: str, diff: str, *, number: int = 42) -> dict:
    body = dpe.render_issue_body(
        source,
        [
            {
                "repo": consumer,
                "target": source,
                "action": dpe.ACTION_KEPT,
                "last_product_commit": "abc",
                "upstream_diff": diff,
            }
        ],
    )
    return {"number": number, "title": dpe.ISSUE_TITLE_PREFIX + source, "body": body}


def test_open_upstream_program_sources_returns_program_paths_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held_body = dpe.render_issue_body(
        "scripts/check_deliberate_break.py",
        [
            {
                "repo": "stranske/Portable-Alpha-Extension-Model",
                "target": "scripts/check_deliberate_break.py",
                "action": dpe.ACTION_KEPT,
            }
        ],
    )
    doc_body = dpe.render_issue_body(
        "docs/contracts/example.md",
        [
            {
                "repo": "stranske/Example",
                "target": "docs/contracts/example.md",
                "action": dpe.ACTION_KEPT,
            }
        ],
    )

    def fake_list(_repo: str) -> list[dict]:
        return [
            {
                "number": 1,
                "title": dpe.ISSUE_TITLE_PREFIX + "scripts/check_deliberate_break.py",
                "body": held_body,
                "labels": [],
            },
            {
                "number": 2,
                "title": dpe.ISSUE_TITLE_PREFIX + "docs/contracts/example.md",
                "body": doc_body,
                "labels": [],
            },
        ]

    monkeypatch.setattr(dpe, "list_open_upstream_issues", fake_list)
    assert dpe.open_upstream_program_sources("stranske/Workflows") == [
        "scripts/check_deliberate_break.py"
    ]


@pytest.mark.parametrize(
    ("source", "consumer", "base", "original", "replacement"),
    [
        pytest.param(
            "scripts/check_deliberate_break.py",
            "stranske/Portable-Alpha-Extension-Model",
            "def _infer_break_file():\n    return 'base'\n\ndef main():\n    return _infer_break_file()\n",
            "return 'base'",
            "return 'consumer'",
            id="deliberate-break",
        ),
        pytest.param(
            "tools/resolve_mypy_pin.py",
            "stranske/trip-planner",
            """def main() -> int:
    if mypy_version:  # noqa: SIM108
        output_version = mypy_version
    else:
        # Default to the primary Python version (first in typical matrices)
        output_version = matrix_version or "3.14"
""",
            "  # noqa: SIM108",
            "",
            id="trip-planner-sim108",
        ),
    ],
)
def test_maint_68_replaces_recorded_program_conflict(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    source: str,
    consumer: str,
    base: str,
    original: str,
    replacement: str,
) -> None:
    root = Path(__file__).resolve().parents[2]
    detector = root / "scripts/consumer_sync/detect_product_edits.py"
    product_text = base.replace(original, replacement)
    workflows_text = (root / source).read_text(encoding="utf-8")
    repo = _workflows_repo(tmp_path, source, versions=(base, workflows_text), seed_maint68=True)
    consumer_root = tmp_path / "consumer"
    target = consumer_root / source
    target.parent.mkdir(parents=True)
    target.write_text(product_text, encoding="utf-8")
    _git(consumer_root, "init", "-q", "-b", "main")
    _git(consumer_root, "config", "user.name", "test")
    _git(consumer_root, "config", "user.email", "test@example.invalid")
    _git(consumer_root, "add", source)
    _git(consumer_root, "commit", "-qm", "consumer edit")
    assert dpe.detect(repo, source, target).status == dpe.EDITED

    diff = dpe.upstream_diff(base, product_text, source)
    issues_file = tmp_path / "upstream-issues.json"
    issues_file.write_text("[]", encoding="utf-8")
    gh = tmp_path / "gh"
    gh.write_text(
        "#!/bin/sh\n"
        'case "$1 $2" in\n'
        '    "issue list") cat upstream-issues.json ;;\n'
        "    \"issue view\") printf '%s\\n' '{\"comments\": []}' ;;\n"
        '    "issue comment") cat > /dev/null ;;\n'
        '    "issue create") cat > created-issue-body.md ;;\n'
        '    "issue edit") [ "$3" = 42 ] && cat > edited-issue-body.md ;;\n'
        "    *) exit 1 ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join((str(tmp_path), os.environ["PATH"])))

    plan_scope = "source-delta"
    scope_base, source_commit, changed_paths = changed_paths_for_range(repo, "HEAD^", "HEAD")
    delivery_plan, scope = select_plan(
        compile_manifest(root / ".github/sync-manifest.yml").to_plan(),
        mode=plan_scope,
        changed_paths=changed_paths,
        base_sha=scope_base,
        source_commit=source_commit,
    )
    assert scope["selected_targets"] == [source]

    artifact_script = tmp_path / "write-sync-result.sh"
    artifact_script.write_text(_maint68_step_script("Write sync result artifact"), encoding="utf-8")
    results_dir = tmp_path / "artifacts/consumer-sync-results"
    artifact_file = results_dir / f"{consumer.replace('/', '-')}.json"

    def write_result(*, create_pr_status: str = "") -> dict:
        output = (tmp_path / "github_output").read_text(encoding="utf-8")
        sync_outputs = dict(line.split("=", 1) for line in output.splitlines())
        artifact = subprocess.run(
            ["bash", "-e", str(artifact_script)],
            cwd=tmp_path,
            env={
                "PATH": os.environ["PATH"],
                "REPO": consumer,
                "PLAN_ID": delivery_plan["plan_id"],
                "PLAN_SCOPE": plan_scope,
                "SCOPE_BASE_SHA": scope_base,
                "SOURCE_COMMIT": source_commit,
                "CONSUMER_HEAD_SHA": _git(consumer_root, "rev-parse", "HEAD").strip(),
                "SYNC_OUTCOME": "success",
                "HAS_CHANGES": sync_outputs["has_changes"],
                "CHANGES_COUNT": sync_outputs["changes_count"],
                "CREATE_PR_STATUS": create_pr_status,
            },
            capture_output=True,
            text=True,
        )
        assert artifact.returncode == 0, artifact.stdout + artifact.stderr
        return json.loads(artifact_file.read_text(encoding="utf-8"))

    (tmp_path / "scripts").symlink_to(root / "scripts", target_is_directory=True)
    summary_script = tmp_path / "reconcile-upstream-issues.sh"
    summary_script.write_text(
        _maint68_step_script("Reconcile product-edit upstream issues"), encoding="utf-8"
    )

    def run_upstream_summary(summary_file: Path) -> str:
        summary = subprocess.run(
            ["bash", "-e", str(summary_script)],
            cwd=tmp_path,
            env={
                "PATH": os.environ["PATH"],
                "DRY_RUN": "false",
                "GITHUB_REPOSITORY": "stranske/Workflows",
                "GITHUB_STEP_SUMMARY": str(summary_file),
            },
            capture_output=True,
            text=True,
        )
        assert summary.returncode == 0, summary.stdout + summary.stderr
        return summary.stdout

    _run_maint68_copy(tmp_path, delivery_plan, repo=consumer, plan_scope=plan_scope)

    held_result = write_result()
    assert held_result["repo"] == consumer
    assert held_result["status"] == "product_edit_hold"
    assert held_result["product_edit_checked"] == [source]
    (held_edit,) = held_result["product_edits"]
    assert held_edit["action"] == dpe.ACTION_KEPT
    assert _git(consumer_root, "diff", "HEAD", "--", source) == ""

    held_summary = run_upstream_summary(tmp_path / "held-summary.md")
    assert "Upstream issues opened or updated: 1; closed: 0; failures: 0" in held_summary
    created_body = (tmp_path / "created-issue-body.md").read_text(encoding="utf-8")
    assert diff.rstrip() in created_body
    issue = {
        "number": 42,
        "title": dpe.ISSUE_TITLE_PREFIX + source,
        "body": created_body,
        "labels": [{"name": "priority:normal"}],
    }
    issues_file.write_text(json.dumps([issue]), encoding="utf-8")

    _run_maint68_copy(tmp_path, delivery_plan, repo=consumer, plan_scope=plan_scope)

    sync_result = write_result(create_pr_status="created_pr")
    assert sync_result["repo"] == consumer
    assert sync_result["plan_id"] == delivery_plan["plan_id"]
    assert sync_result["plan_scope"] == plan_scope
    assert sync_result["scope_base_sha"] == scope_base
    assert sync_result["source_commit"] == source_commit
    assert sync_result["consumer_head_sha"] == _git(consumer_root, "rev-parse", "HEAD").strip()
    assert sync_result["status"] == "created_pr"
    assert sync_result["product_edit_checked"] == [source]
    (edit,) = sync_result["product_edits"]
    assert edit["target"] == source
    assert edit["action"] == dpe.ACTION_REPLACED
    assert edit["upstream_issue"] == str(issue["number"])

    summary_file = tmp_path / "upstream-summary.md"
    summary_stdout = run_upstream_summary(summary_file)
    assert "Upstream issues opened or updated: 1; closed: 0; failures: 0" in summary_stdout
    edited_body = tmp_path / "edited-issue-body.md"
    persisted_body = edited_body.read_text(encoding="utf-8")
    assert diff.rstrip() in persisted_body
    assert (
        f"- `{consumer}` `{source}`: replaced (issue #{issue['number']})"
        in summary_file.read_text(encoding="utf-8")
    )

    published_file = tmp_path / "published" / source
    published_file.parent.mkdir(parents=True)
    expected_file = tmp_path / "workflows-source.py"
    expected_file.write_bytes(
        subprocess.check_output(["git", "-C", str(repo), "show", f"{source_commit}:{source}"])
    )

    def read_published_file() -> None:
        published_file.write_bytes(
            subprocess.check_output(
                ["git", "-C", str(consumer_root), "show", f"refs/heads/main:{source}"]
            )
        )

    def compare_published_file() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["diff", str(published_file), str(expected_file)], capture_output=True, text=True
        )

    def detect_published_file() -> dict:
        result = subprocess.run(
            [
                sys.executable,
                str(detector),
                "detect",
                "--workflows",
                str(repo),
                "--source",
                source,
                "--target",
                str(published_file),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        return json.loads(result.stdout)

    # A sync PR commit leaves the default branch edited until the replacement lands.
    _git(consumer_root, "switch", "--detach")
    _git(consumer_root, "add", "--", source)
    _git(consumer_root, "commit", "-qm", "sync replacement")
    sync_head = _git(consumer_root, "rev-parse", "HEAD").strip()
    read_published_file()
    assert compare_published_file().returncode == 1
    assert detect_published_file()["status"] == dpe.EDITED

    _git(consumer_root, "switch", "main")
    _git(consumer_root, "merge", "--ff-only", sync_head)
    read_published_file()
    comparison = compare_published_file()
    assert comparison.returncode == 0, comparison.stdout + comparison.stderr
    detection = detect_published_file()
    assert detection["status"] == dpe.NOT_EDITED
    assert detection["base_blob"] == _git(repo, "rev-parse", f"{source_commit}:{source}").strip()

    # The detector ignores whitespace, so its result alone cannot prove byte equality.
    published_file.write_bytes(published_file.read_bytes() + b"\n")
    assert detect_published_file()["status"] == dpe.NOT_EDITED
    assert compare_published_file().returncode == 1

    persisted_issue = {**issue, "body": persisted_body}
    issues_file.write_text(json.dumps([persisted_issue]), encoding="utf-8")
    edited_body.unlink()

    _run_maint68_copy(tmp_path, delivery_plan, repo=consumer, plan_scope=plan_scope)

    replay_result = write_result()
    assert replay_result["repo"] == consumer
    assert replay_result["source_commit"] == source_commit
    assert replay_result["consumer_head_sha"] == _git(consumer_root, "rev-parse", "HEAD").strip()
    assert replay_result["status"] == "no_changes"
    assert replay_result["product_edit_checked"] == [source]
    assert replay_result["product_edits"] == []
    replay_summary = tmp_path / "replay-summary.md"
    run_upstream_summary(replay_summary)
    assert not edited_body.exists()
    assert (
        "Upstream issues opened or updated: 0; closed: 0; failures: 0"
        in replay_summary.read_text(encoding="utf-8")
    )


def test_inv_man_intake_validator_replacement_converges(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    source = "scripts/validate_run_contract.py"
    consumer = "stranske/Inv-Man-Intake"
    schema = Path("docs/contracts/schemas/identity-map-v1.schema.json")
    # Reduce the issue #6915 diff to the changed manager branch.
    original = """\
def check_manager(document, entry, expected, key, report, entry_prefix):
    if expected is None and not key.startswith("unresolved_"):
        report.fail(
            "manager without CIK or CRD requires an unresolved canonical_id",
            f"{entry_prefix}canonical_id",
        )
"""
    product = """\
def check_manager(document, entry, expected, key, report, entry_prefix):
    if expected is None and not key.startswith("unresolved_"):
        publisher = document.get("publisher")
        confidence = entry.get("confidence")
        intake_name_anchored = (
            publisher == "stranske/Inv-Man-Intake"
            and isinstance(confidence, (int, float))
            and float(confidence) < 1.0
        )
        if not intake_name_anchored:
            report.fail(
                "manager without CIK or CRD requires an unresolved canonical_id",
                f"{entry_prefix}canonical_id",
            )
"""
    repo = _workflows_repo(
        tmp_path, source, versions=(original, (root / source).read_text(encoding="utf-8"))
    )
    consumer_root = tmp_path / "consumer"
    target = consumer_root / source
    target.parent.mkdir(parents=True)
    target.write_text(product, encoding="utf-8")
    issue = {
        "number": 6915,
        "body": dpe.render_issue_body(
            source,
            [
                {
                    "repo": consumer,
                    "target": source,
                    "action": dpe.ACTION_MERGED,
                    "upstream_diff": dpe.upstream_diff(original, product, source),
                }
            ],
        ),
    }
    lookup = dpe.UpstreamIssueLookup(entries=[issue])

    outcome = dpe.reconcile(
        repo, source, repo / source, target, consumer_repo=consumer, upstream_issue_lookup=lookup
    )
    assert outcome.action == dpe.ACTION_REPLACED, outcome
    assert outcome.extra["upstream_issue"] == "6915"

    schema_path = consumer_root / schema
    schema_path.parent.mkdir(parents=True)
    schema_path.write_bytes((root / schema).read_bytes())
    payload = consumer_root / "identity_map.json"
    entry = {
        "canonical_id": "manager:summit_arc_advisors",
        "aliases": ["Summit Arc Advisors"],
        "native_keys": {},
        "confidence": 0.9,
    }
    identity_map = {
        "schema_version": "identity-map/v1",
        "entity_type": "manager",
        "publisher": consumer,
        "published_at": "2026-12-31T12:00:00Z",
        "entries": [entry],
    }
    report_path = consumer_root / "report.json"
    command = [
        sys.executable,
        "-I",
        str(target),
        "--identity-map",
        str(payload),
        "--report-json",
        str(report_path),
    ]
    payload.write_text(json.dumps(identity_map), encoding="utf-8")
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr

    # Keep the valid fallback in the same snapshot and report every ineligible entry.
    identity_map["entries"].extend(
        [
            {**entry, "canonical_id": "manager:cik_0001067983"},
            {**entry, "canonical_id": "manager:crd_105958"},
            {**entry, "canonical_id": "manager:cedar_ridge_advisors", "confidence": 1.0},
        ]
    )
    payload.write_text(json.dumps(identity_map), encoding="utf-8")
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 1, result.stderr
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["conformant"] is False
    assert report["violations"] == [
        {
            "path": f"{payload}:/entries/{index}/canonical_id",
            "message": "manager without CIK or CRD requires an unresolved canonical_id",
        }
        for index in (1, 2, 3)
    ]

    replay = dpe.reconcile(repo, source, repo / source, target, dry_run=True)
    assert replay.detection == dpe.NOT_EDITED
    assert replay.action == dpe.ACTION_COPIED


@pytest.mark.parametrize(
    ("scenario", "exit_code", "message"),
    [
        ("match", 0, "detect(): not_edited"),
        ("newer-main-copy", 0, "detect(): not_edited"),
        ("remote-only-source", 0, "detect(): not_edited"),
        ("source-download-failed", 1, "Verification failed"),
        ("auto-match", 0, "detect(): not_edited"),
        ("auto-no-commit", 1, "No commit found for tools/resolve_mypy_pin.py"),
        ("auto-no-pr", 1, "Could not identify a single merged PR"),
        ("auto-ambiguous-pr", 1, "Could not identify a single merged PR"),
        ("unmerged-sync", 1, "must be a Maint 68 sync PR merged into main"),
        ("unrelated-pr", 1, "must be a Maint 68 sync PR merged into main"),
        ("sync-before-issue", 1, "must have merged after stranske/Workflows#6878 opened"),
        ("missing-sync-path", 1, "did not change tools/resolve_mypy_pin.py"),
        ("missing-sync-marker", 1, "has no valid Maint 68 run metadata"),
        ("invalid-sync-source", 1, "has no valid Maint 68 run metadata"),
        ("wrong-sync-run", 1, "references a run from another workflow"),
        ("wrong-merge-copy", 1, "did not install the Workflows copy"),
        ("merge-matches-only-current-main", 1, "did not install the Workflows copy"),
        ("missing-main", 1, "Could not resolve stranske/trip-planner main"),
        ("sync-outside-main", 1, "main does not contain sync PR #123"),
        ("extra-newline", 1, "diff exit status: 1"),
        ("stale-source", 1, "Workflows origin/main is stale"),
        ("source-changed", 1, "stranske/Workflows main changed"),
        ("consumer-changed", 1, "stranske/trip-planner main changed"),
        ("download-failed", 1, "Verification failed"),
        ("shallow-checkout", 1, "detect(): unknown (shallow checkout)"),
    ],
)
def test_verify_trip_planner_mypy_pin(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    scenario: str,
    exit_code: int,
    message: str,
) -> None:
    source = verify_mypy_pin.SOURCE
    published = b'output_version = mypy_version or (matrix_version or "3.14")\n'
    earlier = b"# earlier pin\n"
    repo = _workflows_repo(tmp_path, source, versions=(earlier.decode(), published.decode()))
    source_ref = (
        "HEAD^" if scenario in {"newer-main-copy", "merge-matches-only-current-main"} else "HEAD"
    )
    source_commit = (
        "ac" * 20
        if scenario == "remote-only-source"
        else _git(repo, "rev-parse", source_ref).strip()
    )
    if scenario == "shallow-checkout":
        _git(tmp_path, "clone", "--depth", "1", repo.as_uri(), "shallow")
        repo = tmp_path / "shallow"
    else:
        _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    source_blob = _git(repo, "rev-parse", f"origin/main:{source}").strip().encode()
    pr_path = "repos/stranske/trip-planner/pulls/123"
    issue_path = "repos/stranske/Workflows/issues/6878"
    consumer_path = f"repos/stranske/trip-planner/contents/{source}"
    source_main_path = f"repos/stranske/Workflows/contents/{source}?ref=main"
    sync_source_path = f"repos/stranske/Workflows/contents/{source}?ref={source_commit}"
    consumer_main_path = f"{consumer_path}?ref=main"
    merge_sha = "ab" * 20
    main_sha = "cd" * 20
    file_commit = "fe" * 20
    branches_path = "repos/stranske/trip-planner/branches/main"
    commits_path = "repos/stranske/trip-planner/commits"
    associated_prs_path = f"{commits_path}/{file_commit}/pulls"
    comparison_path = f"repos/stranske/trip-planner/compare/{merge_sha}...{main_sha}?per_page=1"
    run_path = "repos/stranske/Workflows/actions/runs/456/attempts/2"
    metadata = {
        "schema": "workflows-consumer-sync-pr/v1",
        "source_repository": "stranske/Workflows",
        "source_commit": "main" if scenario == "invalid-sync-source" else source_commit,
        "consumer_repo": "stranske/trip-planner",
        "sync_branch": "sync/workflows-delivery",
        "run_id": "456",
        "run_attempt": "2",
    }
    sync_body = f"<!-- workflows-consumer-sync:v1 {json.dumps(metadata)} -->"
    requested_paths: list[str] = []

    def github_api(path: str, *args: str) -> bytes:
        requested_paths.append(path)
        if path == commits_path:
            assert args == (
                "--method",
                "GET",
                "-f",
                f"sha={main_sha}",
                "-f",
                f"path={source}",
                "-f",
                "per_page=1",
                "--jq",
                ".[0].sha // empty",
            )
            return b"" if scenario == "auto-no-commit" else file_commit.encode()
        if path == associated_prs_path:
            assert args == ("--paginate", "--jq", ".[] | select(.merged_at != null) | .number")
            if scenario == "auto-no-pr":
                return b""
            return b"123\n124\n" if scenario == "auto-ambiguous-pr" else b"123\n"
        if path == pr_path:
            return json.dumps(
                {
                    "merged": scenario != "unmerged-sync",
                    "merged_at": "2027-01-01T06:00:00Z",
                    "body": None if scenario == "missing-sync-marker" else sync_body,
                    "base": {"ref": "main"},
                    "head": {
                        "ref": (
                            "other-branch"
                            if scenario == "unrelated-pr"
                            else "sync/workflows-delivery"
                        ),
                        "repo": {"full_name": "stranske/trip-planner"},
                    },
                    "merge_commit_sha": merge_sha,
                }
            ).encode()
        if path == issue_path:
            assert args == ("--jq", ".created_at")
            return (
                b"2027-01-01T07:00:00Z\n"
                if scenario == "sync-before-issue"
                else b"2027-01-01T05:00:00Z\n"
            )
        if path == f"{pr_path}/files":
            assert args == ("--paginate", "--jq", ".[].filename")
            return b"README.md\n" if scenario == "missing-sync-path" else source.encode() + b"\n"
        if path == run_path:
            assert args == ("--jq", ".path")
            if scenario == "wrong-sync-run":
                return b".github/workflows/maint-71-merge-sync-prs.yml\n"
            return b".github/workflows/maint-68-sync-consumer-repos.yml@refs/heads/main\n"
        if path == source_main_path:
            assert args == ("--jq", ".sha")
            if scenario == "stale-source" or (
                scenario == "source-changed" and requested_paths.count(path) == 2
            ):
                return b"0" * len(source_blob)
            return source_blob
        if path == consumer_main_path:
            assert args == ("--jq", ".sha")
            return b"0" * len(source_blob) if scenario == "consumer-changed" else source_blob
        if path == branches_path:
            assert args == ("--jq", ".commit.sha")
            return b"\n" if scenario == "missing-main" else f"{main_sha}\n".encode()
        if path == comparison_path:
            assert args == ("--jq", ".merge_base_commit.sha")
            return b"ef" * 20 if scenario == "sync-outside-main" else f"{merge_sha}\n".encode()
        assert args == ("-H", "Accept: application/vnd.github.raw")
        if path == sync_source_path:
            if scenario == "source-download-failed":
                raise subprocess.CalledProcessError(1, ["gh", "api"])
            return earlier if source_ref == "HEAD^" else published
        if path == f"{consumer_path}?ref={merge_sha}":
            return earlier if scenario in {"wrong-merge-copy", "newer-main-copy"} else published
        assert path == f"{consumer_path}?ref={main_sha}"
        if scenario == "download-failed":
            raise subprocess.CalledProcessError(1, ["gh", "api"])
        return published + b"\n" if scenario == "extra-newline" else published

    monkeypatch.setattr(verify_mypy_pin, "_github_api", github_api)

    args = ["--workflows", str(repo)]
    if not scenario.startswith("auto-"):
        args.extend(["--sync-pr", "123"])
    assert verify_mypy_pin.main(args) == exit_code
    output = capsys.readouterr()
    assert message in output.out + output.err
    assert requested_paths[0] == branches_path
    if scenario == "auto-no-commit":
        assert requested_paths == [branches_path, commits_path]
    elif scenario in {"auto-no-pr", "auto-ambiguous-pr"}:
        assert requested_paths == [branches_path, commits_path, associated_prs_path]
    elif scenario == "auto-match":
        assert requested_paths[:4] == [branches_path, commits_path, associated_prs_path, pr_path]
    elif scenario != "missing-main":
        assert requested_paths[1] == pr_path
    if scenario == "sync-before-issue":
        assert requested_paths == [branches_path, pr_path, issue_path]
    elif scenario in {"missing-sync-marker", "invalid-sync-source"}:
        assert requested_paths[-1] == f"{pr_path}/files"
    elif scenario == "wrong-sync-run":
        assert requested_paths[-1] == run_path
    elif scenario == "source-download-failed":
        assert requested_paths[-1] == sync_source_path
    if scenario in {
        "match",
        "newer-main-copy",
        "remote-only-source",
        "auto-match",
        "source-changed",
        "consumer-changed",
    }:
        assert sync_source_path in requested_paths
        assert requested_paths[requested_paths.index(comparison_path) + 1] == (
            f"{consumer_path}?ref={main_sha}"
        )
        rechecks = [source_main_path]
        if scenario != "source-changed":
            rechecks.append(consumer_main_path)
        assert requested_paths[-len(rechecks) :] == rechecks
        assert "https://github.com/stranske/Workflows/actions/runs/456/attempts/2" in output.out
        assert f"Checking stranske/trip-planner main at {main_sha}" in output.out
    elif scenario in {"extra-newline", "download-failed", "shallow-checkout"}:
        assert requested_paths[-2:] == [comparison_path, f"{consumer_path}?ref={main_sha}"]
        assert f"Checking stranske/trip-planner main at {main_sha}" in output.out
    else:
        assert f"{consumer_path}?ref={main_sha}" not in requested_paths
    assert ("diff exit status: 0" in output.out) == (
        scenario
        in {
            "match",
            "newer-main-copy",
            "remote-only-source",
            "auto-match",
            "shallow-checkout",
            "source-changed",
            "consumer-changed",
        }
    )
    assert ("detect():" in output.out) == (
        scenario
        in {"match", "newer-main-copy", "remote-only-source", "auto-match", "shallow-checkout"}
    )


def test_python_except_bracket_style_difference_is_copied(tmp_path: Path) -> None:
    source = "scripts/pef/handler.py"
    repo = _workflows_repo(tmp_path, source)
    base = (
        "def run():\n"
        "    try:\n"
        "        return 1\n"
        "    except ValueError:\n"
        "        return 0\n"
    )
    styled = (
        "def run():\n"
        "    try:\n"
        "        return 1\n"
        "    except (ValueError):\n"
        "        return 0\n"
    )
    newer = base.replace("return 1", "return 2") + "\n# shipped\n"
    (repo / source).write_text(base + "\n# shipped\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "v3")
    (repo / source).write_text(newer, encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "v4")

    target = tmp_path / "consumer" / source
    target.parent.mkdir(parents=True, exist_ok=True)

    # Same AST as v3, but consumer added its own comment: must be EDITED and retained.
    product_only_comment = styled + "\n# consumer-only\n"
    target.write_text(product_only_comment, encoding="utf-8")
    assert dpe.detect(repo, source, target).status == dpe.EDITED
    comment_outcome = dpe.reconcile(repo, source, repo / source, target)
    assert comment_outcome.action != dpe.ACTION_COPIED
    assert "# consumer-only" in target.read_text(encoding="utf-8")

    # Same AST and same comments as v3 (differs only in except brackets): copied to v4.
    target.write_text(styled + "\n# shipped\n", encoding="utf-8")
    assert dpe.detect(repo, source, target).status == dpe.NOT_EDITED
    outcome = dpe.reconcile(repo, source, repo / source, target)
    assert outcome.action == dpe.ACTION_COPIED
    assert target.read_text(encoding="utf-8") == newer


def _program_conflict_repo(tmp_path: Path, source: str) -> tuple[Path, str, str]:
    """Return (workflows repo, product text, current workflows text) with a merge conflict."""
    repo = tmp_path / "workflows"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "test")
    path = repo / source
    path.parent.mkdir(parents=True, exist_ok=True)
    v1 = "const value = 'base';\nconst tail = 'same';\n"
    product_text = v1.replace("value = 'base'", "value = 'product'")
    workflows_text = v1.replace("value = 'base'", "value = 'workflows'")
    workflows_text += "// " + ("wf-" * 200) + "\n"
    path.write_text(v1, encoding="utf-8")
    _git(repo, "add", source)
    _git(repo, "commit", "-q", "-m", "v1")
    path.write_text(workflows_text, encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "v2")
    return repo, product_text, workflows_text


def test_program_conflict_with_recorded_issue_is_replaced(tmp_path: Path) -> None:
    source = ".github/scripts/x.js"
    repo, product_text, _workflows_text = _program_conflict_repo(tmp_path, source)

    target = tmp_path / "consumer" / source
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(product_text, encoding="utf-8")

    detection = dpe.detect(repo, source, target)
    assert detection.status == dpe.EDITED
    diff = dpe.upstream_diff(detection.base_text or "", product_text, source)
    issue = _issue_for_conflict(source, "stranske/Example", diff)
    lookup = dpe.UpstreamIssueLookup(entries=[issue])

    outcome = dpe.reconcile(
        repo,
        source,
        repo / source,
        target,
        consumer_repo="stranske/Example",
        upstream_issue_lookup=lookup,
    )
    assert outcome.action == dpe.ACTION_REPLACED
    assert target.read_text(encoding="utf-8") == (repo / source).read_text(encoding="utf-8")
    assert outcome.extra["upstream_issue"] == "42"


def test_program_conflict_with_other_consumer_issue_is_kept(tmp_path: Path) -> None:
    source = ".github/scripts/x.js"
    repo, product_text, _workflows_text = _program_conflict_repo(tmp_path, source)
    target = tmp_path / "consumer" / source
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(product_text, encoding="utf-8")

    detection = dpe.detect(repo, source, target)
    diff = dpe.upstream_diff(detection.base_text or "", product_text, source)
    issue = _issue_for_conflict(source, "stranske/Other", diff)
    lookup = dpe.UpstreamIssueLookup(entries=[issue])
    outcome = dpe.reconcile(
        repo,
        source,
        repo / source,
        target,
        consumer_repo="stranske/Example",
        upstream_issue_lookup=lookup,
    )
    assert outcome.action == dpe.ACTION_KEPT
    assert target.read_text(encoding="utf-8") == product_text


def test_program_conflict_with_diff_mismatch_issue_is_kept(tmp_path: Path) -> None:
    source = ".github/scripts/x.js"
    repo, product_text, _workflows_text = _program_conflict_repo(tmp_path, source)
    target = tmp_path / "consumer" / source
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(product_text, encoding="utf-8")

    issue = _issue_for_conflict(source, "stranske/Example", "--- unrelated diff\n")
    lookup = dpe.UpstreamIssueLookup(entries=[issue])
    outcome = dpe.reconcile(
        repo,
        source,
        repo / source,
        target,
        consumer_repo="stranske/Example",
        upstream_issue_lookup=lookup,
    )
    assert outcome.action == dpe.ACTION_KEPT
    assert target.read_text(encoding="utf-8") == product_text


def test_program_conflict_with_refused_issue_lookup_is_kept(tmp_path: Path) -> None:
    source = ".github/scripts/x.js"
    repo, product_text, _workflows_text = _program_conflict_repo(tmp_path, source)
    target = tmp_path / "consumer" / source
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(product_text, encoding="utf-8")

    lookup = dpe.UpstreamIssueLookup(refused=True)
    outcome = dpe.reconcile(
        repo,
        source,
        repo / source,
        target,
        consumer_repo="stranske/Example",
        upstream_issue_lookup=lookup,
    )
    assert outcome.action == dpe.ACTION_KEPT
    assert target.read_text(encoding="utf-8") == product_text
    assert "refused" in outcome.reason


def test_markdown_conflict_is_kept(tmp_path: Path) -> None:
    source = "docs/x.md"
    repo = _workflows_repo(tmp_path, source)
    product_text = V1.replace(
        "Artifacts ship in the manifest.\n",
        "Artifacts ship in the product bundle.\n",
    )
    target = tmp_path / "consumer" / source
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(product_text, encoding="utf-8")
    detection = dpe.detect(repo, source, target)
    diff = dpe.upstream_diff(detection.base_text or "", product_text, source)
    issue = _issue_for_conflict(source, "stranske/Example", diff)
    lookup = dpe.UpstreamIssueLookup(entries=[issue])
    outcome = dpe.reconcile(
        repo,
        source,
        repo / source,
        target,
        consumer_repo="stranske/Example",
        upstream_issue_lookup=lookup,
    )
    assert outcome.action == dpe.ACTION_KEPT
    assert target.read_text(encoding="utf-8") == product_text


def test_upstream_issue_with_replaced_file_is_not_closed() -> None:
    edit = {
        "source": SOURCE,
        "target": SOURCE,
        "action": dpe.ACTION_REPLACED,
        "last_product_commit": "abc123",
        "upstream_diff": "",
    }
    held = [{"repo": "stranske/A", "product_edits": [edit], "product_edit_checked": [SOURCE]}]
    issue = _issue_for_conflict(SOURCE, "stranske/A", "+ line\n", number=5)
    plan = dpe.plan_upstream_issues(held, [issue])
    assert plan["close"] == []
    assert plan["upsert"] and plan["upsert"][0]["number"] == 5


def test_upstream_issue_stays_open_after_replacement_sync_clears_consumer_edit() -> None:
    body = dpe.render_issue_body(
        SOURCE,
        [
            {
                "repo": "stranske/A",
                "target": SOURCE,
                "action": dpe.ACTION_REPLACED,
                "last_product_commit": "abc",
                "upstream_diff": "+ a line\n",
            }
        ],
    )
    issue = {"number": 9, "title": dpe.ISSUE_TITLE_PREFIX + SOURCE, "body": body}
    cleared = [
        {
            "repo": "stranske/A",
            "product_edits": [],
            "product_edit_checked": [SOURCE],
        }
    ]
    plan = dpe.plan_upstream_issues(cleared, [issue])
    assert plan["close"] == []
    assert plan["upsert"] == []

    # With a second consumer whose kept edit later clears, the replaced entry and
    # diff must survive in the updated issue body and prevent closure on later runs.
    multi_body = dpe.render_issue_body(
        SOURCE,
        [
            {
                "repo": "stranske/A",
                "target": SOURCE,
                "action": dpe.ACTION_REPLACED,
                "last_product_commit": "abc",
                "upstream_diff": "+ a line\n",
            },
            {
                "repo": "stranske/B",
                "target": SOURCE,
                "action": dpe.ACTION_KEPT,
                "last_product_commit": "def",
                "upstream_diff": "+ b line\n",
            },
        ],
    )
    multi_issue = {"number": 10, "title": dpe.ISSUE_TITLE_PREFIX + SOURCE, "body": multi_body}
    both_cleared = [
        {"repo": "stranske/A", "product_edits": [], "product_edit_checked": [SOURCE]},
        {"repo": "stranske/B", "product_edits": [], "product_edit_checked": [SOURCE]},
    ]
    next_plan = dpe.plan_upstream_issues(both_cleared, [multi_issue])
    assert next_plan["close"] == []
    assert len(next_plan["upsert"]) == 1
    updated_body = next_plan["upsert"][0]["body"]
    assert "+ a line" in updated_body
    assert "+ b line" not in updated_body
    meta = dpe._issue_meta({"body": updated_body})
    assert meta is not None
    assert meta["products"] == ["stranske/A"]
    assert meta["entries"][0]["action"] == dpe.ACTION_REPLACED

    # A third sync against the updated issue body still does not close or drop it.
    third_plan = dpe.plan_upstream_issues(cleared, [{**multi_issue, "body": updated_body}])
    assert third_plan["close"] == []
    assert third_plan["upsert"] == []


def test_template_owned_workflow_is_program_sync_path(tmp_path: Path) -> None:
    assert dpe.is_program_sync_path("templates/consumer-repo/.github/workflows/autofix.yml")
    assert dpe.is_program_sync_path(
        "templates/consumer-repo/.github/scripts/keepalive_orchestrator_gate_runner.js"
    )
    assert not dpe.is_program_sync_path("templates/consumer-repo/config/source_of_truth_docs.yml")

    source = "templates/consumer-repo/.github/workflows/autofix.yml"
    repo, product_text, _workflows_text = _program_conflict_repo(tmp_path, source)
    target = tmp_path / "consumer/.github/workflows/autofix.yml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(product_text, encoding="utf-8")

    detection = dpe.detect(repo, source, target)
    diff = dpe.upstream_diff(detection.base_text or "", product_text, source)
    issue = _issue_for_conflict(source, "stranske/Example", diff, number=77)
    outcome = dpe.reconcile(
        repo,
        source,
        repo / source,
        target,
        consumer_repo="stranske/Example",
        upstream_issue_lookup=dpe.UpstreamIssueLookup(entries=[issue]),
    )
    assert outcome.action == dpe.ACTION_REPLACED
    assert outcome.extra["upstream_issue"] == "77"


def test_program_local_dependencies_resolve_extensionless_and_static_imports(
    tmp_path: Path,
) -> None:
    consumer = tmp_path / "consumer"
    root = consumer / ".github/scripts"
    root.mkdir(parents=True)
    (root / "issue_scope_parser.js").write_text("exports.x = 1;\n", encoding="utf-8")
    loop = root / "keepalive_loop.js"
    loop.write_text(
        "const p = require('./issue_scope_parser');\n"
        "import { run } from '../scripts/jobs/run.js';\n"
        "import { note } from './issue_scope_parser.js'; // sidecar\n",
        encoding="utf-8",
    )
    (consumer / ".github/scripts/jobs").mkdir(parents=True)
    (consumer / ".github/scripts/jobs/run.js").write_text("// run\n", encoding="utf-8")

    deps = dpe.program_local_dependencies(
        ".github/scripts/keepalive_loop.js", loop.read_text(encoding="utf-8"), consumer
    )
    assert ".github/scripts/issue_scope_parser.js" in deps
    assert ".github/scripts/jobs/run.js" in deps
    assert deps.count(".github/scripts/issue_scope_parser.js") == 1


def test_program_local_dependencies_python_relative_imports(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    pkg = consumer / "scripts/pkg"
    helpers = pkg / "helpers"
    helpers.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (helpers / "__init__.py").write_text("", encoding="utf-8")
    (helpers / "parser.py").write_text("def parse():\n    return 1\n", encoding="utf-8")
    body = "from . import (\n" "    helpers,\n" ")\n" "from .helpers import parser\n"
    run = pkg / "run.py"
    run.write_text(body, encoding="utf-8")

    deps = dpe.program_local_dependencies(
        "scripts/pkg/run.py", run.read_text(encoding="utf-8"), consumer
    )
    assert "scripts/pkg/helpers/__init__.py" in deps
    assert "scripts/pkg/helpers/parser.py" in deps


def test_bare_relative_import_keeps_package_initializer(tmp_path: Path) -> None:
    package = tmp_path / "scripts/pkg"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("SETTINGS = {}\n", encoding="utf-8")

    deps = dpe.program_local_dependencies(
        "scripts/pkg/run.py", "from . import SETTINGS\n", tmp_path
    )
    assert deps == ["scripts/pkg/__init__.py"]


def test_extensionless_require_resolves_directory_index(tmp_path: Path) -> None:
    helpers = tmp_path / "scripts/helpers"
    helpers.mkdir(parents=True)
    (helpers / "index.js").write_text("module.exports = {};\n", encoding="utf-8")

    deps = dpe.program_local_dependencies("scripts/run.js", "require('./helpers');\n", tmp_path)
    assert deps == ["scripts/helpers/index.js"]


@pytest.mark.parametrize(
    ("suffix", "adapter_text"),
    [(".mjs", "import parser from './parser.js';\n"), (".cjs", "require('./parser.js');\n")],
)
def test_co_keep_traverses_js_module_suffixes(
    tmp_path: Path, suffix: str, adapter_text: str
) -> None:
    source = ".github/scripts/run.js"
    workflows, product_text, _ = _program_conflict_repo(tmp_path, source)
    consumer = tmp_path / "consumer"
    target = consumer / source
    target.parent.mkdir(parents=True)
    adapter = target.with_name(f"adapter{suffix}")
    parser = target.with_name("parser.js")
    target.write_text(product_text + f"import('./{adapter.name}');\n", encoding="utf-8")
    adapter.write_text(adapter_text, encoding="utf-8")
    parser.write_text("module.exports = {};\n", encoding="utf-8")

    deps = dpe.discover_co_keep_dependencies(workflows, consumer, [(workflows / source, target)])
    assert deps == {
        adapter.relative_to(consumer).as_posix(),
        parser.relative_to(consumer).as_posix(),
    }


def test_discover_pre_acknowledge_write_refusal_holds_dependencies_before_copy(
    tmp_path: Path,
) -> None:
    dep_src = ".github/scripts/dep.js"
    main_src = ".github/scripts/z.js"
    repo = tmp_path / "workflows"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "test")

    dep_base = "module.exports = { version: 'base' };\n"
    main_base = (
        "const dep = require('./dep.js');\n"
        "const value = 'base';\n"
        "module.exports = { value, dep };\n"
    )
    (repo / dep_src).parent.mkdir(parents=True, exist_ok=True)
    (repo / dep_src).write_text(dep_base, encoding="utf-8")
    (repo / main_src).write_text(main_base, encoding="utf-8")
    _git(repo, "add", dep_src, main_src)
    _git(repo, "commit", "-q", "-m", "base")

    (repo / dep_src).write_text("module.exports = { version: 'workflows' };\n", encoding="utf-8")
    main_wf = main_base.replace("value = 'base'", "value = 'workflows'")
    main_wf += "// " + ("wf-" * 200) + "\n"
    (repo / main_src).write_text(main_wf, encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "upstream")

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    product_main = main_base.replace("value = 'base'", "value = 'product'")
    product_dep = "module.exports = { version: 'product' };\n"
    (consumer / main_src).parent.mkdir(parents=True, exist_ok=True)
    (consumer / main_src).write_text(product_main, encoding="utf-8")
    (consumer / dep_src).write_text(product_dep, encoding="utf-8")

    detection = dpe.detect(repo, main_src, consumer / main_src)
    diff = dpe.upstream_diff(detection.base_text or "", product_main, main_src)
    issue = _issue_for_conflict(main_src, "stranske/Example", diff)
    lookup = dpe.UpstreamIssueLookup(entries=[issue], write_refused=True)
    pairs = [(repo / dep_src, consumer / dep_src), (repo / main_src, consumer / main_src)]

    without_pre_ack = dpe.discover_co_keep_dependencies(
        repo, consumer, pairs, consumer_repo="stranske/Example", upstream_issue_lookup=lookup
    )
    assert dep_src not in without_pre_ack

    with_pre_ack = dpe.discover_co_keep_dependencies(
        repo,
        consumer,
        pairs,
        consumer_repo="stranske/Example",
        upstream_issue_lookup=lookup,
        pre_acknowledge=True,
    )
    assert dep_src in with_pre_ack


def test_acknowledge_replacement_caches_outcome_between_discover_and_reconcile(
    tmp_path: Path,
) -> None:
    source = ".github/scripts/x.js"
    repo, product_text, _workflows_text = _program_conflict_repo(tmp_path, source)
    target = tmp_path / "consumer" / source
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(product_text, encoding="utf-8")
    detection = dpe.detect(repo, source, target)
    diff = dpe.upstream_diff(detection.base_text or "", product_text, source)
    issue = _issue_for_conflict(source, "stranske/Example", diff)
    calls: list[str] = []

    def ack_writer(_issue: dict, body: str) -> None:
        calls.append(body)

    lookup = dpe.UpstreamIssueLookup(entries=[issue], ack_writer=ack_writer)
    deps = dpe.discover_co_keep_dependencies(
        repo,
        tmp_path / "consumer",
        [(repo / source, target)],
        consumer_repo="stranske/Example",
        upstream_issue_lookup=lookup,
        pre_acknowledge=True,
    )
    assert deps == set()
    assert len(calls) == 1

    outcome = dpe.reconcile(
        repo,
        source,
        repo / source,
        target,
        consumer_repo="stranske/Example",
        upstream_issue_lookup=lookup,
    )
    assert outcome.action == dpe.ACTION_REPLACED
    assert len(calls) == 1


def test_ensure_priority_label_skips_existing_priority(tmp_path: Path, monkeypatch) -> None:
    calls: list[tuple[str, ...]] = []

    def fake_gh(*args: str, input_text: str | None = None) -> str:
        calls.append(args)
        return ""

    monkeypatch.setattr(dpe, "_gh", fake_gh)
    issue = {"labels": [{"name": "priority:high"}]}
    dpe._ensure_priority_label("stranske/Workflows", 1, issue)
    assert calls == []


def test_upstream_issue_create_uses_priority_normal_and_refusal_exits_nonzero(
    tmp_path: Path, monkeypatch
) -> None:
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    edit = {"source": SOURCE, "target": SOURCE, "action": dpe.ACTION_KEPT}
    (results_dir / "a.json").write_text(
        json.dumps({"repo": "stranske/A", "product_edits": [edit]}), encoding="utf-8"
    )
    calls: list[tuple[str, ...]] = []

    def fake_gh(*args: str, input_text: str | None = None) -> str:
        calls.append(args)
        if args[:2] == ("issue", "list"):
            return "[]"
        raise subprocess.CalledProcessError(1, "gh", stderr="rate limit")

    monkeypatch.setattr(dpe, "_gh", fake_gh)
    assert dpe.run_upstream_issues(results_dir, "stranske/Workflows", False, "") == 1
    assert ("issue", "create") in [call[:2] for call in calls]

    def fake_gh_ok(*args: str, input_text: str | None = None) -> str:
        calls.append(args)
        return "[]" if args[:2] == ("issue", "list") else ""

    calls.clear()
    monkeypatch.setattr(dpe, "_gh", fake_gh_ok)
    assert dpe.run_upstream_issues(results_dir, "stranske/Workflows", False, "") == 0
    create = next(call for call in calls if call[:2] == ("issue", "create"))
    assert "priority:normal" in create


def test_maint_68_kept_program_file_keeps_local_parser(tmp_path: Path) -> None:
    loop_src = ".github/scripts/keepalive_loop.js"
    parser_src = ".github/scripts/issue_scope_parser.js"
    repo = tmp_path / "workflows"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "test")

    base_loop = (
        "const { stripCollapsibleDetails } = require('./issue_scope_parser');\n"
        "module.exports = { run() { return stripCollapsibleDetails('wf'); } };\n"
    )
    base_parser = (
        "exports.stripCollapsibleDetails = (text) => text;\n"
        "exports.unchanged = () => 1;\n"
        "exports.trailer = 'v1';\n"
    )
    (repo / loop_src).parent.mkdir(parents=True, exist_ok=True)
    (repo / loop_src).write_text(base_loop, encoding="utf-8")
    (repo / parser_src).write_text(base_parser, encoding="utf-8")
    _git(repo, "add", loop_src, parser_src)
    _git(repo, "commit", "-q", "-m", "base")
    (repo / loop_src).write_text(
        base_loop.replace("return stripCollapsibleDetails('wf')", "return 'wf-upstream';")
        + "// "
        + ("wf-" * 200)
        + "\n",
        encoding="utf-8",
    )
    (repo / parser_src).write_text(
        base_parser.replace("exports.trailer = 'v1';", "exports.trailer = 'v2';"),
        encoding="utf-8",
    )
    _git(repo, "commit", "-q", "-am", "upstream changes")

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _git(consumer, "init", "-q", "-b", "main")
    _git(consumer, "config", "user.email", "test@example.invalid")
    _git(consumer, "config", "user.name", "test")
    product_loop = base_loop.replace(
        "return stripCollapsibleDetails('wf')", "return stripCollapsibleDetails('local');"
    )
    product_parser = base_parser.replace(
        "exports.stripCollapsibleDetails = (text) => text;",
        "exports.stripCollapsibleDetails = (text) => text.toUpperCase();",
    )
    (consumer / loop_src).parent.mkdir(parents=True, exist_ok=True)
    (consumer / loop_src).write_text(product_loop, encoding="utf-8")
    (consumer / parser_src).write_text(product_parser, encoding="utf-8")
    _git(consumer, "add", loop_src, parser_src)
    _git(consumer, "commit", "-q", "-m", "consumer")

    parser_path = consumer / parser_src
    standalone = dpe.reconcile(
        repo,
        parser_src,
        repo / parser_src,
        parser_path,
        consumer_repo="stranske/Example",
    )
    assert standalone.action == dpe.ACTION_MERGED
    merged_text = parser_path.read_text(encoding="utf-8")
    assert "toUpperCase" in merged_text and "v2" in merged_text
    parser_path.write_text(product_parser, encoding="utf-8")

    _seed_maint68_workflows(repo)
    manifest = {
        "version": 1,
        "scripts": [
            {"source": parser_src, "description": "parser"},
            {"source": loop_src, "description": "loop"},
        ],
    }
    manifest_path = repo / ".github/sync-manifest.yml"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    _git(repo, "add", ".github/sync-manifest.yml")
    _git(repo, "commit", "-q", "-m", "manifest")
    plan = compile_manifest(manifest_path).to_plan()
    before = parser_path.read_text(encoding="utf-8")
    _run_maint68_copy(tmp_path, plan)
    assert parser_path.read_text(encoding="utf-8") == before
    assert "toUpperCase" in before
    record = json.loads((tmp_path / "product_edits.json").read_text(encoding="utf-8"))
    kept = [e for e in record["product_edits"] if e["target"] == parser_src]
    assert kept and kept[0]["action"] == dpe.ACTION_KEPT
    sync_summary = (tmp_path / "sync_summary.md").read_text(encoding="utf-8")
    assert parser_src in sync_summary and "co-kept dependency" in sync_summary


def test_maint_68_co_kept_dependency_unknown_detection_stays_unchecked(tmp_path: Path) -> None:
    loop_src = ".github/scripts/keepalive_loop.js"
    parser_src = ".github/scripts/issue_scope_parser.js"
    repo = tmp_path / "workflows"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "test")

    base_loop = (
        "const { stripCollapsibleDetails } = require('./issue_scope_parser');\n"
        "module.exports = { run() { return stripCollapsibleDetails('wf'); } };\n"
    )
    (repo / loop_src).parent.mkdir(parents=True, exist_ok=True)
    (repo / loop_src).write_text(base_loop, encoding="utf-8")
    _git(repo, "add", loop_src)
    _git(repo, "commit", "-q", "-m", "base loop")
    (repo / loop_src).write_text(
        base_loop.replace("return stripCollapsibleDetails('wf')", "return 'wf-upstream';")
        + "// "
        + ("wf-" * 200)
        + "\n",
        encoding="utf-8",
    )
    _git(repo, "commit", "-q", "-am", "upstream loop")

    # Write parser into workflows working tree WITHOUT committing its history so
    # detect() returns UNKNOWN ("no Workflows history for source path").
    (repo / parser_src).write_text(
        "exports.stripCollapsibleDetails = (text) => text;\n", encoding="utf-8"
    )

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _git(consumer, "init", "-q", "-b", "main")
    _git(consumer, "config", "user.email", "test@example.invalid")
    _git(consumer, "config", "user.name", "test")
    product_loop = base_loop.replace(
        "return stripCollapsibleDetails('wf')", "return stripCollapsibleDetails('local');"
    )
    product_parser = "exports.stripCollapsibleDetails = (text) => text.toUpperCase();\n"
    (consumer / loop_src).parent.mkdir(parents=True, exist_ok=True)
    (consumer / loop_src).write_text(product_loop, encoding="utf-8")
    (consumer / parser_src).write_text(product_parser, encoding="utf-8")
    _git(consumer, "add", loop_src, parser_src)
    _git(consumer, "commit", "-q", "-m", "consumer")

    _seed_maint68_workflows(repo)
    manifest = {
        "version": 1,
        "scripts": [
            {"source": parser_src, "description": "parser"},
            {"source": loop_src, "description": "loop"},
        ],
    }
    manifest_path = repo / ".github/sync-manifest.yml"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    _git(repo, "add", ".github/sync-manifest.yml")
    _git(repo, "commit", "-q", "-m", "manifest")
    plan = compile_manifest(manifest_path).to_plan()

    _run_maint68_copy(tmp_path, plan)
    assert (consumer / parser_src).read_text(encoding="utf-8") == product_parser
    record = json.loads((tmp_path / "product_edits.json").read_text(encoding="utf-8"))
    assert parser_src not in record["product_edit_checked"]
    assert any(item["source"] == parser_src for item in record["product_edit_unknown"])

    existing_issue = _issue_for_conflict(
        parser_src, "stranske/Example", "+ toUpperCase\n", number=8
    )
    issue_plan = dpe.plan_upstream_issues(
        [{"repo": "stranske/Example", **record}], [existing_issue]
    )
    assert issue_plan["close"] == []


def test_run_upstream_issues_backfills_priority_and_prints_zero_counts(
    tmp_path: Path, monkeypatch
) -> None:
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    edit = {
        "source": SOURCE,
        "target": SOURCE,
        "action": dpe.ACTION_KEPT,
        "upstream_diff": "+ edit\n",
    }
    (results_dir / "a.json").write_text(
        json.dumps(
            {"repo": "stranske/A", "product_edits": [edit], "product_edit_checked": [SOURCE]}
        ),
        encoding="utf-8",
    )
    existing_body = dpe.render_issue_body(
        SOURCE, [{"repo": "stranske/A", "target": SOURCE, "action": dpe.ACTION_KEPT}]
    )
    listed = [
        {
            "number": 12,
            "title": dpe.ISSUE_TITLE_PREFIX + SOURCE,
            "body": existing_body,
            "labels": [],
        }
    ]
    calls: list[tuple[str, ...]] = []

    def fake_gh(*args: str, input_text: str | None = None) -> str:
        calls.append(args)
        return json.dumps(listed) if args[:2] == ("issue", "list") else ""

    monkeypatch.setattr(dpe, "_gh", fake_gh)
    summary = tmp_path / "summary.md"
    assert dpe.run_upstream_issues(results_dir, "stranske/Workflows", False, str(summary)) == 0
    assert any(
        call[:3] == ("issue", "edit", "12") and "--add-label" in call and "priority:normal" in call
        for call in calls
    )
    text = summary.read_text(encoding="utf-8")
    assert "Files replaced with Workflows version (recorded upstream issue): 0" in text


def test_run_upstream_issues_backfills_priority_when_upsert_plan_empty(
    tmp_path: Path, monkeypatch
) -> None:
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    body = dpe.render_issue_body(
        SOURCE,
        [
            {
                "repo": "stranske/A",
                "target": SOURCE,
                "action": dpe.ACTION_REPLACED,
                "last_product_commit": "abc",
                "upstream_diff": "+ line\n",
            }
        ],
    )
    listed = [
        {
            "number": 15,
            "title": dpe.ISSUE_TITLE_PREFIX + SOURCE,
            "body": body,
            "labels": [],
        }
    ]
    cleared = [
        {
            "repo": "stranske/A",
            "product_edits": [],
            "product_edit_checked": [SOURCE],
        }
    ]
    (results_dir / "cleared.json").write_text(json.dumps(cleared[0]), encoding="utf-8")
    calls: list[tuple[str, ...]] = []

    def fake_gh(*args: str, input_text: str | None = None) -> str:
        calls.append(args)
        return json.dumps(listed) if args[:2] == ("issue", "list") else ""

    monkeypatch.setattr(dpe, "_gh", fake_gh)
    assert dpe.plan_upstream_issues(cleared, listed)["upsert"] == []
    assert dpe.run_upstream_issues(results_dir, "stranske/Workflows", False, "") == 0
    assert any(
        call[:3] == ("issue", "edit", "15") and "--add-label" in call and "priority:normal" in call
        for call in calls
    )


@pytest.mark.parametrize(
    "contents", ["[", "{}", None], ids=["malformed", "not-a-list", "unreadable"]
)
def test_invalid_pending_upserts_abort_before_issue_calls(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    contents: str | None,
) -> None:
    pending_path = tmp_path / dpe._PENDING_UPSTREAM_UPSERTS
    if contents is None:
        pending_path.mkdir()
    else:
        pending_path.write_text(contents, encoding="utf-8")

    calls: list[tuple[str, ...]] = []

    def fake_gh(*args: str, input_text: str | None = None) -> str:
        calls.append(args)
        return "[]"

    monkeypatch.setattr(dpe, "_gh", fake_gh)
    assert dpe.run_upstream_issues(tmp_path, "stranske/Workflows", False, "") == 1
    assert calls == []
    assert f"::error::Could not load {pending_path.name}:" in capsys.readouterr().out


def test_refused_upsert_restored_on_fresh_runner_prevents_premature_close(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Simulate cross-run cache restore into a fresh results directory."""
    first_run = tmp_path / "run1"
    first_run.mkdir()
    diff = "+ consumer-only line\n"
    kept_body = dpe.render_issue_body(
        SOURCE,
        [
            {
                "repo": "stranske/A",
                "target": SOURCE,
                "action": dpe.ACTION_KEPT,
                "last_product_commit": "abc",
                "upstream_diff": diff,
            }
        ],
    )
    issue = {"number": 22, "title": dpe.ISSUE_TITLE_PREFIX + SOURCE, "body": kept_body}
    replaced_edit = {
        "source": SOURCE,
        "target": SOURCE,
        "action": dpe.ACTION_REPLACED,
        "upstream_diff": diff,
    }
    (first_run / "replaced.json").write_text(
        json.dumps(
            {
                "repo": "stranske/A",
                "product_edits": [replaced_edit],
                "product_edit_checked": [SOURCE],
            }
        ),
        encoding="utf-8",
    )
    phase = {"upsert": 0}
    calls: list[tuple[str, ...]] = []

    def fake_gh(*args: str, input_text: str | None = None) -> str:
        calls.append(args)
        if args[:2] == ("issue", "list"):
            return json.dumps([issue])
        if args[:3] == ("issue", "edit", "22") and "--body-file" in args:
            phase["upsert"] += 1
            if phase["upsert"] == 1:
                raise subprocess.CalledProcessError(1, "gh", stderr="refused")
        return ""

    monkeypatch.setattr(dpe, "_gh", fake_gh)
    assert dpe.run_upstream_issues(first_run, "stranske/Workflows", False, "") == 1
    pending_payload = (first_run / dpe._PENDING_UPSTREAM_UPSERTS).read_text(encoding="utf-8")

    fresh_run = tmp_path / "run2"
    fresh_run.mkdir()
    (fresh_run / dpe._PENDING_UPSTREAM_UPSERTS).write_text(pending_payload, encoding="utf-8")
    (fresh_run / "cleared.json").write_text(
        json.dumps(
            {
                "repo": "stranske/A",
                "product_edits": [],
                "product_edit_checked": [SOURCE],
            }
        ),
        encoding="utf-8",
    )
    calls.clear()
    assert dpe.run_upstream_issues(fresh_run, "stranske/Workflows", False, "") == 0
    assert not any(call[:2] == ("issue", "close") for call in calls)


def test_refused_issue_upsert_after_replaced_prevents_close_on_next_sync(
    tmp_path: Path, monkeypatch
) -> None:
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    diff = "+ consumer-only line\n"
    kept_body = dpe.render_issue_body(
        SOURCE,
        [
            {
                "repo": "stranske/A",
                "target": SOURCE,
                "action": dpe.ACTION_KEPT,
                "last_product_commit": "abc",
                "upstream_diff": diff,
            }
        ],
    )
    issue = {"number": 22, "title": dpe.ISSUE_TITLE_PREFIX + SOURCE, "body": kept_body}
    replaced_edit = {
        "source": SOURCE,
        "target": SOURCE,
        "action": dpe.ACTION_REPLACED,
        "upstream_diff": diff,
    }
    (results_dir / "replaced.json").write_text(
        json.dumps(
            {
                "repo": "stranske/A",
                "product_edits": [replaced_edit],
                "product_edit_checked": [SOURCE],
            }
        ),
        encoding="utf-8",
    )

    phase = {"upsert": 0}
    calls: list[tuple[str, ...]] = []

    def fake_gh(*args: str, input_text: str | None = None) -> str:
        calls.append(args)
        if args[:2] == ("issue", "list"):
            return json.dumps([issue])
        if args[:3] == ("issue", "edit", "22") and "--body-file" in args:
            phase["upsert"] += 1
            if phase["upsert"] == 1:
                raise subprocess.CalledProcessError(1, "gh", stderr="refused")
        return ""

    monkeypatch.setattr(dpe, "_gh", fake_gh)
    assert dpe.run_upstream_issues(results_dir, "stranske/Workflows", False, "") == 1
    pending_path = results_dir / dpe._PENDING_UPSTREAM_UPSERTS
    assert pending_path.is_file()

    cleared = [
        {
            "repo": "stranske/A",
            "product_edits": [],
            "product_edit_checked": [SOURCE],
        }
    ]
    (results_dir / "cleared.json").write_text(json.dumps(cleared[0]), encoding="utf-8")
    (results_dir / "replaced.json").unlink()

    next_plan = dpe.plan_upstream_issues(cleared, [issue])
    assert next_plan["close"] == [{"source": SOURCE, "number": 22}]
    assert dpe.run_upstream_issues(results_dir, "stranske/Workflows", False, "") == 0
    assert not any(call[:2] == ("issue", "close") for call in calls)
    assert pending_path.is_file() is False


def test_matching_issue_read_with_refused_write_keeps_product_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = ".github/scripts/x.js"
    repo, product_text, _workflows_text = _program_conflict_repo(tmp_path, source)
    target = tmp_path / "consumer" / source
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(product_text, encoding="utf-8")

    detection = dpe.detect(repo, source, target)
    diff = dpe.upstream_diff(detection.base_text or "", product_text, source)
    issue = _issue_for_conflict(source, "stranske/Example", diff, number=42)
    calls: list[tuple[str, ...]] = []

    def fake_gh(*args: str, input_text: str | None = None) -> str:
        calls.append(args)
        if args[:2] == ("issue", "list"):
            return json.dumps([issue])
        if args[:3] == ("issue", "view", "42"):
            return json.dumps({"comments": []})
        if args[:3] == ("issue", "comment", "42"):
            raise subprocess.CalledProcessError(1, "gh", stderr="403 resource not accessible")
        return ""

    monkeypatch.setattr(dpe, "_gh", fake_gh)
    lookup = dpe.UpstreamIssueLookup(repo="stranske/Workflows")
    outcome = dpe.reconcile(
        repo,
        source,
        repo / source,
        target,
        consumer_repo="stranske/Example",
        upstream_issue_lookup=lookup,
    )
    assert outcome.action == dpe.ACTION_KEPT
    assert target.read_text(encoding="utf-8") == product_text
    assert "refused" in outcome.reason
    assert "403 resource not accessible" in outcome.reason
    assert ("issue", "comment") in [call[:2] for call in calls]


def test_maint_68_refused_issue_write_keeps_conflict_and_delivers_unrelated(
    tmp_path: Path,
) -> None:
    source = ".github/scripts/x.js"
    unrelated = "scripts/pef/unrelated.md"
    repo, product_text, _workflows_text = _program_conflict_repo(tmp_path, source)
    (repo / unrelated).parent.mkdir(parents=True, exist_ok=True)
    (repo / unrelated).write_text("v1\n", encoding="utf-8")
    _git(repo, "add", unrelated)
    _git(repo, "commit", "-q", "-m", "unrelated v1")
    (repo / unrelated).write_text("v2\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "unrelated v2")
    _seed_maint68_workflows(repo)

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _git(consumer, "init", "-q", "-b", "main")
    _git(consumer, "config", "user.email", "test@example.invalid")
    _git(consumer, "config", "user.name", "test")
    (consumer / source).parent.mkdir(parents=True, exist_ok=True)
    (consumer / source).write_text(product_text, encoding="utf-8")
    (consumer / unrelated).parent.mkdir(parents=True, exist_ok=True)
    (consumer / unrelated).write_text("v1\n", encoding="utf-8")
    _git(consumer, "add", source, unrelated)
    _git(consumer, "commit", "-q", "-m", "consumer")

    detection = dpe.detect(repo, source, consumer / source)
    diff = dpe.upstream_diff(detection.base_text or "", product_text, source)
    issue = _issue_for_conflict(source, "stranske/Example", diff, number=42)

    manifest = {
        "version": 1,
        "scripts": [
            {"source": source, "description": "conflicting script"},
            {"source": unrelated, "description": "unrelated file"},
        ],
    }
    manifest_path = repo / ".github/sync-manifest.yml"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    _git(repo, "add", ".github/sync-manifest.yml")
    _git(repo, "commit", "-q", "-m", "manifest")
    plan = compile_manifest(manifest_path).to_plan()

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    issues_file = tmp_path / "issues.json"
    issues_file.write_text(json.dumps([issue]), encoding="utf-8")
    fake_gh = fake_bin / "gh"
    fake_gh.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "args = sys.argv[1:]\n"
        "if args[:2] == ['issue', 'list']:\n"
        f"    sys.stdout.write(open({json.dumps(str(issues_file))}, encoding='utf-8').read())\n"
        "    sys.exit(0)\n"
        "if args[:2] == ['issue', 'view']:\n"
        "    sys.stdout.write(json.dumps({'comments': []}))\n"
        "    sys.exit(0)\n"
        "if args[:2] == ['issue', 'comment']:\n"
        "    sys.stderr.write('403 write refused\\n')\n"
        "    sys.exit(1)\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    fake_gh.chmod(0o755)

    root = Path(__file__).resolve().parents[2]
    (tmp_path / "manifest.json").write_text(json.dumps(plan), encoding="utf-8")
    (tmp_path / ".product-edit-tools").symlink_to(root, target_is_directory=True)
    output = tmp_path / "github_output"
    summary = tmp_path / "github_step_summary"
    completed = subprocess.run(
        [sys.executable, "-B", "-c", _maint68_sync_script()],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}",
            "CURRENT_REPO": "stranske/Example",
            "GITHUB_REPOSITORY": "stranske/Workflows",
            "DRY_RUN": "false",
            "FORCE": "false",
            "PLAN_SCOPE": "full",
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(summary),
        },
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout
    assert (consumer / source).read_text(encoding="utf-8") == product_text
    assert (consumer / unrelated).read_text(encoding="utf-8") == "v2\n"
    assert "has_changes=true" in output.read_text(encoding="utf-8")
    assert "- Kept: 1" in summary.read_text(encoding="utf-8")
    record = json.loads((tmp_path / "product_edits.json").read_text(encoding="utf-8"))
    kept = [entry for entry in record["product_edits"] if entry["target"] == source]
    assert len(kept) == 1
    assert kept[0]["action"] == dpe.ACTION_KEPT
    assert "403 write refused" in kept[0]["reason"]


def test_replacement_acknowledgement_persists_across_fresh_results_dir_and_consumers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = ".github/scripts/x.js"
    repo, product_text_a, workflows_text = _program_conflict_repo(tmp_path, source)
    product_text_b = product_text_a.replace("value = 'product'", "value = 'product-b'")

    target_a = tmp_path / "consumer-a" / source
    target_a.parent.mkdir(parents=True, exist_ok=True)
    target_a.write_text(product_text_a, encoding="utf-8")
    target_b = tmp_path / "consumer-b" / source
    target_b.parent.mkdir(parents=True, exist_ok=True)
    target_b.write_text(product_text_b, encoding="utf-8")

    det_a = dpe.detect(repo, source, target_a)
    det_b = dpe.detect(repo, source, target_b)
    diff_a = dpe.upstream_diff(det_a.base_text or "", product_text_a, source)
    diff_b = dpe.upstream_diff(det_b.base_text or "", product_text_b, source)

    issue_body = dpe.render_issue_body(
        source,
        [
            {
                "repo": "stranske/A",
                "target": source,
                "action": dpe.ACTION_KEPT,
                "last_product_commit": "aaa",
                "upstream_diff": diff_a,
            },
            {
                "repo": "stranske/B",
                "target": source,
                "action": dpe.ACTION_KEPT,
                "last_product_commit": "bbb",
                "upstream_diff": diff_b,
            },
        ],
    )
    stored_issue = {
        "number": 55,
        "title": dpe.ISSUE_TITLE_PREFIX + source,
        "body": issue_body,
        "labels": [{"name": "priority:normal"}],
    }
    stored_comments: list[dict[str, str]] = []
    calls: list[tuple[str, ...]] = []

    def fake_gh(*args: str, input_text: str | None = None) -> str:
        calls.append(args)
        if args[:2] == ("issue", "list"):
            return json.dumps([dict(stored_issue)])
        if args[:3] == ("issue", "view", "55"):
            return json.dumps({"comments": list(stored_comments)})
        if args[:3] == ("issue", "comment", "55"):
            assert input_text is not None
            stored_comments.append({"body": input_text})
            return ""
        if args[:3] == ("issue", "edit", "55") and "--body-file" in args:
            assert input_text is not None
            stored_issue["body"] = input_text
            return ""
        return ""

    monkeypatch.setattr(dpe, "_gh", fake_gh)

    # Dry run must not mutate the issue or destination.
    dry_outcome = dpe.reconcile(
        repo,
        source,
        repo / source,
        target_a,
        dry_run=True,
        consumer_repo="stranske/A",
        upstream_issue_lookup=dpe.UpstreamIssueLookup(repo="stranske/Workflows"),
    )
    assert dry_outcome.action == dpe.ACTION_REPLACED
    assert target_a.read_text(encoding="utf-8") == product_text_a
    assert stored_comments == []

    # Live replacement for A writes its ack comment before replacing A's file.
    outcome_a = dpe.reconcile(
        repo,
        source,
        repo / source,
        target_a,
        consumer_repo="stranske/A",
        upstream_issue_lookup=dpe.UpstreamIssueLookup(repo="stranske/Workflows"),
    )
    assert outcome_a.action == dpe.ACTION_REPLACED
    assert target_a.read_text(encoding="utf-8") == workflows_text
    assert len(stored_comments) == 1

    # Re-running replacement for A with the same diff is idempotent (no duplicate comment).
    target_a.write_text(product_text_a, encoding="utf-8")
    repeat_a = dpe.reconcile(
        repo,
        source,
        repo / source,
        target_a,
        consumer_repo="stranske/A",
        upstream_issue_lookup=dpe.UpstreamIssueLookup(repo="stranske/Workflows"),
    )
    assert repeat_a.action == dpe.ACTION_REPLACED
    assert len(stored_comments) == 1

    # A second consumer sharing the same source appends its own ack without clobbering A.
    outcome_b = dpe.reconcile(
        repo,
        source,
        repo / source,
        target_b,
        consumer_repo="stranske/B",
        upstream_issue_lookup=dpe.UpstreamIssueLookup(repo="stranske/Workflows"),
    )
    assert outcome_b.action == dpe.ACTION_REPLACED
    assert target_b.read_text(encoding="utf-8") == workflows_text
    assert len(stored_comments) == 2

    # Fresh workflow run with a brand-new results directory (no pending upserts file,
    # issue body still lists action="kept"): neither A nor B triggers automatic closure.
    fresh_results = tmp_path / "fresh-results"
    fresh_results.mkdir()
    for consumer_name in ("stranske/A", "stranske/B"):
        safe = consumer_name.replace("/", "-")
        (fresh_results / f"{safe}.json").write_text(
            json.dumps(
                {
                    "repo": consumer_name,
                    "product_edits": [],
                    "product_edit_checked": [source],
                }
            ),
            encoding="utf-8",
        )
    calls.clear()
    assert dpe.run_upstream_issues(fresh_results, "stranske/Workflows", False, "") == 0
    assert not any(call[:2] == ("issue", "close") for call in calls)


@pytest.mark.parametrize(
    "import_stmt",
    ["import parser\n", "from parser import parse\n"],
    ids=["import_parser", "from_parser_import_parse"],
)
def test_kept_python_script_protects_local_module_for_both_absolute_import_forms(
    tmp_path: Path, import_stmt: str
) -> None:
    runner_src = "scripts/pkg/run.py"
    parser_src = "scripts/pkg/parser.py"
    repo = tmp_path / "workflows"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "test")

    base_runner = "import json\n" f"{import_stmt}" "def run():\n" "    return 'base'\n"
    base_parser = "def parse(text):\n    return text\n\nVERSION = 1\n"
    (repo / runner_src).parent.mkdir(parents=True, exist_ok=True)
    (repo / runner_src).write_text(base_runner, encoding="utf-8")
    (repo / parser_src).write_text(base_parser, encoding="utf-8")
    _git(repo, "add", runner_src, parser_src)
    _git(repo, "commit", "-q", "-m", "base")

    (repo / runner_src).write_text(
        base_runner.replace("return 'base'", "return 'workflows'") + "# " + ("wf-" * 100) + "\n",
        encoding="utf-8",
    )
    (repo / parser_src).write_text(
        base_parser.replace("VERSION = 1", "VERSION = 2"), encoding="utf-8"
    )
    _git(repo, "commit", "-q", "-am", "upstream")
    _seed_maint68_workflows(repo)

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _git(consumer, "init", "-q", "-b", "main")
    _git(consumer, "config", "user.email", "test@example.invalid")
    _git(consumer, "config", "user.name", "test")
    product_runner = base_runner.replace("return 'base'", "return 'product'")
    product_parser = base_parser.replace("return text", "return text.strip()")
    (consumer / runner_src).parent.mkdir(parents=True, exist_ok=True)
    (consumer / runner_src).write_text(product_runner, encoding="utf-8")
    (consumer / parser_src).write_text(product_parser, encoding="utf-8")
    _git(consumer, "add", runner_src, parser_src)
    _git(consumer, "commit", "-q", "-m", "consumer")

    deps = dpe.program_local_dependencies(runner_src, product_runner, consumer)
    assert deps == [parser_src]

    manifest = {
        "version": 1,
        "scripts": [
            {"source": parser_src, "description": "local parser"},
            {"source": runner_src, "description": "runner"},
        ],
    }
    manifest_path = repo / ".github/sync-manifest.yml"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    _git(repo, "add", ".github/sync-manifest.yml")
    _git(repo, "commit", "-q", "-m", "manifest")
    plan = compile_manifest(manifest_path).to_plan()

    _run_maint68_copy(tmp_path, plan)
    assert (consumer / parser_src).read_text(encoding="utf-8") == product_parser
    record = json.loads((tmp_path / "product_edits.json").read_text(encoding="utf-8"))
    kept = [entry for entry in record["product_edits"] if entry["target"] == parser_src]
    assert kept and kept[0]["action"] == dpe.ACTION_KEPT


def test_maint_68_reports_co_kept_non_eligible_suffix_and_unedited_dependency(
    tmp_path: Path,
) -> None:
    loop_src = ".github/scripts/keepalive_loop.js"
    adapter_src = ".github/scripts/adapter.mjs"
    helper_src = ".github/scripts/helper.js"
    repo = tmp_path / "workflows"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "test")

    base_loop = (
        "import './adapter.mjs';\n"
        "const helper = require('./helper');\n"
        "export const mode = 'base';\n"
    )
    base_adapter = "export const version = 1;\n"
    base_helper = "exports.version = 1;\n"
    (repo / loop_src).parent.mkdir(parents=True, exist_ok=True)
    (repo / loop_src).write_text(base_loop, encoding="utf-8")
    (repo / adapter_src).write_text(base_adapter, encoding="utf-8")
    (repo / helper_src).write_text(base_helper, encoding="utf-8")
    _git(repo, "add", loop_src, adapter_src, helper_src)
    _git(repo, "commit", "-q", "-m", "base")

    (repo / loop_src).write_text(
        base_loop.replace("mode = 'base'", "mode = 'workflows'") + "// " + ("wf-" * 100) + "\n",
        encoding="utf-8",
    )
    (repo / adapter_src).write_text("export const version = 2;\n", encoding="utf-8")
    (repo / helper_src).write_text("exports.version = 2;\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "upstream")
    _seed_maint68_workflows(repo)

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _git(consumer, "init", "-q", "-b", "main")
    _git(consumer, "config", "user.email", "test@example.invalid")
    _git(consumer, "config", "user.name", "test")
    (consumer / loop_src).parent.mkdir(parents=True, exist_ok=True)
    (consumer / loop_src).write_text(
        base_loop.replace("mode = 'base'", "mode = 'product'"), encoding="utf-8"
    )
    # adapter.mjs (.mjs is outside replacement eligibility) has a product edit;
    # helper.js is an unedited older Workflows version whose bytes differ from v2.
    product_adapter = "export const version = 'product';\n"
    (consumer / adapter_src).write_text(product_adapter, encoding="utf-8")
    (consumer / helper_src).write_text(base_helper, encoding="utf-8")
    _git(consumer, "add", loop_src, adapter_src, helper_src)
    _git(consumer, "commit", "-q", "-m", "consumer")

    manifest = {
        "version": 1,
        "scripts": [
            {"source": adapter_src, "description": "mjs adapter"},
            {"source": helper_src, "description": "unedited helper"},
            {"source": loop_src, "description": "loop"},
        ],
    }
    manifest_path = repo / ".github/sync-manifest.yml"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    _git(repo, "add", ".github/sync-manifest.yml")
    _git(repo, "commit", "-q", "-m", "manifest")
    plan = compile_manifest(manifest_path).to_plan()

    assert not dpe.is_program_sync_path(adapter_src)
    _run_maint68_copy(tmp_path, plan)
    assert (consumer / adapter_src).read_text(encoding="utf-8") == product_adapter
    assert (consumer / helper_src).read_text(encoding="utf-8") == base_helper

    record = json.loads((tmp_path / "product_edits.json").read_text(encoding="utf-8"))
    by_target = {entry["target"]: entry for entry in record["product_edits"]}
    assert by_target[adapter_src]["action"] == dpe.ACTION_KEPT
    assert by_target[adapter_src]["detection"] == dpe.EDITED
    assert by_target[helper_src]["action"] == dpe.ACTION_KEPT
    assert by_target[helper_src]["detection"] == dpe.NOT_EDITED

    sync_summary = (tmp_path / "sync_summary.md").read_text(encoding="utf-8")
    assert adapter_src in sync_summary
    assert helper_src in sync_summary

    # Unedited co-kept helper must not open a bogus upstream issue; edited .mjs must.
    issue_plan = dpe.plan_upstream_issues([{"repo": "stranske/Example", **record}], [])
    upsert_sources = {item["source"] for item in issue_plan["upsert"]}
    assert adapter_src in upsert_sources
    assert helper_src not in upsert_sources


def test_run_upstream_issues_attempts_priority_label_once_and_reports_actual_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    edit = {
        "source": SOURCE,
        "target": SOURCE,
        "action": dpe.ACTION_KEPT,
        "upstream_diff": "+ edit\n",
    }
    (results_dir / "a.json").write_text(
        json.dumps(
            {"repo": "stranske/A", "product_edits": [edit], "product_edit_checked": [SOURCE]}
        ),
        encoding="utf-8",
    )
    existing_body = dpe.render_issue_body(
        SOURCE, [{"repo": "stranske/A", "target": SOURCE, "action": dpe.ACTION_KEPT}]
    )
    listed = [
        {
            "number": 12,
            "title": dpe.ISSUE_TITLE_PREFIX + SOURCE,
            "body": existing_body,
            "labels": [],
        }
    ]
    calls: list[tuple[str, ...]] = []

    def fake_gh(*args: str, input_text: str | None = None) -> str:
        calls.append(args)
        if args[:2] == ("issue", "list"):
            return json.dumps(listed)
        if "--add-label" in args:
            raise subprocess.CalledProcessError(1, "gh", stderr="label priority:normal not found")
        return ""

    monkeypatch.setattr(dpe, "_gh", fake_gh)
    summary = tmp_path / "summary.md"
    assert dpe.run_upstream_issues(results_dir, "stranske/Workflows", False, str(summary)) == 1
    label_calls = [call for call in calls if "--add-label" in call]
    assert len(label_calls) == 1
    summary_text = summary.read_text(encoding="utf-8")
    assert "label priority:normal not found" in summary_text
    assert "failures: 1" in summary_text


def test_maint_68_upstream_issue_step_surfaces_actual_failure_and_nonzero_exit(
    tmp_path: Path,
) -> None:
    root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load(
        (root / ".github/workflows/maint-68-sync-consumer-repos.yml").read_text(encoding="utf-8")
    )
    step = next(
        step
        for step in workflow["jobs"]["summary"]["steps"]
        if step.get("name") == "Reconcile product-edit upstream issues"
    )
    results_dir = tmp_path / "artifacts/consumer-sync-results"
    results_dir.mkdir(parents=True)
    (results_dir / dpe._PENDING_UPSTREAM_UPSERTS).write_text("{", encoding="utf-8")
    (tmp_path / "scripts").symlink_to(root / "scripts", target_is_directory=True)
    summary_file = tmp_path / "step_summary.md"
    summary_file.write_text("", encoding="utf-8")

    completed = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        cwd=tmp_path,
        env={
            **os.environ,
            "DRY_RUN": "false",
            "GITHUB_REPOSITORY": "stranske/Workflows",
            "GITHUB_STEP_SUMMARY": str(summary_file),
        },
        capture_output=True,
        text=True,
    )
    assert completed.returncode != 0
    summary_text = summary_file.read_text(encoding="utf-8")
    assert "Could not load pending_upstream_issue_upserts.json" in summary_text
    assert "API call refused" not in summary_text


@pytest.mark.parametrize("later_action", [dpe.ACTION_KEPT, dpe.ACTION_MERGED])
def test_later_edit_from_same_consumer_preserves_earlier_replaced_patch(
    later_action: str,
) -> None:
    """Finding 1 (#6902): a newer edit from the same consumer must not erase a replaced patch."""
    source = ".github/scripts/x.js"
    consumer = "stranske/A"
    original_diff = "--- a/x.js\n+++ b/x.js\n@@ -1 +1 @@\n-old\n+original-replaced-patch\n"
    later_diff = "--- a/x.js\n+++ b/x.js\n@@ -1 +1 @@\n-old\n+later-product-edit\n"

    ack_comment = dpe.render_replacement_ack_comment(source, consumer, original_diff)
    assert "original-replaced-patch" in ack_comment

    initial_body = dpe.render_issue_body(
        source,
        [
            {
                "repo": consumer,
                "target": source,
                "action": dpe.ACTION_REPLACED,
                "last_product_commit": "commit-orig",
                "upstream_diff": original_diff,
            }
        ],
    )
    issue = {
        "number": 91,
        "title": dpe.ISSUE_TITLE_PREFIX + source,
        "body": initial_body,
        "comments": [{"body": ack_comment}],
    }

    # Same consumer later introduces a different edit to the same file.
    later_results = [
        {
            "repo": consumer,
            "product_edits": [
                {
                    "source": source,
                    "target": source,
                    "action": later_action,
                    "last_product_commit": "commit-later",
                    "upstream_diff": later_diff,
                }
            ],
            "product_edit_checked": [source],
        }
    ]
    plan_after_later = dpe.plan_upstream_issues(later_results, [issue])
    assert plan_after_later["close"] == []
    assert len(plan_after_later["upsert"]) == 1
    updated_body = plan_after_later["upsert"][0]["body"]
    assert "original-replaced-patch" in updated_body
    assert "later-product-edit" in updated_body
    assert "commit-orig" in updated_body
    assert "commit-later" in updated_body

    updated_issue = {**issue, "body": updated_body}
    # The newer edit is still recognized for conflict lookup alongside the replaced patch.
    lookup = dpe.UpstreamIssueLookup(entries=[updated_issue])
    matched_issue, reason = dpe._recorded_issue_for_conflict(lookup, source, consumer, later_diff)
    assert matched_issue is not None, reason
    assert matched_issue["number"] == 91

    # When the newer edit later clears, the issue must NOT close and must still keep original_diff.
    cleared_results = [
        {
            "repo": consumer,
            "product_edits": [],
            "product_edit_checked": [source],
        }
    ]
    plan_after_clear = dpe.plan_upstream_issues(cleared_results, [updated_issue])
    assert plan_after_clear["close"] == []
    assert len(plan_after_clear["upsert"]) == 1
    remaining_body = plan_after_clear["upsert"][0]["body"]
    assert "original-replaced-patch" in remaining_body
    assert "later-product-edit" not in remaining_body

    # A subsequent cleared sync against the remaining replaced-only body is a no-op.
    stable_issue = {**issue, "body": remaining_body}
    plan_stable = dpe.plan_upstream_issues(cleared_results, [stable_issue])
    assert plan_stable == {"upsert": [], "close": []}


def test_run_upstream_issues_preserves_ack_only_replaced_patch_on_later_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When body still shows kept but ack comment recorded replacement, a later edit keeps it."""
    source = ".github/scripts/x.js"
    consumer = "stranske/A"
    original_diff = "+ original-replaced-via-ack\n"
    later_diff = "+ second-consumer-edit\n"

    stored_issue = {
        "number": 92,
        "title": dpe.ISSUE_TITLE_PREFIX + source,
        "body": dpe.render_issue_body(
            source,
            [
                {
                    "repo": consumer,
                    "target": source,
                    "action": dpe.ACTION_KEPT,
                    "last_product_commit": "commit-orig",
                    "upstream_diff": original_diff,
                }
            ],
        ),
        "labels": [{"name": "priority:normal"}],
    }
    stored_comments = [
        {"body": dpe.render_replacement_ack_comment(source, consumer, original_diff)}
    ]
    closed_numbers: list[str] = []

    def fake_gh(*args: str, input_text: str | None = None) -> str:
        if args[:2] == ("issue", "list"):
            return json.dumps([dict(stored_issue)])
        if args[:3] == ("issue", "view", "92"):
            return json.dumps({"comments": list(stored_comments)})
        if args[:3] == ("issue", "edit", "92") and "--body-file" in args:
            assert input_text is not None
            stored_issue["body"] = input_text
            return ""
        if args[:2] == ("issue", "close"):
            closed_numbers.append(args[2])
            return ""
        return ""

    monkeypatch.setattr(dpe, "_gh", fake_gh)

    run1 = tmp_path / "run1"
    run1.mkdir()
    (run1 / "a.json").write_text(
        json.dumps(
            {
                "repo": consumer,
                "product_edits": [
                    {
                        "source": source,
                        "target": source,
                        "action": dpe.ACTION_KEPT,
                        "last_product_commit": "commit-later",
                        "upstream_diff": later_diff,
                    }
                ],
                "product_edit_checked": [source],
            }
        ),
        encoding="utf-8",
    )
    assert dpe.run_upstream_issues(run1, "stranske/Workflows", False, "") == 0
    assert "original-replaced-via-ack" in stored_issue["body"]
    assert "second-consumer-edit" in stored_issue["body"]

    # Now the second edit clears in a fresh results dir; the issue must stay open.
    run2 = tmp_path / "run2"
    run2.mkdir()
    (run2 / "a.json").write_text(
        json.dumps(
            {
                "repo": consumer,
                "product_edits": [],
                "product_edit_checked": [source],
            }
        ),
        encoding="utf-8",
    )
    assert dpe.run_upstream_issues(run2, "stranske/Workflows", False, "") == 0
    assert closed_numbers == []
    assert "original-replaced-via-ack" in stored_issue["body"]
    assert "second-consumer-edit" not in stored_issue["body"]


def test_replacing_second_edit_from_same_consumer_preserves_both_replaced_patches() -> None:
    """When a consumer's second edit is later replaced too, both replaced patches remain."""
    source = ".github/scripts/x.js"
    consumer = "stranske/A"
    diff_one = "+ first-replaced-patch\n"
    diff_two = "+ second-replaced-patch\n"

    issue_body = dpe.render_issue_body(
        source,
        [
            {
                "repo": consumer,
                "target": source,
                "action": dpe.ACTION_REPLACED,
                "last_product_commit": "c1",
                "upstream_diff": diff_one,
            },
            {
                "repo": consumer,
                "target": source,
                "action": dpe.ACTION_KEPT,
                "last_product_commit": "c2",
                "upstream_diff": diff_two,
            },
        ],
    )
    issue = {
        "number": 93,
        "title": dpe.ISSUE_TITLE_PREFIX + source,
        "body": issue_body,
        "comments": [
            {"body": dpe.render_replacement_ack_comment(source, consumer, diff_one)},
            {"body": dpe.render_replacement_ack_comment(source, consumer, diff_two)},
        ],
    }

    replaced_second = [
        {
            "repo": consumer,
            "product_edits": [
                {
                    "source": source,
                    "target": source,
                    "action": dpe.ACTION_REPLACED,
                    "last_product_commit": "c2",
                    "upstream_diff": diff_two,
                }
            ],
            "product_edit_checked": [source],
        }
    ]
    plan = dpe.plan_upstream_issues(replaced_second, [issue])
    assert plan["close"] == []
    assert len(plan["upsert"]) == 1
    body = plan["upsert"][0]["body"]
    assert "first-replaced-patch" in body
    assert "second-replaced-patch" in body
    meta = dpe._issue_meta({"body": body})
    assert meta is not None
    assert len(meta["entries"]) == 2
    assert {entry["action"] for entry in meta["entries"]} == {dpe.ACTION_REPLACED}


@pytest.mark.parametrize(
    "import_stmt",
    ["import pkg.helper\n", "from pkg import helper\n"],
    ids=["import_pkg_helper", "from_pkg_import_helper"],
)
def test_absolute_import_not_shadowed_by_incidental_sibling_package_init(
    tmp_path: Path, import_stmt: str
) -> None:
    """Finding 2 (#6902): incidental scripts/pkg/__init__.py must not hide root pkg/helper.py."""
    consumer = tmp_path / "consumer"
    (consumer / "scripts/pkg").mkdir(parents=True)
    (consumer / "scripts/pkg/__init__.py").write_text("", encoding="utf-8")
    (consumer / "pkg").mkdir(parents=True)
    (consumer / "pkg/__init__.py").write_text("", encoding="utf-8")
    (consumer / "pkg/helper.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
    (consumer / "scripts/run.py").write_text(import_stmt, encoding="utf-8")

    deps = dpe.program_local_dependencies("scripts/run.py", import_stmt, consumer)
    assert "pkg/helper.py" in deps
    assert "pkg/__init__.py" in deps
    if import_stmt.startswith("import "):
        assert "scripts/pkg/__init__.py" not in deps


def test_from_nested_package_not_shadowed_by_incidental_parent_init(tmp_path: Path) -> None:
    """An incidental scripts/pkg/__init__.py must not stop discovery of root pkg/sub/helper.py."""
    consumer = tmp_path / "consumer"
    (consumer / "scripts/pkg").mkdir(parents=True)
    (consumer / "scripts/pkg/__init__.py").write_text("", encoding="utf-8")
    (consumer / "pkg/sub").mkdir(parents=True)
    (consumer / "pkg/__init__.py").write_text("", encoding="utf-8")
    (consumer / "pkg/sub/__init__.py").write_text("", encoding="utf-8")
    (consumer / "pkg/sub/helper.py").write_text("VALUE = 1\n", encoding="utf-8")
    import_stmt = "from pkg.sub import helper\n"
    (consumer / "scripts/run.py").write_text(import_stmt, encoding="utf-8")

    deps = dpe.program_local_dependencies("scripts/run.py", import_stmt, consumer)
    assert "pkg/sub/helper.py" in deps
    assert "pkg/sub/__init__.py" in deps
    assert "pkg/__init__.py" in deps
    assert "scripts/pkg/__init__.py" not in deps


@pytest.mark.parametrize(
    "import_stmt",
    ["import pkg.helper\n", "from pkg import helper\n"],
    ids=["import_pkg_helper", "from_pkg_import_helper"],
)
def test_discover_co_keep_protects_root_helper_despite_incidental_scripts_pkg_init(
    tmp_path: Path, import_stmt: str
) -> None:
    """Held scripts/run.py co-keeps root pkg/helper.py even when scripts/pkg/__init__.py exists."""
    runner_src = "scripts/run.py"
    helper_src = "pkg/helper.py"
    repo = tmp_path / "workflows"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "test")

    base_runner = f"{import_stmt}def main():\n    return 'base'\n"
    base_helper = "def run():\n    return 1\n"
    (repo / runner_src).parent.mkdir(parents=True, exist_ok=True)
    (repo / helper_src).parent.mkdir(parents=True, exist_ok=True)
    (repo / runner_src).write_text(base_runner, encoding="utf-8")
    (repo / helper_src).write_text(base_helper, encoding="utf-8")
    _git(repo, "add", runner_src, helper_src)
    _git(repo, "commit", "-q", "-m", "base")

    (repo / runner_src).write_text(
        base_runner.replace("return 'base'", "return 'workflows'") + "# " + ("wf-" * 100) + "\n",
        encoding="utf-8",
    )
    (repo / helper_src).write_text("def run():\n    return 2\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "upstream")

    consumer = tmp_path / "consumer"
    (consumer / "scripts/pkg").mkdir(parents=True)
    (consumer / "scripts/pkg/__init__.py").write_text("", encoding="utf-8")
    (consumer / "pkg").mkdir(parents=True)
    (consumer / "pkg/__init__.py").write_text("", encoding="utf-8")
    (consumer / runner_src).write_text(
        base_runner.replace("return 'base'", "return 'product'"), encoding="utf-8"
    )
    (consumer / helper_src).write_text("def run():\n    return 'product'\n", encoding="utf-8")

    co_keep = dpe.discover_co_keep_dependencies(
        repo,
        consumer,
        [(repo / helper_src, consumer / helper_src), (repo / runner_src, consumer / runner_src)],
    )
    assert helper_src in co_keep
