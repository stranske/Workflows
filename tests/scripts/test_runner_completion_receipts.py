"""Adversarial API interleavings for authoritative completion persistence."""

import copy
import json
import os
import subprocess
from pathlib import Path

import pytest
from scripts.runner_lib import core


class CommentApi:
    repo = "owner/repo"

    def __init__(self, reservation):
        prefix = (
            core.MARKER_PREFIX
            if "reservation_id" not in reservation
            else core.RESERVATION_MARKER_PREFIX
        )
        self.reservation = {
            "id": 1,
            "body": core._build_marker(42, "codex", reservation, marker_prefix=prefix),
        }
        self.receipts = []
        self.replace_before_write = None
        self.writes = []
        self.reads = []

    def comments(self):
        return [self.reservation, *self.receipts]

    def request(self, method, path, body=None):
        if method == "POST" and path == "/graphql":
            cursor = body["variables"]["cursor"]
            self.reads.append(cursor)
            comments = sorted(self.comments(), key=lambda item: item["id"])
            if cursor is not None:
                comments = [item for item in comments if item["id"] < int(cursor)]
            page = comments[-100:]
            return {
                "data": {
                    "repository": {
                        "pullRequest": {
                            "comments": {
                                "nodes": [
                                    {
                                        "databaseId": item["id"],
                                        "body": item["body"],
                                        "author": item.get("user"),
                                        "authorAssociation": item.get("author_association"),
                                    }
                                    for item in copy.deepcopy(page)
                                ],
                                "pageInfo": {
                                    "hasPreviousPage": len(comments) > len(page),
                                    "startCursor": str(page[0]["id"]) if page else None,
                                    "hasNextPage": False,
                                    "endCursor": str(page[-1]["id"]) if page else None,
                                },
                            }
                        }
                    }
                }
            }
        if self.replace_before_write:
            self.receipts.append(
                {
                    "id": len(self.receipts) + 2,
                    "body": core._build_marker(
                        42,
                        "codex",
                        self.replace_before_write,
                        marker_prefix=core.RESERVATION_MARKER_PREFIX,
                    ),
                }
            )
            self.replace_before_write = None
        self.writes.append(method)
        if method == "PATCH":
            target_id = int(path.rsplit("/", 1)[-1])
            target = next(
                item for item in [self.reservation, *self.receipts] if item["id"] == target_id
            )
            target["body"] = body["body"]
            return copy.deepcopy(target)
        assert method == "POST"
        receipt = {"id": len(self.receipts) + 2, "body": body["body"]}
        self.receipts.append(receipt)
        return copy.deepcopy(receipt)


def reservation(attempt="old", *, legacy=False):
    value = {
        "provider": "codex",
        "pr_number": 42,
        "head_sha": "aaa",
        "key": core._runner_key(42, "aaa", "codex"),
        "status": "pending",
        "workflow_attempt_id": attempt,
        "started_at": "2026-09-20T00:00:00Z",
    }
    if not legacy:
        value["reservation_id"] = attempt + "-reservation"
    return value


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("automatic", [False, True])
def test_stale_completion_cannot_overwrite_new_reservation(monkeypatch, legacy, automatic):
    monkeypatch.setattr(core, "_workflow_attempt_id", lambda: "old")
    api = CommentApi(reservation(legacy=legacy))
    primary = core.PrCommentRunnerStorage(api)
    storage = core.FallbackRunnerStorage(primary, primary) if automatic else primary
    newer = reservation("new")
    api.replace_before_write = newer
    core.record_completion(42, "aaa", "codex", {"success": True}, storage=storage)
    current = primary.read_record(42, "codex")
    assert current == newer
    assert api.writes == ["POST"], "Completion must never PATCH the reservation"


@pytest.mark.parametrize("legacy", [False, True])
def test_matching_receipt_is_read_and_completion_retry_is_idempotent(monkeypatch, legacy):
    monkeypatch.setattr(core, "_workflow_attempt_id", lambda: "old")
    api = CommentApi(reservation(legacy=legacy))
    storage = core.PrCommentRunnerStorage(api)
    original = copy.deepcopy(api.reservation)
    first = core.record_completion(
        42, "aaa", "codex", {"success": True}, storage=storage, produced_work=False
    )
    assert storage.read_record(42, "codex")["status"] == "completed"
    second = core.record_completion(
        42, "aaa", "codex", {"success": True}, storage=storage, produced_work=False
    )
    assert first["completed_at"] == second["completed_at"]
    assert first["unproductive_completions"] == second["unproductive_completions"] == 1
    assert api.reservation == original
    assert api.writes == ["POST"], "Identical retry reuses its existing receipt"


@pytest.mark.parametrize(
    "source",
    [
        ".github/scripts/autofix_metrics.js",
        "templates/consumer-repo/.github/scripts/autofix_metrics.js",
    ],
)
@pytest.mark.parametrize("observed_head", ["a" * 40, "b" * 40])
@pytest.mark.parametrize("head_observed", [None, False])
def test_autofix_observation_recovery_preserves_authoritative_retry_budget(
    monkeypatch, source, observed_head, head_observed
):
    """Exercise the candidate validator with real receipt storage before workflow wiring."""
    monkeypatch.setattr(core, "_workflow_attempt_id", lambda: "old")
    before = "a" * 40
    pending = {
        **reservation(),
        "head_sha": before,
        "key": core._runner_key(42, before, "codex"),
        "unproductive_completions": 1,
    }
    api = CommentApi(pending)
    storage = core.PrCommentRunnerStorage(api)
    original = copy.deepcopy(api.reservation)
    helper = Path(__file__).resolve().parents[2] / source

    def record_when_measured(metrics):
        # The fail-fast read must finish before any receipt write is allowed.
        measurement = subprocess.run(
            [
                "bash",
                "-euo",
                "pipefail",
                "-c",
                'read -r HEAD WORK EXIT_CODE < <(node "$HELPER")\n'
                'printf "%s %s %s\\n" "$HEAD" "$WORK" "$EXIT_CODE"',
            ],
            env={
                **os.environ,
                "HELPER": str(helper),
                "HEAD_SHA": before,
                "METRICS_JSON": json.dumps(metrics),
            },
            capture_output=True,
            text=True,
            check=True,
        )
        head, work, exit_code = measurement.stdout.split()
        return core.record_completion(
            42,
            before,
            "codex",
            {"success": exit_code == "0"},
            storage=storage,
            produced_work=work == "true",
            observed_head_sha=head if head != before else "",
        )

    fallback = {
        "head_sha_before": before,
        "head_sha_after": before,
        "fix_applied": False,
        "autofix_result": "success",
    }
    if head_observed is not None:
        fallback["head_observed"] = head_observed
    # Repeated unavailable observations neither create receipts nor spend retries.
    for _ in range(2):
        with pytest.raises(subprocess.CalledProcessError) as error:
            record_when_measured(fallback)
        assert "retain reservation" in error.value.stderr
        assert api.reservation == original
        assert api.receipts == []
        assert api.writes == []
        assert storage.read_record(42, "codex") == pending

    advanced = observed_head != before
    completed = record_when_measured(
        {
            **fallback,
            "head_observed": True,
            "head_sha_after": observed_head,
            "fix_applied": advanced,
        }
    )
    assert completed["productive"] is advanced
    assert completed["unproductive_completions"] == (0 if advanced else 2)
    assert storage.read_record(42, "codex") == completed
    assert api.reservation == original
    assert api.writes == ["POST"]
    assert len(api.receipts) == 1


def test_receipts_are_found_on_older_cursor_page(monkeypatch):
    monkeypatch.setattr(core, "_workflow_attempt_id", lambda: "old")
    api = CommentApi(reservation())
    storage = core.PrCommentRunnerStorage(api)
    core.record_completion(42, "aaa", "codex", {"success": True}, storage=storage)
    receipt = api.receipts[-1]
    api.receipts.extend({"id": index, "body": "ordinary"} for index in range(3, 103))
    assert storage.read_record(42, "codex")["status"] == "completed"
    assert len(api.reads) >= 2
    receipt["user"] = {"login": "untrusted-contributor"}
    receipt["author_association"] = "NONE"
    assert storage.read_record(42, "codex")["status"] == "pending"


def test_receipt_cannot_invent_a_missing_reservation(monkeypatch):
    monkeypatch.setattr(core, "_workflow_attempt_id", lambda: "old")
    api = CommentApi(reservation())
    api.reservation["body"] = "ordinary comment"
    result = core.record_completion(
        42, "aaa", "codex", {"success": True}, storage=core.PrCommentRunnerStorage(api)
    )
    assert result["completion_recorded"] is False
    assert result["completion_reason"] == "authoritative-reservation-missing"
    assert api.writes == []


@pytest.mark.parametrize("advanced", [False, True])
@pytest.mark.parametrize("outcome", ["success", "failure", "cancelled"])
def test_native_autofix_cli_retains_reservation_until_head_observation_recovers(
    monkeypatch, capsys, advanced, outcome
):
    """The workflow's existing METRICS_JSON must gate the real receipt writer."""
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setattr(core, "_workflow_attempt_id", lambda: "old")
    before, after = "a" * 40, "b" * 40
    pending = {
        **reservation(),
        "head_sha": before,
        "key": core._runner_key(42, before, "codex"),
        "unproductive_completions": 1,
    }
    api = CommentApi(pending)
    storage = core.PrCommentRunnerStorage(api)
    original = copy.deepcopy(api.reservation)
    monkeypatch.setattr(core, "_storage_from_name", lambda _name: storage)

    def complete(metrics):
        monkeypatch.setenv("METRICS_JSON", json.dumps(metrics))
        args = [
            "record-completion",
            "--provider",
            "codex",
            "--pr-number",
            "42",
            "--head-sha",
            before,
            "--produced-work",
            str(metrics["fix_applied"]).lower(),
            "--exit-code",
            "0" if metrics["autofix_result"] == "success" else "1",
            "--summary",
            "Native autofix completed; productivity measured by the metrics job.",
            "--storage",
            "auto",
        ]
        if metrics["head_sha_after"] != before:
            args.extend(["--observed-head-sha", metrics["head_sha_after"]])
        return core.main(args)

    fallback = {
        "head_sha_before": before,
        "head_sha_after": before,
        "fix_applied": False,
        "autofix_result": outcome,
    }
    # These fallback values pass the current workflow's inline validation, but
    # must never become a durable completion or spend an unproductive retry.
    for head_observed in [None, False, "true", 1]:
        metrics = dict(fallback)
        if head_observed is not None:
            metrics["head_observed"] = head_observed
        assert complete(metrics) == 1
        assert "retain reservation" in capsys.readouterr().err
        assert api.reservation == original
        assert storage.read_record(42, "codex") == pending
        assert api.receipts == []
        assert api.writes == []

    assert (
        complete(
            {
                **fallback,
                "head_observed": True,
                "head_sha_after": after if advanced else before,
                "fix_applied": advanced,
            }
        )
        == 0
    )
    completed = storage.read_record(42, "codex")
    assert completed["status"] == ("completed" if outcome == "success" else "error")
    if outcome == "success":
        assert completed["productive"] is advanced
        assert completed["unproductive_completions"] == (0 if advanced else 2)
    else:
        assert completed["unproductive_completions"] == 1
    assert api.reservation == original
    assert api.writes == ["POST"]
    assert len(api.receipts) == 1


@pytest.mark.parametrize(
    "raw_metrics",
    [
        "",
        "{",
        "null",
        "[]",
        "true",
        json.dumps({"head_observed": True, "head_sha_before": "b" * 40}),
    ],
)
def test_native_autofix_cli_rejects_malformed_metrics_before_storage(
    monkeypatch, capsys, raw_metrics
):
    monkeypatch.setenv("METRICS_JSON", raw_metrics)

    def unexpected_storage(_name):
        pytest.fail("Unobserved autofix completion must not access receipt storage")

    monkeypatch.setattr(core, "_storage_from_name", unexpected_storage)
    assert (
        core.main(
            [
                "record-completion",
                "--provider",
                "codex",
                "--pr-number",
                "42",
                "--head-sha",
                "a" * 40,
            ]
        )
        == 1
    )
    assert "retain reservation" in capsys.readouterr().err


@pytest.mark.parametrize(
    "measurement,arguments",
    [
        ({"head_sha_after": None}, {}),
        ({"head_sha_after": ""}, {}),
        ({"head_sha_after": "b" * 39}, {}),
        ({"head_sha_after": ["b" * 40]}, {}),
        ({"fix_applied": None}, {}),
        ({"fix_applied": "true"}, {}),
        ({"fix_applied": False}, {}),
        ({"head_sha_after": "a" * 40}, {}),
        ({"autofix_result": None}, {}),
        ({"autofix_result": "skipped"}, {}),
        ({"autofix_result": ["success"]}, {}),
        ({}, {"--observed-head-sha": ""}),
        ({}, {"--observed-head-sha": "c" * 40}),
        ({}, {"--produced-work": "false"}),
        ({}, {"--produced-work": "unknown"}),
        ({}, {"--exit-code": "1"}),
        ({"autofix_result": "failure"}, {}),
    ],
)
def test_native_autofix_cli_rejects_inconsistent_observations_before_storage(
    monkeypatch, capsys, measurement, arguments
):
    """An observation flag alone cannot authorize a false completion verdict."""
    metrics = {
        "head_observed": True,
        "head_sha_before": "a" * 40,
        "head_sha_after": "b" * 40,
        "fix_applied": True,
        "autofix_result": "success",
        **measurement,
    }
    monkeypatch.setenv("METRICS_JSON", json.dumps(metrics))
    options = {
        "--provider": "codex",
        "--pr-number": "42",
        "--head-sha": "a" * 40,
        "--observed-head-sha": "b" * 40,
        "--produced-work": "true",
        "--exit-code": "0",
        **arguments,
    }

    def unexpected_storage(_name):
        pytest.fail("Incomplete measurement must retain the reservation without storage access")

    monkeypatch.setattr(core, "_storage_from_name", unexpected_storage)
    argv = ["record-completion"]
    for name, value in options.items():
        argv.extend([name, value])
    assert core.main(argv) == 1
    assert "retain reservation" in capsys.readouterr().err


def test_long_comment_history_reads_from_tail_and_stops_at_latest_reservation():
    class LongHistoryApi(CommentApi):
        def __init__(self, current):
            super().__init__(current)
            self.reservation["id"] = 601
            self.receipts = [{"id": index, "body": "ordinary"} for index in range(1, 601)]

    api = LongHistoryApi(reservation())
    storage = core.PrCommentRunnerStorage(api)
    assert storage.read_record(42, "codex")["reservation_id"] == "old-reservation"
    assert len(api.reads) == 1, "Cursor tail read must not reread 600 old comments"


def test_deleting_an_older_comment_between_pages_cannot_hide_new_reservation():
    class DeletingApi(CommentApi):
        def request(self, method, path, body=None):
            if method == "POST" and path == "/graphql" and body["variables"]["cursor"]:
                self.receipts = [item for item in self.receipts if item["id"] != 50]
            return super().request(method, path, body)

    api = DeletingApi(reservation())
    api.receipts.extend({"id": index, "body": "ordinary"} for index in range(2, 101))
    api.receipts.append(
        {
            "id": 101,
            "body": core._build_marker(
                42, "codex", reservation("new"), marker_prefix=core.RESERVATION_MARKER_PREFIX
            ),
        }
    )
    api.receipts.extend({"id": index, "body": "ordinary"} for index in range(102, 203))
    assert core.PrCommentRunnerStorage(api).read_record(42, "codex") == reservation("new")
    assert len(api.reads) == 2


def test_unmarked_json_cannot_complete_a_reservation():
    api = CommentApi(reservation())
    completed = {**reservation(), "status": "completed", "completed_at": "2026-09-20T00:01:00Z"}
    api.receipts.append(
        {
            "id": 2,
            "body": json.dumps(
                {
                    "schema": "runner-completion-receipt/v1",
                    "provider": "codex",
                    "reservation_id": "old-reservation",
                    "record": completed,
                }
            ),
        }
    )
    assert core.PrCommentRunnerStorage(api).read_record(42, "codex") == reservation()


def test_completion_retry_updates_its_own_receipt_without_appending():
    api = CommentApi(reservation())
    storage = core.PrCommentRunnerStorage(api)
    completed = {**reservation(), "status": "completed", "completed_at": "2026-09-20T00:01:00Z"}
    storage.write_completion(42, "codex", completed)
    revised = {**completed, "productive": False}
    storage.write_completion(42, "codex", revised)
    assert api.writes == ["POST", "PATCH"]
    assert len(api.receipts) == 1
    assert storage.read_record(42, "codex") == revised


def test_completion_retry_never_edits_an_unmarked_json_comment():
    api = CommentApi(reservation())
    storage = core.PrCommentRunnerStorage(api)
    completed = {**reservation(), "status": "completed", "completed_at": "2026-09-20T00:01:00Z"}
    ordinary = {
        "id": 2,
        "body": json.dumps({"provider": "codex", "reservation_id": "old-reservation"}),
    }
    api.receipts.append(ordinary)
    storage.write_completion(42, "codex", completed)
    assert api.writes == ["POST"]
    assert ordinary["body"].startswith("{")


class MinimizingApi(CommentApi):
    """Comment API that returns node ids for posted comments and accepts minimizeComment."""

    def __init__(self, current, *, minimize_failure=None):
        super().__init__(current)
        self.minimized = []
        self.minimize_failure = minimize_failure
        self.served_minimized = []

    def request(self, method, path, body=None):
        if method == "POST" and path == "/graphql" and "minimizeComment" in body["query"]:
            assert "classifier:OUTDATED" in body["query"]
            if isinstance(self.minimize_failure, Exception):
                raise self.minimize_failure
            if self.minimize_failure is not None:
                return self.minimize_failure
            node_id = body["variables"]["id"]
            self.minimized.append(node_id)
            return {"data": {"minimizeComment": {"minimizedComment": {"isMinimized": True}}}}
        response = super().request(method, path, body)
        if method == "POST" and path == "/graphql":
            # GitHub keeps minimized comments in the connection, flagged rather than removed.
            for node in response["data"]["repository"]["pullRequest"]["comments"]["nodes"]:
                node["isMinimized"] = f"IC_{node['databaseId']}" in self.minimized
                if node["isMinimized"]:
                    self.served_minimized.append(node["databaseId"])
        elif method == "POST":
            response["node_id"] = f"IC_{response['id']}"
        return response


def test_runner_records_are_minimized_after_posting():
    api = MinimizingApi(reservation())
    storage = core.PrCommentRunnerStorage(api)
    storage.write_record(42, "codex", reservation("new"))
    completed = {
        **reservation("new"),
        "status": "completed",
        "completed_at": "2026-09-20T00:01:00Z",
    }
    storage.write_completion(42, "codex", completed)
    posted = [item["id"] for item in api.receipts]
    assert api.writes == ["POST", "POST"]
    assert api.minimized == [f"IC_{comment_id}" for comment_id in posted]
    # A retry edits its own receipt in place; nothing new is posted, so nothing new is minimized.
    storage.write_completion(42, "codex", {**completed, "productive": False})
    assert api.writes == ["POST", "POST", "PATCH"]
    assert api.minimized == [f"IC_{comment_id}" for comment_id in posted]


@pytest.mark.parametrize(
    "failure",
    [
        RuntimeError("GitHub API POST /graphql failed: 403 {}"),
        {"errors": [{"message": "Resource not accessible by integration"}]},
    ],
)
def test_failed_minimize_does_not_fail_the_record(capsys, failure):
    api = MinimizingApi(reservation(), minimize_failure=failure)
    storage = core.PrCommentRunnerStorage(api)
    storage.write_record(42, "codex", reservation("new"))
    warnings = [line for line in capsys.readouterr().err.splitlines() if line.strip()]
    assert len(warnings) == 1
    assert warnings[0].startswith("warning: runner record comment was not minimized")
    assert api.minimized == []
    assert storage.read_record(42, "codex") == reservation("new")


def test_minimized_record_is_still_read_back():
    api = MinimizingApi(reservation())
    storage = core.PrCommentRunnerStorage(api)
    storage.write_record(42, "codex", reservation("new"))
    completed = {
        **reservation("new"),
        "status": "completed",
        "completed_at": "2026-09-20T00:01:00Z",
    }
    storage.write_completion(42, "codex", completed)
    assert len(api.minimized) == 2
    api.served_minimized = []
    assert storage.read_record(42, "codex") == completed
    assert sorted(api.served_minimized) == sorted(item["id"] for item in api.receipts)


def test_retry_gets_new_reservation_identity_with_same_head_attempt_and_time(monkeypatch):
    monkeypatch.setattr(core, "_workflow_attempt_id", lambda: "old")
    monkeypatch.setattr(core, "_utc_now", lambda: "2026-09-20T00:00:00Z")
    api = CommentApi(reservation())
    storage = core.PrCommentRunnerStorage(api)
    core.record_completion(
        42, "aaa", "codex", {"success": True}, storage=storage, produced_work=False
    )
    assert core.should_dispatch(42, "aaa", "codex", storage=storage).should_dispatch
    current = storage.read_record(42, "codex")
    assert current["status"] == "pending"
    assert current["reservation_id"] != "old-reservation"
    assert current["workflow_attempt_id"] == "old"
    # An old deployed client may still create/update its legacy marker later.
    late_legacy = {**reservation("older-client"), "status": "completed"}
    api.receipts.append({"id": 999, "body": core._build_marker(42, "codex", late_legacy)})
    assert storage.read_record(42, "codex") == current


def test_compact_summary_carries_requested_and_reported_model() -> None:
    compact = core._compact_runner_result_payload(
        {
            "provider": "claude",
            "success": True,
            "summary": "done",
            "requested_model": "claude-opus-5-5",
            "reported_model": "claude-sonnet-5-0",
        }
    )

    assert compact["schema"] == "runner-result-summary/v1"
    assert compact["requested_model"] == "claude-opus-5-5"
    assert compact["reported_model"] == "claude-sonnet-5-0"


def test_compact_summary_rejects_non_model_text() -> None:
    compact = core._compact_runner_result_payload(
        {"requested_model": "gpt-6.1-sol\ninjected=1", "reported_model": "some prose -->"}
    )

    assert compact["requested_model"] == ""
    assert compact["reported_model"] == ""


def test_payload_without_models_yields_empty_strings_and_round_trips(monkeypatch) -> None:
    monkeypatch.setattr(core, "_workflow_attempt_id", lambda: "old")
    api = CommentApi(reservation())
    storage = core.PrCommentRunnerStorage(api)

    written = core.record_completion(
        42, "aaa", "codex", {"provider": "codex", "success": True}, storage=storage
    )

    assert written["result"]["requested_model"] == ""
    assert written["result"]["reported_model"] == ""
    stored = storage.read_record(42, "codex")
    assert stored["status"] == "completed"
    assert stored["result"] == written["result"]


def test_models_round_trip_through_the_receipt_reader(monkeypatch) -> None:
    monkeypatch.setattr(core, "_workflow_attempt_id", lambda: "old")
    api = CommentApi(reservation())
    storage = core.PrCommentRunnerStorage(api)

    core.record_completion(
        42,
        "aaa",
        "codex",
        {
            "provider": "codex",
            "success": True,
            "requested_model": "gpt-6.1-sol",
            "reported_model": "gpt-5.6-terra",
        },
        storage=storage,
    )

    result = storage.read_record(42, "codex")["result"]
    assert result["requested_model"] == "gpt-6.1-sol"
    assert result["reported_model"] == "gpt-5.6-terra"


def test_receipt_written_before_model_fields_still_parses(monkeypatch) -> None:
    monkeypatch.setattr(core, "_workflow_attempt_id", lambda: "old")
    reserved = reservation()
    api = CommentApi(reserved)
    old_record = {
        **reserved,
        "status": "completed",
        "completed_at": "2026-09-20T00:05:00Z",
        "result": {
            "schema": "runner-result-summary/v1",
            "provider": "codex",
            "success": True,
            "summary": "done",
            "error": "",
            "truncated": False,
        },
        "completion": {"reason": "no_progress"},
    }
    api.receipts.append(
        {
            "id": 2,
            "body": core._build_marker(
                42,
                "codex",
                {
                    "schema": "runner-completion-receipt/v1",
                    "provider": "codex",
                    "reservation_id": reserved["reservation_id"],
                    "record": old_record,
                },
                marker_prefix=core.COMPLETION_MARKER_PREFIX,
            ),
        }
    )

    stored = core.PrCommentRunnerStorage(api).read_record(42, "codex")

    assert stored["result"] == old_record["result"]
    assert stored["result"].get("requested_model", "") == ""


def test_record_completion_cli_passes_models_into_the_receipt(monkeypatch, capsys) -> None:
    records: dict[tuple[int, str], dict] = {}

    class Storage:
        def read_record(self, pr_number, provider):
            return records.get((pr_number, provider))

        def write_record(self, pr_number, provider, record):
            records[(pr_number, provider)] = dict(record)

    monkeypatch.setattr(core, "_storage_from_name", lambda _name: Storage())
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_RUN_ID", "200")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    common = ["--provider", "claude", "--pr-number", "42", "--head-sha", "aaa"]
    assert core.main(["should-dispatch", *common]) == 0
    assert (
        core.main(
            [
                "record-completion",
                *common,
                "--summary",
                "Done",
                "--requested-model",
                "claude-opus-5-5",
                "--reported-model",
                "claude-sonnet-5-0",
            ]
        )
        == 0
    )
    capsys.readouterr()

    result = records[(42, "claude")]["result"]
    assert result["requested_model"] == "claude-opus-5-5"
    assert result["reported_model"] == "claude-sonnet-5-0"


@pytest.mark.parametrize(
    ("observed", "refused_head", "productive"),
    [("c" * 40, "b" * 40, True), ("aaa", "aaa", None)],
    ids=["delivered", "refusal-only"],
)
def test_refusal_receipt_keeps_identity_apart_from_observed_head(
    monkeypatch, capsys, observed, refused_head, productive
) -> None:
    records: dict[tuple[int, str], dict] = {}

    class Storage:
        def read_record(self, pr_number, provider):
            return records.get((pr_number, provider))

        def write_record(self, pr_number, provider, record):
            records[(pr_number, provider)] = dict(record)

    monkeypatch.setattr(core, "_storage_from_name", lambda _name: Storage())
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_RUN_ID", "201")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    common = ["--provider", "codex", "--pr-number", "42", "--head-sha", "aaa"]
    assert core.main(["should-dispatch", *common]) == 0
    assert (
        core.main(
            [
                "record-completion",
                *common,
                "--summary",
                "Pushed the rest",
                "--observed-head-sha",
                observed,
                "--completion-reason",
                "workflow_file_refused",
                "--refused-files",
                ".github/workflows/ci.yml,.github/workflows/a.yml",
                "--refused-head-sha",
                refused_head,
            ]
        )
        == 0
    )
    capsys.readouterr()

    record = records[(42, "codex")]
    # Measured productivity does not rewrite a refusal into `progressed`, and the refusal identity
    # is the delivered/rejected head, whatever head was observed afterwards.
    assert record["completion"] == {
        "reason": "workflow_file_refused",
        "refused_files": [".github/workflows/a.yml", ".github/workflows/ci.yml"],
        "refused_head_sha": refused_head,
    }
    assert record["observed_head_sha"] == observed
    assert bool(record.get("productive")) is (productive is True)


def test_codex_requested_model_falls_back_to_the_configured_model() -> None:
    """2026-11-16: 13 hosted codex rounds stopped at "Setup Codex auth" (expired CODEX_AUTH_JSON) before the
    CLI step, so run_codex never set requested-model and every receipt read requested_model="" (half of the
    Workflows#4693 pass-number sample). The configured model is known before the run starts."""
    from pathlib import Path

    import yaml

    workflow = yaml.safe_load(
        (
            Path(__file__).resolve().parents[2] / ".github/workflows/reusable-codex-run.yml"
        ).read_text()
    )
    output = workflow["jobs"]["codex"]["outputs"]["requested-model"]
    # The CLI-level request wins; then the resolved profile model; then the configured input.
    assert output == (
        "${{ steps.run_codex.outputs.requested-model || steps.codex_model.outputs.model"
        " || inputs.codex_model }}"
    )
