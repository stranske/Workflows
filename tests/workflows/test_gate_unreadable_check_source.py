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
UNREADABLE_CHECKOUT_FILES = frozenset(
    {
        "scripts/__init__.py",
        "scripts/api_client.py",
        "scripts/check_unreadable_workflows.py",
        "scripts/workflow_startup_failure_diagnostic.py",
    }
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


def _is_base_ref_checkout(ref_expr: str) -> bool:
    return "base.ref" in ref_expr and "base.sha" not in ref_expr and "head.sha" not in ref_expr


def _copy_sparse_paths(
    source_root: Path,
    workspace: Path,
    patterns: list[str],
    *,
    exclude: frozenset[str] = frozenset(),
) -> None:
    for pattern in patterns:
        norm = pattern.strip("/")
        if norm in exclude:
            continue
        original = source_root / norm
        target = workspace / norm
        if original.is_dir():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(original, target)
            for rel in exclude:
                candidate = workspace / rel
                if candidate.is_file():
                    candidate.unlink()
        elif original.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original, target)


class _GithubApiStandIn:
    def __init__(self) -> None:
        self._responses: dict[str, bytes] = {}
        self.requested_paths: list[str] = []
        self._server: ThreadingHTTPServer | None = None

    def set_json(self, path: str, payload: object) -> None:
        self._responses[path] = json.dumps(payload).encode("utf-8")

    def start(self) -> str:
        responses = self._responses
        requested_paths = self.requested_paths

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: object) -> None:
                return None

            def do_GET(self) -> None:
                req_path = urlparse(self.path).path
                requested_paths.append(req_path)
                body = responses.get(req_path, b"")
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
        f"#!{sys.executable}\n"
        "import os\n"
        "import runpy\n"
        "import sys\n"
        "from pathlib import Path\n\n"
        f"REAL = {sys.executable!r}\n\n"
        "def main() -> None:\n"
        "    if len(sys.argv) >= 2 and sys.argv[1].endswith('check_unreadable_workflows.py'):\n"
        "        script = Path(sys.argv[1])\n"
        "        if not script.is_file():\n"
        "            os.execv(REAL, [REAL, *sys.argv[1:]])\n"
        "        mock_api = os.environ['GATE_MOCK_GITHUB_API'].rstrip('/')\n"
        "        import requests\n"
        "        orig_request = requests.request\n"
        "        def patched_request(method, url, *args, **kwargs):\n"
        "            if isinstance(url, str) and url.startswith('https://api.github.com'):\n"
        "                url = mock_api + url[len('https://api.github.com'):]\n"
        "            return orig_request(method, url, *args, **kwargs)\n"
        "        requests.request = patched_request\n"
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
    """The summary step succeeds when head/base.sha lack the checker and base.ref supplies it."""
    step, checkouts = _summary_checkouts_before_step()
    assert checkouts, "expected at least one checkout before the unreadable-workflow step"

    workspace = tmp_path / "workspace"
    workspace.mkdir()

    for checkout in checkouts:
        checkout_if = checkout.get("if")
        if checkout_if is not None and checkout_if != step.get("if"):
            continue
        ref_expr = _ref_expression(checkout)
        patterns = _sparse_lines(checkout)
        destination = (workspace / str((checkout.get("with") or {}).get("path") or ".")).resolve()
        destination.relative_to(workspace.resolve())
        if _is_base_ref_checkout(ref_expr):
            _copy_sparse_paths(ROOT, destination, patterns)
        elif patterns:
            _copy_sparse_paths(ROOT, destination, patterns, exclude=UNREADABLE_CHECKOUT_FILES)

    standin = _GithubApiStandIn()
    standin.set_json(
        "/repos/stranske/Workflows/pulls/6589/files",
        [{"filename": ".github/workflows/pr-00-gate.yml"}],
    )
    standin.set_json(
        "/repos/stranske/Workflows/actions/runs",
        {
            "workflow_runs": [
                {
                    "path": ".github/workflows/pr-00-gate.yml",
                    "name": "Gate",
                    "conclusion": "success",
                    "created_at": "2026-12-29T00:00:00Z",
                    "html_url": "https://github.com/stranske/Workflows/actions/runs/1",
                }
            ]
        },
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
        "base": {
            "ref": "main",
            "sha": "b" * 40,
            "repo": {"full_name": "stranske/Workflows"},
        },
    }
    try:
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
                "WORKFLOW_SWEEP_PACE_SECONDS": "0",
                "PATH": os.pathsep.join([str(python_shim.parent), os.environ["PATH"]]),
            },
        )
    finally:
        standin.close()

    assert result.returncode == 0, result.stderr + result.stdout
    assert "warning" not in result.stderr.lower(), result.stderr
    assert "/repos/stranske/Workflows/pulls/6589/files" in standin.requested_paths
    assert "/repos/stranske/Workflows/actions/runs" in standin.requested_paths
