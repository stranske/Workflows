"""Unit tests for ``scripts/repo_review_heartbeat.py``.

The 2026-05-13 cycle's #2087 PR added test coverage for the coordinator and
the round-2 runner, but its Non-Goals explicitly excluded heartbeat and
body-writer. Those two modules sit on the critical path of every per-repo
agent invocation and had zero direct test coverage. This module pins:

- happy path (process exits cleanly, sentinel reflects ``exited``)
- non-zero exit propagates as ``succeeded=False`` with the rc preserved
- spawn failure (invalid cmd) returns a sane HeartbeatResult, no crash
- hard timeout terminates a long-running process and reports ``timed_out``
- stall detection terminates a process that stops growing its log
- stall detection does NOT fire during the initial grace window
- the sentinel file is updated with each loop iteration

Tests use real subprocesses (``echo``, ``sleep``) to keep coverage honest —
the heartbeat loop is timing- and IO-sensitive, and mocking the poll loop
would defeat the purpose. Each test runs in well under 5s.
"""

from __future__ import annotations

import json
import signal
import subprocess
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from scripts import repo_review_heartbeat as heartbeat


def test_sentinel_path_appends_heartbeat_json_suffix(tmp_path: Path) -> None:
    log = tmp_path / "logs" / "agent.log"
    sentinel = heartbeat._sentinel_path_for_log(log)
    assert sentinel == tmp_path / "logs" / "agent.log.heartbeat.json"


def test_happy_path_exited_rc_zero(tmp_path: Path) -> None:
    log = tmp_path / "echo.log"
    result = heartbeat.run_with_heartbeat(
        ["/bin/sh", "-c", "echo hello"],
        prompt=None,
        cwd=tmp_path,
        env=None,
        log_file=log,
        timeout=10,
        heartbeat_interval=1,
        stall_threshold=10,
        label="echo",
    )
    assert result.succeeded is True
    assert result.returncode == 0
    assert result.stuck is False
    assert result.timed_out is False
    assert result.elapsed_seconds < 5
    assert log.read_text(encoding="utf-8").strip() == "hello"

    sentinel = json.loads(result.sentinel_path.read_text(encoding="utf-8"))
    assert sentinel["state"] == "exited"
    assert sentinel["note"].startswith("exited rc=0")


def test_non_zero_exit_propagates_returncode(tmp_path: Path) -> None:
    log = tmp_path / "fail.log"
    result = heartbeat.run_with_heartbeat(
        ["/bin/sh", "-c", "echo oops; exit 7"],
        prompt=None,
        cwd=tmp_path,
        env=None,
        log_file=log,
        timeout=10,
        heartbeat_interval=1,
        stall_threshold=10,
        label="fail",
    )
    assert result.succeeded is False
    assert result.returncode == 7
    assert result.stuck is False
    assert result.timed_out is False


def test_spawn_failure_returns_failed_result(tmp_path: Path) -> None:
    log = tmp_path / "missing.log"
    progress = tmp_path / "existing-progress.json"
    progress.write_text("{}\n", encoding="utf-8")
    result = heartbeat.run_with_heartbeat(
        ["/no/such/binary/" + "x" * 10],
        prompt=None,
        cwd=tmp_path,
        env=None,
        log_file=log,
        timeout=5,
        heartbeat_interval=1,
        stall_threshold=5,
        label="missing",
        progress_files=(progress,),
    )
    assert result.succeeded is False
    assert result.returncode is None
    assert result.stuck is False
    assert result.timed_out is False
    assert "spawn failed" in result.note

    sentinel = json.loads(result.sentinel_path.read_text(encoding="utf-8"))
    assert sentinel["state"] == "spawn_failed"
    assert sentinel["last_progress_mtime"] == progress.stat().st_mtime


def test_hard_timeout_terminates_long_running_subprocess(tmp_path: Path) -> None:
    log = tmp_path / "sleep.log"
    started = time.time()
    result = heartbeat.run_with_heartbeat(
        ["/bin/sh", "-c", "sleep 30"],
        prompt=None,
        cwd=tmp_path,
        env=None,
        log_file=log,
        timeout=2,
        heartbeat_interval=1,
        # stall_threshold MUST be >= timeout to disable stall detection,
        # so this test is purely about the hard-timeout path.
        stall_threshold=5,
        label="sleep",
    )
    elapsed = time.time() - started
    assert result.succeeded is False
    assert result.timed_out is True
    assert result.stuck is False
    # The runner allows up to 15s for graceful SIGTERM + 5s for SIGKILL on
    # top of the configured timeout — assert we didn't blow far past that.
    assert elapsed < 30

    sentinel = json.loads(result.sentinel_path.read_text(encoding="utf-8"))
    assert sentinel["state"] == "timed_out"


def test_stall_detection_terminates_silent_subprocess(tmp_path: Path) -> None:
    """A subprocess that writes something then sits silent past the stall
    threshold should be declared stuck and terminated — without waiting for
    the hard wall."""
    log = tmp_path / "stuck.log"
    # Write 'starting' immediately so the agent has shown initial signs of
    # life, then sleep silently. Stall detection only counts AFTER the
    # initial grace window (stall_threshold seconds since spawn). To exercise
    # the stuck path quickly we use stall_threshold=1: the loop will declare
    # stuck only once elapsed > 1s AND stall_for > 1s.
    cmd = ["/bin/sh", "-c", "echo starting; sleep 30"]
    started = time.time()
    result = heartbeat.run_with_heartbeat(
        cmd,
        prompt=None,
        cwd=tmp_path,
        env=None,
        log_file=log,
        timeout=20,
        heartbeat_interval=1,
        stall_threshold=1,
        label="stuck",
    )
    elapsed = time.time() - started
    assert result.succeeded is False
    assert result.stuck is True
    assert result.timed_out is False
    # Stall detection should kick in well before the 20s hard timeout.
    assert elapsed < 15

    sentinel = json.loads(result.sentinel_path.read_text(encoding="utf-8"))
    assert sentinel["state"] == "stuck"
    assert "stuck" in result.note


def test_stall_detection_skipped_during_initial_grace_window(tmp_path: Path) -> None:
    """A subprocess that goes silent BEFORE the stall_threshold has elapsed
    must NOT be declared stuck — agents are allowed to think silently for a
    while before producing initial output. Exercising this means: an agent
    that exits cleanly within the grace window despite never writing to its
    log should still succeed."""
    log = tmp_path / "quiet.log"
    # Sleep briefly without writing anything, then exit cleanly. The grace
    # window (stall_threshold=10) is longer than the sleep — so the stall
    # check is suppressed and the process exits normally.
    cmd = ["/bin/sh", "-c", "sleep 1; echo done"]
    result = heartbeat.run_with_heartbeat(
        cmd,
        prompt=None,
        cwd=tmp_path,
        env=None,
        log_file=log,
        timeout=10,
        heartbeat_interval=1,
        stall_threshold=10,
        label="quiet",
    )
    assert result.succeeded is True
    assert result.stuck is False
    assert result.timed_out is False


def test_progress_file_activity_prevents_false_stall(tmp_path: Path) -> None:
    """A quiet agent advancing its required artifact must remain healthy."""
    log = tmp_path / "artifact-writer.log"
    progress = tmp_path / "result.json"
    cmd = [
        "/bin/sh",
        "-c",
        "echo starting; sleep 1; touch result.json; sleep 1; touch result.json; "
        "sleep 1; touch result.json; sleep 1",
    ]

    result = heartbeat.run_with_heartbeat(
        cmd,
        prompt=None,
        cwd=tmp_path,
        env=None,
        log_file=log,
        timeout=10,
        heartbeat_interval=1,
        stall_threshold=2,
        label="artifact-writer",
        progress_files=(progress,),
    )

    assert result.succeeded is True
    assert result.stuck is False
    sentinel = json.loads(result.sentinel_path.read_text(encoding="utf-8"))
    assert sentinel["last_progress_mtime"] is not None


def test_prompt_is_piped_to_stdin(tmp_path: Path) -> None:
    log = tmp_path / "stdin.log"
    result = heartbeat.run_with_heartbeat(
        # `cat` reflects stdin to stdout, which is redirected to the log.
        ["/bin/cat"],
        prompt="the agent prompt body\n",
        cwd=tmp_path,
        env=None,
        log_file=log,
        timeout=5,
        heartbeat_interval=1,
        stall_threshold=5,
        label="cat",
    )
    assert result.succeeded is True
    assert log.read_text(encoding="utf-8") == "the agent prompt body\n"


def test_sentinel_payload_has_expected_fields(tmp_path: Path) -> None:
    log = tmp_path / "fields.log"
    result = heartbeat.run_with_heartbeat(
        ["/bin/sh", "-c", "echo done"],
        prompt=None,
        cwd=tmp_path,
        env=None,
        log_file=log,
        timeout=5,
        heartbeat_interval=1,
        stall_threshold=5,
        label="fields",
    )
    payload = json.loads(result.sentinel_path.read_text(encoding="utf-8"))
    expected_keys = {
        "state",
        "pid",
        "started_at",
        "last_check",
        "last_log_mtime",
        "last_progress_mtime",
        "elapsed_seconds",
        "stall_seconds",
        "note",
    }
    assert expected_keys.issubset(payload.keys())
    assert payload["state"] == "exited"
    assert isinstance(payload["pid"], int)


def test_sentinel_directory_is_created_on_demand(tmp_path: Path) -> None:
    nested_log = tmp_path / "a" / "b" / "c" / "deep.log"
    result = heartbeat.run_with_heartbeat(
        ["/bin/sh", "-c", "echo deep"],
        prompt=None,
        cwd=tmp_path,
        env=None,
        log_file=nested_log,
        timeout=5,
        heartbeat_interval=1,
        stall_threshold=5,
        label="deep",
    )
    assert result.succeeded is True
    assert nested_log.exists()
    assert result.sentinel_path.exists()


def test_spawn_uses_new_session_and_killpg(tmp_path: Path) -> None:
    """Popen must be called with start_new_session=True, and the terminate path
    must use os.killpg (not proc.send_signal / proc.kill) on stall/timeout."""
    log = tmp_path / "killpg_test.log"
    fake_pgid = 99999

    # Build a mock proc that looks alive for one heartbeat tick then triggers
    # the stall/timeout path by never advancing mtime.
    mock_proc = MagicMock()
    mock_proc.pid = 12345
    # poll() returning None means the process is still running (drives the loop)
    # then returning 0 after terminate to unblock proc.wait().
    mock_proc.poll.return_value = None
    mock_proc.wait.return_value = 0

    def _killpg_exited(_pgid: int, sig: int) -> None:
        if sig == 0:
            raise ProcessLookupError

    with (
        patch("subprocess.Popen", return_value=mock_proc) as mock_popen,
        patch("os.killpg", side_effect=_killpg_exited) as mock_killpg,
        patch("os.getpgid", return_value=fake_pgid),
    ):
        # Use timeout=1 and stall_threshold=1 so the loop terminates quickly.
        # log_file is never written, so mtime stays None and stall_for grows.
        heartbeat.run_with_heartbeat(
            ["fake-agent", "--arg"],
            prompt=None,
            cwd=tmp_path,
            env=None,
            log_file=log,
            timeout=1,
            heartbeat_interval=1,
            stall_threshold=1,
            label="killpg-test",
        )

    # Assert Popen was called with start_new_session=True
    assert mock_popen.call_count == 1
    _, popen_kwargs = mock_popen.call_args
    assert (
        popen_kwargs.get("start_new_session") is True
    ), "Popen must be called with start_new_session=True"

    # Assert os.killpg was called at least once with the process group id
    assert mock_killpg.call_count >= 1, "os.killpg must be called on the terminate path"
    first_killpg_call = mock_killpg.call_args_list[0]
    assert (
        first_killpg_call.args[0] == fake_pgid
    ), f"os.killpg first arg must be the pgid ({fake_pgid}), got {first_killpg_call.args[0]}"


def test_timeout_is_reported_when_child_exits_before_killpg(tmp_path: Path) -> None:
    """A just-exited child can make killpg race; that must not mask timeout."""
    mock_proc = MagicMock()
    mock_proc.pid = 12345
    mock_proc.poll.return_value = None

    with (
        patch("subprocess.Popen", return_value=mock_proc),
        patch("os.getpgid", return_value=12345),
        patch("os.killpg", side_effect=ProcessLookupError),
    ):
        result = heartbeat.run_with_heartbeat(
            ["fake-agent"],
            prompt=None,
            cwd=tmp_path,
            env=None,
            log_file=tmp_path / "race.log",
            timeout=0,
            heartbeat_interval=1,
            stall_threshold=1,
        )

    assert result.succeeded is False
    assert result.timed_out is True
    assert result.stuck is False


def test_timeout_escalates_to_sigkill_when_sigterm_does_not_exit(tmp_path: Path) -> None:
    mock_proc = MagicMock()
    mock_proc.pid = 12345
    mock_proc.poll.return_value = None
    mock_proc.wait.side_effect = [subprocess.TimeoutExpired("fake-agent", 15), 0]

    def _killpg_exited(_pgid: int, sig: int) -> None:
        if sig == 0:
            raise ProcessLookupError

    with (
        patch("subprocess.Popen", return_value=mock_proc),
        patch("os.getpgid", return_value=12345),
        patch("os.killpg", side_effect=_killpg_exited) as killpg,
    ):
        result = heartbeat.run_with_heartbeat(
            ["fake-agent"],
            prompt=None,
            cwd=tmp_path,
            env=None,
            log_file=tmp_path / "sigkill.log",
            timeout=0,
            heartbeat_interval=1,
            stall_threshold=1,
        )

    assert result.timed_out is True
    assert killpg.call_args_list[1].args == (12345, signal.SIGKILL)
    assert mock_proc.wait.call_args_list[1].kwargs == {"timeout": 5}


def test_prompt_broken_pipe_does_not_mask_clean_process_exit(tmp_path: Path) -> None:
    """A child that closes stdin before the prompt is sent is still observed."""
    log = tmp_path / "broken-pipe.log"
    mock_proc = MagicMock()
    mock_proc.pid = 123
    mock_proc.poll.return_value = 0
    mock_proc.stdin.write.side_effect = BrokenPipeError

    with patch("subprocess.Popen", return_value=mock_proc):
        result = heartbeat.run_with_heartbeat(
            ["fake-agent"],
            prompt="prompt",
            cwd=tmp_path,
            env=None,
            log_file=log,
            timeout=5,
            heartbeat_interval=1,
            stall_threshold=5,
        )

    assert result.succeeded is True
    assert result.returncode == 0
    mock_proc.stdin.close.assert_not_called()


def test_cancel_event_terminates_process_group_promptly(tmp_path: Path) -> None:
    import os
    import sys
    import threading

    pid_file = tmp_path / "group.pids"
    cancel_event = threading.Event()
    script = (
        f"import os, subprocess, sys, time; "
        f"child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
        f"open({str(pid_file)!r}, 'w').write(f'{{os.getpid()}}\\n{{child.pid}}\\n'); "
        f"time.sleep(60)"
    )

    def _trigger() -> None:
        deadline = time.monotonic() + 5.0
        while not pid_file.is_file() and time.monotonic() < deadline:
            time.sleep(0.05)
        cancel_event.set()

    trigger = threading.Thread(target=_trigger, daemon=True)
    trigger.start()
    started = time.monotonic()
    result = heartbeat.run_with_heartbeat(
        [sys.executable, "-c", script],
        prompt=None,
        cwd=tmp_path,
        env=None,
        log_file=tmp_path / "cancel.log",
        timeout=60,
        heartbeat_interval=30,
        stall_threshold=60,
        label="cancel-test",
        cancel_event=cancel_event,
    )
    elapsed = time.monotonic() - started
    trigger.join(timeout=5)

    assert result.succeeded is False
    assert result.cancelled is True
    assert result.timed_out is False
    assert result.stuck is False
    assert elapsed < 10

    sentinel = json.loads(result.sentinel_path.read_text(encoding="utf-8"))
    assert sentinel["state"] == "cancelled"

    pids = [int(line) for line in pid_file.read_text(encoding="utf-8").splitlines() if line]
    assert len(pids) == 2
    deadline = time.monotonic() + 0.5
    for pid in pids:
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            pass
        else:
            os.kill(pid, signal.SIGKILL)
            raise AssertionError(f"process {pid} survived cancel_event")


def test_cancel_event_already_set_skips_spawn(tmp_path: Path) -> None:
    import threading

    cancel_event = threading.Event()
    cancel_event.set()
    with patch("subprocess.Popen") as mock_popen:
        result = heartbeat.run_with_heartbeat(
            ["/bin/echo", "never"],
            prompt=None,
            cwd=tmp_path,
            env=None,
            log_file=tmp_path / "pre-cancel.log",
            timeout=10,
            heartbeat_interval=1,
            stall_threshold=10,
            cancel_event=cancel_event,
        )

    mock_popen.assert_not_called()
    assert result.succeeded is False
    assert result.cancelled is True
    sentinel = json.loads(result.sentinel_path.read_text(encoding="utf-8"))
    assert sentinel["state"] == "cancelled"


def test_cancel_event_kills_sigterm_ignoring_worker_after_leader_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When SIGTERM stops the leader, a worker in the same process group that
    ignores SIGTERM must still be SIGKILLed before cancellation returns."""
    import contextlib
    import os
    import sys
    import threading

    monkeypatch.setattr(heartbeat, "SIGTERM_GRACE_SECONDS", 0.5, raising=False)

    leader_pid_file = tmp_path / "leader.pid"
    worker_pid_file = tmp_path / "worker.pid"
    cancel_event = threading.Event()

    worker_code = (
        "import os, signal, time; "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        f"tmp = {str(worker_pid_file) + '.tmp'!r}; "
        f"dst = {str(worker_pid_file)!r}; "
        "f = open(tmp, 'w', encoding='utf-8'); "
        "f.write(f'{os.getpid()}\\n{os.getpgrp()}\\n'); f.close(); "
        "os.replace(tmp, dst); "
        "time.sleep(60)"
    )
    leader_code = (
        "import os, subprocess, sys, time; "
        f"tmp = {str(leader_pid_file) + '.tmp'!r}; "
        f"dst = {str(leader_pid_file)!r}; "
        "f = open(tmp, 'w', encoding='utf-8'); f.write(str(os.getpid())); f.close(); "
        "os.replace(tmp, dst); "
        f"subprocess.Popen([sys.executable, '-c', {worker_code!r}]); "
        "time.sleep(60)"
    )

    def _trigger() -> None:
        deadline = time.monotonic() + 5.0
        while (
            not (leader_pid_file.is_file() and worker_pid_file.is_file())
            and time.monotonic() < deadline
        ):
            time.sleep(0.02)
        cancel_event.set()

    trigger = threading.Thread(target=_trigger, daemon=True)
    trigger.start()
    started = time.monotonic()
    try:
        result = heartbeat.run_with_heartbeat(
            [sys.executable, "-c", leader_code],
            prompt=None,
            cwd=tmp_path,
            env=None,
            log_file=tmp_path / "cancel-ignore-sigterm.log",
            timeout=60,
            heartbeat_interval=30,
            stall_threshold=60,
            label="cancel-ignore-sigterm",
            cancel_event=cancel_event,
        )
        elapsed = time.monotonic() - started
        trigger.join(timeout=5)

        assert leader_pid_file.is_file(), "leader did not start"
        assert worker_pid_file.is_file(), "worker did not install SIG_IGN before cancellation"
        leader_pid = int(leader_pid_file.read_text(encoding="utf-8").strip())
        worker_lines = worker_pid_file.read_text(encoding="utf-8").splitlines()
        worker_pid = int(worker_lines[0].strip())
        worker_pgid = int(worker_lines[1].strip())
        assert (
            worker_pgid == leader_pid
        ), f"worker {worker_pid} pgid {worker_pgid} must match leader {leader_pid}"

        assert result.succeeded is False
        assert result.cancelled is True
        assert result.timed_out is False
        assert result.stuck is False
        assert result.returncode == -signal.SIGTERM
        assert elapsed < 5.0

        sentinel = json.loads(result.sentinel_path.read_text(encoding="utf-8"))
        assert sentinel["state"] == "cancelled"

        for label, pid in (("leader", leader_pid), ("worker", worker_pid)):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                pass
            else:
                raise AssertionError(f"{label} process {pid} survived cancel_event past deadline")
    finally:
        for pid_file in (leader_pid_file, worker_pid_file):
            if pid_file.is_file():
                first_line = pid_file.read_text(encoding="utf-8").splitlines()[:1]
                raw = first_line[0].strip() if first_line else ""
                if raw.isdigit():
                    with contextlib.suppress(ProcessLookupError):
                        os.kill(int(raw), signal.SIGKILL)


def test_termination_budget_stays_within_coordinator_deadline_and_shares_kill_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Default SIGTERM+SIGKILL budget fits inside the coordinator's grace window,
    and post-SIGKILL waiting shares one deadline across proc.wait and group poll."""
    from scripts import repo_review_coordinator as coordinator

    assert (
        heartbeat.SIGTERM_GRACE_SECONDS + heartbeat.SIGKILL_WAIT_SECONDS
        < coordinator.PRODUCT_USER_SESSIONS_TERM_GRACE_SECONDS
    )

    mock_proc = MagicMock()
    mock_proc.pid = 51515

    def _wait(timeout: float | None = None) -> int:
        if timeout == 0.05:
            raise subprocess.TimeoutExpired("fake-agent", timeout)
        time.sleep(0.08)
        raise subprocess.TimeoutExpired("fake-agent", timeout or 0)

    mock_proc.wait.side_effect = _wait

    monkeypatch.setattr(heartbeat, "_GROUP_POLL_INTERVAL_SECONDS", 0.01)
    started = time.monotonic()
    with (
        patch("os.getpgid", return_value=51515),
        patch("os.killpg", side_effect=lambda _pgid, sig: None),
    ):
        heartbeat._terminate_process_group(
            mock_proc,
            grace_seconds=0.05,
            kill_wait_seconds=0.1,
        )
    elapsed = time.monotonic() - started
    # Shared kill_deadline keeps post-SIGKILL wait bounded near 0.1s (not 0.1s + 0.1s).
    assert elapsed < 0.18


def test_terminate_process_group_falls_back_to_pid_when_getpgid_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If the leader already exited before os.getpgid, killpg still targets proc.pid."""
    monkeypatch.setattr(heartbeat, "SIGTERM_GRACE_SECONDS", 0.05)
    monkeypatch.setattr(heartbeat, "SIGKILL_WAIT_SECONDS", 0.05)
    mock_proc = MagicMock()
    mock_proc.pid = 42424
    mock_proc.wait.return_value = 0

    signals_sent: list[tuple[int, int]] = []
    alive = {"group": True}

    def _fake_killpg(pgid: int, sig: int) -> None:
        signals_sent.append((pgid, sig))
        if sig == signal.SIGKILL:
            alive["group"] = False
        elif sig == 0 and not alive["group"]:
            raise ProcessLookupError

    with (
        patch("os.getpgid", side_effect=ProcessLookupError),
        patch("os.killpg", side_effect=_fake_killpg),
    ):
        heartbeat._terminate_process_group(mock_proc)

    assert signals_sent[0] == (42424, signal.SIGTERM)
    assert (42424, signal.SIGKILL) in signals_sent
    assert signals_sent[-1] == (42424, 0)
