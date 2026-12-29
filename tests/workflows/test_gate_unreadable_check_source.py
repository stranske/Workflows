"""Gate summary must run the unreadable-workflow checker from base.ref, not PR head."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import yaml

ROOT = Path(__file__).resolve().parents[2]
GATE_WORKFLOW = ROOT / ".github/workflows/pr-00-gate.yml"
STEP_NAME = "Reject unreadable changed workflows"
UNREADABLE_CHECKOUT_FILES = (
    "scripts/__init__.py",
    "scripts/api_client.py",
    "scripts/check_unreadable_workflows.py",
    "scripts/workflow_startup_failure_diagnostic.py",
)


def _summary_checkouts_before_step() -> tuple[dict, list[dict]]:
    workflow = yaml.safe_load(GATE_WORKFLOW.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["summary"]["steps"]
    step = next(item for item in steps if item.get("name") == STEP_NAME)
    index = steps.index(step)
    checkouts = [
        item
        for item in steps[:index]
        if isinstance(item.get("uses"), str) and item["uses"].startswith("actions/checkout")
    ]
    return step, checkouts


def _sparse_lines(checkout: dict) -> list[str]:
    raw = str((checkout.get("with") or {}).get("sparse-checkout") or "")
    return [line.strip() for line in raw.splitlines() if line.strip()]


def _ref_expression(checkout: dict) -> str:
    return str((checkout.get("with") or {}).get("ref") or "")


def _copy_sparse_paths(source_root: Path, workspace: Path, patterns: list[str]) -> None:
    for pattern in patterns:
        original = source_root / pattern
        target = workspace / pattern
        target.parent.mkdir(parents=True, exist_ok=True)
        if original.is_dir():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(original, target)
        else:
            shutil.copyfile(original, target)


class _GithubApiStandIn:
    def __init__(self) -> None:
        self._responses: dict[str, bytes] = {}
        self._server: ThreadingHTTPServer | None = None

    def set_json(self, path: str, payload: object) -> None:
        self._responses[path] = json.dumps(payload).encode("utf-8")

    def start(self) -> str:
        responses = self._responses

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: object) -> None:
                return None

            def do_GET(self) -> None:
                body = responses.get(urlparse(self.path).path, b"")
                status = 200 if body else 404
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                if body:
                    self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self._server = server
        return f"http://127.0.0.1:{port}"

    def close(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()


def _python_shim(directory: Path) -> Path:
    shim = directory / "python"
    shim.write_text(
        "#!/usr/bin/env python3\n"
        "import os\n"
        "import runpy\n"
        "import sys\n"
        "from pathlib import Path\n\n"
        f"REAL = {sys.executable!r}\n\n"
        "def main() -> None:\n"
        "    if (\n"
        "        len(sys.argv) >= 2\n"
        "        and sys.argv[1].endswith('check_unreadable_workflows.py')\n"
        "        and '.gate-base' in Path(sys.argv[1]).as_posix()\n"
        "    ):\n"
        "        script = Path(sys.argv[1])\n"
        "        if not script.is_file():\n"
        "            os.execv(REAL, [REAL, *sys.argv[1:]])\n"
        "        script = script.resolve()\n"
        "        root = script.parents[1]\n"
        "        sys.path.insert(0, str(root))\n"
        "        import scripts.api_client as ac\n"
        "        ac.GITHUB_API = os.environ['GATE_MOCK_GITHUB_API'].rstrip('/')\n"
        "        sys.argv = [str(script), *sys.argv[2:]]\n"
        "        runpy.run_path(str(script), run_name='__main__')\n"
        "        return\n"
        "    os.execv(REAL, [REAL, *sys.argv[1:]])\n\n"
        "if __name__ == '__main__':\n"
        "    main()\n",
        encoding="utf-8",
    )
    shim.chmod(0o755)
    return shim


def test_unreadable_check_runs_when_head_lacks_script(tmp_path: Path) -> None:
    """The summary step must succeed when helpers omit the checker but base.ref supplies it."""
    step, checkouts = _summary_checkouts_before_step()
    assert checkouts, "expected at least one checkout before the unreadable-workflow step"
    assert any(
        str((checkout.get("with") or {}).get("path") or "") == ".gate-base"
        for checkout in checkouts
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()

    for checkout in checkouts:
        ref_expr = _ref_expression(checkout)
        patterns = _sparse_lines(checkout)
        destination = workspace / str((checkout.get("with") or {}).get("path") or ".")
        if destination.name == ".gate-base" and "base.ref" in ref_expr:
            _copy_sparse_paths(ROOT, destination, list(UNREADABLE_CHECKOUT_FILES))
            continue
        if patterns:
            deliver = [p for p in patterns if p not in UNREADABLE_CHECKOUT_FILES]
            _copy_sparse_paths(ROOT, destination, deliver)

    standin = _GithubApiStandIn()
    standin.set_json(
        "/repos/stranske/Workflows/pulls/6589/files",
        [{"filename": "docs/README.md"}],
    )
    api_root = standin.start()

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    python_shim = _python_shim(bin_dir)

    pr = {
        "number": 6589,
        "head": {
            "sha": "a" * 40,
            "ref": "orch/issue-6589",
            "repo": {"full_name": "stranske/Workflows"},
        },
        "base": {"ref": "main", "repo": {"full_name": "stranske/Workflows"}},
    }
    result = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", step["run"]],
        cwd=workspace,
        text=True,
        capture_output=True,
        env={
            **os.environ,
            "GATE_MOCK_GITHUB_API": api_root,
            "GH_TOKEN": "gate-test-token",
            "GATE_PR_JSON": json.dumps(pr),
            "GITHUB_REPOSITORY": "stranske/Workflows",
            "PATH": os.pathsep.join([str(python_shim.parent), os.environ["PATH"]]),
        },
    )
    standin.close()

    assert result.returncode == 0, result.stderr + result.stdout
    assert "warning" not in result.stderr.lower(), result.stderr
