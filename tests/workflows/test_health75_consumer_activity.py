"""Protect the optional consumer runner and the independent current report."""

from pathlib import Path

import yaml

WORKFLOW = (
    Path(__file__).resolve().parents[2] / ".github/workflows/health-75-api-rate-diagnostic.yml"
)


def test_health75_starts_consumer_job_only_for_manual_opt_in():
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    consumer = jobs["check-consumer-repos"]
    report = jobs["generate-report"]

    manual_opt_in = consumer["env"]["RUN_CONSUMER_CHECKS"]
    assert manual_opt_in == (
        "${{ github.event_name == 'workflow_dispatch' && inputs.include_consumer_repos != false }}"
    )
    assert consumer[
        "if"
    ] == "${{ inputs.report_mode != 'historical' && " + manual_opt_in.removeprefix("${{ ")
    assert report["needs"] == ["collect-rate-limits", "check-consumer-repos"]
    assert report["if"] == "${{ always() && inputs.report_mode != 'historical' }}"


def test_health75_closes_its_high_usage_alert_only_on_a_measured_recovery():
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["alert-on-high-usage"]["steps"]
    by_name = {step.get("name"): step for step in steps}
    opener = by_name["Create issue for high usage (if needed)"]
    closer = by_name["Close the high-usage alert once usage is back under the threshold"]

    assert opener["if"] == "steps.check.outputs.alert_needed == 'true'"
    # The alert this job opens is closed by this job, and never by an unmeasured run.
    assert closer["if"] == (
        "steps.check.outputs.alert_needed == 'false' && steps.check.outputs.usage_measured == 'true'"
    )
    assert "closeRecoveredHighUsageIssue()" in closer["run"]
    assert steps.index(closer) > steps.index(opener)


def test_health75_alert_check_knows_every_pool_the_collect_job_measures():
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    check = next(step for step in jobs["alert-on-high-usage"]["steps"] if step.get("id") == "check")
    collect = {step.get("id"): step for step in jobs["collect-rate-limits"]["steps"]}
    # Each flag names the secrets the collect job's step condition reads, so a configured pool whose
    # token failed to mint is known to be unmeasured (Workflows#5801 review).
    flags = {
        "OWNER_PR_PAT_CONFIGURED": ("pat", ["OWNER_PR_PAT"]),
        "SERVICE_BOT_PAT_CONFIGURED": ("service_bot", ["SERVICE_BOT_PAT"]),
        "WORKFLOWS_APP_CONFIGURED": (
            "app_token",
            ["WORKFLOWS_APP_ID", "WORKFLOWS_APP_PRIVATE_KEY"],
        ),
        "KEEPALIVE_APP_CONFIGURED": (
            "keepalive_app_token",
            ["KEEPALIVE_APP_ID", "KEEPALIVE_APP_PRIVATE_KEY"],
        ),
        "GH_APP_CONFIGURED": ("gh_app_token", ["GH_APP_ID", "GH_APP_PRIVATE_KEY"]),
    }
    assert set(check["env"]) == set(flags)
    for flag, (step_id, secrets) in flags.items():
        for secret in secrets:
            assert f"secrets.{secret} != ''" in check["env"][flag], flag
            assert f"env.{secret} != ''" in collect[step_id]["if"], step_id
