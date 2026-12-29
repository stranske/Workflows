from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from scripts import bootstrap_consumer_settings as bcs

_REAL_PULL_REQUEST_TARGET_POLICY_FINDINGS = bcs._pull_request_target_policy_findings
_REAL_RESOLVE_PULL_REQUEST_TARGET_POLICY_OPERATION = (
    bcs.resolve_pull_request_target_policy_operation
)


def _independent_template_pull_request_target_paths() -> list[str]:
    """Discovery duplicated in tests so acceptance checks do not share the plan helper."""
    include_paths: list[str] = []
    for workflow_path in sorted(bcs.CONSUMER_TEMPLATE_WORKFLOWS_DIR.glob("*.yml")):
        text = workflow_path.read_text(encoding="utf-8")
        if bcs._PULL_REQUEST_TARGET_ON_TRIGGER_RE.search(text):
            include_paths.append(f".github/workflows/{workflow_path.name}")
    return include_paths


@pytest.fixture(autouse=True)
def _default_pull_request_target_policy_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        bcs,
        "_pull_request_target_policy_findings",
        lambda repo: (True, []),
    )


@pytest.mark.parametrize(
    ("repo", "expected"),
    [
        ("stranske/Foo", ("stranske", "Foo")),
        ("  stranske/Foo  ", ("stranske", "Foo")),
    ],
)
def test_split_repo_parses_owner_and_name(repo: str, expected: tuple[str, str]) -> None:
    assert bcs._split_repo(repo) == expected


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "foo",
        "owner/",
        "/name",
        "a/b/c",
        "owner/repo;touch-pwned",
        "owner/repo name",
        "owner/repo\n--help",
    ],
)
def test_split_repo_rejects_malformed(bad: str) -> None:
    with pytest.raises(SystemExit, match="owner/name"):
        bcs._split_repo(bad)


def test_default_keepalive_logins_is_owner() -> None:
    assert bcs._default_keepalive_logins("stranske/Bar") == "stranske"


def test_workflow_permissions_command_matches_checklist() -> None:
    assert bcs._workflow_permissions_command("stranske/Foo") == [
        "gh",
        "api",
        "--method",
        "PUT",
        "/repos/stranske/Foo/actions/permissions/workflow",
        "-F",
        "default_workflow_permissions=write",
        "-F",
        "can_approve_pull_request_reviews=true",
    ]


def test_variable_command_sets_repo_variable_without_shell_execution() -> None:
    assert bcs._variable_command("stranske/Foo", "ALLOWED_KEEPALIVE_LOGINS", "alice,bob") == [
        "gh",
        "variable",
        "set",
        "ALLOWED_KEEPALIVE_LOGINS",
        "--repo",
        "stranske/Foo",
        "--body",
        "alice,bob",
    ]


def test_collaborator_command_invites_push_collaborator() -> None:
    assert bcs._collaborator_command("stranske/Foo", "custom-bot") == [
        "gh",
        "api",
        "--method",
        "PUT",
        "/repos/stranske/Foo/collaborators/custom-bot",
        "-f",
        "permission=push",
    ]


def test_plan_has_settings_then_priority_labels_in_order() -> None:
    plan = bcs.build_bootstrap_plan("stranske/Foo")
    assert [op["id"] for op in plan] == [
        "workflow_permissions",
        "var_use_consolidated_workflows",
        "var_allowed_keepalive_logins",
        "bot_collaborator",
        "pull_request_target_policy",
        "label_high",
        "label_normal",
        "label_low",
    ]


def test_plan_workflow_permissions_command_matches_checklist() -> None:
    plan = bcs.build_bootstrap_plan("stranske/Foo")
    cmd = plan[0]["command"]
    # SETUP_CHECKLIST.md 3.3.1: gh api -X PUT .../actions/permissions/workflow
    assert cmd == [
        "gh",
        "api",
        "--method",
        "PUT",
        "/repos/stranske/Foo/actions/permissions/workflow",
        "-F",
        "default_workflow_permissions=write",
        "-F",
        "can_approve_pull_request_reviews=true",
    ]


def test_plan_sets_use_consolidated_workflows_true() -> None:
    plan = bcs.build_bootstrap_plan("stranske/Foo")
    cmd = plan[1]["command"]
    assert cmd[:3] == ["gh", "variable", "set"]
    assert cmd[3] == "USE_CONSOLIDATED_WORKFLOWS"
    assert "--body" in cmd and cmd[cmd.index("--body") + 1] == "true"
    assert "--repo" in cmd and cmd[cmd.index("--repo") + 1] == "stranske/Foo"


def test_plan_defaults_allowed_keepalive_logins_to_owner() -> None:
    plan = bcs.build_bootstrap_plan("stranske/Foo")
    cmd = plan[2]["command"]
    assert cmd[3] == "ALLOWED_KEEPALIVE_LOGINS"
    assert cmd[cmd.index("--body") + 1] == "stranske"


def test_plan_keepalive_logins_override_is_honored() -> None:
    plan = bcs.build_bootstrap_plan("stranske/Foo", keepalive_logins="stranske,octocat")
    cmd = plan[2]["command"]
    assert cmd[cmd.index("--body") + 1] == "stranske,octocat"


def test_plan_collaborator_command_uses_default_bot_and_push() -> None:
    plan = bcs.build_bootstrap_plan("stranske/Foo")
    cmd = plan[3]["command"]
    assert cmd == [
        "gh",
        "api",
        "--method",
        "PUT",
        f"/repos/stranske/Foo/collaborators/{bcs.DEFAULT_BOT}",
        "-f",
        "permission=push",
    ]


def test_plan_collaborator_bot_override_is_honored() -> None:
    plan = bcs.build_bootstrap_plan("stranske/Foo", bot="other-bot")
    cmd = plan[3]["command"]
    assert cmd[4] == "/repos/stranske/Foo/collaborators/other-bot"


def test_build_plan_rejects_malformed_repo() -> None:
    with pytest.raises(SystemExit, match="owner/name"):
        bcs.build_bootstrap_plan("not-a-repo")


def test_format_command_quotes_parts() -> None:
    formatted = bcs._format_command(["gh", "variable", "set", "X", "--body", "a b"])
    assert formatted == "gh variable set X --body 'a b'"


# ---------------------------------------------------------------------------
# main() tests
# ---------------------------------------------------------------------------


def test_main_dry_run_prints_commands(capsys: pytest.CaptureFixture[str]) -> None:
    """Default (no --execute) prints commands without running them."""
    with patch("sys.argv", ["bcs", "--repo", "stranske/Foo"]):
        rc = bcs.main()
    assert rc == 0
    out = capsys.readouterr().out
    # All four operation descriptions should appear
    assert "default_workflow_permissions=write" in out
    assert "USE_CONSOLIDATED_WORKFLOWS" in out
    assert "ALLOWED_KEEPALIVE_LOGINS" in out
    assert bcs.DEFAULT_BOT in out
    # Commands should be printed as shell-escaped strings, not executed
    assert "gh api" in out
    assert "gh variable set" in out


def test_main_dry_run_does_not_call_subprocess(capsys: pytest.CaptureFixture[str]) -> None:
    with (
        patch("sys.argv", ["bcs", "--repo", "stranske/Foo"]),
        patch("subprocess.run") as mock_run,
    ):
        bcs.main()
        mock_run.assert_not_called()


def test_main_execute_runs_settings_then_applies_priority_labels() -> None:
    """--execute preserves the settings operations before label reconciliation."""
    with (
        patch("sys.argv", ["bcs", "--repo", "stranske/Foo", "--execute"]),
        patch("subprocess.run") as mock_run,
        patch(
            "scripts.bootstrap_consumer_settings.resolve_pull_request_target_policy_operation",
            return_value=None,
        ),
        patch("scripts.bootstrap_consumer_settings.apply_priority_labels") as mock_labels,
    ):
        rc = bcs.main()
    assert rc == 0
    assert mock_run.call_count == 4
    mock_labels.assert_called_once_with("stranske/Foo")


def test_main_execute_workflow_permissions_command() -> None:
    """--execute first call sets workflow permissions."""
    with (
        patch("sys.argv", ["bcs", "--repo", "stranske/Foo", "--execute"]),
        patch("subprocess.run") as mock_run,
        patch(
            "scripts.bootstrap_consumer_settings.resolve_pull_request_target_policy_operation",
            return_value=None,
        ),
        patch("scripts.bootstrap_consumer_settings.apply_priority_labels"),
    ):
        bcs.main()
    first_cmd = mock_run.call_args_list[0][0][0]
    assert first_cmd[3] == "PUT"
    assert "/repos/stranske/Foo/actions/permissions/workflow" in first_cmd[4]
    assert "default_workflow_permissions=write" in first_cmd


@pytest.mark.parametrize(
    "argv",
    [
        ["bcs"],
        ["bcs", "--repo", "x/y", "--check", "--verify"],
        ["bcs", "--repo", "x/y", "--labels-only", "--verify"],
    ],
)
def test_main_rejects_invalid_mode_combinations(argv: list[str]) -> None:
    with patch("sys.argv", argv), pytest.raises(SystemExit):
        bcs.main()


def test_main_check_verify_and_health_check(monkeypatch, tmp_path, capsys) -> None:
    result = MagicMock(stdout='{"default_workflow_permissions": "write"}')
    with (
        patch("sys.argv", ["bcs", "--repo", "x/y", "--check"]),
        patch("subprocess.run", return_value=result),
    ):
        assert bcs.main() == 0
    with (
        patch("sys.argv", ["bcs", "--repo", "x/y", "--verify"]),
        patch(
            "scripts.bootstrap_consumer_settings.verify_bootstrap_settings",
            return_value={"a": True, "b": False},
        ),
    ):
        assert bcs.main() == 1
    assert "[FAIL] b" in capsys.readouterr().out
    manifest = tmp_path / "manifest.yml"
    manifest.write_text("x", encoding="utf-8")
    with (
        patch("sys.argv", ["bcs", "--health-check", "--manifest", str(manifest)]),
        patch("scripts.bootstrap_consumer_settings.extract_repos", return_value=["x/y"]) as extract,
        patch(
            "scripts.bootstrap_consumer_settings.check_consumer_health",
            return_value=(
                [
                    {
                        "repository": "x/y",
                        "status": "OK",
                        "missing": [],
                        "metadata_mismatch": [],
                        "implementation_count": 0,
                        "priority_labelled_count": 0,
                        "unprioritized_count": 0,
                        "excluded": {},
                        "error": None,
                    }
                ],
                0,
            ),
        ) as health_check,
    ):
        assert bcs.main() == 0
        extract.assert_called_once_with(manifest)
        health_check.assert_called_once_with(["x/y"])
    health_output = capsys.readouterr().out
    assert "x/y" in health_output and "OK" in health_output
    assert "[FAIL] b" not in health_output


def test_main_execute_sets_use_consolidated_workflows() -> None:
    """--execute second call sets USE_CONSOLIDATED_WORKFLOWS=true."""
    with (
        patch("sys.argv", ["bcs", "--repo", "stranske/Foo", "--execute"]),
        patch("subprocess.run") as mock_run,
        patch(
            "scripts.bootstrap_consumer_settings.resolve_pull_request_target_policy_operation",
            return_value=None,
        ),
        patch("scripts.bootstrap_consumer_settings.apply_priority_labels"),
    ):
        bcs.main()
    second_cmd = mock_run.call_args_list[1][0][0]
    assert "USE_CONSOLIDATED_WORKFLOWS" in second_cmd
    assert "true" in second_cmd


def test_main_execute_sets_allowed_keepalive_logins() -> None:
    """--execute third call sets ALLOWED_KEEPALIVE_LOGINS to repo owner."""
    with (
        patch("sys.argv", ["bcs", "--repo", "stranske/Foo", "--execute"]),
        patch("subprocess.run") as mock_run,
        patch(
            "scripts.bootstrap_consumer_settings.resolve_pull_request_target_policy_operation",
            return_value=None,
        ),
        patch("scripts.bootstrap_consumer_settings.apply_priority_labels"),
    ):
        bcs.main()
    third_cmd = mock_run.call_args_list[2][0][0]
    assert "ALLOWED_KEEPALIVE_LOGINS" in third_cmd
    assert "stranske" in third_cmd


def test_main_execute_keepalive_logins_override() -> None:
    """--keepalive-logins overrides the default owner-derived value."""
    with (
        patch(
            "sys.argv",
            ["bcs", "--repo", "stranske/Foo", "--execute", "--keepalive-logins", "alice,bob"],
        ),
        patch("subprocess.run") as mock_run,
        patch(
            "scripts.bootstrap_consumer_settings.resolve_pull_request_target_policy_operation",
            return_value=None,
        ),
        patch("scripts.bootstrap_consumer_settings.apply_priority_labels"),
    ):
        bcs.main()
    third_cmd = mock_run.call_args_list[2][0][0]
    assert "alice,bob" in third_cmd


def test_main_execute_sends_bot_collaborator_invite() -> None:
    """--execute fourth call invites the bot as push collaborator."""
    with (
        patch("sys.argv", ["bcs", "--repo", "stranske/Foo", "--execute"]),
        patch("subprocess.run") as mock_run,
        patch(
            "scripts.bootstrap_consumer_settings.resolve_pull_request_target_policy_operation",
            return_value=None,
        ),
        patch("scripts.bootstrap_consumer_settings.apply_priority_labels"),
    ):
        bcs.main()
    fourth_cmd = mock_run.call_args_list[3][0][0]
    assert bcs.DEFAULT_BOT in fourth_cmd[4]
    assert "permission=push" in fourth_cmd


def test_main_execute_bot_override() -> None:
    """--bot overrides DEFAULT_BOT in the collaborator invite."""
    with (
        patch("sys.argv", ["bcs", "--repo", "stranske/Foo", "--execute", "--bot", "other-bot"]),
        patch("subprocess.run") as mock_run,
        patch(
            "scripts.bootstrap_consumer_settings.resolve_pull_request_target_policy_operation",
            return_value=None,
        ),
        patch("scripts.bootstrap_consumer_settings.apply_priority_labels"),
    ):
        bcs.main()
    fourth_cmd = mock_run.call_args_list[3][0][0]
    assert "other-bot" in fourth_cmd[4]


def test_main_check_reads_workflow_permissions(capsys: pytest.CaptureFixture[str]) -> None:
    """--check calls the read endpoint and prints the result."""
    fake_result = MagicMock()
    fake_result.stdout = (
        '{"default_workflow_permissions":"write","can_approve_pull_request_reviews":true}'
    )
    with (
        patch("sys.argv", ["bcs", "--repo", "stranske/Foo", "--check"]),
        patch("subprocess.run", return_value=fake_result) as mock_run,
    ):
        rc = bcs.main()
    assert rc == 0
    mock_run.assert_called_once()
    called_cmd = mock_run.call_args[0][0]
    assert "/repos/stranske/Foo/actions/permissions/workflow" in called_cmd
    out = capsys.readouterr().out
    assert "default_workflow_permissions" in out


def test_main_execute_and_check_are_mutually_exclusive() -> None:
    """Passing both --execute and --check raises SystemExit."""
    with (
        patch("sys.argv", ["bcs", "--repo", "stranske/Foo", "--execute", "--check"]),
        pytest.raises(SystemExit, match="Choose only one"),
    ):
        bcs.main()


def test_main_missing_repo_raises_system_exit() -> None:
    """Missing --repo causes argparse to exit."""
    with patch("sys.argv", ["bcs"]), pytest.raises(SystemExit):
        bcs.main()


def test_main_execute_check_and_verify_are_mutually_exclusive() -> None:
    """Combining any two of --execute, --check, --verify raises SystemExit."""
    for combo in [
        ["--execute", "--check"],
        ["--execute", "--verify"],
        ["--check", "--verify"],
    ]:
        with (
            patch("sys.argv", ["bcs", "--repo", "stranske/Foo"] + combo),
            pytest.raises(SystemExit, match="Choose only one"),
        ):
            bcs.main()


# ---------------------------------------------------------------------------
# verify_bootstrap_settings() tests
# ---------------------------------------------------------------------------


def _make_proc(stdout: str = "", returncode: int = 0) -> object:
    """Build a minimal mock subprocess result."""
    m = MagicMock()
    m.stdout = stdout
    m.returncode = returncode
    return m


def _perms_json(write: bool = True, approve: bool = True) -> str:
    import json

    return json.dumps(
        {
            "default_workflow_permissions": "write" if write else "read",
            "can_approve_pull_request_reviews": approve,
        }
    )


def _vars_json(
    consolidated: str = "true",
    keepalive: str = "stranske",
) -> str:
    import json

    return json.dumps(
        [
            {"name": "USE_CONSOLIDATED_WORKFLOWS", "value": consolidated},
            {"name": "ALLOWED_KEEPALIVE_LOGINS", "value": keepalive},
        ]
    )


def _all_ok_side_effect(*args, **kwargs):
    """Return a successful mock result for any subprocess call."""
    cmd = args[0]
    cmd_str = " ".join(cmd)
    if "actions/permissions/workflow" in cmd_str and "variable" not in cmd_str:
        return _make_proc(_perms_json())
    if "variable list" in cmd_str:
        return _make_proc(_vars_json())
    # collaborator check
    return _make_proc("")


def test_verify_all_settings_ok() -> None:
    with patch("subprocess.run", side_effect=_all_ok_side_effect):
        result = bcs.verify_bootstrap_settings("stranske/Foo")
    assert result == {
        "pull_request_target_policy": True,
        "workflow_permissions": True,
        "var_use_consolidated_workflows": True,
        "var_allowed_keepalive_logins": True,
        "bot_collaborator": True,
    }


def test_verify_workflow_permissions_wrong_value() -> None:
    def side_effect(*args, **kwargs):
        cmd_str = " ".join(args[0])
        if "actions/permissions/workflow" in cmd_str and "variable" not in cmd_str:
            return _make_proc(_perms_json(write=False))
        if "variable list" in cmd_str:
            return _make_proc(_vars_json())
        return _make_proc("")

    with patch("subprocess.run", side_effect=side_effect):
        result = bcs.verify_bootstrap_settings("stranske/Foo")
    assert result["workflow_permissions"] is False
    assert result["var_use_consolidated_workflows"] is True


def test_verify_workflow_permissions_api_failure() -> None:
    """When the permissions endpoint returns non-zero, workflow_permissions is False."""

    def side_effect(*args, **kwargs):
        cmd_str = " ".join(args[0])
        if "actions/permissions/workflow" in cmd_str and "variable" not in cmd_str:
            raise subprocess.CalledProcessError(1, args[0])
        if "variable list" in cmd_str:
            return _make_proc(_vars_json())
        return _make_proc("")

    with patch("subprocess.run", side_effect=side_effect):
        result = bcs.verify_bootstrap_settings("stranske/Foo")
    assert result["workflow_permissions"] is False
    assert result["var_use_consolidated_workflows"] is True


def test_verify_collaborator_not_yet_accepted() -> None:
    """Collaborator check returns False when gh api returns non-zero (invite pending)."""

    def side_effect(*args, **kwargs):
        cmd_str = " ".join(args[0])
        if "collaborators" in cmd_str:
            raise subprocess.CalledProcessError(1, args[0])
        if "actions/permissions/workflow" in cmd_str:
            return _make_proc(_perms_json())
        if "variable list" in cmd_str:
            return _make_proc(_vars_json())
        return _make_proc("")

    with patch("subprocess.run", side_effect=side_effect):
        result = bcs.verify_bootstrap_settings("stranske/Foo")
    assert result["bot_collaborator"] is False


def test_verify_variable_api_failure() -> None:
    """When variable list fails, both variable checks return False."""

    def side_effect(*args, **kwargs):
        cmd_str = " ".join(args[0])
        if "variable" in cmd_str:
            raise subprocess.CalledProcessError(1, args[0])
        if "actions/permissions/workflow" in cmd_str:
            return _make_proc(_perms_json())
        return _make_proc("")

    with patch("subprocess.run", side_effect=side_effect):
        result = bcs.verify_bootstrap_settings("stranske/Foo")
    assert result["var_use_consolidated_workflows"] is False
    assert result["var_allowed_keepalive_logins"] is False


def test_verify_missing_variables_from_successful_list() -> None:
    """A successful variable-list call still fails settings absent from the payload."""

    def side_effect(*args, **kwargs):
        cmd_str = " ".join(args[0])
        if "actions/permissions/workflow" in cmd_str and "variable" not in cmd_str:
            return _make_proc(_perms_json())
        if "variable list" in cmd_str:
            return _make_proc("[]")
        return _make_proc("")

    with patch("subprocess.run", side_effect=side_effect) as mock_run:
        result = bcs.verify_bootstrap_settings("stranske/Foo")
    assert result == {
        "pull_request_target_policy": True,
        "workflow_permissions": True,
        "var_use_consolidated_workflows": False,
        "var_allowed_keepalive_logins": False,
        "bot_collaborator": True,
    }
    assert mock_run.call_count == 3


def test_verify_keepalive_logins_override() -> None:
    """--keepalive-logins override is passed through to verify comparison."""

    def side_effect(*args, **kwargs):
        cmd_str = " ".join(args[0])
        if "actions/permissions/workflow" in cmd_str and "variable" not in cmd_str:
            return _make_proc(_perms_json())
        if "variable list" in cmd_str:
            return _make_proc(_vars_json(keepalive="alice,bob"))
        return _make_proc("")

    with patch("subprocess.run", side_effect=side_effect):
        result = bcs.verify_bootstrap_settings("stranske/Foo", keepalive_logins="alice,bob")
    assert result["var_allowed_keepalive_logins"] is True


def test_verify_bot_override() -> None:
    """--bot override reaches the collaborator check command."""
    calls = []

    def side_effect(*args, **kwargs):
        calls.append(args[0])
        cmd_str = " ".join(args[0])
        if "actions/permissions/workflow" in cmd_str and "variable" not in cmd_str:
            return _make_proc(_perms_json())
        if "variable list" in cmd_str:
            return _make_proc(_vars_json())
        return _make_proc("")

    with patch("subprocess.run", side_effect=side_effect):
        bcs.verify_bootstrap_settings("stranske/Foo", bot="custom-bot")
    collab_calls = [c for c in calls if "collaborators" in " ".join(c)]
    assert len(collab_calls) == 1
    assert "custom-bot" in collab_calls[0][-1]


# ---------------------------------------------------------------------------
# main() --verify flag tests
# ---------------------------------------------------------------------------


def test_main_verify_all_ok_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with (
        patch("sys.argv", ["bcs", "--repo", "stranske/Foo", "--verify"]),
        patch(
            "scripts.bootstrap_consumer_settings.verify_bootstrap_settings",
            return_value={
                "workflow_permissions": True,
                "var_use_consolidated_workflows": True,
                "var_allowed_keepalive_logins": True,
                "bot_collaborator": True,
            },
        ),
    ):
        rc = bcs.main()
    assert rc == 0
    out = capsys.readouterr().out
    assert "[OK]" in out
    assert "bot_collaborator" in out


def test_main_verify_partial_failure_exits_one(capsys: pytest.CaptureFixture[str]) -> None:
    with (
        patch("sys.argv", ["bcs", "--repo", "stranske/Foo", "--verify"]),
        patch(
            "scripts.bootstrap_consumer_settings.verify_bootstrap_settings",
            return_value={
                "workflow_permissions": True,
                "var_use_consolidated_workflows": True,
                "var_allowed_keepalive_logins": True,
                "bot_collaborator": False,
            },
        ),
    ):
        rc = bcs.main()
    assert rc == 1
    out = capsys.readouterr().out
    assert "[FAIL]" in out
    assert "bot_collaborator" in out


def test_main_verify_passes_bot_and_keepalive_overrides() -> None:
    with (
        patch(
            "sys.argv",
            [
                "bcs",
                "--repo",
                "stranske/Foo",
                "--verify",
                "--bot",
                "custom-bot",
                "--keepalive-logins",
                "alice",
            ],
        ),
        patch(
            "scripts.bootstrap_consumer_settings.verify_bootstrap_settings",
            return_value={
                "workflow_permissions": True,
                "var_use_consolidated_workflows": True,
                "var_allowed_keepalive_logins": True,
                "bot_collaborator": True,
            },
        ) as mock_verify,
    ):
        bcs.main()
    mock_verify.assert_called_once_with(
        "stranske/Foo",
        bot="custom-bot",
        keepalive_logins="alice",
    )


@pytest.mark.parametrize(
    ("raw", "match"),
    [
        ("'unclosed", "invalid quoted label value"),
        ('"unterminated', "invalid quoted label value"),
        ("true", "label value must be text"),
        ("''", "label value is empty"),
    ],
)
def test_decode_simple_yaml_scalar_rejects_invalid_forms(
    tmp_path: Path, raw: str, match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        bcs._decode_simple_yaml_scalar(raw, path=tmp_path / "labels.yml", line_number=1)


def test_decode_simple_yaml_scalar_rejects_non_text_json(tmp_path: Path) -> None:
    with (
        patch("scripts.bootstrap_consumer_settings.json.loads", return_value=123),
        pytest.raises(ValueError, match="label value must be text"),
    ):
        bcs._decode_simple_yaml_scalar('"ignored"', path=tmp_path / "labels.yml", line_number=1)


def test_load_core_label_entries_rejects_unsupported_syntax(tmp_path: Path) -> None:
    labels = tmp_path / "labels-core.yml"
    labels.write_text("- name: priority:high\n  nested:\n    bad: 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported label YAML syntax"):
        bcs._load_core_label_entries(labels)


@pytest.mark.parametrize(
    "payload",
    [
        '{"not":"a-list"}',
        '[{"number": 1}, "mixed"]',
        '[[{"number": 1}], {"number": 2}]',
        "[[1, 2]]",
    ],
)
def test_read_paginated_collection_rejects_malformed_payloads(payload: str) -> None:
    result = MagicMock(stdout=payload)
    with patch("subprocess.run", return_value=result), pytest.raises(ValueError):
        bcs._read_paginated_collection("/repos/x/y/labels")


def test_read_paginated_collection_accepts_empty_and_flat_pages() -> None:
    empty = MagicMock(stdout="[]")
    flat = MagicMock(stdout=json.dumps([{"name": "priority:high"}]))
    with patch("subprocess.run", side_effect=[empty, flat]):
        assert bcs._read_paginated_collection("/repos/x/y/labels") == []
        assert bcs._read_paginated_collection("/repos/x/y/labels") == [{"name": "priority:high"}]


def test_priority_label_inventory_rejects_malformed_names() -> None:
    with (
        patch(
            "scripts.bootstrap_consumer_settings._read_paginated_collection",
            return_value=[{"name": ""}, {"name": "ok"}],
        ),
        pytest.raises(ValueError, match="Malformed label payload"),
    ):
        bcs._priority_label_inventory("x/y")


@pytest.mark.parametrize(
    ("issue", "match"),
    [
        ({"labels": "not-a-list"}, "Issue labels must be a list"),
        ({"labels": [None]}, "Issue label entry is malformed"),
        ({"labels": [{}]}, "Issue label entry is malformed"),
    ],
)
def test_issue_labels_rejects_malformed_entries(issue: dict, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        bcs._issue_labels(issue)


def test_non_implementation_reason_covers_remaining_holders() -> None:
    with pytest.raises(ValueError, match="Issue title is missing"):
        bcs._non_implementation_reason({"labels": []})
    assert (
        bcs._non_implementation_reason(
            {
                "title": "Weekly agent metrics rollup",
                "labels": [{"name": "agent-metrics"}],
                "user": {"login": "bot"},
            }
        )
        == "agent_metrics_holder"
    )
    assert (
        bcs._non_implementation_reason(
            {
                "title": "Sync bookkeeping",
                "labels": [{"name": "sync-generated"}],
                "user": {"login": "bot"},
            }
        )
        == "sync_bookkeeping"
    )
    assert bcs._issue_labels({"labels": ["Priority:High", {"name": "bug"}]}) == {
        "priority:high",
        "bug",
    }


def test_check_consumer_health_empty_repos_and_issue_systemic_failure() -> None:
    with pytest.raises(SystemExit, match="Registered consumer list is empty"):
        bcs.check_consumer_health([])
    issue_error = subprocess.CalledProcessError(
        1, ["gh", "api"], stderr="API rate limit exceeded for installation"
    )
    with (
        patch(
            "scripts.bootstrap_consumer_settings._priority_label_inventory",
            return_value={
                name: {"color": defn["color"], "description": defn["description"]}
                for name, defn in bcs.PRIORITY_LABELS.items()
            },
        ) as priority_inventory,
        patch(
            "scripts.bootstrap_consumer_settings._read_paginated_collection",
            side_effect=issue_error,
        ) as read_collection,
    ):
        rows, code = bcs.check_consumer_health(["stranske/One", "stranske/Two"])
    # A systemic failure suppresses every subsequent API read, including labels.
    assert [entry.args for entry in priority_inventory.call_args_list] == [("stranske/One",)]
    assert [entry.args for entry in read_collection.call_args_list] == [
        ("/repos/stranske/One/issues?state=open&per_page=100",),
    ]
    assert code == 2
    assert [row["status"] for row in rows] == ["ERROR", "ERROR"]
    assert "issue read failed" in (rows[0]["error"] or "")

    assert rows[1]["error"] == rows[0]["error"]


def test_check_consumer_health_all_ok_and_render_details() -> None:
    inventory = {
        name: {"color": definition["color"], "description": definition["description"]}
        for name, definition in bcs.PRIORITY_LABELS.items()
    }
    with (
        patch(
            "scripts.bootstrap_consumer_settings._priority_label_inventory",
            return_value=inventory,
        ),
        patch(
            "scripts.bootstrap_consumer_settings._read_paginated_collection",
            return_value=[],
        ),
    ):
        rows, code = bcs.check_consumer_health(["stranske/Ok"])
    assert code == 0 and rows[0]["status"] == "OK"
    rendered = bcs._render_health_row(
        {
            **rows[0],
            "excluded": {"pull_request": 2},
            "error": "partial failure",
            "status": "ERROR",
        }
    )
    assert "excluded=pull_request:2" in rendered
    assert "error=partial failure" in rendered


def test_public_plan_pull_request_target_policy_matches_template_files() -> None:
    expected = _independent_template_pull_request_target_paths()
    assert len(expected) >= 1
    plan = bcs.build_bootstrap_plan("stranske/Foo")
    policy_op = next(op for op in plan if op["id"] == "pull_request_target_policy")
    payload = json.loads(str(policy_op["stdin"]))
    assert payload["name"] == bcs.PULL_REQUEST_TARGET_POLICY_NAME
    assert sorted(payload["conditions"]["workflow_path"]["include"]) == sorted(expected)
    rule = payload["rules"][0]
    assert rule["type"] == "restrict_action_events"
    assert "pull_request_target" in rule["parameters"]["allowed_events"]


def test_deliberate_break_omitting_pull_request_target_path_fails_plan_match() -> None:
    """Acceptance deliberate-break: one omitted include path fails the public-plan check."""
    expected = _independent_template_pull_request_target_paths()
    assert len(expected) >= 2
    with patch.object(
        bcs,
        "_discover_template_pull_request_target_workflow_paths",
        return_value=expected[:-1],
    ):
        plan = bcs.build_bootstrap_plan("stranske/Foo")
        policy_op = next(op for op in plan if op["id"] == "pull_request_target_policy")
        payload = json.loads(str(policy_op["stdin"]))
        assert sorted(payload["conditions"]["workflow_path"]["include"]) != sorted(expected)


def test_pull_request_target_policy_update_uses_put() -> None:
    cmd = bcs._pull_request_target_policy_update_command("stranske/Foo", 42)
    assert cmd[cmd.index("--method") + 1] == "PUT"


def test_policy_findings_fetches_detail_not_summary_only() -> None:
    expected = bcs._discover_template_pull_request_target_workflow_paths()
    assert expected
    summary_policy = {"name": bcs.PULL_REQUEST_TARGET_POLICY_NAME, "id": 9}
    detail_policy = {
        "name": bcs.PULL_REQUEST_TARGET_POLICY_NAME,
        "conditions": {"workflow_path": {"include": expected, "exclude": []}},
    }
    calls: list[list[str]] = []

    def fake_run_gh_json(command: list[str]) -> object:
        calls.append(command)
        endpoint = command[-1]
        if endpoint == "/repos/stranske/Foo":
            return {"private": False}
        if endpoint == "/repos/stranske/Foo/actions/policies/9":
            return detail_policy
        raise AssertionError(f"unexpected command {command}")

    with (
        patch.object(bcs, "_run_gh_json", side_effect=fake_run_gh_json),
        patch.object(bcs, "_list_action_policies", return_value=[summary_policy]),
    ):
        ok, missing = _REAL_PULL_REQUEST_TARGET_POLICY_FINDINGS("stranske/Foo")
    assert ok is True
    assert missing == []
    assert any(cmd[-1] == "/repos/stranske/Foo/actions/policies/9" for cmd in calls)


def test_resolve_pull_request_target_policy_update_preserves_existing_rules() -> None:
    expected = bcs._discover_template_pull_request_target_workflow_paths()
    assert len(expected) >= 2
    partial = expected[:-1]
    missing_path = expected[-1]
    summary_policy = {"name": bcs.PULL_REQUEST_TARGET_POLICY_NAME, "id": 3}
    detail_policy = {
        "name": bcs.PULL_REQUEST_TARGET_POLICY_NAME,
        "target": "actions",
        "enforcement": "active",
        "conditions": {"workflow_path": {"include": partial, "exclude": []}},
        "rules": [
            {
                "type": "restrict_actors",
                "parameters": {"actors": ["@stranske/some-team"]},
            },
            {
                "type": "restrict_action_events",
                "parameters": {"allowed_events": ["pull_request_target"]},
            },
        ],
    }

    def fake_run_gh_json(command: list[str]) -> object:
        if command[-1] == "/repos/stranske/Foo":
            return {"private": False}
        if command[-1] == "/repos/stranske/Foo/actions/policies/3":
            return detail_policy
        raise AssertionError(f"unexpected command {command}")

    with (
        patch.object(bcs, "_run_gh_json", side_effect=fake_run_gh_json),
        patch.object(bcs, "_list_action_policies", return_value=[summary_policy]),
    ):
        op = _REAL_RESOLVE_PULL_REQUEST_TARGET_POLICY_OPERATION("stranske/Foo")
    assert op is not None
    assert op["command"][op["command"].index("--method") + 1] == "PUT"
    body = json.loads(str(op["stdin"]))
    assert missing_path in body["conditions"]["workflow_path"]["include"]
    assert body["rules"][0]["type"] == "restrict_actors"


def test_resolve_pull_request_target_policy_propagates_metadata_read_failure() -> None:
    with (
        patch.object(
            bcs,
            "_run_gh_json",
            side_effect=subprocess.CalledProcessError(1, ["gh"]),
        ),
        pytest.raises(subprocess.CalledProcessError),
    ):
        _REAL_RESOLVE_PULL_REQUEST_TARGET_POLICY_OPERATION("stranske/Foo")


def test_resolve_pull_request_target_policy_skips_private_repo() -> None:
    with patch.object(bcs, "_run_gh_json", return_value={"private": True}):
        assert _REAL_RESOLVE_PULL_REQUEST_TARGET_POLICY_OPERATION("stranske/Foo") is None


def test_resolve_pull_request_target_policy_create_when_no_policy() -> None:
    expected = bcs._discover_template_pull_request_target_workflow_paths()

    def fake_run_gh_json(command: list[str]) -> object:
        if command[-1] == "/repos/stranske/Foo":
            return {"private": False}
        raise AssertionError(command)

    with (
        patch.object(bcs, "_run_gh_json", side_effect=fake_run_gh_json),
        patch.object(bcs, "_list_action_policies", return_value=[]),
    ):
        op = _REAL_RESOLVE_PULL_REQUEST_TARGET_POLICY_OPERATION("stranske/Foo")
    assert op is not None
    assert op["command"][op["command"].index("--method") + 1] == "POST"
    body = json.loads(str(op["stdin"]))
    assert sorted(body["conditions"]["workflow_path"]["include"]) == sorted(expected)


def test_resolve_pull_request_target_policy_skips_when_paths_complete() -> None:
    expected = bcs._discover_template_pull_request_target_workflow_paths()
    summary_policy = {"name": bcs.PULL_REQUEST_TARGET_POLICY_NAME, "id": 7}
    detail_policy = {
        "name": bcs.PULL_REQUEST_TARGET_POLICY_NAME,
        "conditions": {"workflow_path": {"include": expected, "exclude": []}},
        "rules": [],
    }

    def fake_run_gh_json(command: list[str]) -> object:
        if command[-1] == "/repos/stranske/Foo":
            return {"private": False}
        if command[-1] == "/repos/stranske/Foo/actions/policies/7":
            return detail_policy
        raise AssertionError(command)

    with (
        patch.object(bcs, "_run_gh_json", side_effect=fake_run_gh_json),
        patch.object(bcs, "_list_action_policies", return_value=[summary_policy]),
    ):
        assert _REAL_RESOLVE_PULL_REQUEST_TARGET_POLICY_OPERATION("stranske/Foo") is None


def test_main_execute_delivers_policy_stdin_to_subprocess() -> None:
    expected = bcs._discover_template_pull_request_target_workflow_paths()
    resolved = {
        "id": "pull_request_target_policy",
        "description": "policy op",
        "command": bcs._pull_request_target_policy_create_command("stranske/Foo"),
        "stdin": json.dumps(bcs._pull_request_target_policy_payload(expected)),
    }
    with (
        patch("sys.argv", ["bcs", "--repo", "stranske/Foo", "--execute"]),
        patch("subprocess.run") as mock_run,
        patch(
            "scripts.bootstrap_consumer_settings.resolve_pull_request_target_policy_operation",
            return_value=resolved,
        ),
        patch("scripts.bootstrap_consumer_settings.apply_priority_labels"),
    ):
        assert bcs.main() == 0
    policy_call = mock_run.call_args_list[4]
    assert policy_call.kwargs["input"] == resolved["stdin"]
    assert policy_call.kwargs["text"] is True


def test_private_plan_omits_pull_request_target_policy() -> None:
    plan = bcs.build_bootstrap_plan("stranske/Foo", is_private=True)
    assert all(op["id"] != "pull_request_target_policy" for op in plan)


def test_verify_pull_request_target_policy_fails_when_path_missing() -> None:
    expected = bcs._discover_template_pull_request_target_workflow_paths()
    assert expected
    partial = expected[1:]

    def fake_findings(repo: str) -> tuple[bool, list[str]]:
        del repo
        missing = sorted(set(expected) - set(partial))
        return (False, missing)

    with patch.object(bcs, "_pull_request_target_policy_findings", fake_findings):
        result = bcs.verify_bootstrap_settings("stranske/Foo")
    assert result["pull_request_target_policy"] is False


def test_main_verify_reports_missing_pull_request_target_paths(
    capsys: pytest.CaptureFixture[str],
) -> None:
    expected = bcs._discover_template_pull_request_target_workflow_paths()

    def fake_findings(repo: str) -> tuple[bool, list[str]]:
        del repo
        return (False, expected[:1])

    with (
        patch("sys.argv", ["bcs", "--repo", "stranske/Foo", "--verify"]),
        patch.object(bcs, "_pull_request_target_policy_findings", fake_findings),
        patch(
            "scripts.bootstrap_consumer_settings.verify_bootstrap_settings",
            return_value={
                "pull_request_target_policy": False,
                "workflow_permissions": True,
                "var_use_consolidated_workflows": True,
                "var_allowed_keepalive_logins": True,
                "bot_collaborator": True,
            },
        ),
    ):
        rc = bcs.main()
    assert rc == 1
    out = capsys.readouterr().out
    assert "[FAIL] pull_request_target_policy" in out
    assert expected[0] in out


def test_main_health_check_rejects_repo_and_missing_manifest(tmp_path: Path) -> None:
    with (
        patch("sys.argv", ["bcs", "--health-check", "--repo", "x/y"]),
        pytest.raises(SystemExit, match="do not pass --repo"),
    ):
        bcs.main()
    missing = tmp_path / "missing-manifest.yml"
    with (
        patch("sys.argv", ["bcs", "--health-check", "--manifest", str(missing)]),
        pytest.raises(SystemExit, match="Manifest not found"),
    ):
        bcs.main()
