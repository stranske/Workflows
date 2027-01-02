import base64
import hashlib
import json
import threading
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from scripts import ci_time_budget as budget

NOW = datetime(2026, 10, 17, 12, tzinfo=UTC)
REPO = "stranske/Example"


class FakeGitHub:
    def __init__(self):
        self.issues = []
        self.calls = []
        self.comments = {}
        self.clock = NOW  # GitHub's server time for comments and closes

    def pages(self, path, key=None, **params):
        if path.endswith("/comments"):
            since = datetime.fromisoformat(params.pop("since"))
            assert key is None and params == {}
            return [
                comment
                for comment in self.comments.get(int(path.split("/")[-2]), [])
                if datetime.fromisoformat(comment["created_at"]) >= since
            ]
        assert path.endswith("/issues")
        assert params in (
            {"state": "open", "labels": "ci-budget"},
            {"state": "closed", "labels": "ci-budget"},
        )
        return [
            issue
            for issue in self.issues
            if issue.get("state", "open") == params["state"]
            and "ci-budget" in issue.get("labels", [])
        ]

    def optional(self, path):
        return {"name": path.rsplit("/", 1)[-1]}

    def request(self, method, path, payload=None):
        self.calls.append((method, path, payload))
        if method == "POST" and path.endswith("/issues"):
            issue = {"number": 42 + len(self.issues), "created_at": NOW.isoformat(), **payload}
            self.issues.append(issue)
            return issue
        if method == "POST" and path.endswith("/comments"):
            comment = {"body": payload["body"], "created_at": self.clock.isoformat()}
            self.comments.setdefault(int(path.split("/")[-2]), []).append(comment)
        if method == "PATCH":
            number = int(path.rsplit("/", 1)[-1])
            issue = next(issue for issue in self.issues if issue["number"] == number)
            issue.update(payload)
            if payload.get("state") == "closed":
                issue.update(closed_at=self.clock.isoformat(), state_reason="completed")
            return issue
        return {}

    def fix_close(self, issue, at):
        """The closer closes the issue when a fix merges; this job records nothing."""
        issue.update(state="closed", closed_at=at.isoformat(), state_reason="completed")


def metrics(p50=15):
    return {
        "p50": p50,
        "p90": p50 + 2,
        "longest_job": {
            "name": "python ci / test (3.13)",
            "minutes": 20,
            "url": "https://example.org/job",
        },
    }


@pytest.mark.parametrize(
    "distance,expected",
    [(0, 0), (0.25, 0.05), (0.5, 0.1), (0.75, 0.2), (1.0, 0.4), (2.0, 0.5), (1000, 0.5)],
)
def test_share_curve(distance, expected):
    assert budget.share(distance) == pytest.approx(expected)


def test_issue_filed_once_per_repo_and_updated_without_destroying_tasks():
    api = FakeGitHub()
    row = budget.observation({}, metrics(), NOW)
    budget.reconcile(api, REPO, row)
    first_body = api.issues[0]["body"]
    for day in range(1, 4):
        row = budget.observation(row, metrics(), NOW + timedelta(days=day))
        budget.reconcile(api, REPO, row)
    creations = [c for c in api.calls if c[0] == "POST" and c[1].endswith("/issues")]
    assert len(creations) == 1
    assert creations[0][2]["labels"] == ["ci-budget", "priority:high"]
    for heading in (
        "Why",
        "Scope",
        "Non-Goals",
        "Tasks",
        "Acceptance Criteria",
        "Implementation Notes",
    ):
        assert f"## {heading}" in first_body
    assert "python ci / test (3.13)" in first_body
    assert "15.00" in first_body
    assert "10 min" in first_body
    assert "10.00%" in first_body
    assert api.issues[0]["body"] == first_body
    assert row["filing_latency_hours"] == 0
    assert row["filed_under_24h"] is True


def test_issue_closed_after_seven_under_target_days(capsys):
    api = FakeGitHub()
    row = budget.observation({}, metrics(20), NOW)
    budget.reconcile(api, REPO, row)
    for day in range(1, 8):
        row = budget.observation(row, metrics(8), NOW + timedelta(days=day))
        budget.reconcile(api, REPO, row)
        assert row["share"] == 0
        assert row["drainable_in"] == 7 - day
        assert (api.issues[0].get("state") == "closed") is (day == 7)
    closings = [c for c in api.calls if c[0] == "PATCH"]
    assert len(closings) == 1
    comment = [c[2]["body"] for c in api.calls if c[1].endswith("/comments")][-2]
    assert "ci-time-budget:recovery-close" in api.calls[-1][2]["body"]
    for day in range(1, 8):
        assert f"2026-10-{17 + day}: 8.00 min" in comment
    assert "share=0, drainable_in=0" in comment
    assert "share=0, issue closed" in capsys.readouterr().out
    assert row["issue_numbers"] == []


def test_recurrence_starts_new_filing_clock():
    previous = {"first_over_target_at": NOW.isoformat(), "drained_at": NOW.isoformat()}
    row = budget.observation(previous, metrics(), NOW + timedelta(days=20))
    assert row["first_over_target_at"] == (NOW + timedelta(days=20)).isoformat()
    assert "drained_at" not in row


@pytest.mark.parametrize("interruption", [None, 11, "missing"])
def test_owner_reopened_budget_issue_is_reused_until_uninterrupted_recovery(
    monkeypatch, interruption
):
    api = FakeGitHub()
    issue = {
        "number": 4642,
        "state": "closed",
        "created_at": NOW.isoformat(),
        "labels": ["ci-budget", "priority:high"],
        "body": "- [x] Reduce Gate duration\n- [ ] Verify seven daily measurements",
    }
    api.issues.append(issue)
    original = json.loads(json.dumps(issue))
    row = budget.observation({}, metrics(8), NOW)
    budget.reconcile(api, budget.SOURCE_REPO, row)
    assert row["issue_numbers"] == []
    assert api.calls == []
    assert issue == original

    # Reopening belongs to the authorized owner; reconciliation discovers open labels.
    issue["state"] = "open"
    monkeypatch.setenv("GITHUB_REPOSITORY", budget.SOURCE_REPO)
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    for offset in range(11):
        if offset == 3 and interruption == "missing":
            continue
        now = NOW + timedelta(days=offset)
        monkeypatch.setenv("GITHUB_RUN_ID", str(1000 + offset))
        value = 11 if offset == 0 else 8
        if offset == 3:
            value = interruption
        row = budget.observation(row, metrics(value) if value is not None else None, now)
        budget.reconcile(api, budget.SOURCE_REPO, row)
        assert row["issue_numbers"] == ([4642] if offset < 10 else [])
        assert issue["state"] == ("open" if offset < 10 else "closed")
        assert issue["labels"] == original["labels"]
        assert issue["body"] == original["body"]
        if offset < 10:
            assert row["drainable_in"] > 0
            assert all(
                method == "POST" and path.endswith("/comments") for method, path, _ in api.calls
            )

    # The same issue gets the seven dated values before the automation closes it.
    assert api.issues == [issue]
    closing_comment, closing_patch, record = api.calls[-3:]
    assert record[2]["body"].endswith(
        f"<!-- ci-time-budget:recovery-close closed_at={NOW.isoformat()} -->"
    )
    assert closing_comment[:2] == (
        "POST",
        f"/repos/{budget.SOURCE_REPO}/issues/4642/comments",
    )
    for offset in range(4, 11):
        day = (NOW + timedelta(days=offset)).date().isoformat()
        assert f"{day}: 8.00 min" in closing_comment[2]["body"]
        assert row["daily_observations"][day]["source_run_url"] == (
            f"https://github.com/{budget.SOURCE_REPO}/actions/runs/{1000 + offset}"
        )
    assert closing_patch == (
        "PATCH",
        f"/repos/{budget.SOURCE_REPO}/issues/4642",
        {"state": "closed"},
    )
    assert row["drainable_in"] == 0


@pytest.mark.parametrize("interruption", [None, 11, "missing"])
def test_gap_unknown_or_over_target_resets_recovery(interruption):
    row = {}
    for day in range(7):
        if day == 3 and interruption == "missing":
            continue
        measurement = None if day == 3 and interruption is None else metrics(8)
        if day == 3 and interruption == 11:
            measurement = metrics(11)
        row = budget.observation(row, measurement, NOW + timedelta(days=day))
    assert row["drainable_in"] == 4


def test_same_day_reruns_do_not_accelerate_drain_and_target_equality_is_healthy():
    row = {}
    for _ in range(10):
        row = budget.observation(row, metrics(10), NOW)
    assert row["share"] == 0
    assert row["drainable_in"] == 6
    assert len(row["p50_series"]) == 1


def test_source_repo_retains_native_daily_observations_within_thirty_days(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", budget.SOURCE_REPO)
    monkeypatch.setenv("GITHUB_RUN_ID", "42809062881")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    stale_day = (NOW.date() - timedelta(days=30)).isoformat()
    previous = {
        "daily_observations": {
            stale_day: {
                "date": stale_day,
                "p50_minutes": 9.0,
                "run_id": 100,
            }
        }
    }
    row = budget.observation(previous, metrics(9.5), NOW)
    today = NOW.date().isoformat()
    assert stale_day not in row["daily_observations"]
    assert row["daily_observations"][today] == {
        "date": today,
        "p50_minutes": 9.5,
        "run_id": 42809062881,
        "run_attempt": 2,
        "measured_at": NOW.isoformat(),
        "window_start": (NOW - timedelta(days=7)).isoformat(),
        "source_run_url": f"https://github.com/{budget.SOURCE_REPO}/actions/runs/42809062881",
    }


def test_unknown_cannot_close_issue_or_reserve_slots():
    api = FakeGitHub()
    row = budget.observation({}, metrics(), NOW)
    budget.reconcile(api, REPO, row)
    for day in range(1, 8):
        row = budget.observation(row, None, NOW + timedelta(days=day))
        budget.reconcile(api, REPO, row)
    assert row["share"] is None
    assert row["p50"] is None
    assert row["drainable_in"] == 7
    assert not any(c[0] == "PATCH" for c in api.calls)


class ActionsAPI:
    def __init__(self, jobs):
        self.jobs = jobs
        self.calls = []

    def request(self, method, path, payload=None):
        self.calls.append(path)
        query = parse_qs(urlsplit(path).query)
        assert "status" not in query
        assert "2026-10-10" in query["created"][0]
        return {
            "total_count": len(self.jobs),
            "workflow_runs": [{"id": i, "conclusion": "success"} for i in self.jobs],
        }

    def pages(self, path, key=None, **params):
        assert key == "jobs"
        assert params == ({} if "/attempts/" in path else {"filter": "latest"})
        return self.jobs[int(path.split("/runs/")[1].split("/")[0])]


def job(name, minutes, **overrides):
    return {
        "name": name,
        "conclusion": "success",
        "started_at": (NOW - timedelta(minutes=minutes + 1)).isoformat(),
        "completed_at": (NOW - timedelta(minutes=1)).isoformat(),
        "html_url": "https://example.org/job",
        **overrides,
    }


def test_measure_uses_per_run_bottlenecks_and_interpolated_percentiles():
    api = ActionsAPI(
        {
            1: [job("setup", 1), job("test (3.13)", 10), job("skipped", 99, conclusion="skipped")],
            2: [job("setup", 1), job("test (3.14)", 20)],
            3: [job("setup", 1), job("test (3.13)", 30)],
        }
    )
    measured = budget.measure(REPO, api=api, now=NOW)
    assert measured["p50"] == 20
    assert measured["p90"] == 28
    assert measured["sample_count"] == 3
    assert measured["longest_job"] == {
        "name": "test (3.13)",
        "minutes": 30,
        "url": "https://example.org/job",
    }


@pytest.mark.parametrize("jobs", [{}, {1: [job("skipped", 1, conclusion="skipped")]}])
def test_empty_or_skipped_measurement_is_unknown(jobs):
    with pytest.raises(RuntimeError, match="No completed executed Gate jobs"):
        budget.measure(REPO, api=ActionsAPI(jobs), now=NOW)


def test_measure_fetches_all_job_pages():
    class API(budget.GitHub):
        def __init__(self):
            pass

        def request(self, method, path, payload=None):
            if path.endswith("per_page=1"):
                return {"total_count": 1}
            if "/runs?" in path:
                return {"total_count": 1, "workflow_runs": [{"id": 1, "conclusion": "success"}]}
            page = parse_qs(urlsplit(path).query)["page"][0]
            jobs = [job("setup", 1)] * 100 if page == "1" else [job("slow", 25)]
            return {"total_count": 101, "jobs": jobs}

    assert budget.measure(REPO, api=API(), now=NOW)["p50"] == 25


def test_filtered_run_ceiling_is_subdivided_and_boundaries_deduplicated():
    class API:
        def request(self, method, path, payload=None):
            query = parse_qs(urlsplit(path).query)
            window = query["created"][0]
            start, end = map(datetime.fromisoformat, window.split(".."))
            if (end - start).days == 7:
                return {"total_count": 1001}
            ids = range(1, 502) if start == NOW - timedelta(days=7) else range(501, 1002)
            ids = list(ids)
            if query["per_page"] == ["1"]:
                return {"total_count": len(ids)}
            page = int(query["page"][0])
            return {
                "total_count": len(ids),
                "workflow_runs": [{"id": i} for i in ids[(page - 1) * 100 : page * 100]],
            }

    assert len(budget.gate_runs(API(), REPO, NOW - timedelta(days=7), NOW)) == 1001


def test_run_finishing_while_listing_does_not_discard_the_window():
    """A busy repo always has a Gate finishing; its window must still be measured."""

    class API(ActionsAPI):
        def __init__(self):
            super().__init__({1: [job("test", 20)], 2: [job("test", 99)]})
            self.listed = 0

        def request(self, method, path, payload=None):
            self.listed += 1
            second = "success" if self.listed > 1 else None  # run 2 finishes after the count
            runs = [{"id": 1, "conclusion": "success"}, {"id": 2, "conclusion": second}]
            if "status=completed" in path:
                runs = [run for run in runs if run["conclusion"]]
            return {"total_count": len(runs), "workflow_runs": runs}

    assert budget.measure(REPO, api=API(), now=NOW)["sample_count"] == 2


def test_unfinished_runs_are_listed_but_not_counted_or_read():
    class API(ActionsAPI):
        def request(self, method, path, payload=None):
            page = super().request(method, path, payload)
            page["workflow_runs"][1]["conclusion"] = None
            return page

    api = API({1: [job("test", 20)], 2: [job("test", 99)]})
    runs = budget.gate_runs(api, REPO, NOW - timedelta(days=7), NOW)
    assert [run["id"] for run in budget.pending_runs(REPO, runs, {})] == [1]
    assert budget.backfill_coverage(REPO, {"status": "unknown"}, runs) == {
        "eligible_runs": 1,
        "pending_runs": 1,
    }
    measured = budget.measure(REPO, api=api, now=NOW)
    assert (measured["p50"], measured["sample_count"]) == (20, 1)


def test_publish_json_includes_drain_and_uses_expected_sha(tmp_path, monkeypatch):
    monkeypatch.setattr(budget, "REPORT_PATH", tmp_path / "ci-budget.json")
    report = {REPO: budget.observation({}, metrics(), NOW)}
    api = FakeGitHub()

    def request(method, path, payload=None):
        assert method == "PUT"
        assert payload["sha"] == "previous-blob"
        assert payload["branch"] == "ci-time-budget"
        content = json.loads(base64.b64decode(payload["content"]))
        assert content[REPO]["drainable_in"] == 7
        assert content[REPO]["distance"] == 0.5
        assert content[REPO]["share"] == 0.1
        return {"content": {"sha": "new-blob"}}

    api.request = request
    assert budget.publish(report, api=api, sha="previous-blob") == "new-blob"
    assert json.loads((tmp_path / "ci-budget.json").read_text()) == report

    def request_no_sha(method, path, payload=None):
        assert method == "PUT"
        assert "sha" not in payload
        return {"content": {"sha": "empty-sha-blob"}}

    api.request = request_no_sha
    assert budget.publish(report, api=api, sha="") == "empty-sha-blob"


def test_run_persists_first_detection_before_failed_issue_write(monkeypatch):
    snapshots = []
    monkeypatch.setattr(budget, "load_report", lambda api: ({}, None))
    monkeypatch.setattr(budget, "gate_runs", lambda *_: [])
    monkeypatch.setattr(budget, "measure", lambda *a, **kw: metrics())

    def publish(report, **kwargs):
        snapshots.append(json.loads(json.dumps(report)))
        return "sha"

    def reconcile(*args):
        raise RuntimeError("permission denied")

    monkeypatch.setattr(budget, "publish", publish)
    monkeypatch.setattr(budget, "reconcile", reconcile)
    assert budget.run(FakeGitHub(), [REPO], NOW) == 1
    assert snapshots[0][REPO]["first_over_target_at"] == NOW.isoformat()
    assert snapshots[1][REPO]["error"] == "permission denied"


def test_filing_latency_preserves_first_detection_across_days():
    api = FakeGitHub()
    row = budget.observation({}, metrics(), NOW - timedelta(days=2))
    row = budget.observation(row, metrics(), NOW)
    budget.reconcile(api, REPO, row)
    assert row["filing_latency_hours"] == 48
    assert row["filed_under_24h"] is False


def test_first_publish_creates_branch_only_after_report_commit_exists(tmp_path, monkeypatch):
    monkeypatch.setattr(budget, "REPORT_PATH", tmp_path / "ci-budget.json")
    calls = []

    def request(method, path, payload=None):
        calls.append((method, path, payload))
        if method == "GET" and path.endswith("Workflows"):
            return {"default_branch": "main"}
        if method == "GET" and path.endswith("/heads/main"):
            return {"object": {"sha": "parent"}}
        if method == "GET" and path.endswith("/commits/parent"):
            return {"tree": {"sha": "base-tree"}}
        if path.endswith("/blobs"):
            assert json.loads(payload["content"])[REPO]["drainable_in"] == 7
            return {"sha": "report-blob"}
        if path.endswith("/trees"):
            assert payload["tree"][0]["sha"] == "report-blob"
            assert payload["base_tree"] == "base-tree"
            return {"sha": "report-tree"}
        if path.endswith("/commits"):
            assert payload["tree"] == "report-tree"
            return {"sha": "report-commit"}
        assert path.endswith("/refs")
        assert payload == {"ref": "refs/heads/ci-time-budget", "sha": "report-commit"}
        return {}

    api = FakeGitHub()
    api.request = request
    report = {REPO: budget.observation({}, metrics(), NOW)}
    assert budget.publish(report, api=api, sha=None) == "report-blob"
    assert calls[-1][1].endswith("/git/refs")


def test_no_mutation_when_state_publication_fails(monkeypatch):
    monkeypatch.setattr(budget, "load_report", lambda api: ({}, None))
    monkeypatch.setattr(budget, "gate_runs", lambda *_: [])
    monkeypatch.setattr(budget, "measure", lambda *a, **kw: metrics())

    def fail(*args, **kwargs):
        raise RuntimeError("state write failed")

    def forbidden(*args, **kwargs):
        pytest.fail("Cannot reconcile before durable state publication")

    monkeypatch.setattr(budget, "publish", fail)
    monkeypatch.setattr(budget, "reconcile", forbidden)
    with pytest.raises(RuntimeError, match="state write failed"):
        budget.run(FakeGitHub(), [REPO], NOW)


def test_partial_measurement_failure_continues_other_repos(monkeypatch):
    reconciled = []
    snapshots = []
    monkeypatch.setattr(budget, "load_report", lambda api: ({}, None))

    def measure(repo, **kwargs):
        if repo == REPO:
            raise RuntimeError("Actions unavailable")
        return metrics(8)

    def publish(report, **kwargs):
        snapshots.append(json.loads(json.dumps(report)))
        return "sha"

    def reconcile(api, repo, row):
        reconciled.append((repo, row["status"]))

    monkeypatch.setattr(budget, "gate_runs", lambda *_: [])
    monkeypatch.setattr(budget, "measure", measure)
    monkeypatch.setattr(budget, "publish", publish)
    monkeypatch.setattr(budget, "reconcile", reconcile)
    assert budget.run(FakeGitHub(), [REPO, budget.SOURCE_REPO], NOW) == 1
    assert reconciled == [(REPO, "unknown"), (budget.SOURCE_REPO, "measured")]
    assert snapshots[-1][REPO]["share"] is None
    assert snapshots[-1][budget.SOURCE_REPO]["share"] == 0


@pytest.mark.parametrize("interruption", ["missing", "unavailable", "over_target"])
def test_daily_runs_reload_native_sources_and_publish_before_recovery_closure(
    tmp_path, monkeypatch, interruption
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_REPOSITORY", budget.SOURCE_REPO)
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    root = f"/repos/{budget.SOURCE_REPO}"
    contents = budget.REPORT_PATH

    class ReportAPI(FakeGitHub):
        def __init__(self):
            super().__init__()
            self.saved = {}
            self.revision = 0
            self.published = []
            self.meta_path = f"{root}/contents/{contents.as_posix()}?ref=ci-time-budget"

        def request_contents_metadata(self, path):
            if path == self.meta_path:
                return {
                    "content": base64.b64encode(json.dumps(self.saved).encode()).decode(),
                    "sha": str(self.revision),
                }
            raise AssertionError(f"unexpected contents metadata path: {path}")

        def request(self, method, path, payload=None):
            if method == "GET" and path == self.meta_path:
                pytest.fail("load_report must not request default Contents metadata")
            if method == "PUT" and path == f"{root}/contents/{contents.as_posix()}":
                assert payload["branch"] == "ci-time-budget"
                assert payload["sha"] == str(self.revision)
                self.saved = json.loads(base64.b64decode(payload["content"]))
                self.published.append(self.saved)
                self.revision += 1
                return {"content": {"sha": str(self.revision)}}
            if method == "PATCH":
                # Closure must follow durable publication of all seven native dates.
                row = self.saved[budget.SOURCE_REPO]
                assert row["drainable_in"] == 0
                assert len(row["p50_series"]) == budget.SERIES_WINDOW_DAYS
                for day, value in row["p50_series"].items():
                    assert row["daily_observations"][day]["p50_minutes"] == value
                assert self.calls[-1][1] == f"{root}/issues/4642/comments"
            return super().request(method, path, payload)

    api = ReportAPI()
    # The owner has reopened the original issue before the scheduled invocation.
    api.issues.append(
        {
            "number": 4642,
            "state": "open",
            "labels": ["ci-budget"],
            "created_at": NOW.isoformat(),
            "body": "- [ ] Wait for seven actual daily observations",
        }
    )

    def measure(repo, *, api, now, prior_run_summaries=None, runs=None):
        assert repo == budget.SOURCE_REPO
        if now == NOW + timedelta(days=3) and interruption == "unavailable":
            raise RuntimeError("Actions unavailable")
        over_target = now == NOW or (
            now == NOW + timedelta(days=3) and interruption == "over_target"
        )
        return metrics(11 if over_target else 10)

    monkeypatch.setattr(budget, "gate_runs", lambda *_: [])
    monkeypatch.setattr(budget, "measure", measure)
    for offset in range(11):
        if offset == 3 and interruption == "missing":
            continue
        now = NOW + timedelta(days=offset)
        monkeypatch.setenv("GITHUB_RUN_ID", str(2000 + offset))
        failed = offset == 3 and interruption == "unavailable"
        assert budget.run(api, [], now) == int(failed)
        row = api.saved[budget.SOURCE_REPO]
        assert json.loads(budget.REPORT_PATH.read_text()) == api.saved
        assert api.issues[0]["state"] == ("closed" if offset == 10 else "open")
        assert row["issue_numbers"] == ([] if offset == 10 else [4642])
        assert len(api.published) == 2 * (offset + 1 - (interruption == "missing" and offset > 3))
        for earlier in range(offset + 1):
            day = (NOW + timedelta(days=earlier)).date().isoformat()
            if earlier == 3 and interruption == "missing":
                assert day not in row["daily_observations"]
                continue
            item = row["daily_observations"][day]
            assert item["p50_minutes"] == (
                None
                if earlier == 3 and interruption == "unavailable"
                else 11 if earlier == 0 or (earlier == 3 and interruption == "over_target") else 10
            )
            assert item["source_run_url"] == (
                f"https://github.com/{budget.SOURCE_REPO}/actions/runs/{2000 + earlier}"
            )
    assert len(api.issues) == 1
    assert api.issues[0]["labels"] == ["ci-budget"]
    assert api.issues[0]["body"] == "- [ ] Wait for seven actual daily observations"
    closing_comment = api.calls[-3][2]["body"]
    for day in row["p50_series"]:
        assert f"{day}: 10.00 min" in closing_comment


def test_missing_report_on_existing_state_branch_is_not_an_empty_history():
    api = FakeGitHub()

    def fail(*args, **kwargs):
        raise RuntimeError("GitHub API error 404: report missing")

    api.request_contents_metadata = fail
    api.optional = lambda path: {"ref": "refs/heads/ci-time-budget"}
    with pytest.raises(RuntimeError, match="report missing"):
        budget.load_report(api)


def test_share_finite_and_under_target_guards():
    assert budget.share(-0.1) == 0
    with pytest.raises(ValueError, match="finite"):
        budget.share(float("nan"))


def test_under_target_does_not_create_work():
    api = FakeGitHub()
    row = budget.observation({}, metrics(8), NOW)
    budget.reconcile(api, REPO, row)
    assert api.calls == []


def test_denied_closure_does_not_claim_issue_closed(capsys):
    api = FakeGitHub()
    row = budget.observation({}, metrics(), NOW)
    budget.reconcile(api, REPO, row)
    for day in range(1, 8):
        row = budget.observation(row, metrics(8), NOW + timedelta(days=day))

    original_request = api.request

    def request(method, path, payload=None):
        if method == "PATCH":
            raise RuntimeError("close denied")
        return original_request(method, path, payload)

    api.request = request
    with pytest.raises(RuntimeError, match="close denied"):
        budget.reconcile(api, REPO, row)
    assert "drained_at" not in row
    assert "issue closed" not in capsys.readouterr().out
    assert "issue closed" not in api.calls[-1][2]["body"]


def test_completed_run_jobs_are_reused_only_for_the_exact_revision(tmp_path):
    class Cached(budget.GitHub):
        def pages(self, path, key=None, **params):
            self.reads += 1
            if self.failure:
                raise RuntimeError("unavailable")
            return [{"run_id": 123, "status": self.status}]

    api = Cached("fixture-token")
    api.cache_dir = tmp_path
    api.reads, api.failure, api.status = 0, False, "completed"
    run = {
        "id": 123,
        "run_attempt": 1,
        "status": "completed",
        "head_sha": "a" * 40,
        "updated_at": NOW.isoformat(),
    }
    first = api.run_jobs(REPO, run)
    assert api.run_jobs(REPO, run) == first and api.reads == 1
    run["run_attempt"] = 2
    api.run_jobs(REPO, run)
    assert api.reads == 2
    run["updated_at"] = (NOW + timedelta(seconds=1)).isoformat()
    api.run_jobs(REPO, run)
    assert api.reads == 3
    for path in tmp_path.glob("*.json"):
        path.write_text("{incomplete")
    api.run_jobs(REPO, run)
    assert api.reads == 4
    run["run_attempt"] = 3
    api.status = "in_progress"
    api.run_jobs(REPO, run)
    api.run_jobs(REPO, run)
    assert api.reads == 6
    api.failure = True
    with pytest.raises(RuntimeError, match="unavailable"):
        api.run_jobs(REPO, run)
    assert api.reads == 7


@pytest.mark.parametrize("cache_layer", ["empty", "jobs", "summary"])
def test_measure_reads_the_discovered_attempt_when_a_rerun_supersedes_it(
    tmp_path, monkeypatch, cache_layer
):
    run = {
        "id": 123,
        "run_attempt": 1,
        "status": "completed",
        "conclusion": "success",
        "head_sha": "a" * 40,
        "updated_at": (NOW - timedelta(minutes=1)).isoformat(),
    }
    monkeypatch.setattr(budget, "gate_runs", lambda *_: [run])

    class RerunAPI(budget.GitHub):
        def pages(self, path, key=None, **params):
            assert key == "jobs"
            if path == f"/repos/{REPO}/actions/runs/123/attempts/1/jobs":
                assert params == {}
                return [job("test", 12, run_id=123, status="completed")]
            assert path == f"/repos/{REPO}/actions/runs/123/jobs"
            assert params == {"filter": "latest"}
            return [
                job(
                    "test",
                    2,
                    run_id=123,
                    status="completed",
                    started_at=NOW.isoformat(),
                    completed_at=(NOW + timedelta(minutes=2)).isoformat(),
                )
            ]

    api = RerunAPI("fixture-token")
    api.cache_dir = tmp_path
    identity = budget.immutable_run_identity(REPO, run)
    assert identity is not None
    key = budget.run_summary_key(identity)
    # A pre-fix cache can contain a later attempt's jobs under the earlier key.
    wrong_jobs = [job("test", 2, run_id=123, status="completed")]
    prior_summaries = {}
    if cache_layer == "jobs":
        (tmp_path / f"{key}.json").write_text(
            json.dumps(
                {
                    "schema": "ci-budget-jobs/v1",
                    "identity": identity,
                    "jobs": wrong_jobs,
                    "sha256": hashlib.sha256(
                        json.dumps(wrong_jobs, sort_keys=True).encode()
                    ).hexdigest(),
                }
            )
        )
    elif cache_layer == "summary":
        prior_summaries[key] = {
            "schema": "ci-budget-run-summary/v2",
            "identity": identity,
            "jobs": wrong_jobs,
        }
    measured = budget.measure(REPO, api=api, now=NOW, prior_run_summaries=prior_summaries)
    assert measured["sample_count"] == 1
    assert measured["p50"] == 12


def test_github_client_and_pagination_edge_cases(tmp_path, monkeypatch):
    monkeypatch.setattr(budget, "is_owner_excluded", lambda repo: repo == "excluded/repo")
    api = budget.GitHub("tok")
    api.cache_dir = tmp_path

    with pytest.raises(ValueError, match="Repository is excluded"):
        api.run_jobs("excluded/repo", {"id": 1})

    # Cache file exists with valid JSON and "jobs" key, but schema mismatch triggers refetch
    run = {
        "id": 999,
        "run_attempt": 1,
        "status": "completed",
        "head_sha": "b" * 40,
        "updated_at": NOW.isoformat(),
    }
    fetches = []

    def pages(*args, **kwargs):
        fetches.append(1)
        return [{"run_id": 999, "status": "completed"}]

    monkeypatch.setattr(api, "pages", pages)
    api.run_jobs(REPO, run)
    assert len(fetches) == 1
    for cache_file in tmp_path.glob("*.json"):
        data = json.loads(cache_file.read_text())
        data["schema"] = "wrong-schema"
        cache_file.write_text(json.dumps(data))
    assert api.run_jobs(REPO, run) == [{"run_id": 999, "status": "completed"}]

    assert len(fetches) == 2

    # request delegates to api_client._request_response when no Session is available
    called = []

    class OkResponse:
        status_code = 200

        def json(self):
            return {"ok": True}

        text = "{}"

    api._session = None
    monkeypatch.setattr(
        budget.api_client,
        "_request_response",
        lambda method, url, token, payload, **kwargs: (
            called.append((method, url, token, payload, kwargs.get("max_attempts"))) or OkResponse()
        ),
    )
    assert api.request("GET", "/test") == {"ok": True}
    assert called[-1][4] == 3

    # optional handles 404 and re-raises other RuntimeErrors
    monkeypatch.setattr(
        api,
        "request",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("GitHub API error 404: not found")),
    )
    assert api.optional("/missing") is None

    monkeypatch.setattr(
        api,
        "request",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("GitHub API error 500: boom")),
    )
    with pytest.raises(RuntimeError, match="500: boom"):
        api.optional("/boom")

    # pages without key and incomplete pagination error
    p_api = budget.GitHub("tok")
    monkeypatch.setattr(p_api, "request", lambda *a, **kw: [{"id": 1}])
    assert p_api.pages("/items") == [{"id": 1}]

    monkeypatch.setattr(
        p_api,
        "request",
        lambda *a, **kw: {"total_count": 5, "items": [{"id": 1}]},
    )
    with pytest.raises(RuntimeError, match="Incomplete or changing pagination"):
        p_api.pages("/items", "items")

    monkeypatch.setattr(
        p_api,
        "request",
        lambda *a, **kw: [{"id": i} for i in range(100)],
    )
    with pytest.raises(RuntimeError, match="Pagination limit reached"):
        p_api.pages("/infinite")


def test_gate_runs_and_measure_validation_errors(monkeypatch):
    class CeilingAPI:
        def request(self, method, path, payload=None):
            return {"total_count": 1001}

    with pytest.raises(RuntimeError, match="exceeds the API ceiling within one second"):
        budget.gate_runs(CeilingAPI(), REPO, NOW, NOW + timedelta(seconds=1))

    class ChangingSubdivisionAPI:
        def request(self, method, path, payload=None):
            query = parse_qs(urlsplit(path).query)
            start, end = map(datetime.fromisoformat, query["created"][0].split(".."))
            if (end - start).total_seconds() > 10:
                return {"total_count": 1001}
            return {"total_count": 1, "workflow_runs": [{"id": 1}]}

    with pytest.raises(RuntimeError, match="Gate run window changed during subdivision"):
        budget.gate_runs(ChangingSubdivisionAPI(), REPO, NOW, NOW + timedelta(seconds=20))

    class ChangingPagingAPI:
        def __init__(self):
            self.calls = 0

        def request(self, method, path, payload=None):
            self.calls += 1
            if self.calls == 1:
                return {"total_count": 1}
            return {"total_count": 2, "workflow_runs": [{"id": 1}]}

    with pytest.raises(RuntimeError, match="Gate run count changed while paging"):
        budget.gate_runs(ChangingPagingAPI(), REPO, NOW - timedelta(days=1), NOW)

    class DuplicateRunsAPI:
        def request(self, method, path, payload=None):
            if "per_page=1&" in path or path.endswith("per_page=1"):
                return {"total_count": 2}
            return {"total_count": 2, "workflow_runs": [{"id": 1}, {"id": 1}]}

    with pytest.raises(RuntimeError, match="Incomplete Gate run window"):
        budget.gate_runs(DuplicateRunsAPI(), REPO, NOW - timedelta(days=1), NOW)

    monkeypatch.setattr(budget, "is_owner_excluded", lambda repo: repo == "excluded/repo")
    with pytest.raises(ValueError, match="Repository is excluded"):
        budget.measure("excluded/repo", api=FakeGitHub(), now=NOW)
    monkeypatch.setattr(budget, "is_owner_excluded", lambda repo: False)

    # Measure skips cancelled runs, jobs outside window, and rejects jobs missing timestamps
    monkeypatch.setattr(
        budget,
        "gate_runs",
        lambda *a: [
            {"id": 1, "conclusion": "cancelled"},
            {"id": 2, "conclusion": "success"},
        ],
    )

    class JobChecksAPI:
        def __init__(self, jobs_list):
            self.jobs_list = jobs_list

        def run_jobs(self, repo, run):
            return self.jobs_list

    with pytest.raises(RuntimeError, match="Executed Gate job has no duration"):
        budget.measure(
            REPO,
            api=JobChecksAPI([{"name": "j", "conclusion": "success", "started_at": None}]),
            now=NOW,
        )

    outside_job = job(
        "old",
        5,
        started_at=(NOW - timedelta(days=9)).isoformat(),
        completed_at=(NOW - timedelta(days=8)).isoformat(),
    )
    valid_job = job("curr", 8)
    res = budget.measure(REPO, api=JobChecksAPI([outside_job, valid_job]), now=NOW)
    assert res["p50"] == 8


def test_reconcile_creates_missing_labels_and_load_report_and_main(monkeypatch):
    api = FakeGitHub()
    api.optional = lambda path: None
    row = budget.observation({}, metrics(), NOW)
    budget.reconcile(api, REPO, row)
    label_posts = [c for c in api.calls if c[0] == "POST" and c[1].endswith("/labels")]
    assert len(label_posts) == 2

    # load_report when branch ref is None vs existing
    assert budget.load_report(api) == ({}, None)
    api.optional = lambda path: {"ref": "refs/heads/ci-time-budget"}
    encoded = base64.b64encode(b'{"hello": "world"}').decode()
    api.request_contents_metadata = lambda path: {"content": encoded, "sha": "abc123"}
    assert budget.load_report(api) == ({"hello": "world"}, "abc123")

    # run skips excluded repo
    monkeypatch.setattr(budget, "is_owner_excluded", lambda repo: repo == "excluded/repo")
    monkeypatch.setattr(budget, "load_report", lambda a: ({}, "sha1"))
    monkeypatch.setattr(budget, "gate_runs", lambda *_: [])
    monkeypatch.setattr(budget, "measure", lambda *a, **kw: metrics(8))
    monkeypatch.setattr(budget, "publish", lambda *a, **kw: "sha2")
    assert budget.run(FakeGitHub(), ["excluded/repo"], NOW) == 0
    monkeypatch.setattr(budget, "is_owner_excluded", lambda repo: False)

    # main without GH_TOKEN and with GH_TOKEN
    monkeypatch.setattr("sys.argv", ["ci_time_budget.py"])
    monkeypatch.delenv("GH_TOKEN", raising=False)
    with pytest.raises(SystemExit, match="GH_TOKEN"):
        budget.main()

    monkeypatch.setenv("GH_TOKEN", "test-token")
    monkeypatch.setattr(budget, "extract_repos", lambda p: [REPO])
    monkeypatch.setattr(budget, "run", lambda a, r, n: 0)
    assert budget.main() == 0


def test_native_daily_observation_is_bound_to_measured_repository(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", budget.SOURCE_REPO)
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    source = budget.observation({}, metrics(), NOW, repo=budget.SOURCE_REPO)
    consumer = budget.observation({}, metrics(), NOW, repo="example/consumer")
    assert source["daily_observations"][NOW.date().isoformat()]["run_id"] == 123
    assert consumer["daily_observations"] == {}


def test_wall_clock_matches_latest_summary_without_changing_budget(monkeypatch):
    jobs = {
        1: [job("python", 7), job("summary", 1)],
        2: [job("python", 8), job("summary", 1, conclusion="failure")],
        3: [job("python", 6), job("summary", 1, conclusion="skipped")],
        4: [job("python", 90), job("summary", 1)],
        5: [job("python", 5), job("python ci / logs summary", 1)],
        6: [job("python", 7), job("summary", 1), job("summary", 1)],
        7: [job("python", 7), job("summary", 1)],
        8: [job("python", 7), job("summary", 1)],
    }
    runs = [
        {
            "id": i,
            "conclusion": "cancelled" if i == 4 else "failure" if i == 2 else "success",
            "created_at": (
                None
                if i == 7
                else (NOW - timedelta(minutes={1: 11, 2: 15, 8: 0}.get(i, 12))).isoformat()
            ),
            "run_attempt": 2 if i == 2 else 1,
            "run_started_at": (NOW - timedelta(minutes=9)).isoformat(),
        }
        for i in jobs
    ]
    monkeypatch.setattr(budget, "gate_runs", lambda *_: runs)
    api = ActionsAPI(jobs)
    source = budget.measure(budget.SOURCE_REPO, api=api, now=NOW)
    consumer = budget.measure(REPO, api=api, now=NOW)
    timing = source.pop("gate_wall_clock")
    assert source == consumer  # Even absent/ambiguous summaries leave old metrics intact.
    assert source["p50"] == 7
    assert timing == {
        "p50": 12,
        "p90": pytest.approx(13.6),
        "sample_count": 2,
        "eligible_count": 7,
        "matched_rerun_count": 1,
        "over_10_minutes_count": 1,  # Exactly 10 minutes is not over.
        "over_10_minutes_share": 0.5,
    }
    previous = {"gate_wall_clock": timing}
    for measured in (None, source):
        assert "gate_wall_clock" not in budget.observation(previous, measured, NOW)


def test_wall_clock_reuses_exact_attempt_job_cache_and_reports_missing_coverage(
    tmp_path, monkeypatch
):
    class Cached(budget.GitHub):
        reads = 0

        def pages(self, path, key=None, **params):
            self.reads += 1
            assert self.reads == 1, "Existing raw-job cache should be reused"
            return [
                job(name, minutes, run_id=123, status="completed")
                for name, minutes in (("python ci / python 3.14", 533 / 60), ("summary", 28 / 60))
            ]

    api = Cached("fixture-token")
    api.cache_dir = tmp_path
    run = {
        "id": 123,
        "run_attempt": 1,
        "status": "completed",
        "conclusion": "success",
        "head_sha": "a" * 40,
        "updated_at": NOW.isoformat(),
        "created_at": (NOW - timedelta(seconds=733 + 60)).isoformat(),
    }
    monkeypatch.setattr(budget, "gate_runs", lambda *_: [run])
    api.run_jobs(budget.SOURCE_REPO, run)
    result = budget.measure(budget.SOURCE_REPO, api=api, now=NOW)
    assert result["p50"] == pytest.approx(533 / 60)
    assert result["gate_wall_clock"]["p50"] == pytest.approx(733 / 60)
    assert result["gate_wall_clock"]["sample_count"] == 1

    del run["created_at"]
    result = budget.measure(budget.SOURCE_REPO, api=api, now=NOW)
    assert result["gate_wall_clock"] == {
        "p50": None,
        "p90": None,
        "sample_count": 0,
        "eligible_count": 1,
        "matched_rerun_count": 0,
        "over_10_minutes_count": 0,
        "over_10_minutes_share": None,
    }


# --- Option B (owner decision 2026-11-28): code-only criteria + one-window refile hold ---


def _section(body, heading):
    start = body.index(f"## {heading}\n")
    end = body.find("\n## ", start + 1)
    return body[start : end if end != -1 else None]


def _issue_format_validator():
    import sys
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path

    spec = spec_from_file_location("issue_format", Path(".github/scripts/issue_format.py"))
    module = module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _fixed_issue(number, closed_at, state_reason="completed"):
    return {
        "number": number,
        "state": "closed",
        "state_reason": state_reason,
        "closed_at": closed_at.isoformat(),
        "created_at": (closed_at - timedelta(days=3)).isoformat(),
        "labels": ["ci-budget", "priority:high"],
    }


@pytest.mark.parametrize("previous", [None, {"number": 4619, "closed_at": "2026-11-11T01:47Z"}])
def test_acceptance_criteria_are_the_code_slice_without_a_multi_day_observation(previous):
    row = budget.observation({}, metrics(), NOW)
    body = budget.issue_body(REPO, row, previous)
    criteria = _section(body, "Acceptance Criteria")
    assert criteria.count("- [ ]") == 3
    for observation_wording in (
        "consecutive",
        "daily",
        "series",
        "Health 85",
        "trailing",
        f"{budget.SERIES_WINDOW_DAYS} days",
        f"{budget.SERIES_WINDOW_DAYS}-day",
        "seven",
    ):
        assert observation_wording not in criteria, observation_wording
    # The code slice is checkable on the fix PR's own CI run.
    assert "gh pr checks" in criteria and "gh run view <run-id> --json jobs" in criteria
    assert "python ci / test (3.13)" in criteria and "20.00 min" in criteria
    # The series is stated as Health 85's context, outside the criteria, with no checkbox.
    note = _section(body, "Observation (Health 85 owns it; not an acceptance criterion)")
    assert f"{budget.SERIES_WINDOW_DAYS} consecutive" in note and "- [" not in note
    report = _issue_format_validator().validate(body)
    assert report.ok, report.as_markdown()
    assert ("#4619" in body) is (previous is not None)


def test_no_refile_within_one_window_after_a_merged_fix_then_refile_after(capsys):
    api = FakeGitHub()
    fixed_at = NOW - timedelta(hours=10)  # closer closed it when the fix PR merged
    api.issues.append(_fixed_issue(4619, fixed_at))
    row = {}
    window = timedelta(days=budget.SERIES_WINDOW_DAYS)
    for hours in range(0, 24 * budget.SERIES_WINDOW_DAYS + 1, 12):
        now = NOW + timedelta(hours=hours)
        row = budget.observation(row, metrics(12), now)
        budget.reconcile(api, REPO, row)
        if now < fixed_at + window:
            assert [i["number"] for i in api.issues] == [4619], now
            assert row["issue_numbers"] == []
            assert row["refile_hold"]["previous_issue"] == 4619
        else:
            break
    assert now >= fixed_at + window
    refiled = [i for i in api.issues if i["number"] != 4619]
    assert len(refiled) == 1
    assert "Previous `ci-budget` issue: #4619" in refiled[0]["body"]
    assert row["issue_numbers"] == [refiled[0]["number"]]
    assert "refile_hold" not in row
    assert f"hold 0 d (series window after #4619 ended); refiled #{refiled[0]['number']}" in (
        capsys.readouterr().out
    )


@pytest.mark.parametrize("state_reason", ["not_planned", "duplicate"])
def test_close_without_a_fix_does_not_hold(state_reason):
    api = FakeGitHub()
    api.issues.append(_fixed_issue(4619, NOW - timedelta(hours=1), state_reason))
    row = budget.observation({}, metrics(12), NOW)
    budget.reconcile(api, REPO, row)
    assert len(api.issues) == 2 and "refile_hold" not in row


def _recover(api, row=None):
    """File on NOW, then close on recovery after one window of healthy days."""
    row = budget.observation(row or {}, metrics(20), NOW)
    budget.reconcile(api, REPO, row)
    for day in range(1, budget.SERIES_WINDOW_DAYS + 1):
        api.clock = NOW + timedelta(days=day, seconds=30)
        row = budget.observation(row, metrics(8), NOW + timedelta(days=day))
        budget.reconcile(api, REPO, row)
    assert api.issues[0]["state"] == "closed"
    return row


def test_own_recovery_close_does_not_hold_a_new_breach():
    api = FakeGitHub()
    row = _recover(api)
    row = budget.observation(row, metrics(12), NOW + timedelta(days=9))
    budget.reconcile(api, REPO, row)
    assert len(api.issues) == 2 and api.issues[1].get("state", "open") == "open"
    assert "refile_hold" not in row


@pytest.mark.parametrize("after_recovery", [timedelta(days=1), timedelta(minutes=2)])
def test_reopened_recovery_issue_later_closed_by_a_fix_starts_a_hold(after_recovery):
    api = FakeGitHub()
    row = _recover(api)
    issue = api.issues[0]
    # Reopened, then closed by the closer when a fix merged; the minutes case is
    # inside any time window around the recovery comment, so only order can tell.
    recovered_at = datetime.fromisoformat(issue["closed_at"])
    issue["state"] = "open"
    api.clock = fixed_at = recovered_at + after_recovery
    api.fix_close(issue, fixed_at)
    row = budget.observation(row, metrics(12), fixed_at + timedelta(hours=1))
    budget.reconcile(api, REPO, row)
    assert len(api.issues) == 1
    assert row["refile_hold"]["previous_issue"] == issue["number"]
    assert row["refile_hold"]["fix_closed_at"] == fixed_at.isoformat()


def test_recovery_close_is_still_recognised_after_the_final_publish_fails(monkeypatch):
    monkeypatch.setattr(budget, "gate_runs", lambda *_: [])
    api = FakeGitHub()
    saved = {"report": {}, "fail_after_reconcile": False, "publishes": 0}
    monkeypatch.setattr(budget, "load_report", lambda api: (saved["report"], "sha"))

    def publish(report, *, api, sha):
        saved["publishes"] += 1
        if saved["fail_after_reconcile"] and saved["publishes"] % 2 == 0:
            raise RuntimeError("final publish failed")
        saved["report"] = json.loads(json.dumps(report))
        return "sha"

    monkeypatch.setattr(budget, "publish", publish)
    p50 = {}
    monkeypatch.setattr(budget, "measure", lambda repo, *, now, **kw: metrics(p50[now]))
    window = budget.SERIES_WINDOW_DAYS
    for day in range(window + 2):
        now = NOW + timedelta(days=day)
        api.clock = now + timedelta(seconds=30)
        p50[now] = 20 if day in (0, window + 1) else 8
        saved["fail_after_reconcile"] = day == window  # the recovery-close day
        if day == window:
            with pytest.raises(RuntimeError, match="final publish failed"):
                budget.run(api, [], now)
            assert api.issues[0]["state"] == "closed"
        else:
            budget.run(api, [], now)
    # The breach one day after the recovery close is filed at once, not held for it.
    row = saved["report"][budget.SOURCE_REPO]
    assert "refile_hold" not in row
    assert [issue.get("state", "open") for issue in api.issues] == ["closed", "open"]
    assert row["issue_numbers"] == [api.issues[1]["number"]]


def test_held_refile_prints_the_reason_with_its_clear_time(capsys):
    api = FakeGitHub()
    api.issues.append(_fixed_issue(4619, NOW))
    row = budget.observation({}, metrics(12), NOW + timedelta(days=2))
    budget.reconcile(api, REPO, row)
    clears = (NOW + timedelta(days=budget.SERIES_WINDOW_DAYS)).isoformat()
    assert row["refile_hold"] == {
        "previous_issue": 4619,
        "fix_closed_at": NOW.isoformat(),
        "window_days": budget.SERIES_WINDOW_DAYS,
        "remaining_days": budget.SERIES_WINDOW_DAYS - 2,
        "clears_at": clears,
    }
    out = capsys.readouterr().out
    assert (
        f"{REPO}: refile held: ci-budget #4619 closed {NOW.isoformat()} (fix merged); "
        f"series window {budget.SERIES_WINDOW_DAYS} d; "
        f"hold {budget.SERIES_WINDOW_DAYS - 2:.2f} d; clears_at={clears}; share=4.35%"
    ) in out


def test_one_constant_drives_measurement_recovery_and_hold(monkeypatch):
    monkeypatch.setattr(budget, "SERIES_WINDOW_DAYS", 3)
    api = FakeGitHub()
    api.issues.append(_fixed_issue(4619, NOW))
    row = budget.observation({}, metrics(12), NOW)
    budget.reconcile(api, REPO, row)
    assert row["drainable_in"] == 3
    assert row["refile_hold"]["clears_at"] == (NOW + timedelta(days=3)).isoformat()
    row = budget.observation(row, metrics(12), NOW + timedelta(days=3))
    budget.reconcile(api, REPO, row)
    assert "refile_hold" not in row and len(api.issues) == 2
    seen = []

    def gate_runs(api, repo, start, end):
        seen.append(end - start)
        return []

    monkeypatch.setattr(budget, "gate_runs", gate_runs)
    with pytest.raises(RuntimeError, match="trailing 3 days"):
        budget.measure(REPO, api=FakeGitHub(), now=NOW)
    assert seen == [timedelta(days=3)]


def test_orphaned_recovery_comment_then_fix_close_starts_a_hold():
    """Recovery comment posted, PATCH fails, then a fix closes the issue (no reopen)."""
    api = FakeGitHub()
    row = budget.observation({}, metrics(20), NOW)
    budget.reconcile(api, REPO, row)
    window = budget.SERIES_WINDOW_DAYS
    for day in range(1, window + 1):
        api.clock = NOW + timedelta(days=day)
        row = budget.observation(row, metrics(8), NOW + timedelta(days=day))
        if day < window:
            budget.reconcile(api, REPO, row)
    original = api.request

    def deny_close(method, path, payload=None):
        if method == "PATCH":
            raise RuntimeError("close denied")
        return original(method, path, payload)

    api.request = deny_close
    with pytest.raises(RuntimeError, match="close denied"):
        budget.reconcile(api, REPO, row)
    api.request = original
    issue = api.issues[0]
    assert budget.RECOVERY_CLOSE_TEXT in api.comments[issue["number"]][-1]["body"]
    fixed_at = NOW + timedelta(days=window, minutes=5)
    api.fix_close(issue, fixed_at)
    row = budget.observation(row, metrics(12), fixed_at + timedelta(hours=1))
    budget.reconcile(api, REPO, row)
    assert len(api.issues) == 1
    assert row["refile_hold"]["previous_issue"] == issue["number"]
    assert row["refile_hold"]["fix_closed_at"] == fixed_at.isoformat()


def test_recovery_close_is_still_recognised_when_the_marker_comment_fails(monkeypatch):
    """PATCH closes the issue, the marker POST fails; the report row carries the close."""
    monkeypatch.setattr(budget, "gate_runs", lambda *_: [])
    api = FakeGitHub()
    saved = {"report": {}}
    monkeypatch.setattr(budget, "load_report", lambda api: (saved["report"], "sha"))

    def publish(report, *, api, sha):
        saved["report"] = json.loads(json.dumps(report))
        return "sha"

    monkeypatch.setattr(budget, "publish", publish)
    p50 = {}
    monkeypatch.setattr(budget, "measure", lambda repo, *, now, **kw: metrics(p50[now]))
    original = api.request

    def marker_fails(method, path, payload=None):
        if method == "POST" and "ci-time-budget:recovery-close" in (payload or {}).get("body", ""):
            raise RuntimeError("marker write failed")
        return original(method, path, payload)

    window = budget.SERIES_WINDOW_DAYS
    for day in range(window + 2):
        now = NOW + timedelta(days=day)
        api.clock = now + timedelta(seconds=30)
        p50[now] = 20 if day in (0, window + 1) else 8
        api.request = marker_fails if day == window else original
        # The recovery-close day reports the failed marker write as an error.
        assert budget.run(api, [], now) == int(day == window)
    issue = api.issues[0]
    assert issue["state"] == "closed"
    assert not any(
        "ci-time-budget:recovery-close" in c["body"] for c in api.comments[issue["number"]]
    )
    # The breach one day after the recovery close is filed at once, not held for it.
    row = saved["report"][budget.SOURCE_REPO]
    assert row["recovery_closes"] == {str(issue["number"]): issue["closed_at"]}
    assert "refile_hold" not in row
    assert [i.get("state", "open") for i in api.issues] == ["closed", "open"]


def test_prior_run_summaries_skip_jobs_fetch_when_disk_cache_empty(tmp_path, monkeypatch):
    """Durable ci-time-budget run_summaries must satisfy Gate metrics without /jobs calls."""
    runs = [
        {
            "id": run_id,
            "status": "completed",
            "conclusion": "success",
            "run_attempt": 1,
            "head_sha": "c" * 40,
            "updated_at": (NOW - timedelta(hours=run_id)).isoformat(),
        }
        for run_id in (1, 2, 3)
    ]
    jobs_by_id = {
        1: [job("setup", 1), job("test (3.13)", 10)],
        2: [job("setup", 1), job("test (3.14)", 20)],
        3: [job("setup", 1), job("test (3.13)", 30)],
    }
    monkeypatch.setattr(budget, "gate_runs", lambda *_args, **_kwargs: runs)

    class API(budget.GitHub):
        job_reads = 0

        def pages(self, path, key=None, **params):
            if key == "jobs":
                type(self).job_reads += 1
                run_id = int(path.split("/runs/")[1].split("/")[0])
                return jobs_by_id[run_id]
            return super().pages(path, key, **params)

    api = API("tok")
    api.cache_dir = tmp_path
    baseline = budget.measure(REPO, api=api, now=NOW)
    summaries = baseline.pop("_run_summaries")
    assert baseline == {
        "p50": 20,
        "p90": 28,
        "longest_job": {"name": "test (3.13)", "minutes": 30, "url": "https://example.org/job"},
        "sample_count": 3,
    }
    assert API.job_reads == 3

    API.job_reads = 0
    remeasured = budget.measure(REPO, api=api, now=NOW, prior_run_summaries=summaries)
    remeasured.pop("_run_summaries", None)
    assert remeasured == baseline
    assert API.job_reads == 0


class FakeResponse:
    def __init__(self, status_code, body, headers=None):
        self.status_code = status_code
        self.headers = headers or {}
        self.text = body if isinstance(body, str) else json.dumps(body)

    def json(self):
        return json.loads(self.text)


def test_load_report_reads_report_via_raw_when_contents_missing_inline():
    """Above 1 MB the default media type fails; only object and raw reads may be used."""
    report = {budget.SOURCE_REPO: {"p50": 9, "padding": "x" * 1_100_000}}
    accepts = []

    def transport(method, url, *, headers, **kwargs):
        assert method == "GET"
        if "/git/ref/" in url:
            return FakeResponse(200, {"ref": "refs/heads/ci-time-budget"})
        assert urlsplit(url).path.endswith(f"/contents/{budget.REPORT_PATH.as_posix()}")
        accepts.append(headers["Accept"])
        if headers["Accept"] == "application/vnd.github.object+json":
            return FakeResponse(200, {"sha": "filesha", "encoding": "none", "content": ""})
        if headers["Accept"] == "application/vnd.github.raw":
            return FakeResponse(200, json.dumps(report))
        return FakeResponse(403, {"message": "This API returns blobs up to 1 MB in size"})

    api = budget.GitHub("tok")
    api._session.request = transport
    assert budget.load_report(api) == (report, "filesha")
    assert accepts == ["application/vnd.github.object+json", "application/vnd.github.raw"]


def test_run_reuses_prior_run_summaries_without_jobs_fetch(tmp_path, monkeypatch):
    """run() must match measure() metrics without /jobs when durable summaries exist."""
    run = {
        "id": 123,
        "status": "completed",
        "conclusion": "success",
        "run_attempt": 1,
        "head_sha": "a" * 40,
        "updated_at": NOW.isoformat(),
        "created_at": (NOW - timedelta(seconds=733 + 60)).isoformat(),
    }
    gate_jobs = [
        job("python ci / python 3.14", 533 / 60, run_id=123, status="completed"),
        job("summary", 28 / 60, run_id=123, status="completed"),
    ]
    monkeypatch.setattr(budget, "gate_runs", lambda *_: [run])

    class API(budget.GitHub):
        job_reads = 0

        def pages(self, path, key=None, **params):
            if key == "jobs":
                type(self).job_reads += 1
                return gate_jobs
            return super().pages(path, key, **params)

    api = API("tok")
    api.cache_dir = tmp_path / "baseline"
    baseline = budget.measure(budget.SOURCE_REPO, api=api, now=NOW)
    assert API.job_reads == 1
    summaries = baseline.pop("_run_summaries")
    timing = baseline.pop("gate_wall_clock")
    prior_row = budget.observation({}, baseline, NOW, repo=budget.SOURCE_REPO)
    prior_row["run_summaries"] = summaries
    published: list[dict] = []
    monkeypatch.setattr(
        budget, "load_report", lambda _api: ({budget.SOURCE_REPO: prior_row}, "sha")
    )
    monkeypatch.setattr(
        budget,
        "publish",
        lambda report, *, api, sha: published.append(dict(report)) or "sha2",
    )
    monkeypatch.setattr(budget, "reconcile", lambda *_a, **_kw: None)

    API.job_reads = 0
    api.cache_dir = tmp_path / "replay-empty"
    api.cache_dir.mkdir()
    assert budget.run(api, [budget.SOURCE_REPO], NOW) == 0
    assert API.job_reads == 0
    row = published[0][budget.SOURCE_REPO]
    assert row["p50"] == baseline["p50"]
    assert row["p90"] == baseline["p90"]
    assert row["longest_job"] == baseline["longest_job"]
    assert row["gate_wall_clock"] == timing


PRIMARY_LIMIT = (
    403,
    {"message": "API rate limit exceeded for user ID 1."},
    {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "99999999999"},
)
SECONDARY_LIMIT = (429, {"message": "You have exceeded a secondary rate limit"}, {})


@pytest.mark.parametrize(
    "limit, expected_sleeps, error",
    [
        (PRIMARY_LIMIT, [], "API rate limit exceeded"),
        # No Retry-After: wait GitHub's minute once, then keep the rest for publishing.
        (SECONDARY_LIMIT, [60.0], "secondary rate limit"),
        # A successful read that reaches the reserve stops the next one before a 403.
        (None, [], "rate limit exhausted"),
        # Not a throttle at all: progress must survive it too.
        ((404, {"message": "Not Found"}, {}), [], "404"),
    ],
)
def test_interrupted_backfill_checkpoints_summaries_and_resumes(
    tmp_path, monkeypatch, limit, expected_sleeps, error
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(budget, "BACKFILL_READ_WORKERS", 1)  # pin which read halts
    monkeypatch.setattr(budget, "is_owner_excluded", lambda repo: repo == budget.SOURCE_REPO)
    monkeypatch.setattr(budget, "reconcile", lambda *_args, **_kwargs: None)
    slept = []
    monkeypatch.setattr(budget.time, "sleep", slept.append)
    runs = [
        {
            "id": run_id,
            "status": "completed",
            "conclusion": "success",
            "run_attempt": 1,
            "head_sha": "e" * 40,
            "updated_at": (NOW - timedelta(hours=run_id)).isoformat(),
        }
        for run_id in (1, 2, 3)
    ]
    state = {"report": {}, "interrupt": True, "job_reads": []}

    def transport(method, url, **kwargs):
        path = urlsplit(url).path
        if method == "PUT":
            state["report"] = json.loads(base64.b64decode(kwargs["json"]["content"]))
            return FakeResponse(200, {"content": {"sha": "next"}})
        if "/git/ref/" in path:
            return FakeResponse(200, {"ref": "refs/heads/ci-time-budget"})
        if "/contents/" in path:
            content = base64.b64encode(json.dumps(state["report"]).encode()).decode()
            return FakeResponse(200, {"sha": "blob", "content": content})
        if path.endswith("/pr-00-gate.yml/runs"):
            return FakeResponse(200, {"total_count": 3, "workflow_runs": runs})
        run_id = int(path.split("/runs/")[1].split("/")[0])
        state["job_reads"].append(run_id)
        if run_id == 3 and state["interrupt"] and limit is not None:
            return FakeResponse(*limit)
        remaining = "4000"
        if run_id == 2 and state["interrupt"] and limit is None:
            remaining = str(budget.CHECKPOINT_QUOTA_RESERVE)
        jobs = [job("test", run_id * 10, run_id=run_id, status="completed")]
        return FakeResponse(
            200, {"total_count": 1, "jobs": jobs}, {"X-RateLimit-Remaining": remaining}
        )

    def invoke(name):
        api = budget.GitHub("tok")
        api.cache_dir = tmp_path / name
        api._session.request = transport
        state["job_reads"] = []
        return budget.run(api, [REPO], NOW)

    assert invoke("first") == 1
    halted = state["report"][REPO]
    assert halted["status"] == "unknown"
    assert halted["p50"] is None
    assert error in halted["error"]
    assert {row["identity"]["id"] for row in halted["run_summaries"].values()} == {1, 2}
    assert slept == expected_sleeps

    state["interrupt"] = False
    assert invoke("resume") == 0
    assert state["job_reads"] == [3]
    assert state["report"][REPO]["status"] == "measured"
    assert state["report"][REPO]["p50"] == 20


def test_durable_summaries_match_fresh_measure_when_cutoff_moves(tmp_path, monkeypatch):
    """Cross the cutoff by one job of a run, a whole run, and only a run's creation."""
    later = NOW + timedelta(days=2)
    cutoff = later - timedelta(days=budget.SERIES_WINDOW_DAYS)

    def at(minutes):
        return (cutoff + timedelta(minutes=minutes)).isoformat()

    def timed(name, start, end):
        return job(name, 0, started_at=at(start), completed_at=at(end))

    jobs_by_id = {
        1: [timed("test", -5, 25), timed("lint", 1, 5), timed("summary", 26, 27)],
        2: [timed("test", -30, -10), timed("summary", -9, -8)],
        3: [timed("test", 1, 9), timed("summary", 10, 11)],
        4: [timed("test", 60, 80), timed("summary", 81, 82)],
    }
    created = {1: -6, 2: -31, 3: -1, 4: 59}
    runs = [
        {
            "id": run_id,
            "status": "completed",
            "conclusion": "success",
            "run_attempt": 1,
            "head_sha": "f" * 40,
            "created_at": at(created[run_id]),
            "updated_at": at(90),
        }
        for run_id in jobs_by_id
    ]
    monkeypatch.setattr(budget, "gate_runs", lambda *_args, **_kwargs: runs)
    job_reads = []

    class API(budget.GitHub):
        def pages(self, path, key=None, **params):
            assert key == "jobs"
            run_id = int(path.split("/runs/")[1].split("/")[0])
            job_reads.append(run_id)
            return jobs_by_id[run_id]

    def measure(name, now, prior=None):
        api = API("tok")
        api.cache_dir = tmp_path / name
        job_reads.clear()
        result = budget.measure(budget.SOURCE_REPO, api=api, now=now, prior_run_summaries=prior)
        return result, result.pop("_run_summaries")

    before, summaries = measure("before", NOW)
    assert before["sample_count"] == before["gate_wall_clock"]["sample_count"] == 4
    replayed, _ = measure("replay", later, summaries)
    assert job_reads == []
    fresh, _ = measure("fresh", later)
    assert sorted(job_reads) == [1, 2, 3, 4]
    assert replayed == fresh
    assert replayed["sample_count"] == 3
    assert replayed["gate_wall_clock"]["sample_count"] == 1

    # v1 kept only finished metrics, so it is measured again instead of replayed.
    legacy = {
        key: {"schema": "ci-budget-run-summary/v1", "identity": row["identity"], "max_minutes": 99}
        for key, row in summaries.items()
    }
    assert measure("legacy", later, legacy)[0] == fresh


def test_throttled_publication_waits_and_still_publishes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    slept = []
    monkeypatch.setattr(budget.time, "sleep", slept.append)
    responses = [
        FakeResponse(
            403, {"message": "You have exceeded a secondary rate limit"}, {"Retry-After": "7"}
        ),
        FakeResponse(200, {"content": {"sha": "next"}}),
    ]
    api = budget.GitHub("tok")
    api.backfill_halted = True  # Stopping backfill reads must not stop the checkpoint.
    api._session.request = lambda *_args, **_kwargs: responses.pop(0)
    assert budget.publish({}, api=api, sha="old") == "next"
    assert slept == [7.0]

    # A wait beyond the budget is refused instead of slept, and a plain 403 never waits.
    for headers, body in (({"Retry-After": "3600"}, "rate limit"), ({}, "Forbidden")):
        responses.append(FakeResponse(403, {"message": body}, headers))
        with pytest.raises(RuntimeError, match="GitHub API error 403"):
            budget.publish({}, api=api, sha="old")
    assert slept == [7.0]


def test_hard_failure_exit_treats_backfill_halt_as_recoverable():
    row = {"error": budget.BACKFILL_WALL_CLOCK_ERROR}
    errors = [f"{REPO}: measurement unavailable"]
    assert budget._hard_failure_exit(errors, {REPO: row}) == 0
    assert (
        budget._hard_failure_exit(errors + [f"{REPO}: issue reconciliation failed"], {REPO: row})
        == 1
    )
    assert (
        budget._hard_failure_exit(
            errors,
            {REPO: {"error": "GitHub API error 403: rate limit exceeded"}},
        )
        == 1
    )


def test_repeated_wall_clock_exhaustion_gives_skipped_repos_a_turn(monkeypatch):
    repos = ["stranske/Orchestrator", "stranske/Trend_Model_Project", budget.SOURCE_REPO]
    clock = [0.0]
    attempted = []
    persisted = {}

    def measure_one(repo, **kwargs):
        attempted.append(repo)
        clock[0] += budget.BACKFILL_WALL_CLOCK_BUDGET_SECONDS
        return {**metrics(p50=8), "sample_count": 1}

    def publish(report, **kwargs):
        persisted.update(json.loads(json.dumps(report)))
        return "next"

    monkeypatch.setattr(budget.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(budget, "gate_runs", lambda *_: [])
    monkeypatch.setattr(budget, "load_report", lambda api: (persisted.copy(), "previous"))
    monkeypatch.setattr(budget, "measure", measure_one)
    monkeypatch.setattr(budget, "publish", publish)
    monkeypatch.setattr(budget, "reconcile", lambda *_: None)

    for day in range(len(repos) + 1):
        now = NOW + timedelta(days=day)
        assert budget.run(FakeGitHub(), repos[:-1], now) == 0

    expected = [budget.SOURCE_REPO, "stranske/Orchestrator", "stranske/Trend_Model_Project"]
    assert attempted == [*expected, expected[0]]
    assert persisted[budget.SOURCE_REPO]["p50_series"][NOW.date().isoformat()] == 8
    assert (
        persisted[budget.SOURCE_REPO]["p50_series"][(NOW + timedelta(days=3)).date().isoformat()]
        == 8
    )


def test_wall_clock_budget_halts_backfill_publishes_summaries_and_resumes(tmp_path, monkeypatch):
    """Hitting the wall-clock budget halts job reads, publishes checkpoints, and resumes warm."""
    assert 0 < budget.BACKFILL_WALL_CLOCK_BUDGET_SECONDS < 60 * 60
    assert budget.PUBLISH_HEADROOM_SECONDS > 0
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(budget, "BACKFILL_READ_WORKERS", 1)  # pin which read halts
    monkeypatch.setattr(budget, "is_owner_excluded", lambda repo: repo == budget.SOURCE_REPO)
    monkeypatch.setattr(budget, "reconcile", lambda *_args, **_kwargs: None)

    repo_a = "stranske/Alpha"
    repo_b = "stranske/Beta"
    repo_c = "stranske/Gamma"
    runs_by_repo = {
        repo_a: [
            {
                "id": run_id,
                "status": "completed",
                "conclusion": "success",
                "run_attempt": 1,
                "head_sha": "a" * 40,
                "updated_at": (NOW - timedelta(hours=run_id)).isoformat(),
            }
            for run_id in (1, 2)
        ],
        repo_b: [
            {
                "id": run_id,
                "status": "completed",
                "conclusion": "success",
                "run_attempt": 1,
                "head_sha": "b" * 40,
                "updated_at": (NOW - timedelta(hours=run_id)).isoformat(),
            }
            for run_id in (10, 11, 12)
        ],
        repo_c: [
            {
                "id": 20,
                "status": "completed",
                "conclusion": "success",
                "run_attempt": 1,
                "head_sha": "c" * 40,
                "updated_at": (NOW - timedelta(hours=1)).isoformat(),
            }
        ],
    }
    minutes_by_id = {1: 6, 2: 8, 10: 10, 11: 20, 12: 30, 20: 9}

    clock = [1000.0]
    monkeypatch.setattr(budget.time, "monotonic", lambda: clock[0])

    prior_attempt = (NOW - timedelta(days=1)).isoformat()
    state: dict = {
        "report": {
            repo_a: {"backfill_attempted_at": prior_attempt},
            repo_b: {"backfill_attempted_at": prior_attempt},
            repo_c: {
                "p50_series": {(NOW - timedelta(days=1)).date().isoformat(): 9.0},
                "status": "measured",
                "backfill_attempted_at": prior_attempt,
            },
        },
        "published": [],
        "run_reads": [],
        "job_reads": [],
        "advance_clock": True,
    }

    def transport(method, url, **kwargs):
        path = urlsplit(url).path
        if method == "PUT":
            payload = json.loads(base64.b64decode(kwargs["json"]["content"]))
            state["report"] = payload
            state["published"].append(json.loads(json.dumps(payload)))
            return FakeResponse(200, {"content": {"sha": f"sha-{len(state['published'])}"}})
        if "/git/ref/" in path:
            return FakeResponse(200, {"ref": "refs/heads/ci-time-budget"})
        if "/contents/" in path:
            content = base64.b64encode(json.dumps(state["report"]).encode()).decode()
            return FakeResponse(200, {"sha": "blob", "content": content})
        parts = path.split("/")
        repo = f"{parts[2]}/{parts[3]}"
        if path.endswith("/pr-00-gate.yml/runs"):
            state["run_reads"].append(repo)
            runs = runs_by_repo[repo]
            return FakeResponse(200, {"total_count": len(runs), "workflow_runs": runs})
        run_id = int(path.split("/runs/")[1].split("/")[0])
        state["job_reads"].append((repo, run_id))
        if state["advance_clock"]:
            if (repo, run_id) == (repo_a, 2):
                clock[0] = 1000.0 + budget.CHECKPOINT_INTERVAL_SECONDS + 1.0
            elif (repo, run_id) == (repo_b, 11):
                clock[0] = 1000.0 + budget.BACKFILL_WALL_CLOCK_BUDGET_SECONDS
        jobs = [job("test", minutes_by_id[run_id], run_id=run_id, status="completed")]
        return FakeResponse(
            200, {"total_count": 1, "jobs": jobs}, {"X-RateLimit-Remaining": "4500"}
        )

    def invoke(name: str) -> int:
        api = budget.GitHub("tok")
        api.cache_dir = tmp_path / name
        api._session.request = transport
        state["run_reads"] = []
        state["job_reads"] = []
        return budget.run(api, [repo_a, repo_b, repo_c], NOW)

    assert invoke("cold-halted") == 0
    # Smallest backlog first: repo_c (1 run), repo_a (2), then repo_b (3).
    assert state["job_reads"] == [
        (repo_c, 20),
        (repo_a, 1),
        (repo_a, 2),
        (repo_b, 10),
        (repo_b, 11),
    ]
    assert state["run_reads"] == [repo_a, repo_a, repo_b, repo_b, repo_c, repo_c]
    # Incremental checkpoint publishes finished repos and keeps repo_c's earlier series.
    assert len(state["published"]) >= 3
    first_checkpoint = state["published"][0]
    assert {r["identity"]["id"] for r in first_checkpoint[repo_a]["run_summaries"].values()} == {
        1,
        2,
    }
    assert first_checkpoint[repo_c]["p50_series"] == {
        (NOW - timedelta(days=1)).date().isoformat(): 9.0,
        NOW.date().isoformat(): 9,
    }
    # Final persisted report retains repo_a complete and repo_b partial summaries.
    assert state["report"][repo_a]["status"] == "measured"
    assert state["report"][repo_a]["p50"] == 7
    assert state["report"][repo_b]["status"] == "unknown"
    assert state["report"][repo_b]["p50"] is None
    assert budget.BACKFILL_WALL_CLOCK_ERROR in state["report"][repo_b]["error"]
    assert {r["identity"]["id"] for r in state["report"][repo_b]["run_summaries"].values()} == {
        10,
        11,
    }
    assert state["report"][repo_b]["backfill"] == {"eligible_runs": 3, "pending_runs": 1}
    assert state["report"][repo_c]["status"] == "measured"

    # Subsequent invocation with an empty disk cache resumes from durable run_summaries.
    clock[0] = 10_000.0
    state["advance_clock"] = False
    assert invoke("warm-resume") == 0
    assert state["job_reads"] == [(repo_b, 12)]
    assert state["report"][repo_a]["status"] == "measured"
    assert state["report"][repo_a]["p50"] == 7
    assert state["report"][repo_b]["status"] == "measured"
    assert state["report"][repo_b]["p50"] == 20
    assert state["report"][repo_c]["status"] == "measured"
    assert state["report"][repo_c]["p50"] == 9


def test_measure_wall_clock_deadline_halts_before_remaining_job_reads(monkeypatch):
    runs = [
        {
            "id": run_id,
            "status": "completed",
            "conclusion": "success",
            "run_attempt": 1,
            "head_sha": "d" * 40,
            "updated_at": (NOW - timedelta(hours=run_id)).isoformat(),
        }
        for run_id in (1, 2, 3)
    ]
    monkeypatch.setattr(budget, "gate_runs", lambda *_args, **_kwargs: runs)
    monkeypatch.setattr(budget, "BACKFILL_READ_WORKERS", 1)
    clock = [500.0]
    monkeypatch.setattr(budget.time, "monotonic", lambda: clock[0])
    reads: list[int] = []

    class StubAPI:
        def run_jobs(self, repo, run):
            reads.append(run["id"])
            clock[0] = 600.0
            return [job("test", 12, run_id=run["id"], status="completed")]

    with pytest.raises(budget.MeasurementStopped, match=budget.BACKFILL_WALL_CLOCK_ERROR) as exc:
        budget.measure(REPO, api=StubAPI(), now=NOW, deadline=550.0)
    assert reads == [1]
    assert {row["identity"]["id"] for row in exc.value.run_summaries.values()} == {1}


def test_throttle_wait_respects_remaining_wall_clock_budget(monkeypatch):
    clock = [2000.0]
    slept: list[float] = []
    monkeypatch.setattr(budget.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(budget.time, "sleep", slept.append)

    api = budget.GitHub("tok")
    api.backfill_deadline = 2015.0
    api._session.request = lambda *_args, **_kwargs: FakeResponse(
        429, {"message": "You have exceeded a secondary rate limit"}, {"Retry-After": "30"}
    )
    with pytest.raises(RuntimeError, match="GitHub API error 429"):
        api.request("GET", f"/repos/{REPO}/actions/runs/1/jobs")
    assert slept == []
    assert api.backfill_halted is True


def test_configure_line_buffered_output_reconfigures_streams(monkeypatch):
    calls: list[tuple[str, bool]] = []

    class FakeStream:
        def __init__(self, name: str):
            self.name = name

        def reconfigure(self, *, line_buffering: bool = False):
            calls.append((self.name, line_buffering))

    monkeypatch.setattr(budget.sys, "stdout", FakeStream("stdout"))
    monkeypatch.setattr(budget.sys, "stderr", FakeStream("stderr"))
    budget._configure_line_buffered_output()
    assert calls == [("stdout", True), ("stderr", True)]


def test_backfill_cutoff_does_not_starve_tail_repos_or_source_repo(tmp_path, monkeypatch):
    """A slow mid-alphabet repo hitting the 35-min cutoff must not starve tail repos or Workflows."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(budget, "reconcile", lambda *_args, **_kwargs: None)

    repo_a = "stranske/Alpha"
    repo_slow = "stranske/Orchestrator"
    repo_tail = "stranske/TailConsumer"
    repo_source = budget.SOURCE_REPO

    def make_runs(base_id: int, count: int, at: datetime) -> list[dict]:
        return [
            {
                "id": base_id + idx,
                "status": "completed",
                "conclusion": "success",
                "run_attempt": 1,
                "head_sha": f"{(base_id + idx) % 16:x}" * 40,
                "updated_at": (at - timedelta(hours=idx + 1)).isoformat(),
            }
            for idx in range(count)
        ]

    clock = [1000.0]
    monkeypatch.setattr(budget.time, "monotonic", lambda: clock[0])

    # Start from a legacy production-shaped report (no new ordering fields yet):
    # Alpha measured, Orchestrator halted mid-backfill with partial summaries,
    # TailConsumer and Workflows skipped with 0 summaries.
    day0 = NOW
    day1 = NOW + timedelta(days=1)
    day2 = NOW + timedelta(days=2)
    prior_summary = {
        "schema": budget.RUN_SUMMARY_SCHEMA,
        "identity": {
            "repo": repo_slow,
            "id": 900,
            "run_attempt": 1,
            "head_sha": "a" * 40,
            "updated_at": (day0 - timedelta(hours=1)).isoformat(),
        },
        "created_at": None,
        "jobs": [
            {
                "name": "test",
                "conclusion": "success",
                "started_at": (day0 - timedelta(minutes=8)).isoformat(),
                "completed_at": (day0 - timedelta(minutes=1)).isoformat(),
                "html_url": "https://example.org/job",
            }
        ],
    }
    state: dict = {
        "report": {
            repo_a: {
                "status": "measured",
                "p50": 5.0,
                "measured_at": day0.isoformat(),
                "p50_series": {day0.date().isoformat(): 5.0},
                "run_summaries": {},
            },
            repo_slow: {
                "status": "unknown",
                "p50": None,
                "measured_at": day0.isoformat(),
                "error": budget.BACKFILL_WALL_CLOCK_ERROR,
                "p50_series": {day0.date().isoformat(): None},
                "run_summaries": {budget.run_summary_key(prior_summary["identity"]): prior_summary},
            },
            repo_tail: {
                "status": "unknown",
                "p50": None,
                "measured_at": day0.isoformat(),
                "error": budget.BACKFILL_WALL_CLOCK_ERROR,
                "p50_series": {day0.date().isoformat(): None},
                "run_summaries": {},
            },
            repo_source: {
                "status": "unknown",
                "p50": None,
                "measured_at": day0.isoformat(),
                "error": budget.BACKFILL_WALL_CLOCK_ERROR,
                "p50_series": {day0.date().isoformat(): None},
                "run_summaries": {},
            },
        },
        "runs_by_repo": {},
        "attempt_order": [],
    }

    def transport(method, url, **kwargs):
        path = urlsplit(url).path
        if method == "PUT":
            state["report"] = json.loads(base64.b64decode(kwargs["json"]["content"]))
            return FakeResponse(200, {"content": {"sha": "next-sha"}})
        if "/git/ref/" in path:
            return FakeResponse(200, {"ref": "refs/heads/ci-time-budget"})
        if "/contents/" in path:
            content = base64.b64encode(json.dumps(state["report"]).encode()).decode()
            return FakeResponse(200, {"sha": "blob-sha", "content": content})
        parts = path.split("/")
        repo = f"{parts[2]}/{parts[3]}"
        if path.endswith("/pr-00-gate.yml/runs"):
            runs = state["runs_by_repo"][repo]
            return FakeResponse(200, {"total_count": len(runs), "workflow_runs": runs})
        state["attempt_order"].append(repo)
        run_id = int(path.split("/runs/")[1].split("/")[0])
        if repo == repo_slow:
            # Orchestrator exhausts the 35-minute wall-clock cutoff on its first uncached job.
            clock[0] += budget.BACKFILL_WALL_CLOCK_BUDGET_SECONDS + 1.0
        jobs = [job("test", 8, run_id=run_id, status="completed")]
        return FakeResponse(
            200, {"total_count": 1, "jobs": jobs}, {"X-RateLimit-Remaining": "4500"}
        )

    def invoke(name: str, at: datetime) -> int:
        clock[0] = 1000.0
        state["attempt_order"] = []
        state["runs_by_repo"] = {
            repo_a: make_runs(100, 1, at),
            repo_slow: make_runs(200 + int((at - day0).days) * 10, 2, at),
            repo_tail: make_runs(300, 1, at),
            repo_source: make_runs(400, 1, at),
        }
        api = budget.GitHub("tok")
        api.cache_dir = tmp_path / name
        api._session.request = transport
        return budget.run(api, [repo_a, repo_slow, repo_tail], at)

    # Day 1: Workflows and previously skipped TailConsumer must run BEFORE slow Orchestrator.
    assert invoke("day1", day1) == 0
    assert state["report"][repo_source]["status"] == "measured"
    assert state["report"][repo_tail]["status"] == "measured"
    assert state["attempt_order"][0] == repo_source
    assert state["attempt_order"].index(repo_tail) < state["attempt_order"].index(repo_slow)
    assert state["report"][repo_a]["status"] == "measured"
    assert state["report"][repo_slow]["status"] == "unknown"

    # Day 2: Orchestrator still stalls, yet Workflows, Alpha, and TailConsumer all stay measured.
    assert invoke("day2", day2) == 0
    assert state["attempt_order"][0] == repo_source
    assert state["report"][repo_source]["status"] == "measured"
    assert state["report"][repo_tail]["status"] == "measured"
    assert state["report"][repo_a]["status"] == "measured"
    assert state["report"][repo_source]["p50_series"][day1.date().isoformat()] is not None
    assert state["report"][repo_source]["p50_series"][day2.date().isoformat()] is not None


def test_rate_limit_600s_reset_still_persists_collected_summaries(tmp_path, monkeypatch):
    """Primary rate limit with a 600s reset must not lose newly collected run_summaries."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(budget, "is_owner_excluded", lambda repo: repo == budget.SOURCE_REPO)
    monkeypatch.setattr(budget, "reconcile", lambda *_args, **_kwargs: None)
    # Finish the first two reads before the next batch hits the rate limit.
    monkeypatch.setattr(budget, "BACKFILL_READ_WORKERS", 2, raising=False)

    now_epoch = [1_700_000_000.0]
    reset_at = now_epoch[0] + 600.0
    slept: list[float] = []

    def fake_sleep(seconds: float) -> None:
        slept.append(seconds)
        now_epoch[0] += seconds

    monkeypatch.setattr(budget.time, "time", lambda: now_epoch[0])
    monkeypatch.setattr(budget.time, "sleep", fake_sleep)

    runs = [
        {
            "id": run_id,
            "status": "completed",
            "conclusion": "success",
            "run_attempt": 1,
            "head_sha": "e" * 40,
            "updated_at": (NOW - timedelta(hours=run_id)).isoformat(),
        }
        for run_id in (1, 2, 3)
    ]
    state: dict = {"report": {}, "rate_limited": False}

    def transport(method, url, **kwargs):
        path = urlsplit(url).path
        if state["rate_limited"] and now_epoch[0] < reset_at:
            return FakeResponse(
                403,
                {"message": "API rate limit exceeded for user ID 1."},
                {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(int(reset_at))},
            )
        if method == "PUT":
            state["report"] = json.loads(base64.b64decode(kwargs["json"]["content"]))
            return FakeResponse(200, {"content": {"sha": "saved-sha"}})
        if "/git/ref/" in path:
            return FakeResponse(200, {"ref": "refs/heads/ci-time-budget"})
        if "/contents/" in path:
            content = base64.b64encode(json.dumps(state["report"]).encode()).decode()
            return FakeResponse(200, {"sha": "blob", "content": content})
        if path.endswith("/pr-00-gate.yml/runs"):
            return FakeResponse(200, {"total_count": 3, "workflow_runs": runs})
        run_id = int(path.split("/runs/")[1].split("/")[0])
        if run_id == 3:
            state["rate_limited"] = True
            return FakeResponse(
                403,
                {"message": "API rate limit exceeded for user ID 1."},
                {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(int(reset_at))},
            )
        jobs = [job("test", run_id * 10, run_id=run_id, status="completed")]
        return FakeResponse(
            200, {"total_count": 1, "jobs": jobs}, {"X-RateLimit-Remaining": "4000"}
        )

    api = budget.GitHub("tok")
    api.cache_dir = tmp_path / "cache"
    api._session.request = transport
    assert budget.run(api, [REPO], NOW) == 1
    assert slept == [600.0]
    assert {row["identity"]["id"] for row in state["report"][REPO]["run_summaries"].values()} == {
        1,
        2,
    }


def test_stalled_source_repo_rotates_behind_skipped_consumers():
    """Even Workflows must rotate behind skipped consumers if it itself stalled."""
    day1 = NOW.isoformat()
    previous = {
        budget.SOURCE_REPO: {
            "status": "unknown",
            "backfill_attempted_at": day1,
            "backfill_stalled": True,
            "error": budget.BACKFILL_WALL_CLOCK_ERROR,
        },
        "stranske/Alpha": {
            "status": "unknown",
            "error": budget.BACKFILL_WALL_CLOCK_ERROR,
        },
        "stranske/Beta": {
            "status": "measured",
            "backfill_attempted_at": day1,
        },
    }
    ordered = budget._order_repos(
        ["stranske/Alpha", "stranske/Beta", budget.SOURCE_REPO],
        previous,
        {},
    )
    assert ordered == ["stranske/Alpha", "stranske/Beta", budget.SOURCE_REPO]


def test_rate_limit_checkpoint_uses_fallback_publish_credential_without_waiting(
    tmp_path, monkeypatch
):
    """A separate publish credential persists summaries immediately even on a 3600s reset."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(budget, "is_owner_excluded", lambda repo: repo == budget.SOURCE_REPO)
    monkeypatch.setattr(budget, "reconcile", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(budget, "BACKFILL_READ_WORKERS", 2)

    now_epoch = [1_700_000_000.0]
    reset_at = now_epoch[0] + 3600.0
    slept: list[float] = []
    monkeypatch.setattr(budget.time, "time", lambda: now_epoch[0])
    monkeypatch.setattr(budget.time, "sleep", slept.append)

    runs = [
        {
            "id": run_id,
            "status": "completed",
            "conclusion": "success",
            "run_attempt": 1,
            "head_sha": "f" * 40,
            "updated_at": (NOW - timedelta(hours=run_id)).isoformat(),
        }
        for run_id in (1, 2, 3)
    ]
    state: dict = {"report": {}, "rate_limited": False, "publish_tokens": []}

    def primary_transport(method, url, **kwargs):
        path = urlsplit(url).path
        if state["rate_limited"]:
            return FakeResponse(
                403,
                {"message": "API rate limit exceeded for user ID 1."},
                {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(int(reset_at))},
            )
        if "/git/ref/" in path:
            return FakeResponse(200, {"ref": "refs/heads/ci-time-budget"})
        if "/contents/" in path:
            content = base64.b64encode(json.dumps(state["report"]).encode()).decode()
            return FakeResponse(200, {"sha": "blob", "content": content})
        if path.endswith("/pr-00-gate.yml/runs"):
            return FakeResponse(200, {"total_count": 3, "workflow_runs": runs})
        run_id = int(path.split("/runs/")[1].split("/")[0])
        if run_id == 3:
            state["rate_limited"] = True
            return FakeResponse(
                403,
                {"message": "API rate limit exceeded for user ID 1."},
                {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(int(reset_at))},
            )
        jobs = [job("test", run_id * 10, run_id=run_id, status="completed")]
        return FakeResponse(
            200, {"total_count": 1, "jobs": jobs}, {"X-RateLimit-Remaining": "4000"}
        )

    def fallback_transport(method, url, **kwargs):
        assert method == "PUT"
        state["publish_tokens"].append(kwargs["headers"]["Authorization"])
        state["report"] = json.loads(base64.b64decode(kwargs["json"]["content"]))
        return FakeResponse(200, {"content": {"sha": "fallback-sha"}})

    api = budget.GitHub("primary-token")
    api.cache_dir = tmp_path / "cache"
    api._session.request = primary_transport
    publish_api = budget.GitHub("checkpoint-token")
    publish_api._session.request = fallback_transport

    assert budget.run(api, [REPO], NOW, publish_api=publish_api) == 1
    assert slept == []
    assert state["publish_tokens"] == ["Bearer checkpoint-token", "Bearer checkpoint-token"]
    assert {row["identity"]["id"] for row in state["report"][REPO]["run_summaries"].values()} == {
        1,
        2,
    }


def test_publish_falls_back_to_primary_wait_if_fallback_credential_fails(tmp_path, monkeypatch):
    """A misconfigured optional fallback token must not block primary credential wait/publish."""
    monkeypatch.chdir(tmp_path)
    now_epoch = [1_700_000_000.0]
    reset_at = now_epoch[0] + 600.0
    slept: list[float] = []

    def fake_sleep(seconds: float) -> None:
        slept.append(seconds)
        now_epoch[0] += seconds

    monkeypatch.setattr(budget.time, "time", lambda: now_epoch[0])
    monkeypatch.setattr(budget.time, "sleep", fake_sleep)

    def primary_transport(method, url, **kwargs):
        if now_epoch[0] < reset_at:
            return FakeResponse(
                403,
                {"message": "API rate limit exceeded"},
                {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(int(reset_at))},
            )
        return FakeResponse(200, {"content": {"sha": "recovered-sha"}})

    api = budget.GitHub("primary-token")
    api.rate_limited = True
    api._session.request = primary_transport

    broken_fallback = budget.GitHub("bad-token")
    broken_fallback._session.request = lambda *_a, **_kw: FakeResponse(
        403, {"message": "Resource not accessible by personal access token"}
    )

    assert budget.publish({}, api=api, sha="old", publish_api=broken_fallback) == "recovered-sha"
    assert slept == [600.0]

    # When api was not yet flagged rate_limited, a throttle on PUT switches immediately to fallback.
    slept.clear()
    fresh_primary = budget.GitHub("primary-token")
    fresh_primary._session.request = lambda *_a, **_kw: FakeResponse(
        403,
        {"message": "API rate limit exceeded"},
        {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(int(now_epoch[0] + 600.0))},
    )
    working_fallback = budget.GitHub("checkpoint-token")
    working_fallback._session.request = lambda *_a, **_kw: FakeResponse(
        200, {"content": {"sha": "direct-fallback-sha"}}
    )
    assert (
        budget.publish({}, api=fresh_primary, sha="old", publish_api=working_fallback)
        == "direct-fallback-sha"
    )
    assert slept == []


def test_main_wires_distinct_checkpoint_token_into_publish_api(monkeypatch):
    captured: list[tuple[str, str | None]] = []

    def fake_run(api, repos, now, *, publish_api=None):
        captured.append((api.token, publish_api.token if publish_api else None))
        return 0

    monkeypatch.setattr("sys.argv", ["ci_time_budget.py"])
    monkeypatch.setattr(budget, "extract_repos", lambda _p: [REPO])
    monkeypatch.setattr(budget, "run", fake_run)

    monkeypatch.setenv("GH_TOKEN", "owner-token")
    monkeypatch.setenv("CHECKPOINT_GH_TOKEN", "bot-token")
    assert budget.main() == 0

    monkeypatch.setenv("CHECKPOINT_GH_TOKEN", "owner-token")
    assert budget.main() == 0

    assert captured == [("owner-token", "bot-token"), ("owner-token", None)]


def _gate_run(run_id):
    return {
        "id": run_id,
        "status": "completed",
        "conclusion": "success",
        "run_attempt": 1,
        "head_sha": "f" * 40,
        "updated_at": (NOW - timedelta(hours=1)).isoformat(),
    }


def test_large_backlog_does_not_starve_later_repos(tmp_path, monkeypatch, capsys):
    """Reports of 2026-12-31 and 2027-01-01: one repo took the reads, nine stayed at zero.

    Alpha's window gains as many runs per day as one invocation can read, so a fixed
    alphabetical order never reaches the repos after it.
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(budget, "is_owner_excluded", lambda repo: repo == budget.SOURCE_REPO)
    monkeypatch.setattr(budget, "reconcile", lambda *_args, **_kwargs: None)
    alpha, beta, gamma = "stranske/Alpha", "stranske/Beta", "stranske/Gamma"
    reads_per_invocation = 8
    windows = {beta: [_gate_run(1)], gamma: [_gate_run(2), _gate_run(3)]}
    monkeypatch.setattr(budget, "gate_runs", lambda api, repo, start, end: windows[repo])
    clock = [0.0]
    monkeypatch.setattr(budget.time, "monotonic", lambda: clock[0])
    saved = {}

    def publish(report, *, api, sha):
        saved.update(json.loads(json.dumps(report)))
        return "sha"

    monkeypatch.setattr(budget, "load_report", lambda api: (dict(saved), "sha"))
    monkeypatch.setattr(budget, "publish", publish)
    day_reads = []

    class API:
        backfill_deadline = None
        backfill_halted = False

        def run_jobs(self, repo, run):
            day_reads.append((repo, run["id"]))
            clock[0] += budget.BACKFILL_WALL_CLOCK_BUDGET_SECONDS / reads_per_invocation
            return [job("test", 5, run_id=run["id"], status="completed")]

    progress = []
    for day in range(2):
        # Newest first, as the Actions API lists them.
        windows[alpha] = [_gate_run(1000 + n) for n in reversed(range(20 + 8 * day))]
        clock[0] = 10_000.0 * (day + 1)
        day_reads.clear()
        assert budget.run(API(), [alpha, beta, gamma], NOW) == 0
        # Bounded: at most one batch is in flight when the budget runs out.
        assert len(day_reads) < reads_per_invocation + budget.BACKFILL_READ_WORKERS
        assert len(day_reads) == len(set(day_reads))
        progress.append(len(saved[alpha]["run_summaries"]))

    assert saved[beta]["status"] == saved[gamma]["status"] == "measured"
    assert saved[beta]["backfill"] == {"eligible_runs": 1, "pending_runs": 0}
    # The large repo still advances, stays unknown, and says what is left.
    assert 0 < progress[0] < progress[1]
    assert saved[alpha]["status"] == "unknown"
    assert saved[alpha]["p50"] is None
    assert saved[alpha]["error"] == budget.BACKFILL_WALL_CLOCK_ERROR
    assert saved[alpha]["backfill"] == {
        "eligible_runs": 28,
        "pending_runs": 28 - progress[1],
    }
    assert f"'pending_runs': {28 - progress[1]}" in capsys.readouterr().out


def test_unreached_repo_keeps_summaries_and_reports_pending_runs(tmp_path, monkeypatch):
    """An exhausted budget leaves the row unknown with its coverage gap stated."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(budget, "is_owner_excluded", lambda repo: repo == budget.SOURCE_REPO)
    monkeypatch.setattr(budget, "reconcile", lambda *_args, **_kwargs: None)
    clock = [0.0]
    monkeypatch.setattr(budget.time, "monotonic", lambda: clock[0])

    def gate_runs(api, repo, start, end):
        clock[0] += budget.BACKFILL_WALL_CLOCK_BUDGET_SECONDS
        if repo == "stranske/Broken":
            raise RuntimeError("GitHub API error 404: Not Found")
        return [_gate_run(1), _gate_run(2)]

    monkeypatch.setattr(budget, "gate_runs", gate_runs)
    saved = {}
    monkeypatch.setattr(budget, "load_report", lambda api: ({}, "sha"))
    monkeypatch.setattr(
        budget, "publish", lambda report, *, api, sha: saved.update(report) or "sha"
    )
    budget.run(FakeGitHub(), [REPO, "stranske/Broken"], NOW)
    assert saved[REPO]["status"] == "unknown"
    assert saved[REPO]["backfill"] == {"eligible_runs": 2, "pending_runs": 2}
    assert saved["stranske/Broken"]["backfill"] is None  # not listed is not zero pending


def test_backfill_reads_overlap_and_a_failed_read_keeps_the_rest_of_its_batch(monkeypatch):
    workers = budget.BACKFILL_READ_WORKERS
    runs = [_gate_run(n) for n in range(1, 2 * workers + 1)]
    together = threading.Barrier(workers, timeout=10)  # breaks unless reads overlap
    reads = []

    class API:
        def run_jobs(self, repo, run):
            reads.append(run["id"])
            together.wait()
            if run["id"] == 2:
                raise RuntimeError("GitHub API error 502")
            return [job("test", 5, run_id=run["id"], status="completed")]

    with pytest.raises(budget.MeasurementStopped, match="502") as exc:
        budget.measure(REPO, api=API(), now=NOW, runs=runs)
    assert sorted(reads) == list(range(1, workers + 1))  # no batch after a failure
    kept = {row["identity"]["id"] for row in exc.value.run_summaries.values()}
    assert kept == set(range(1, workers + 1)) - {2}


def test_read_limit_bounds_one_invocation_and_the_next_one_continues(monkeypatch):
    runs = [_gate_run(n) for n in range(1, 8)]
    reads = []

    class API:
        backfill_reads_left = 6  # not a multiple of the batch size

        def run_jobs(self, repo, run):
            reads.append(run["id"])
            return [job("test", 5, run_id=run["id"], status="completed")]

    with pytest.raises(budget.MeasurementStopped) as exc:
        budget.measure(REPO, api=API(), now=NOW, runs=runs)
    assert str(exc.value) == budget.BACKFILL_READ_LIMIT_ERROR
    assert sorted(reads) == [1, 2, 3, 4, 5, 6]
    row = {"error": str(exc.value)}
    assert budget._hard_failure_exit([f"{REPO}: measurement unavailable"], {REPO: row}) == 0
    reads.clear()
    result = budget.measure(
        REPO, api=API(), now=NOW, runs=runs, prior_run_summaries=exc.value.run_summaries
    )
    assert reads == [7]
    assert result["sample_count"] == 7


def test_read_limit_gives_unread_repos_the_next_turn(monkeypatch):
    """A repo reached after the read cap was not attempted, so it goes first next time."""
    monkeypatch.setattr(budget, "is_owner_excluded", lambda repo: repo == budget.SOURCE_REPO)
    monkeypatch.setattr(budget, "reconcile", lambda *_: None)
    small, large = "stranske/Small", "stranske/Large"
    windows = {
        small: [_gate_run(n) for n in range(1, 5)],
        large: [_gate_run(n) for n in range(11, 17)],
    }
    monkeypatch.setattr(budget, "gate_runs", lambda api, repo, start, end: windows[repo])
    saved = {}
    monkeypatch.setattr(budget, "load_report", lambda api: (json.loads(json.dumps(saved)), "sha"))
    monkeypatch.setattr(
        budget, "publish", lambda report, *, api, sha: saved.update(report) or "sha"
    )
    reads = []

    class API:
        backfill_deadline = None
        backfill_halted = False

        def __init__(self):
            self.backfill_reads_left = 4

        def run_jobs(self, repo, run):
            reads.append(repo)
            return [job("test", 5, run_id=run["id"], status="completed")]

    assert budget.run(API(), [small, large], NOW) == 0
    assert reads == [small] * 4
    assert saved[small]["status"] == "measured"
    assert saved[large]["status"] == "unknown"
    assert saved[large]["error"] == budget.BACKFILL_READ_LIMIT_ERROR
    assert saved[large]["backfill"] == {"eligible_runs": 6, "pending_runs": 6}
    assert "backfill_attempted_at" not in saved[large]

    # Small gains fewer runs than Large still owes, yet Large keeps its turn.
    windows[small] = [*windows[small], _gate_run(5)]
    reads.clear()
    assert budget.run(API(), [small, large], NOW + timedelta(minutes=1)) == 0
    assert reads == [large] * 4


@pytest.mark.parametrize(
    "exhaust_mode,halt_page",
    [("wall_clock", 1), ("quota", 1), ("wall_clock", 2)],
    ids=["wall_clock", "quota", "wall_clock_final_page"],
)
@pytest.mark.parametrize("previously_measured", [False, True], ids=["new", "returning"])
def test_discovery_budget_exhaustion_rotates_starved_repos_first(
    tmp_path, monkeypatch, exhaust_mode, halt_page, previously_measured
):
    """If an early repo exhausts deadline or quota while paging, later repos go first next run."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(budget, "is_owner_excluded", lambda repo: repo == budget.SOURCE_REPO)
    monkeypatch.setattr(budget, "reconcile", lambda *_args, **_kwargs: None)
    alpha, beta, gamma = "stranske/Alpha", "stranske/Beta", "stranske/Gamma"
    alpha_runs = [_gate_run(1000 + n) for n in range(101)]
    beta_runs = [_gate_run(2001)]
    gamma_runs = [_gate_run(3001)]
    clock = [1000.0]
    monkeypatch.setattr(budget.time, "monotonic", lambda: clock[0])

    state: dict = {
        "report": {},
        "list_order": [],
        "job_reads": [],
    }
    if previously_measured:
        # Beta and Gamma had prior listing and measurement attempts before Alpha joined.
        yesterday = NOW - timedelta(days=1)
        for repo, p50 in ((beta, 6), (gamma, 8)):
            state["report"][repo] = {
                **budget.observation({}, metrics(p50), yesterday, repo=repo),
                "list_attempted_at": yesterday.isoformat(),
                "backfill_attempted_at": yesterday.isoformat(),
            }

    def transport(method, url, **kwargs):
        parsed = urlsplit(url)
        path = parsed.path
        query = parse_qs(parsed.query)
        if method == "PUT":
            state["report"] = json.loads(base64.b64decode(kwargs["json"]["content"]))
            return FakeResponse(200, {"content": {"sha": "next"}})
        if "/git/ref/" in path:
            return FakeResponse(200, {"ref": "refs/heads/ci-time-budget"})
        if "/contents/" in path:
            content = base64.b64encode(json.dumps(state["report"]).encode()).decode()
            return FakeResponse(200, {"sha": "blob", "content": content})
        parts = path.split("/")
        repo = f"{parts[2]}/{parts[3]}"
        if path.endswith("/pr-00-gate.yml/runs"):
            if not state["list_order"] or state["list_order"][-1] != repo:
                state["list_order"].append(repo)
            if repo == alpha:
                if query.get("per_page") == ["1"]:
                    return FakeResponse(
                        200, {"total_count": len(alpha_runs)}, {"X-RateLimit-Remaining": "4500"}
                    )
                page = int(query["page"][0])
                remaining = "4500"
                if page == halt_page:
                    if exhaust_mode == "wall_clock":
                        clock[0] += budget.BACKFILL_WALL_CLOCK_BUDGET_SECONDS
                    else:
                        remaining = str(budget.CHECKPOINT_QUOTA_RESERVE)
                chunk = alpha_runs[(page - 1) * 100 : page * 100]
                return FakeResponse(
                    200,
                    {"total_count": len(alpha_runs), "workflow_runs": chunk},
                    {"X-RateLimit-Remaining": remaining},
                )
            runs = beta_runs if repo == beta else gamma_runs
            return FakeResponse(
                200,
                {"total_count": len(runs), "workflow_runs": runs},
                {"X-RateLimit-Remaining": "4500"},
            )
        run_id = int(path.split("/runs/")[1].split("/")[0])
        state["job_reads"].append((repo, run_id))
        minutes = 6 if repo == beta else 8
        jobs = [job("test", minutes, run_id=run_id, status="completed")]
        return FakeResponse(
            200, {"total_count": 1, "jobs": jobs}, {"X-RateLimit-Remaining": "4500"}
        )

    def invoke(day: int) -> int:
        clock[0] = 10_000.0 * (day + 1)
        state["list_order"] = []
        state["job_reads"] = []
        api = budget.GitHub("tok")
        api.cache_dir = tmp_path / f"day-{day}"
        api._session.request = transport
        return budget.run(api, [alpha, beta, gamma], NOW + timedelta(days=day))

    # Day 0: Alpha starts paging first and exhausts budget/quota before Beta and Gamma can list.
    exit_day0 = invoke(0)
    assert exit_day0 == (0 if exhaust_mode == "wall_clock" else 1)
    assert state["list_order"] == [alpha]
    assert state["report"][beta]["backfill"] is None
    assert state["report"][gamma]["backfill"] is None

    # Day 1: Earlier attempts for Beta and Gamma must not make them look like the repo
    # that exhausted discovery. Both must be listed and measured before Alpha tries again.
    exit_day1 = invoke(1)
    assert exit_day1 == (0 if exhaust_mode == "wall_clock" else 1)
    assert state["list_order"] == [beta, gamma, alpha]
    assert state["report"][beta]["status"] == "measured"
    assert state["report"][beta]["p50"] == 6
    assert state["report"][beta]["backfill"] == {"eligible_runs": 1, "pending_runs": 0}
    assert state["report"][gamma]["status"] == "measured"
    assert state["report"][gamma]["p50"] == 8
    assert state["report"][gamma]["backfill"] == {"eligible_runs": 1, "pending_runs": 0}

    # Day 2: Alpha still cannot re-starve Beta and Gamma.
    exit_day2 = invoke(2)
    assert exit_day2 == (0 if exhaust_mode == "wall_clock" else 1)
    assert state["list_order"] == [beta, gamma, alpha]
    assert state["report"][beta]["status"] == "measured"
    assert state["report"][gamma]["status"] == "measured"


def test_deferred_listing_halted_repo_gets_turn_once_its_timestamp_is_oldest(tmp_path, monkeypatch):
    """A repo deferred after exhausting discovery budget still runs first once peers are newer."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(budget, "is_owner_excluded", lambda repo: repo == budget.SOURCE_REPO)
    monkeypatch.setattr(budget, "reconcile", lambda *_args, **_kwargs: None)
    alpha, beta = "stranske/Alpha", "stranske/Beta"
    clock = [1000.0]
    monkeypatch.setattr(budget.time, "monotonic", lambda: clock[0])
    state: dict = {"report": {}, "list_order": [], "day": 0}

    def gate_runs(api, repo, start, end):
        budget._ensure_backfill_can_read(api)
        state["list_order"].append(repo)
        if state["day"] == 0 and repo == alpha:
            clock[0] += budget.BACKFILL_WALL_CLOCK_BUDGET_SECONDS
            budget._ensure_backfill_can_read(api)
        return [_gate_run(10 if repo == alpha else 20)]

    monkeypatch.setattr(budget, "gate_runs", gate_runs)
    monkeypatch.setattr(
        budget, "load_report", lambda api: (json.loads(json.dumps(state["report"])), "sha")
    )
    monkeypatch.setattr(
        budget, "publish", lambda report, *, api, sha: state.update(report=report) or "sha"
    )

    class API:
        def __init__(self):
            self.backfill_deadline = None
            self.backfill_halted = False

        def run_jobs(self, repo, run):
            if state["day"] == 1 and repo == beta:
                clock[0] += budget.BACKFILL_WALL_CLOCK_BUDGET_SECONDS
            return [job("test", 5, run_id=run["id"], status="completed")]

    for day in range(3):
        state["day"] = day
        state["list_order"] = []
        clock[0] = 10_000.0 * (day + 1)
        assert budget.run(API(), [alpha, beta], NOW + timedelta(days=day)) == 0
        if day == 0:
            assert state["list_order"] == [alpha]
        elif day == 1:
            # Beta runs first and exhausts budget while measuring, so Alpha keeps Day 0 timestamp.
            assert state["list_order"] == [beta]
            assert state["report"][beta]["status"] == "measured"
        else:
            # Day 2: Alpha's attempt timestamp is older than Beta's, so Alpha goes first.
            assert state["list_order"] == [alpha, beta]
            assert state["report"][alpha]["status"] == "measured"
            assert state["report"][beta]["status"] == "measured"


def test_cached_listed_repo_still_measures_after_wall_clock_exhaustion(tmp_path, monkeypatch):
    """An already-listed repo with zero pending reads stays measured even after read time runs out."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(budget, "is_owner_excluded", lambda repo: repo == budget.SOURCE_REPO)
    monkeypatch.setattr(budget, "reconcile", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(budget, "BACKFILL_READ_WORKERS", 1)
    busy, cached = "stranske/Busy", "stranske/Cached"
    cached_run = _gate_run(501)
    busy_runs = [_gate_run(601), _gate_run(602)]

    # Build a valid cached run_summary and 6 consecutive healthy days for `cached`.
    identity = budget.immutable_run_identity(cached, cached_run)
    assert identity is not None
    cached_summary = {
        "schema": budget.RUN_SUMMARY_SCHEMA,
        "identity": identity,
        "created_at": cached_run["updated_at"],
        "jobs": [
            {
                "name": "test",
                "conclusion": "success",
                "started_at": (NOW - timedelta(minutes=9)).isoformat(),
                "completed_at": (NOW - timedelta(minutes=1)).isoformat(),
                "html_url": "https://example.org/job",
            }
        ],
    }
    prior_series = {
        (NOW - timedelta(days=offset)).date().isoformat(): 8.0
        for offset in range(1, budget.SERIES_WINDOW_DAYS)
    }
    prior_report = {
        cached: {
            "p50": 8.0,
            "p90": 8.0,
            "status": "measured",
            "p50_series": prior_series,
            "run_summaries": {budget.run_summary_key(identity): cached_summary},
            "backfill_attempted_at": (NOW - timedelta(days=1)).isoformat(),
        }
    }

    windows = {busy: busy_runs, cached: [cached_run]}
    monkeypatch.setattr(budget, "gate_runs", lambda api, repo, start, end: windows[repo])
    clock = [1000.0]
    monkeypatch.setattr(budget.time, "monotonic", lambda: clock[0])
    saved: dict = {}
    monkeypatch.setattr(
        budget, "load_report", lambda api: (json.loads(json.dumps(prior_report)), "sha")
    )
    monkeypatch.setattr(
        budget, "publish", lambda report, *, api, sha: saved.update(report) or "sha"
    )
    job_reads: list[tuple[str, int]] = []

    class API:
        backfill_deadline = None
        backfill_halted = False

        def run_jobs(self, repo, run):
            job_reads.append((repo, run["id"]))
            # Busy uses up the entire wall-clock budget during its first job read.
            clock[0] = 1000.0 + budget.BACKFILL_WALL_CLOCK_BUDGET_SECONDS
            return [job("test", 12, run_id=run["id"], status="completed")]

    assert budget.run(API(), [busy, cached], NOW) == 0
    assert job_reads == [(busy, 601)]
    assert saved[busy]["status"] == "unknown"
    assert saved[busy]["error"] == budget.BACKFILL_WALL_CLOCK_ERROR
    # Cached had 1 eligible run and 0 pending reads, so it must measure and keep its streak.
    assert saved[cached]["status"] == "measured"
    assert saved[cached]["p50"] == 8
    assert "error" not in saved[cached]
    assert saved[cached]["backfill"] == {"eligible_runs": 1, "pending_runs": 0}
    assert saved[cached]["drainable_in"] == 0
    assert saved[cached]["p50_series"][NOW.date().isoformat()] == 8

    # measure() directly with pre-listed cached runs also succeeds past deadline with 0 reads.
    class ForbiddenAPI:
        def run_jobs(self, repo, run):
            pytest.fail("Cached run should not trigger a job read")

    measured = budget.measure(
        cached,
        api=ForbiddenAPI(),
        now=NOW,
        prior_run_summaries=prior_report[cached]["run_summaries"],
        deadline=500.0,
        runs=[cached_run],
    )
    assert measured["p50"] == 8
    assert measured["sample_count"] == 1
    # Unlisted runs or pending unread runs still stop when the deadline has passed.
    with pytest.raises(budget.MeasurementStopped, match=budget.BACKFILL_WALL_CLOCK_ERROR):
        budget.measure(cached, api=ForbiddenAPI(), now=NOW, deadline=500.0)
    with pytest.raises(budget.MeasurementStopped, match=budget.BACKFILL_WALL_CLOCK_ERROR):
        budget.measure(busy, api=ForbiddenAPI(), now=NOW, deadline=500.0, runs=busy_runs)
