"""Contract tests for Maint 68's twice-weekly cadence, urgent_reason guard, and drift lease."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path

import yaml
from scripts.consumer_sync import check_consumer_sync_drift

REPO_ROOT = Path(__file__).resolve().parents[2]
MAINT_68_PATH = REPO_ROOT / ".github" / "workflows" / "maint-68-sync-consumer-repos.yml"
HEALTH_71_PATH = REPO_ROOT / ".github" / "workflows" / "health-71-sync-health-check.yml"
_HEALTH_71_MAX_AGE_FALLBACK = re.compile(
    r"MAX_AGE_HOURS:\s*\$\{\{\s*inputs\.max_age_hours\s*\|\|\s*(\d+)\s*\}\}"
)

_DOW_NAMES = {
    "sun": 0,
    "sunday": 0,
    "mon": 1,
    "monday": 1,
    "tue": 2,
    "tuesday": 2,
    "wed": 3,
    "wednesday": 3,
    "thu": 4,
    "thursday": 4,
    "fri": 5,
    "friday": 5,
    "sat": 6,
    "saturday": 6,
}


def _load_maint_68() -> dict:
    return yaml.safe_load(MAINT_68_PATH.read_text(encoding="utf-8"))


def _workflow_triggers(doc: dict) -> dict:
    # PyYAML 1.1 parses bare `on:` as boolean True.
    triggers = doc.get("on") if "on" in doc else doc.get(True)
    assert isinstance(triggers, dict), "Maint 68 workflow must declare an `on` mapping"
    return triggers


def _parse_cron_field(field: str, minimum: int, maximum: int, *, is_dow: bool = False) -> list[int]:
    values: set[int] = set()

    def _atom(raw: str) -> int:
        lowered = raw.strip().lower()
        if is_dow and lowered in _DOW_NAMES:
            return _DOW_NAMES[lowered]
        num = int(lowered)
        if is_dow and num == 7:
            return 0
        if not minimum <= num <= maximum:
            raise ValueError(f"Cron value {num} outside [{minimum}, {maximum}]")
        return num

    for token in field.split(","):
        range_part, _, step_part = token.strip().partition("/")
        step = int(step_part) if step_part else 1
        if step <= 0:
            raise ValueError(f"Invalid cron step in {token!r}")
        if range_part == "*":
            start, end = minimum, maximum
        elif "-" in range_part:
            raw_start, raw_end = range_part.split("-", 1)
            start, end = _atom(raw_start), _atom(raw_end)
            if is_dow and end == 0 and start > 0:
                end = 7
        else:
            start = _atom(range_part)
            end = maximum if step_part else start
        for current in range(start, end + 1, step):
            values.add(0 if is_dow and current == 7 else current)
    return sorted(values)


def _longest_weekly_schedule_gap(cron_expressions: list[str]) -> timedelta:
    """Return the longest gap between consecutive weekly cron firings across all entries."""
    week_minutes = 7 * 24 * 60
    firing_minutes: set[int] = set()
    for expr in cron_expressions:
        fields = expr.split()
        assert len(fields) == 5, f"Expected 5-field cron expression, got {expr!r}"
        minute_f, hour_f, dom_f, month_f, dow_f = fields
        assert dom_f == "*" and month_f == "*", f"Expected weekly/daily cron, got {expr!r}"
        minutes = _parse_cron_field(minute_f, 0, 59)
        hours = _parse_cron_field(hour_f, 0, 23)
        days = _parse_cron_field(dow_f, 0, 6, is_dow=True)
        for day in days:
            for hour in hours:
                for minute in minutes:
                    firing_minutes.add(day * 24 * 60 + hour * 60 + minute)
    ordered = sorted(firing_minutes)
    assert ordered, "Schedule must produce at least one firing per week"
    gaps = [ordered[idx + 1] - ordered[idx] for idx in range(len(ordered) - 1)]
    gaps.append(ordered[0] + week_minutes - ordered[-1])
    return timedelta(minutes=max(gaps))


def _cadence_step(doc: dict) -> dict:
    steps = doc["jobs"]["prepare"]["steps"]
    matches = [step for step in steps if step.get("id") == "cadence"]
    assert len(matches) == 1, "Maint 68 prepare job must define a single `cadence` step"
    return matches[0]


def _run_cadence_step(
    *,
    env_overrides: dict[str, str],
    now_iso: str,
    open_prs_by_repo: dict[str, list[dict]] | None = None,
) -> dict:
    """Execute the actual Maint 68 cadence step script under Node with mocked GitHub PRs."""
    assert shutil.which("node"), "Node is required to execute the Maint 68 cadence step"
    doc = _load_maint_68()
    step = _cadence_step(doc)
    script = step["with"]["script"]

    harness = r"""
const path = require('node:path');
const repoRoot = process.env.TEST_REPO_ROOT;
const stepScript = process.env.TEST_STEP_SCRIPT;
const openPrsByRepo = JSON.parse(process.env.TEST_OPEN_PRS || '{}');
const fixedNow = new Date(process.env.TEST_NOW_ISO);
const stepEnv = JSON.parse(process.env.TEST_STEP_ENV);

// Freeze Date.now / new Date() with no args so nextScheduledRun uses fixedNow.
const RealDate = Date;
class FixedDate extends RealDate {
  constructor(...args) {
    if (args.length === 0) {
      super(fixedNow.getTime());
    } else {
      super(...args);
    }
  }
  static now() {
    return fixedNow.getTime();
  }
}
global.Date = FixedDate;

const notices = [];
const summaries = [];
const outputs = {};
const listCalls = [];

const core = {
  notice: (msg) => notices.push(String(msg)),
  warning: () => {},
  info: () => {},
  debug: () => {},
  setOutput: (key, value) => { outputs[key] = String(value); },
  summary: {
    _buf: '',
    addRaw(text) {
      this._buf += String(text);
      return this;
    },
    async write() {
      summaries.push(this._buf);
      this._buf = '';
    },
  },
};

const client = {
  rest: {
    pulls: {
      list: async (params) => params,
    },
  },
  paginate: async (_fn, params) => {
    const full = `${params.owner}/${params.repo}`;
    listCalls.push({ repo: full, head: params.head, state: params.state });
    return openPrsByRepo[full] || [];
  },
};

const customRequire = (request) => {
  if (request.startsWith('./.delivery-tools/')) {
    const resolved = path.join(repoRoot, request.slice('./.delivery-tools/'.length));
    if (resolved.endsWith('github-api-with-retry') || resolved.endsWith('github-api-with-retry.js')) {
      return {
        createTokenAwareRetry: async () => ({
          withRetry: async (op) => op(client),
        }),
      };
    }
    return require(resolved);
  }
  return require(request);
};

// Also ensure workflowPath inside .delivery-tools resolves to the repo workflow file.
const fs = require('node:fs');
const origExistsSync = fs.existsSync;
const origReadFileSync = fs.readFileSync;
const remap = (target) => (
  typeof target === 'string' && target.startsWith('./.delivery-tools/')
    ? path.join(repoRoot, target.slice('./.delivery-tools/'.length))
    : target
);
fs.existsSync = (target) => origExistsSync(remap(target));
fs.readFileSync = (target, ...rest) => origReadFileSync(remap(target), ...rest);

const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
const execute = new AsyncFunction('require', 'github', 'context', 'core', 'process', stepScript);

execute(customRequire, client, {}, core, { env: stepEnv })
  .then(() => {
    process.stdout.write(JSON.stringify({ notices, summaries, outputs, listCalls }));
  })
  .catch((error) => {
    console.error(error);
    process.exit(1);
  });
"""
    result = subprocess.run(
        ["node", "-e", harness],
        env={
            "PATH": "/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin",
            "TEST_REPO_ROOT": str(REPO_ROOT),
            "TEST_STEP_SCRIPT": script,
            "TEST_OPEN_PRS": json.dumps(open_prs_by_repo or {}),
            "TEST_NOW_ISO": now_iso,
            "TEST_STEP_ENV": json.dumps(env_overrides),
        },
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, f"Cadence step failed:\n{result.stderr}"
    return json.loads(result.stdout)


def _candidate_pr(repo: str, number: int, *, source_commit: str, plan_id: str) -> dict:
    record = {
        "schema": "sync-pr-delivery-record/v1",
        "durable_issue_url": "https://github.com/stranske/Workflows/issues/1836",
        "plan_id": plan_id,
        "generation": "gen-1",
        "repository": repo,
        "desired_tree_hash": "d" * 40,
        "source_commit": source_commit,
        "lease_expires_at": "2026-12-30T05:00:00Z",
        "delivery_state": "staging",
    }
    return {
        "number": number,
        "state": "open",
        "user": {"login": "stranske-automation-bot"},
        "head": {"ref": "sync/workflows-candidate", "repo": {"full_name": repo}},
        "base": {"repo": {"full_name": repo}},
        "body": f"<!-- sync-pr-delivery-record:v1 {json.dumps(record)} -->\n",
    }


def _health_71_max_age_hours() -> tuple[int, int]:
    doc = yaml.safe_load(HEALTH_71_PATH.read_text(encoding="utf-8"))
    triggers = doc.get("on") if "on" in doc else doc.get(True)
    assert isinstance(triggers, dict), "Health 71 workflow must declare an `on` mapping"
    dispatch = triggers.get("workflow_dispatch") or {}
    inputs = dispatch.get("inputs") or {}
    max_age_input = inputs.get("max_age_hours") or {}
    default_raw = max_age_input.get("default")
    assert default_raw is not None, "Health 71 must declare workflow_dispatch max_age_hours default"
    default_hours = int(default_raw)

    text = HEALTH_71_PATH.read_text(encoding="utf-8")
    match = _HEALTH_71_MAX_AGE_FALLBACK.search(text)
    assert match, "Health 71 must declare MAX_AGE_HOURS fallback for workflow_dispatch input"
    fallback_hours = int(match.group(1))
    return default_hours, fallback_hours


def test_health_71_age_exceeds_longest_schedule_gap() -> None:
    doc = _load_maint_68()
    triggers = _workflow_triggers(doc)
    schedule_entries = triggers.get("schedule") or []
    crons = [entry["cron"] for entry in schedule_entries if isinstance(entry, dict)]
    assert crons, "Maint 68 workflow must declare at least one schedule cron entry"

    longest_gap = _longest_weekly_schedule_gap(crons)
    min_hours = int(longest_gap.total_seconds() // 3600) + 1
    default_hours, fallback_hours = _health_71_max_age_hours()

    assert default_hours == fallback_hours, (
        f"Health 71 max_age_hours default ({default_hours}) must match "
        f"MAX_AGE_HOURS fallback ({fallback_hours})"
    )
    assert default_hours >= min_hours, (
        f"Health 71 max_age_hours ({default_hours}) must be at least "
        f"one hour beyond the longest Maint 68 schedule gap ({longest_gap}, min {min_hours}h)"
    )
    assert fallback_hours >= min_hours


def test_coverage_age_exceeds_longest_schedule_gap() -> None:
    doc = _load_maint_68()
    triggers = _workflow_triggers(doc)
    schedule_entries = triggers.get("schedule") or []
    crons = [entry["cron"] for entry in schedule_entries if isinstance(entry, dict)]
    assert crons, "Maint 68 workflow must declare at least one schedule cron entry"

    longest_gap = _longest_weekly_schedule_gap(crons)
    coverage_age = check_consumer_sync_drift.SYNC_COVERAGE_MAX_AGE
    assert coverage_age > longest_gap, (
        f"SYNC_COVERAGE_MAX_AGE ({coverage_age}) must exceed "
        f"the longest scheduled Maint 68 gap ({longest_gap})"
    )
    assert crons == ["0 5 * * 1,4"], f"Expected Monday/Thursday 05:00 UTC schedule, got {crons}"
    assert longest_gap == timedelta(hours=96)


def test_new_source_canary_waits_without_reason() -> None:
    doc = _load_maint_68()
    triggers = _workflow_triggers(doc)
    inputs = triggers["workflow_dispatch"]["inputs"]
    assert "urgent_reason" in inputs
    assert inputs["urgent_reason"]["type"] == "string"
    assert inputs["urgent_reason"]["required"] is False

    prepare = doc["jobs"]["prepare"]
    assert prepare["outputs"]["cadence_allowed"] == "${{ steps.cadence.outputs.allowed }}"
    refresh_step = next(step for step in prepare["steps"] if step.get("id") == "refresh")
    assert "steps.cadence.outputs.allowed != 'false'" in refresh_step["if"]
    assert "needs.prepare.outputs.cadence_allowed != 'false'" in doc["jobs"]["sync"]["if"]
    assert "needs.prepare.outputs.cadence_allowed != 'false'" in doc["jobs"]["resolve-alert"]["if"]

    new_sha = "2f87464b" + "0" * 32
    new_plan = "sha256:" + "9" * 64

    # Tuesday afternoon -> next scheduled run is Thursday 05:00 UTC.
    wait_tue = _run_cadence_step(
        env_overrides={
            "EVENT_NAME": "workflow_dispatch",
            "REQUESTED_PHASE": "canary",
            "DRY_RUN": "false",
            "NO_IMPACT_PREVIEW": "false",
            "NATIVE_SCOPE_RUN_ID": "",
            "URGENT_REASON": "",
            "EXPECTED_PLAN_ID": "",
            "REFRESH_KEY": "",
            "SOURCE_COMMIT": new_sha,
            "PLAN_ID": new_plan,
        },
        now_iso="2026-12-22T16:52:00Z",
    )
    assert wait_tue["outputs"]["allowed"] == "false"
    assert wait_tue["outputs"]["next_scheduled_run"] == "2026-12-24T05:00:00Z"
    assert any("Thursday 2026-12-24 05:00 UTC" in line for line in wait_tue["notices"])
    assert any("urgent_reason" in line for line in wait_tue["notices"])
    assert any("Thursday 2026-12-24 05:00 UTC" in summary for summary in wait_tue["summaries"])

    # Draft or untrusted candidate PRs carrying the same source commit must not bypass cadence.
    untrusted_pr = {
        **_candidate_pr(
            "stranske/Travel-Plan-Permission",
            102,
            source_commit=new_sha,
            plan_id=new_plan,
        ),
        "user": {"login": "external-contributor"},
    }
    draft_pr = {
        **_candidate_pr(
            "stranske/Portable-Alpha-Extension-Model",
            103,
            source_commit=new_sha,
            plan_id=new_plan,
        ),
        "draft": True,
    }
    wait_untrusted_and_draft = _run_cadence_step(
        env_overrides={
            "EVENT_NAME": "workflow_dispatch",
            "REQUESTED_PHASE": "canary",
            "DRY_RUN": "false",
            "NO_IMPACT_PREVIEW": "false",
            "NATIVE_SCOPE_RUN_ID": "",
            "URGENT_REASON": "",
            "EXPECTED_PLAN_ID": "",
            "REFRESH_KEY": "",
            "SOURCE_COMMIT": new_sha,
            "PLAN_ID": new_plan,
        },
        now_iso="2026-12-24T05:00:00Z",
        open_prs_by_repo={
            "stranske/Travel-Plan-Permission": [untrusted_pr],
            "stranske/Portable-Alpha-Extension-Model": [draft_pr],
        },
    )
    assert wait_untrusted_and_draft["outputs"]["allowed"] == "false"
    assert wait_untrusted_and_draft["outputs"]["next_scheduled_run"] == "2026-12-28T05:00:00Z"
    assert any(
        "Monday 2026-12-28 05:00 UTC" in line for line in wait_untrusted_and_draft["notices"]
    )

    # Friday morning with whitespace-only reason and only an older open PR -> waits for Monday 05:00 UTC.
    older_pr = _candidate_pr(
        "stranske/Travel-Plan-Permission",
        101,
        source_commit="1" * 40,
        plan_id="sha256:" + "1" * 64,
    )
    wait_fri = _run_cadence_step(
        env_overrides={
            "EVENT_NAME": "workflow_dispatch",
            "REQUESTED_PHASE": "canary",
            "DRY_RUN": "false",
            "NO_IMPACT_PREVIEW": "false",
            "NATIVE_SCOPE_RUN_ID": "",
            "URGENT_REASON": "   ",
            "EXPECTED_PLAN_ID": "",
            "REFRESH_KEY": "",
            "SOURCE_COMMIT": new_sha,
            "PLAN_ID": new_plan,
        },
        now_iso="2026-12-25T10:00:00Z",
        open_prs_by_repo={"stranske/Travel-Plan-Permission": [older_pr]},
    )
    assert wait_fri["outputs"]["allowed"] == "false"
    assert wait_fri["outputs"]["next_scheduled_run"] == "2026-12-28T05:00:00Z"
    assert any("Monday 2026-12-28 05:00 UTC" in line for line in wait_fri["notices"])

    # Setting urgent_reason allows the run and prints the reason in the run summary.
    reason = "Security fix for consumer gate check cannot wait until Monday"
    urgent = _run_cadence_step(
        env_overrides={
            "EVENT_NAME": "workflow_dispatch",
            "REQUESTED_PHASE": "canary",
            "DRY_RUN": "false",
            "NO_IMPACT_PREVIEW": "false",
            "NATIVE_SCOPE_RUN_ID": "",
            "URGENT_REASON": reason,
            "EXPECTED_PLAN_ID": "",
            "REFRESH_KEY": "",
            "SOURCE_COMMIT": new_sha,
            "PLAN_ID": new_plan,
        },
        now_iso="2026-12-25T10:00:00Z",
    )
    assert urgent["outputs"]["allowed"] == "true"
    assert urgent["outputs"]["reason"] == "urgent-reason"
    assert any(reason in summary for summary in urgent["summaries"])
    assert urgent["listCalls"] == []


def test_open_campaign_actions_do_not_need_a_reason() -> None:
    doc = _load_maint_68()
    cadence = _cadence_step(doc)
    assert "github.event_name == 'workflow_dispatch'" in cadence["if"]

    source_sha = "a" * 40
    plan_id = "sha256:" + "b" * 64
    base_env = {
        "EVENT_NAME": "workflow_dispatch",
        "REQUESTED_PHASE": "canary",
        "DRY_RUN": "false",
        "NO_IMPACT_PREVIEW": "false",
        "NATIVE_SCOPE_RUN_ID": "",
        "URGENT_REASON": "",
        "EXPECTED_PLAN_ID": "",
        "REFRESH_KEY": "",
        "SOURCE_COMMIT": source_sha,
        "PLAN_ID": plan_id,
    }

    # 1. Scheduled runs never require urgent_reason.
    scheduled = _run_cadence_step(
        env_overrides={**base_env, "EVENT_NAME": "schedule"},
        now_iso="2026-12-24T05:00:00Z",
    )
    assert scheduled["outputs"]["allowed"] == "true"
    assert scheduled["outputs"]["reason"] == "scheduled"

    # 2. Preview and dry-run dispatches do not require urgent_reason.
    for overrides in (
        {"REQUESTED_PHASE": "preview"},
        {"DRY_RUN": "true"},
        {"NO_IMPACT_PREVIEW": "true"},
        {"NATIVE_SCOPE_RUN_ID": "12345"},
    ):
        preview = _run_cadence_step(
            env_overrides={**base_env, **overrides},
            now_iso="2026-12-22T16:52:00Z",
        )
        assert preview["outputs"]["allowed"] == "true"
        assert preview["outputs"]["reason"] == "preview"
        assert preview["listCalls"] == []

    # 3. Promotion does not require urgent_reason.
    promote = _run_cadence_step(
        env_overrides={**base_env, "REQUESTED_PHASE": "promote"},
        now_iso="2026-12-22T16:52:00Z",
    )
    assert promote["outputs"]["allowed"] == "true"
    assert promote["outputs"]["reason"] == "promote"
    assert promote["listCalls"] == []

    open_pr = _candidate_pr(
        "stranske/trip-planner",
        88,
        source_commit=source_sha,
        plan_id=plan_id,
    )

    # 4. Exact-plan recovery / frozen-source replay (e.g. maint71 preserveFrozenCanaryRefresh
    #    and dispatchCanaryRefresh) passes expected_plan_id: blocked without a matching open
    #    trusted candidate PR, allowed once one exists.
    recovery_empty = _run_cadence_step(
        env_overrides={**base_env, "EXPECTED_PLAN_ID": plan_id},
        now_iso="2026-12-22T16:52:00Z",
    )
    assert recovery_empty["outputs"]["allowed"] == "false"
    assert recovery_empty["outputs"]["reason"] == "wait-for-schedule"
    assert recovery_empty["outputs"]["next_scheduled_run"] == "2026-12-24T05:00:00Z"
    assert len(recovery_empty["listCalls"]) > 0

    recovery_open = _run_cadence_step(
        env_overrides={**base_env, "EXPECTED_PLAN_ID": plan_id},
        now_iso="2026-12-22T16:52:00Z",
        open_prs_by_repo={"stranske/trip-planner": [open_pr]},
    )
    assert recovery_open["outputs"]["allowed"] == "true"
    assert recovery_open["outputs"]["reason"] == "open-campaign-expected-plan"
    assert any(call["repo"] == "stranske/trip-planner" for call in recovery_open["listCalls"])

    # 5. Consumer base/head refresh (maint71 dispatchCanaryRefresh) passes refresh_key:
    #    blocked without a matching open trusted candidate PR, allowed once one exists.
    refresh_empty = _run_cadence_step(
        env_overrides={**base_env, "REFRESH_KEY": "c" * 64},
        now_iso="2026-12-22T16:52:00Z",
    )
    assert refresh_empty["outputs"]["allowed"] == "false"
    assert refresh_empty["outputs"]["reason"] == "wait-for-schedule"
    assert refresh_empty["outputs"]["next_scheduled_run"] == "2026-12-24T05:00:00Z"
    assert len(refresh_empty["listCalls"]) > 0

    refresh_open = _run_cadence_step(
        env_overrides={**base_env, "REFRESH_KEY": "c" * 64},
        now_iso="2026-12-22T16:52:00Z",
        open_prs_by_repo={"stranske/trip-planner": [open_pr]},
    )
    assert refresh_open["outputs"]["allowed"] == "true"
    assert refresh_open["outputs"]["reason"] == "open-campaign-refresh-key"
    assert any(call["repo"] == "stranske/trip-planner" for call in refresh_open["listCalls"])

    # 6. Repair/restage of a campaign whose source commit already has an open candidate PR
    #    (e.g. requestForcedSealRestage without expected_plan_id/refresh_key) needs no reason.
    repair = _run_cadence_step(
        env_overrides=base_env,
        now_iso="2026-12-22T16:52:00Z",
        open_prs_by_repo={"stranske/trip-planner": [open_pr]},
    )
    assert repair["outputs"]["allowed"] == "true"
    assert repair["outputs"]["reason"] == "open-campaign-pr"
    assert any(call["repo"] == "stranske/trip-planner" for call in repair["listCalls"])

    # 7. Open candidate PR matching source_commit alone (e.g. scoped repair) or plan_id alone
    #    (frozen-plan replay) also runs without requiring urgent_reason.
    same_source_pr = _candidate_pr(
        "stranske/Portable-Alpha-Extension-Model",
        89,
        source_commit=source_sha,
        plan_id="sha256:" + "c" * 64,
    )
    by_source = _run_cadence_step(
        env_overrides=base_env,
        now_iso="2026-12-22T16:52:00Z",
        open_prs_by_repo={"stranske/Portable-Alpha-Extension-Model": [same_source_pr]},
    )
    assert by_source["outputs"]["allowed"] == "true"
    assert by_source["outputs"]["reason"] == "open-campaign-pr"

    same_plan_pr = _candidate_pr(
        "stranske/Travel-Plan-Permission",
        90,
        source_commit="e" * 40,
        plan_id=plan_id,
    )
    by_plan = _run_cadence_step(
        env_overrides=base_env,
        now_iso="2026-12-22T16:52:00Z",
        open_prs_by_repo={"stranske/Travel-Plan-Permission": [same_plan_pr]},
    )
    assert by_plan["outputs"]["allowed"] == "true"
    assert by_plan["outputs"]["reason"] == "open-campaign-pr"
