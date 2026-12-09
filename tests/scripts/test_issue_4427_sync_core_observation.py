from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts.consumer_sync import issue_4427_sync_core_observation as observation

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/issue_4427/handoff_comments.json"


def test_watermark_tracks_max_handoff_comment_id() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    wm = observation.HandoffWatermark(0).with_comments(data["issue_comments"])
    assert wm.max_handoff_comment_id == 9000000003


def test_poll_quiet_round_detects_new_handoff() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    comments = data["issue_comments"]

    def fetch_page(**_kwargs: object) -> list[dict]:
        return comments[-5:]

    with patch.object(observation.api_client, "fetch_issue_comments", return_value=comments):
        before = observation.HandoffWatermark(9000000002)
        after, new_handoff = observation.poll_quiet_round(
            "token",
            before,
            fetch_page=fetch_page,
        )
    assert new_handoff is True
    assert after.max_handoff_comment_id == 9000000003


def test_poll_quiet_round_is_quiet_when_watermark_current() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    comments = data["issue_comments"]

    def fetch_page(**_kwargs: object) -> list[dict]:
        return comments[-5:]

    with patch.object(observation.api_client, "fetch_issue_comments", return_value=comments):
        before = observation.HandoffWatermark(9000000003)
        after, new_handoff = observation.poll_quiet_round(
            "token",
            before,
            fetch_page=fetch_page,
        )
    assert new_handoff is False
    assert after.max_handoff_comment_id == 9000000003


def test_out_of_compliance_handoff_bodies_ignores_classification_comment() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    comments = list(data["issue_comments"])
    comments.append(
        {
            "id": 9000000099,
            "created_at": "2026-12-09T09:00:00Z",
            "body": "<!-- sync-core/v1 handoff-classification/v1 -->\n## sync-core/v1 handoff classification",
        }
    )
    bodies = observation.out_of_compliance_handoff_bodies(comments, tail=20)
    assert len(bodies) == 3
    assert not any("handoff-classification" in body for body in bodies)


def test_observe_sync_core_inactivity_counts_quiet_rounds_without_sleeping() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    comments = data["issue_comments"]
    polls = {"n": 0}

    def fetch_page(**_kwargs: object) -> list[dict]:
        return comments[-5:]

    with patch.object(observation.api_client, "fetch_issue_comments", return_value=comments):

        def poll_once(*_a: object, **_k: object) -> tuple[observation.HandoffWatermark, bool]:
            polls["n"] += 1
            before = observation.HandoffWatermark(9000000003)
            return before, False

        with patch.object(observation, "poll_quiet_round", side_effect=poll_once):
            quiet, history = observation.observe_sync_core_inactivity(
                "token",
                required_quiet_rounds=3,
                poll_interval_sec=0,
                sleep_fn=lambda _sec: None,
            )
    assert quiet == 3
    assert len(history) == 3
    assert polls["n"] == 3


def test_main_compliance_check_fails_on_active_handoffs() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    with (
        patch.dict("os.environ", {"GH_TOKEN": "tok"}),
        patch.object(
            observation.api_client,
            "fetch_issue_comments",
            return_value=data["issue_comments"],
        ),
    ):
        assert observation.main(["--compliance-check"]) == 1


def test_main_compliance_check_passes_when_tail_is_empty() -> None:
    with (
        patch.dict("os.environ", {"GH_TOKEN": "tok"}),
        patch.object(observation.api_client, "fetch_issue_comments", return_value=[]),
    ):
        assert observation.main(["--compliance-check"]) == 0


def test_main_requires_an_action() -> None:
    with pytest.raises(SystemExit):
        observation.main([])
