#!/usr/bin/env python3
"""Download Maint 89 corpus-trial artifacts for blind session adjudication.

After a ``corpus_adjudicator: session`` dispatch judges every case, ratings still happen
outside Actions (``docs/ops/VERIFIER_SHADOW.md``). This helper pulls the shard JSON
artifacts from a workflow run and can emit blind prompts for the next step.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

SHARD_ARTIFACT_PREFIX = "verifier-shadow-corpus-"


def build_download_argv(*, run_id: str, dest: Path) -> list[str]:
    if not str(run_id).strip().isdigit():
        raise ValueError("run_id must be a numeric Actions run id")
    if not dest.name:
        raise ValueError("dest must be a non-empty path")
    return ["gh", "run", "download", str(run_id).strip(), "-D", str(dest)]


def discover_record_paths(dest: Path) -> list[Path]:
    """Return corpus shard record files under ``dest`` (artifact layout may nest)."""
    paths = sorted(dest.glob("**/corpus-*.json"))
    usable: list[Path] = []
    for path in paths:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(payload, list):
            usable.append(path)
    return usable


def run_download(
    argv: Sequence[str],
    *,
    dry_run: bool,
    gh_executable: str = "gh",
) -> int:
    cmd = list(argv)
    cmd[0] = gh_executable
    if dry_run:
        print(subprocess.list2cmdline(cmd))
        return 0
    proc = subprocess.run(cmd, check=False)
    return int(proc.returncode)


def prepare_prompts(record_paths: Sequence[Path], out_dir: Path) -> int:
    from tools import verifier_shadow_corpus as corpus

    cases = corpus.corpus_cases()
    every = [r for path in record_paths for r in json.loads(path.read_text(encoding="utf-8"))]
    count = corpus.write_prompts(every, cases, out_dir)
    print(f"wrote {count} blind prompt(s) to {out_dir}")
    return 0


def print_session_followup(
    record_paths: Sequence[Path],
    run_id: str,
    *,
    provider: str | None,
    model_id: str | None,
) -> None:
    joined = " ".join(f'"{p}"' for p in record_paths)
    prov = (provider or "").strip() or "<provider>"
    mid = (model_id or "").strip() or "<model-id>"
    print(
        "\nNext (after filling blind answers under prompts/):\n"
        f"  python -m tools.verifier_shadow_corpus apply {joined} \\\n"
        "    --answers <answers-dir> --adjudicator <model-that-wrote-answers>\n"
        f"  python -m tools.verifier_shadow_corpus report {joined} \\\n"
        f"    --markdown maint-89-run-{run_id}-report.md "
        f"--json maint-89-run-{run_id}-report.json\n"
        "When the report shows **MEETS**, advance config/model_registry.json:\n"
        "  python tools/apply_verifier_corpus_registry_promotion.py \\\n"
        f"    --report-json maint-89-run-{run_id}-report.json --run-id {run_id} \\\n"
        f"    --provider {prov} --model-id {mid} --write\n"
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-id",
        required=True,
        help="GitHub Actions run id from maint-89-verifier-shadow-report (corpus dispatch)",
    )
    parser.add_argument(
        "--dest",
        type=Path,
        default=None,
        help="Directory for downloaded artifacts (default: ./maint-89-corpus-<run-id>)",
    )
    parser.add_argument(
        "--prepare-prompts",
        type=Path,
        default=None,
        metavar="DIR",
        help="After download, write blind session adjudication prompts to DIR",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print gh download command only")
    parser.add_argument(
        "--provider",
        default=None,
        help="Provider for apply_verifier_corpus_registry_promotion (follow-up text only)",
    )
    parser.add_argument(
        "--model-id",
        default=None,
        help="Promoted model_id for apply_verifier_corpus_registry_promotion (follow-up text only)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    dest = args.dest or Path(f"maint-89-corpus-{args.run_id}")
    if shutil.which("gh") is None and not args.dry_run:
        print("gh CLI not found on PATH", file=sys.stderr)
        return 2

    try:
        cmd = build_download_argv(run_id=args.run_id, dest=dest)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    rc = run_download(cmd, dry_run=args.dry_run)
    if rc != 0 or args.dry_run:
        return rc

    record_paths = discover_record_paths(dest)
    if not record_paths:
        names = sorted(p.name for p in dest.glob("**/*") if p.is_file())
        print(
            f"no corpus-*.json shard records under {dest}; files: {names!r}",
            file=sys.stderr,
        )
        return 2

    print(f"found {len(record_paths)} corpus shard file(s) under {dest}")
    if args.prepare_prompts is not None:
        prepare_prompts(record_paths, args.prepare_prompts)
    print_session_followup(
        record_paths,
        args.run_id,
        provider=args.provider,
        model_id=args.model_id,
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
