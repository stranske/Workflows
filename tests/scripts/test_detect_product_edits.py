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
    tmp_path: Path, plan: dict, *, repo: str = "stranske/Example", plan_scope: str = "full"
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
            "DRY_RUN": "false",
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


def test_maint_68_summary_job_wires_upstream_issues() -> None:
    root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load(
        (root / ".github/workflows/maint-68-sync-consumer-repos.yml").read_text(encoding="utf-8")
    )
    sync_job = workflow["jobs"]["sync"]
    assert sync_job["permissions"]["contents"] == "read"
    assert sync_job["permissions"]["issues"] == "read"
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
    assert step["env"]["DRY_RUN"] == "${{ inputs.dry_run || 'false' }}"
    assert 'exit "$exit_code"' in step["run"]
    assert "Upstream issue reconciliation failed" in step["run"]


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


def test_maint_68_replaces_recorded_deliberate_break_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = Path(__file__).resolve().parents[2]
    detector = root / "scripts/consumer_sync/detect_product_edits.py"
    source = "scripts/check_deliberate_break.py"
    template = root / "templates/consumer-repo" / source
    consumer = "stranske/Portable-Alpha-Extension-Model"
    base = "def _infer_break_file():\n    return 'base'\n\ndef main():\n    return _infer_break_file()\n"
    product_text = base.replace("return 'base'", "return 'consumer'")
    workflows_text = (root / source).read_text(encoding="utf-8")
    repo = _workflows_repo(tmp_path, source, versions=(base, workflows_text), seed_maint68=True)
    consumer_root = tmp_path / "consumer"
    target = consumer_root / source
    target.parent.mkdir(parents=True)
    target.write_text(product_text, encoding="utf-8")
    _git(consumer_root, "init", "-q")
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
    record_file = tmp_path / "product_edits.json"

    _run_maint68_copy(tmp_path, delivery_plan, repo=consumer, plan_scope=plan_scope)

    held_record = json.loads(record_file.read_text(encoding="utf-8"))
    assert held_record["product_edit_checked"] == [source]
    (held_edit,) = held_record["product_edits"]
    assert held_edit["action"] == dpe.ACTION_KEPT
    assert _git(consumer_root, "diff", "HEAD", "--", source) == ""
    initial_plan = dpe.plan_upstream_issues([{"repo": consumer, **held_record}], [])
    assert initial_plan["close"] == []
    (proposed_issue,) = initial_plan["upsert"]
    assert proposed_issue["number"] is None
    assert proposed_issue["source"] == source
    assert diff.rstrip() in proposed_issue["body"]

    issue = {**proposed_issue, "number": 42, "labels": [{"name": "priority:normal"}]}
    issues_file.write_text(json.dumps([issue]), encoding="utf-8")
    _run_maint68_copy(tmp_path, delivery_plan, repo=consumer, plan_scope=plan_scope)

    record = json.loads(record_file.read_text(encoding="utf-8"))
    assert record["product_edit_checked"] == [source]
    (edit,) = record["product_edits"]
    assert edit["target"] == source
    assert edit["action"] == dpe.ACTION_REPLACED
    assert edit["upstream_issue"] == str(issue["number"])
    plan = dpe.plan_upstream_issues([{"repo": consumer, **record}], [issue])
    assert plan["close"] == []
    (updated_issue,) = plan["upsert"]
    assert updated_issue["number"] == issue["number"]
    assert diff.rstrip() in updated_issue["body"]

    artifact_script = tmp_path / "write-sync-result.sh"
    artifact_script.write_text(_maint68_step_script("Write sync result artifact"), encoding="utf-8")
    results_dir = tmp_path / "artifacts/consumer-sync-results"
    artifact_file = results_dir / "stranske-Portable-Alpha-Extension-Model.json"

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

    sync_result = write_result(create_pr_status="created_pr")
    assert sync_result["repo"] == consumer
    assert sync_result["plan_id"] == delivery_plan["plan_id"]
    assert sync_result["plan_scope"] == plan_scope
    assert sync_result["scope_base_sha"] == scope_base
    assert sync_result["source_commit"] == source_commit
    assert sync_result["consumer_head_sha"] == _git(consumer_root, "rev-parse", "HEAD").strip()
    assert sync_result["status"] == "created_pr"
    assert sync_result["product_edit_checked"] == [source]
    assert sync_result["product_edits"] == [edit]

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

    summary_file = tmp_path / "upstream-summary.md"
    summary_stdout = run_upstream_summary(summary_file)
    assert "Upstream issues opened or updated: 1; closed: 0; failures: 0" in summary_stdout
    edited_body = tmp_path / "edited-issue-body.md"
    persisted_body = edited_body.read_text(encoding="utf-8")
    assert persisted_body == updated_issue["body"]
    assert (
        f"- `{consumer}` `{source}`: replaced (issue #{issue['number']})"
        in summary_file.read_text(encoding="utf-8")
    )

    published_file = tmp_path / "published" / source
    published_file.parent.mkdir(parents=True)

    def detect_published_file() -> dict:
        published_file.write_text(_git(consumer_root, "show", f"HEAD:{source}"), encoding="utf-8")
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

    # A prepared sync replacement leaves the published consumer file edited until delivery.
    old_blob = _git(consumer_root, "rev-parse", f"HEAD:{source}").strip()
    _git(consumer_root, "add", "--", source)
    assert detect_published_file()["status"] == dpe.EDITED

    _git(consumer_root, "commit", "-qm", "sync replacement")
    delivered_blob = _git(consumer_root, "rev-parse", f"HEAD:{source}").strip()
    assert delivered_blob != old_blob
    assert delivered_blob == _git(repo, "hash-object", str(template)).strip()
    detection = detect_published_file()
    assert detection["status"] == dpe.NOT_EDITED
    assert detection["base_blob"] == delivered_blob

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
