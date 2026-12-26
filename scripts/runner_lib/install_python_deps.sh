#!/usr/bin/env bash
# Install the target repository's Python dependencies for an agent runner round.
# Shared by every reusable-*-run.yml "Install Python dependencies" step (stranske/Workflows#6144);
# run from the target checkout root. Writes `error=` to $GITHUB_OUTPUT on failure.
set -euo pipefail
# A failed install must name its cause in the round summary (stranske/Workflows#5901):
# pip's first ERROR: line becomes this step's `error` output, which "Summarize setup
# failure" passes on when the agent never runs.
install_error=""
run_pip() {
  local err="${RUNNER_TEMP:-/tmp}/install-python-pip.err" status=0
  python -m pip "$@" 2>"$err" || status=$?
  cat "$err" >&2
  if [ "$status" -ne 0 ]; then
    install_error="$(grep -m1 '^ERROR:' "$err" | cut -c1-300 || true)"
    install_error="${install_error:-pip $1 exited with status $status}"
  fi
  return "$status"
}
write_install_error() {
  local rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "error=${install_error:-Install Python dependencies failed with status $rc}" \
      >> "$GITHUB_OUTPUT"
  fi
}
trap write_install_error EXIT
run_pip install --upgrade pip
if [ -f requirements.txt ]; then
  run_pip install -r requirements.txt
else
  echo "requirements.txt not found; skipping base requirements install."
fi

if [ -f requirements-dev.txt ]; then
  run_pip install -r requirements-dev.txt
else
  echo "requirements-dev.txt not found; skipping dev requirements file."
fi

if [ -f tools/requirements.txt ]; then
  run_pip install -r tools/requirements.txt
else
  echo "tools/requirements.txt not found; skipping tools requirements."
fi

if [ -f scripts/requirements.txt ]; then
  run_pip install -r scripts/requirements.txt
else
  echo "scripts/requirements.txt not found; skipping scripts requirements."
fi

# GATED ON A DECLARED DISTRIBUTION, not on the file's presence. `[ -f pyproject.toml ]`
# is true for a repo that uses pyproject.toml purely as TOOL CONFIG (ruff/mypy/pytest
# settings, no `[project]`, no build backend) -- a shape this fleet actively supports and
# `reusable-10-ci-python.yml` already guards for with the same helper below. On such a
# repo `pip install -e .` does not fail loudly; setuptools runs a legacy build and emits
# `UNKNOWN.egg-info/` beside the sources, so CI believes it installed the project and has
# in fact installed something anonymous. Observed on stranske/Orchestrator 2026-08-24,
# where the agent run's own `git add -A` then COMMITTED all four generated files to the
# PR. Two costs, one silent: wasted install time on every agent run, and build debris in
# the working tree of a job that stages whatever it finds.
pyproject_declares_distribution() {
  [ -f pyproject.toml ] || return 1
  grep -Eq \
    '^[[:space:]]*\[[[:space:]]*(project|build-system|tool\.poetry)[[:space:]]*\]' \
    pyproject.toml
}

if pyproject_declares_distribution || [ -f setup.cfg ] || [ -f setup.py ]; then
  run_pip install -e ".[dev]" || run_pip install -e .
elif [ -f pyproject.toml ]; then
  echo "pyproject.toml present but declares no distribution ([project]/[build-system]/" \
       "[tool.poetry]) and no setup.py/setup.cfg; skipping editable install."
fi
