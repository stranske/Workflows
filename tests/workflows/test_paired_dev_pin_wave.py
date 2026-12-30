"""End-to-end and contract tests for Maint 52 paired dev-pin waves
(Workflows#6033)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from scripts import pair_dev_pin_wave as pairing

REPO_ROOT = Path(__file__).resolve().parents[2]
PAIR_CONFIG = REPO_ROOT / "config" / "consumer_dev_pin_pairs.json"
MAINT52_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "maint-52-sync-dev-versions.yml"
PAIR_SCRIPT = REPO_ROOT / "scripts" / "pair_dev_pin_wave.py"
LEGACY_PAIRING_SOURCE_SHA = "1ad46c288ff3c7388f4e140c3ca23b9d985c7bba"
WAVE_HASH_INPUTS = (
    ".github/workflows/autofix-versions.env",
    "scripts/sync_dev_dependencies.py",
)
PAIRED_WAVE_HASH_INPUTS = WAVE_HASH_INPUTS + (
    "scripts/pair_dev_pin_wave.py",
    "config/consumer_dev_pin_pairs.json",
)
SYNC_SCRIPT_ARTIFACT = "sync-script"
SYNC_PAIRING_ARTIFACT = "sync-pairing-assets"


def _git_show_paths(ref: str, *paths: str) -> list[Path]:
    """Materialize git blobs for `ref:path` into a temp tree; return file paths."""
    out: list[Path] = []
    tmp_root = Path(subprocess.check_output(["mktemp", "-d"], text=True).strip())
    for rel in paths:
        dest = tmp_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(
            subprocess.check_output(["git", "-C", str(REPO_ROOT), "show", f"{ref}:{rel}"])
        )
        out.append(dest)
    return out


def _commit_available(ref: str, *, repo: Path = REPO_ROOT) -> bool:
    """Whether `ref` is in the checkout; any Git failure other than absence raises."""
    probe = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "-e", ref],
        capture_output=True,
        text=True,
    )
    # Plain absence exits 1 silently. A failed lazy fetch in a partial clone also exits 1,
    # but says why.
    if probe.returncode not in (0, 1) or (probe.returncode == 1 and probe.stderr.strip()):
        raise AssertionError(
            f"git cat-file -e {ref} failed with exit code {probe.returncode}: {probe.stderr.strip()}"
        )
    return probe.returncode == 0


def _nested_sha256(paths: list[Path]) -> str:
    """Match maint-52 `sha256sum … | sha256sum | cut -d' ' -f1`."""
    proc = subprocess.run(
        [
            "bash",
            "-c",
            "sha256sum \"$@\" | sha256sum | cut -d' ' -f1",
            "--",
            *[str(p) for p in paths],
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _object_exists_at(ref: str, path: str) -> bool:
    return (
        subprocess.run(
            ["git", "-C", str(REPO_ROOT), "cat-file", "-e", f"{ref}:{path}"],
            capture_output=True,
        ).returncode
        == 0
    )


def _git(repo_dir: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _init_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    _git(repo_dir, "init", "--quiet", "-b", "main")
    _git(repo_dir, "config", "user.name", "Test Bot")
    _git(repo_dir, "config", "user.email", "test@example.com")
    _git(repo_dir, "config", "commit.gpgsign", "false")


def _commit_all(repo_dir: Path, message: str) -> str:
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "--quiet", "-m", message)
    return _git(repo_dir, "rev-parse", "HEAD")


def _pyproject_text(name: str, *, ruff: str, mypy: str, extra_runtime: str = "") -> str:
    runtime = f'    "{extra_runtime}",\n' if extra_runtime else ""
    return (
        "[project]\n"
        f'name = "{name}"\n'
        'version = "0.1.0"\n'
        "dependencies = [\n"
        '    "fastapi>=0.115.0",\n'
        f"{runtime}"
        "]\n\n"
        "[project.optional-dependencies]\n"
        "dev = [\n"
        f'    "ruff=={ruff}",\n'
        f'    "mypy=={mypy}",\n'
        '    "black==26.12.0",\n'
        '    "pytest==9.2.0",\n'
        '    "pytest-cov==7.1.0",\n'
        "]\n"
    )


def _env_text(*, ruff: str, mypy: str) -> str:
    return (
        f"RUFF_VERSION={ruff}\n"
        f"MYPY_VERSION={mypy}\n"
        "BLACK_VERSION=26.12.0\n"
        "PYTEST_VERSION=9.2.0\n"
        "PYTEST_COV_VERSION=7.1.0\n"
    )


def _lock_text(*, ruff: str, mypy: str, extra_line: str = "") -> str:
    lines = [
        f"ruff=={ruff}",
        f"mypy=={mypy}",
        "black==26.12.0",
        "pytest==9.2.0",
        "pytest-cov==7.1.0",
    ]
    if extra_line:
        lines.append(extra_line)
    return "\n".join(lines) + "\n"


def _smoke_workflow_text(producer_repo: str, pin_env_key: str, pinned_ref: str) -> str:
    return (
        "name: Cross-Repo Smoke\n"
        "on:\n"
        "  pull_request:\n"
        "env:\n"
        f"  {pin_env_key}: {pinned_ref}\n"
        "jobs:\n"
        "  cross-repo-full-product:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/checkout@v7\n"
        "        with:\n"
        f"          repository: {producer_repo}\n"
        f"          ref: ${{{{ env.{pin_env_key} }}}}\n"
    )


def test_wave_moves_the_paired_revision(tmp_path: Path) -> None:
    """End-to-end fixture wave: deliver producer first, defer while unmerged,
    then pair."""
    pairs = pairing.load_pairs(PAIR_CONFIG)
    assert len(pairs) == 1
    pair = pairs[0]

    # Wave planning orders the configured producer before its paired consumer
    # even when the consumer appears earlier in the input list.
    planned = pairing.plan_wave(
        [pair.consumer_repo, "stranske/Template", pair.producer_repo],
        pairs,
    )
    assert planned["primary_repos"] == ["stranske/Template", pair.producer_repo]
    assert planned["paired_repos"] == [pair.consumer_repo]
    assert planned["ordered_repos"].index(pair.producer_repo) < planned["ordered_repos"].index(
        pair.consumer_repo
    )

    # Set up real Git fixture copies of both repositories at the old wave pins.
    producer_dir = tmp_path / "producer"
    consumer_dir = tmp_path / "consumer"
    _init_repo(producer_dir)
    _init_repo(consumer_dir)

    old_producer_pyproject = _pyproject_text("producer-app", ruff="0.17.7", mypy="2.4.1")
    (producer_dir / "pyproject.toml").write_text(old_producer_pyproject, encoding="utf-8")
    (producer_dir / ".github" / "workflows").mkdir(parents=True)
    (producer_dir / ".github" / "workflows" / "autofix-versions.env").write_text(
        _env_text(ruff="0.17.7", mypy="2.4.1"), encoding="utf-8"
    )
    (producer_dir / "requirements.lock").write_text(
        _lock_text(ruff="0.17.7", mypy="2.4.1"), encoding="utf-8"
    )
    old_producer_sha = _commit_all(producer_dir, "initial producer pins")

    (consumer_dir / "pyproject.toml").write_text(
        _pyproject_text("consumer-app", ruff="0.17.7", mypy="2.4.1"), encoding="utf-8"
    )
    (consumer_dir / ".github" / "workflows").mkdir(parents=True)
    (consumer_dir / ".github" / "workflows" / "autofix-versions.env").write_text(
        _env_text(ruff="0.17.7", mypy="2.4.1"), encoding="utf-8"
    )
    (consumer_dir / "requirements.lock").write_text(
        _lock_text(ruff="0.17.7", mypy="2.4.1"), encoding="utf-8"
    )
    workflow_path = consumer_dir / pair.workflow_path
    workflow_path.parent.mkdir(parents=True, exist_ok=True)
    workflow_path.write_text(
        _smoke_workflow_text(pair.producer_repo, pair.pin_env_key, old_producer_sha),
        encoding="utf-8",
    )
    old_snapshot = consumer_dir / pair.snapshot_dir / old_producer_sha / pair.snapshot_filename
    old_snapshot.parent.mkdir(parents=True, exist_ok=True)
    old_snapshot.write_text(old_producer_pyproject, encoding="utf-8")

    doc_mirror = consumer_dir / pair.doc_mirrors[0]
    doc_mirror.parent.mkdir(parents=True, exist_ok=True)
    doc_mirror.write_text(
        f"| Current | `.github/workflows/cross-repo-smoke.yml` pins `{old_producer_sha}` |\n"
        f"| Historical | Preserved baseline `{old_producer_sha}` (unchanged) |\n",
        encoding="utf-8",
    )
    _commit_all(consumer_dir, "initial consumer pins")

    # New canonical wave pins (ruff 0.17.7 -> 0.17.8, mypy 2.4.1 -> 2.5.0).
    wave_env = tmp_path / "wave-autofix-versions.env"
    wave_env.write_text(_env_text(ruff="0.17.8", mypy="2.5.0"), encoding="utf-8")

    def fetch_from_producer_git(repo: str, ref: str) -> str:
        assert repo == pair.producer_repo
        return _git(producer_dir, "show", f"{ref}:pyproject.toml") + "\n"

    def resolve_producer_main(repo: str) -> str:
        assert repo == pair.producer_repo
        return _git(producer_dir, "rev-parse", "refs/heads/main")

    # Stage 1: deliver producer PR branch (NOT yet merged onto producer main).
    _git(producer_dir, "checkout", "--quiet", "-b", "deps/sync-dev-versions-wave1")
    (producer_dir / ".github" / "workflows" / "autofix-versions.env").write_text(
        wave_env.read_text(encoding="utf-8"), encoding="utf-8"
    )
    subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "sync_dev_dependencies.py"),
            "--apply",
            "--pin-file",
            str(wave_env),
        ],
        cwd=producer_dir,
        check=True,
        capture_output=True,
        text=True,
    )
    _commit_all(producer_dir, "deps: sync dev tool versions")
    _git(producer_dir, "checkout", "--quiet", "main")

    # Sync consumer pins while producer main is still at old_producer_sha.
    (consumer_dir / ".github" / "workflows" / "autofix-versions.env").write_text(
        wave_env.read_text(encoding="utf-8"), encoding="utf-8"
    )
    subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "sync_dev_dependencies.py"),
            "--apply",
            "--pin-file",
            str(wave_env),
        ],
        cwd=consumer_dir,
        check=True,
        capture_output=True,
        text=True,
    )

    deferred_touched: list[str] = []
    deferred_status = pairing.pair_consumer(
        consumer_repo=pair.consumer_repo,
        consumer_root=consumer_dir,
        pairs=pairs,
        fetch_file=fetch_from_producer_git,
        resolve_default_head=resolve_producer_main,
        touched=deferred_touched,
    )
    assert deferred_status == pairing.EXIT_DEFERRED
    assert deferred_touched == []
    assert pairing.read_pinned_ref(workflow_path.read_text(encoding="utf-8"), pair) == (
        old_producer_sha
    )

    # Stage 2: producer pin PR merges onto producer main, then paired consumer runs.
    _git(producer_dir, "merge", "--quiet", "--ff-only", "deps/sync-dev-versions-wave1")
    new_producer_sha = _git(producer_dir, "rev-parse", "refs/heads/main")
    assert new_producer_sha != old_producer_sha

    paired_touched: list[str] = []
    paired_status = pairing.pair_consumer(
        consumer_repo=pair.consumer_repo,
        consumer_root=consumer_dir,
        pairs=pairs,
        fetch_file=fetch_from_producer_git,
        resolve_default_head=resolve_producer_main,
        touched=paired_touched,
    )
    assert paired_status == 0

    # Assert pins, pinned revision, snapshot, and doc mirror all agree afterwards.
    assert (
        pairing.read_pinned_ref(workflow_path.read_text(encoding="utf-8"), pair) == new_producer_sha
    )
    new_snapshot = consumer_dir / pair.snapshot_dir / new_producer_sha / pair.snapshot_filename
    assert new_snapshot.is_file()
    assert old_snapshot.is_file()
    assert new_snapshot.read_text(encoding="utf-8") == fetch_from_producer_git(
        pair.producer_repo, new_producer_sha
    )

    consumer_pyproject = (consumer_dir / "pyproject.toml").read_text(encoding="utf-8")
    consumer_lock = (consumer_dir / "requirements.lock").read_text(encoding="utf-8")
    assert (
        pairing.find_pin_conflicts(consumer_pyproject, new_snapshot.read_text(encoding="utf-8"))
        == []
    )
    assert (
        pairing.find_lock_conflicts(consumer_lock, new_snapshot.read_text(encoding="utf-8")) == []
    )
    assert "ruff==0.17.8" in consumer_pyproject
    assert "mypy==2.5.0" in consumer_pyproject
    assert "ruff==0.17.8" in consumer_lock
    assert "mypy==2.5.0" in consumer_lock

    mirror_lines = doc_mirror.read_text(encoding="utf-8").splitlines()
    assert new_producer_sha in mirror_lines[0]
    assert old_producer_sha in mirror_lines[1]

    expected_touched = [
        pair.workflow_path,
        f"{pair.snapshot_dir}/{new_producer_sha}/{pair.snapshot_filename}",
        pair.doc_mirrors[0],
    ]
    assert paired_touched == expected_touched


def test_maint52_workflow_orders_producers_before_paired_consumers_and_preserves_frozen_source() -> (
    None
):
    text = MAINT52_WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)

    assert workflow["permissions"] == {"contents": "read"}
    jobs = workflow["jobs"]
    assert "sync" in jobs
    assert "sync-paired" in jobs
    assert jobs["sync-paired"]["needs"] == ["prepare", "sync"]
    assert jobs["summary"]["needs"] == ["prepare", "sync", "sync-paired"]
    assert int(jobs["sync-paired"]["env"]["DELIVERY_LEASE_HOURS"]) == int(
        jobs["sync"]["env"]["DELIVERY_LEASE_HOURS"]
    )

    # Frozen-source contract: prepare checks out settled source, hashes/uploads pairing
    # inputs only when both are present, and rejects partial layouts.
    assert "Resolve pairing layout at settled source" in text
    assert "refusing ambiguous layout" in text
    assert 'echo "mode=legacy" >> "$GITHUB_OUTPUT"' in text
    assert 'if [ "$PAIRING_MODE" = "paired" ]; then' in text
    assert "config/consumer_dev_pin_pairs.json" in text
    assert "scripts/pair_dev_pin_wave.py" in text
    assert text.count("ref: ${{ inputs.source_sha || github.sha }}") == 2
    assert "python scripts/pair_dev_pin_wave.py plan" in text
    assert "python ../scripts/pair_dev_pin_wave.py pair" in text
    assert 'if [ "$pair_status" -eq 3 ]; then' in text
    assert "git add --pathspec-from-file=../pair_touched.txt" in text
    assert "env:\n          MATRIX_REPO: ${{ matrix.repo }}" in text


def _download_artifact_names(job: dict) -> list[str]:
    names: list[str] = []
    for step in job.get("steps", []):
        uses = step.get("uses", "")
        if "download-artifact" not in uses:
            continue
        names.append(step["with"]["name"])
    return names


def test_maint52_sync_artifact_upload_and_download_names_are_paired() -> None:
    """Prepare must not upload two artifacts with the same name (Actions 409)."""
    workflow = yaml.safe_load(MAINT52_WORKFLOW.read_text(encoding="utf-8"))
    prepare_steps = workflow["jobs"]["prepare"]["steps"]
    upload_names = [
        step["with"]["name"] for step in prepare_steps if "upload-artifact" in step.get("uses", "")
    ]
    assert upload_names == [SYNC_SCRIPT_ARTIFACT, SYNC_PAIRING_ARTIFACT]
    assert len(upload_names) == len(set(upload_names))

    assert _download_artifact_names(workflow["jobs"]["sync"]) == [SYNC_SCRIPT_ARTIFACT]
    assert set(_download_artifact_names(workflow["jobs"]["sync-paired"])) == {
        SYNC_SCRIPT_ARTIFACT,
        SYNC_PAIRING_ARTIFACT,
    }


def test_commit_available_separates_absent_commits_from_git_errors(tmp_path: Path) -> None:
    head = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"], text=True
    ).strip()
    assert _commit_available(head)
    assert not _commit_available("0123456789" * 4)
    with pytest.raises(AssertionError, match="exit code 128"):
        _commit_available(head, repo=tmp_path / "not-a-repository")


def test_commit_available_raises_when_a_partial_clone_cannot_fetch(tmp_path: Path) -> None:
    partial = tmp_path / "partial"
    subprocess.run(["git", "init", "-q", str(partial)], check=True)
    for key, value in {
        "core.repositoryformatversion": "1",
        "extensions.partialClone": "origin",
        "remote.origin.url": (tmp_path / "missing-remote").as_uri(),
        "remote.origin.promisor": "true",
        "remote.origin.partialclonefilter": "blob:none",
    }.items():
        subprocess.run(["git", "-C", str(partial), "config", key, value], check=True)
    with pytest.raises(AssertionError, match="git cat-file -e"):
        _commit_available("0123456789" * 4, repo=partial)


def test_legacy_frozen_source_wave_hash_red_then_fixed() -> None:
    """Pre-pairing source commits must keep the two-input hash; four-input hash is invalid."""
    legacy = LEGACY_PAIRING_SOURCE_SHA
    if not _commit_available(legacy):
        pytest.skip(f"{legacy} not available (shallow clone or missing ref)")
    for rel in PAIRED_WAVE_HASH_INPUTS[2:]:
        assert not _object_exists_at(legacy, rel), f"unexpected {rel} at legacy source {legacy}"

    legacy_paths = _git_show_paths(legacy, *WAVE_HASH_INPUTS)
    paired_paths = _git_show_paths("HEAD", *PAIRED_WAVE_HASH_INPUTS)

    red = subprocess.run(
        ["sha256sum", *[str(p) for p in legacy_paths], "/no/such/pair_dev_pin_wave.py"],
        capture_output=True,
        text=True,
    )
    assert red.returncode != 0

    legacy_hash = _nested_sha256(legacy_paths)
    assert len(legacy_hash) == 64

    paired_hash = _nested_sha256(paired_paths)
    assert len(paired_hash) == 64
    assert paired_hash != legacy_hash


def test_config_drives_pairing_with_no_repo_names_in_code() -> None:
    config = json.loads(PAIR_CONFIG.read_text(encoding="utf-8"))
    assert config["schema"] == pairing.SCHEMA
    assert config["version"] == 1
    assert len(config["pairs"]) >= 1

    forbidden_literals = (
        "Travel-Plan-Permission",
        "trip-planner",
        "TPP_PINNED_REF",
        "tpp_dev_pins",
    )
    for source_path in (PAIR_SCRIPT, MAINT52_WORKFLOW):
        body = source_path.read_text(encoding="utf-8")
        for literal in forbidden_literals:
            assert literal not in body, f"{source_path} must not hardcode {literal!r}"


def test_pair_defers_on_lockfile_runtime_conflict_including_hashed_locks(tmp_path: Path) -> None:
    pair = pairing.load_pairs(PAIR_CONFIG)[0]
    old_sha = "a" * 40
    new_sha = "b" * 40

    (tmp_path / "pyproject.toml").write_text(
        _pyproject_text("consumer-app", ruff="0.17.8", mypy="2.5.0"), encoding="utf-8"
    )
    (tmp_path / "requirements.lock").write_text(
        "ruff==0.17.8 \\\n"
        "    --hash=sha256:0000000000000000000000000000000000000000000000000000000000000000\n"
        "mypy==2.5.0 --hash=sha256:1111111111111111111111111111111111111111111111111111111111111111\n"
        "opentelemetry-api==1.45.3 \\\n"
        "    --hash=sha256:2222222222222222222222222222222222222222222222222222222222222222\n",
        encoding="utf-8",
    )
    workflow_path = tmp_path / pair.workflow_path
    workflow_path.parent.mkdir(parents=True)
    workflow_path.write_text(
        _smoke_workflow_text(pair.producer_repo, pair.pin_env_key, old_sha),
        encoding="utf-8",
    )

    producer_pyprojects = {
        old_sha: _pyproject_text("producer-app", ruff="0.17.7", mypy="2.4.1"),
        new_sha: _pyproject_text(
            "producer-app",
            ruff="0.17.8",
            mypy="2.5.0",
            extra_runtime="opentelemetry-api>=1.46,<1.47",
        ),
    }
    touched: list[str] = []
    status = pairing.pair_consumer(
        consumer_repo=pair.consumer_repo,
        consumer_root=tmp_path,
        pairs=[pair],
        fetch_file=lambda _repo, ref: producer_pyprojects[ref],
        resolve_default_head=lambda _repo: new_sha,
        touched=touched,
    )
    assert status == pairing.EXIT_DEFERRED
    assert touched == []
    assert pairing.read_pinned_ref(workflow_path.read_text(encoding="utf-8"), pair) == old_sha


def test_read_pinned_ref_rejects_job_and_step_env_shadowing() -> None:
    pair = pairing.load_pairs(PAIR_CONFIG)[0]
    sha_a = "1" * 40
    sha_b = "2" * 40

    job_shadowed = (
        "name: Cross-Repo Smoke\n"
        "env:\n"
        f"  {pair.pin_env_key}: {sha_a}\n"
        "jobs:\n"
        "  smoke:\n"
        "    env:\n"
        f"      {pair.pin_env_key}: {sha_b}\n"
        "    steps:\n"
        "      - uses: actions/checkout@v7\n"
        "        with:\n"
        f"          repository: {pair.producer_repo}\n"
        f"          ref: ${{{{ env.{pair.pin_env_key} }}}}\n"
    )
    with pytest.raises(ValueError, match="shadowed"):
        pairing.read_pinned_ref(job_shadowed, pair)

    step_shadowed = (
        "name: Cross-Repo Smoke\n"
        "env:\n"
        f"  {pair.pin_env_key}: {sha_a}\n"
        "jobs:\n"
        "  smoke:\n"
        "    steps:\n"
        "      - uses: actions/checkout@v7\n"
        "        env:\n"
        f"          {pair.pin_env_key}: {sha_b}\n"
        "        with:\n"
        f"          repository: {pair.producer_repo}\n"
        f"          ref: ${{{{ env.{pair.pin_env_key} }}}}\n"
    )
    with pytest.raises(ValueError, match="shadowed"):
        pairing.read_pinned_ref(step_shadowed, pair)


def test_cli_plan_and_pair_touched_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pair = pairing.load_pairs(PAIR_CONFIG)[0]
    assert (
        pairing.main(
            [
                "plan",
                "--config",
                str(PAIR_CONFIG),
                "--repos",
                f"{pair.consumer_repo},{pair.producer_repo}",
            ]
        )
        == 0
    )
    planned = json.loads(capsys.readouterr().out)
    assert planned == {
        "primary_repos": [pair.producer_repo],
        "paired_repos": [pair.consumer_repo],
        "ordered_repos": [pair.producer_repo, pair.consumer_repo],
    }

    old_sha = "c" * 40
    new_sha = "d" * 40
    (tmp_path / "pyproject.toml").write_text(
        _pyproject_text("consumer-app", ruff="0.17.8", mypy="2.5.0"), encoding="utf-8"
    )
    workflow_path = tmp_path / pair.workflow_path
    workflow_path.parent.mkdir(parents=True)
    workflow_path.write_text(
        _smoke_workflow_text(pair.producer_repo, pair.pin_env_key, old_sha),
        encoding="utf-8",
    )

    # First: deferred run writes an empty manifest and exits 3.
    monkeypatch.setattr(
        pairing,
        "gh_fetch_pyproject",
        lambda _repo, _ref: _pyproject_text("producer-app", ruff="0.17.7", mypy="2.4.1"),
    )
    monkeypatch.setattr(pairing, "gh_resolve_default_head", lambda _repo: old_sha)
    touched_file = tmp_path / "touched.txt"
    assert (
        pairing.main(
            [
                "pair",
                "--config",
                str(PAIR_CONFIG),
                "--repo",
                pair.consumer_repo,
                "--consumer-root",
                str(tmp_path),
                "--touched-out",
                str(touched_file),
            ]
        )
        == pairing.EXIT_DEFERRED
    )
    assert touched_file.is_file()
    assert touched_file.read_text(encoding="utf-8") == ""

    # Second: producer HEAD advances and co-resolves -> exits 0 and writes touched paths.
    monkeypatch.setattr(
        pairing,
        "gh_fetch_pyproject",
        lambda _repo, ref: _pyproject_text(
            "producer-app",
            ruff="0.17.8" if ref == new_sha else "0.17.7",
            mypy="2.5.0" if ref == new_sha else "2.4.1",
        ),
    )
    monkeypatch.setattr(pairing, "gh_resolve_default_head", lambda _repo: new_sha)
    assert (
        pairing.main(
            [
                "pair",
                "--config",
                str(PAIR_CONFIG),
                "--repo",
                pair.consumer_repo,
                "--consumer-root",
                str(tmp_path),
                "--touched-out",
                str(touched_file),
            ]
        )
        == 0
    )
    assert touched_file.read_text(encoding="utf-8").splitlines() == [
        pair.workflow_path,
        f"{pair.snapshot_dir}/{new_sha}/{pair.snapshot_filename}",
    ]
