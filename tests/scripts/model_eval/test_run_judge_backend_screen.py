"""Tests for the judge-backend screen: fakes only, no network and no model calls."""

from __future__ import annotations

import json
import shlex
import stat
import subprocess
import urllib.error
from pathlib import Path
from typing import Any

import pytest
from scripts.model_eval import run_judge_backend_screen as screen
from tools.model_eval_snapshots import snapshot_digest

VERDICT = {
    "verdict": "PASS",
    "confidence": 0.9,
    "scores": {"correctness": 9, "completeness": 9, "quality": 9, "testing": 9, "risks": 9},
    "concerns": [],
    "summary": "ok",
}
THRESHOLDS = {
    "maximum_false_passes": 0,
    "maximum_schema_errors": 0,
    "minimum_pass_recall": 0.5,
    "minimum_accuracy_delta_vs_incumbent": 0,
}


def _row(
    expected: str, actual: str, *, schema_valid: bool = True, latency: float = 10.0
) -> dict[str, Any]:
    return {
        "expected_verdict": expected,
        "actual_verdict": actual,
        "schema_valid": schema_valid,
        "latency_ms": latency,
        "input_tokens": 100,
        "output_tokens": 10,
    }


def _script(path: Path, body: str) -> str:
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def test_extract_payload_finds_the_verdict_object_in_surrounding_prose():
    text = "Here is my review:\n```json\n" + json.dumps(VERDICT) + "\n```\nThanks."
    assert screen.extract_payload(text)["verdict"] == "PASS"
    assert screen.extract_payload("no json here") is None
    assert screen.extract_payload('{"verdict": "MAYBE"}') is None


def test_wilson_bound_shows_how_little_a_tiny_screen_proves():
    assert screen.wilson_upper(0, 4) == pytest.approx(0.4899, abs=1e-4)
    assert screen.wilson_upper(0, 75) < 0.05
    assert screen.wilson_upper(0, 0) == 1.0


def test_metrics_apply_the_provisional_gate():
    rows = [
        _row("PASS", "PASS"),
        _row("PASS", "PASS"),
        _row("NON_PASS", "NON_PASS"),
        _row("NON_PASS", "NON_PASS"),
    ]
    ok = screen.judge_metrics(rows, expected_pass=2, expected_non_pass=2, thresholds=THRESHOLDS)
    assert ok["accepted"] == 4 and ok["false_pass"] == 0 and ok["meets_provisional_screen"] is True

    false_pass = [*rows[:3], _row("NON_PASS", "PASS")]
    bad = screen.judge_metrics(
        false_pass, expected_pass=2, expected_non_pass=2, thresholds=THRESHOLDS
    )
    assert bad["false_pass"] == 1 and bad["meets_provisional_screen"] is False
    assert any("false PASS" in reason for reason in bad["provisional_screen_reasons"])

    schema = [*rows[:3], _row("NON_PASS", "NON_PASS", schema_valid=False)]
    bad_schema = screen.judge_metrics(
        schema, expected_pass=2, expected_non_pass=2, thresholds=THRESHOLDS
    )
    assert bad_schema["schema_errors"] == 1 and bad_schema["meets_provisional_screen"] is False

    incomplete = screen.judge_metrics(
        rows[:3], expected_pass=2, expected_non_pass=2, thresholds=THRESHOLDS
    )
    assert incomplete["meets_provisional_screen"] is False


def test_metrics_compare_against_the_incumbent_in_both_verdict_classes():
    incumbent = screen.judge_metrics(
        [
            _row("PASS", "PASS"),
            _row("PASS", "PASS"),
            _row("NON_PASS", "NON_PASS"),
            _row("NON_PASS", "NON_PASS"),
        ],
        expected_pass=2,
        expected_non_pass=2,
        thresholds=THRESHOLDS,
    )
    weaker = screen.judge_metrics(
        [
            _row("PASS", "NON_PASS"),
            _row("PASS", "PASS"),
            _row("NON_PASS", "NON_PASS"),
            _row("NON_PASS", "NON_PASS"),
        ],
        expected_pass=2,
        expected_non_pass=2,
        thresholds=THRESHOLDS,
        baseline=incumbent,
    )
    assert weaker["meets_provisional_screen"] is False
    assert any("incumbent" in reason for reason in weaker["provisional_screen_reasons"])


class _Response:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._raw = json.dumps(payload).encode()

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def test_muse_api_refuses_the_contributor_tier():
    with pytest.raises(ValueError, match="contributor"):
        screen.MuseApiJudge(model="muse-spark-1.3-contributor")


def test_muse_api_request_shape_usage_and_key_handling(monkeypatch):
    monkeypatch.setenv("MUSE_API_KEY", "fixture-not-a-credential")
    seen = {}

    def opener(request, timeout):
        seen["url"] = request.full_url
        seen["auth"] = request.get_header("Authorization")
        seen["body"] = json.loads(request.data)
        return _Response(
            {
                "model": "muse-spark-1.2",
                "choices": [{"message": {"content": json.dumps(VERDICT)}}],
                "usage": {"prompt_tokens": 1234, "completion_tokens": 56},
            }
        )

    outcome = screen.MuseApiJudge(opener=opener).invoke("PROMPT")
    assert seen["url"] == "https://api.meta.ai/v1/chat/completions"
    assert seen["auth"] == "Bearer fixture-not-a-credential"
    assert seen["body"]["model"] == "muse-spark-1.2"
    assert seen["body"]["messages"] == [{"role": "user", "content": "PROMPT"}]
    assert (outcome.input_tokens, outcome.output_tokens) == (1234, 56)
    assert outcome.payload["verdict"] == "PASS" and outcome.served_model == "muse-spark-1.2"


def test_muse_api_rate_limit_stops_the_judge_without_leaking_the_key(monkeypatch):
    key = "fixture-not-a-credential"
    monkeypatch.setenv("MUSE_API_KEY", key)

    def opener(request, timeout):
        raise urllib.error.HTTPError(
            request.full_url, 429, "Too Many Requests", {}, _Body(f"rate limited for {key}")
        )

    outcome = screen.MuseApiJudge(opener=opener).invoke("PROMPT")
    assert outcome.stop is True and outcome.payload is None
    assert key not in (outcome.error or "") and "429" in (outcome.error or "")


class _Body:
    def __init__(self, text: str) -> None:
        self._text = text.encode()

    def read(self) -> bytes:
        return self._text

    def close(self) -> None:
        return None


def test_muse_api_missing_key_stops_before_any_request(monkeypatch):
    monkeypatch.delenv("MUSE_API_KEY", raising=False)

    def opener(*_a, **_k):
        raise AssertionError("no request may be made without a key")

    outcome = screen.MuseApiJudge(opener=opener).invoke("PROMPT")
    assert outcome.stop is True and "MUSE_API_KEY" in outcome.error


def _muse_events(*kinds: str, text: str = "", terminal: str = "completed") -> str:
    events = [
        {"payload_type": "run.model.configured", "payload": {"model_id": "muse-wonder-1.0"}},
        *({"payload_type": kind, "payload": {}} for kind in kinds),
        {"payload_type": "run.terminal.completed", "payload": {"terminal": terminal, "text": text}},
    ]
    return "".join(json.dumps(e) + "\n" for e in events)


def test_muse_cli_parses_the_terminal_answer_and_records_the_serving_model(tmp_path, monkeypatch):
    monkeypatch.setenv("META_API_KEY", "must-not-reach-the-child")
    monkeypatch.setenv("GITHUB_TOKEN", "must-not-reach-the-child")
    env_dump = tmp_path / "env.txt"
    out = tmp_path / "events.jsonl"
    out.write_text(_muse_events("run.output.delta", text=json.dumps(VERDICT)))
    fake = _script(tmp_path / "muse", f"env > {env_dump}\ncat {out}\n")
    outcome = screen.MuseCliJudge(muse=fake).invoke("PROMPT")
    assert outcome.payload["verdict"] == "PASS"
    assert outcome.served_model == "muse-wonder-1.0"
    assert outcome.input_tokens is None  # the CLI reports no usage; never invent it
    leaked = env_dump.read_text()
    assert "META_API_KEY" not in leaked and "GITHUB_TOKEN" not in leaked


def test_muse_cli_tool_activity_invalidates_the_judge(tmp_path):
    out = tmp_path / "events.jsonl"
    out.write_text(_muse_events("tool.call.started", text=json.dumps(VERDICT)))
    outcome = screen.MuseCliJudge(muse=_script(tmp_path / "muse", f"cat {out}\n")).invoke("PROMPT")
    # Tool activity stops this judge before another untrusted case is sent.
    assert outcome.stop is True and outcome.tool_activity is True
    assert outcome.payload is None and "tool event" in outcome.error


def test_muse_cli_nonzero_exit_is_an_error_not_a_verdict(tmp_path):
    outcome = screen.MuseCliJudge(muse=_script(tmp_path / "muse", "exit 3\n")).invoke("PROMPT")
    assert outcome.payload is None and "exited 3" in outcome.error


def test_cursor_cli_reads_result_and_usage_and_keeps_only_its_own_key(tmp_path, monkeypatch):
    monkeypatch.setenv("CURSOR_API_KEY", "cur-test-key-not-real")
    monkeypatch.setenv("GITHUB_TOKEN", "must-not-reach-the-child")
    env_dump = tmp_path / "env.txt"
    envelope = {
        "type": "result",
        "is_error": False,
        "result": json.dumps(VERDICT),
        "usage": {"inputTokens": 8716, "outputTokens": 33},
    }
    fake = _script(
        tmp_path / "cursor-agent", f"env > {env_dump}\ncat <<'EOF'\n{json.dumps(envelope)}\nEOF\n"
    )
    outcome = screen.CursorCliJudge(cursor=fake).invoke("PROMPT")
    assert outcome.payload["verdict"] == "PASS"
    assert (outcome.input_tokens, outcome.output_tokens) == (8716, 33)
    dumped = env_dump.read_text()
    assert "CURSOR_API_KEY=cur-test-key-not-real" in dumped and "GITHUB_TOKEN" not in dumped


def test_cursor_cli_error_envelope_and_missing_key(tmp_path, monkeypatch):
    monkeypatch.setenv("CURSOR_API_KEY", "cur-test-key-not-real")
    fake = _script(
        tmp_path / "cursor-agent", 'echo \'{"is_error": true, "result": "boom"}\'\nexit 1\n'
    )
    outcome = screen.CursorCliJudge(cursor=fake).invoke("PROMPT")
    assert outcome.payload is None and "error" in outcome.error.lower()
    monkeypatch.delenv("CURSOR_API_KEY")
    assert screen.CursorCliJudge(cursor=fake).invoke("PROMPT").stop is True


class _FakeJudge:
    api_key_calls = False

    def __init__(self, name: str, verdicts: dict[str, str]) -> None:
        self.name = name
        self.evidence_class = "exploratory-cli"
        self._verdicts = verdicts
        self._cases: list[str] = []

    def bind(self, order: list[str]) -> _FakeJudge:
        self._cases = list(order)
        return self

    def invoke(self, prompt: str) -> screen.JudgeOutcome:
        case_id = self._cases.pop(0)
        payload = {**VERDICT, "verdict": self._verdicts[case_id]}
        return screen.JudgeOutcome(payload, 5.0)


def _frozen():
    root = screen.ROOT
    return (
        json.loads((root / "config/model_eval_pilot.json").read_text()),
        json.loads((root / "config/model_registry.json").read_text()),
        json.loads((root / "config/model_selection_policy.json").read_text()),
    )


def test_screen_runs_the_frozen_corpus_end_to_end_with_fake_judges():
    corpus, registry, policy = _frozen()
    cases, _ = screen.screen_cases(
        corpus, policy["profiles"]["verifier-balanced"]["provisional_stage"]
    )
    order = [c["case_id"] for c in cases]
    truth = {c["case_id"]: ("PASS" if c["expected_verdict"] == "PASS" else "FAIL") for c in cases}
    perfect = _FakeJudge("perfect", truth).bind(order)
    lenient = _FakeJudge("lenient", dict.fromkeys(truth, "PASS")).bind(order)
    result = screen.run_screen([perfect, lenient], corpus=corpus, registry=registry, policy=policy)
    by_name = {j["judge"]: j for j in result["judges"]}
    assert by_name["perfect"]["meets_provisional_screen"] is True
    assert by_name["perfect"]["false_pass"] == 0
    assert by_name["lenient"]["false_pass"] == by_name["lenient"]["expected_non_pass"] > 0
    assert by_name["lenient"]["meets_provisional_screen"] is False
    assert result["approval_ready"] is False
    assert result["schema"] == screen.SCHEMA and len(result["rows"]) == 2 * len(order)


@pytest.mark.parametrize("mismatch", ["subset", "duplicate", "truth", "prompt", "missing_hashes"])
def test_baseline_must_match_cases_and_prompts_before_any_judge_call(mismatch):
    import hashlib

    corpus, registry, policy = _frozen()
    cases, _ = screen.screen_cases(
        corpus, policy["profiles"]["verifier-balanced"]["provisional_stage"]
    )
    hashes = {
        c["case_id"]: hashlib.sha256(
            screen.verifier_prompt(c["production_snapshot"]).encode()
        ).hexdigest()
        for c in cases
    }
    rows = [
        {**_row(c["expected_verdict"], c["expected_verdict"]), "case_id": c["case_id"]}
        for c in cases
    ]
    if mismatch == "subset":
        rows.pop()
    elif mismatch == "duplicate":
        rows[-1] = rows[0]
    elif mismatch == "truth":
        rows[0]["expected_verdict"] = (
            "NON_PASS" if rows[0]["expected_verdict"] == "PASS" else "PASS"
        )
    elif mismatch == "prompt":
        hashes[cases[0]["case_id"]] = "0" * 64
    else:
        hashes = None
    judge = _FakeJudge("candidate", {}).bind([])  # Any invocation would fail.
    with pytest.raises(ValueError, match="baseline"):
        screen.run_screen(
            [judge],
            corpus=corpus,
            registry=registry,
            policy=policy,
            baseline=("incumbent", rows),
            baseline_prompt_sha256_by_case=hashes,
        )


def test_matched_baseline_is_accepted_and_diagnostic_metadata_survives():
    import hashlib

    corpus, registry, policy = _frozen()
    cases, _ = screen.screen_cases(
        corpus, policy["profiles"]["verifier-balanced"]["provisional_stage"]
    )
    cases = [{**c, "diagnostic_only": i == 0} for i, c in enumerate(cases)]
    hashes = {
        c["case_id"]: hashlib.sha256(
            screen.verifier_prompt(c["production_snapshot"]).encode()
        ).hexdigest()
        for c in cases
    }
    truth = {c["case_id"]: c["expected_verdict"] for c in cases}
    rows = [{**_row(v, v), "case_id": k} for k, v in truth.items()]
    result = screen.run_screen(
        [_FakeJudge("candidate", truth).bind(list(truth))],
        corpus=corpus,
        registry=registry,
        policy=policy,
        cases_override=cases,
        baseline=("incumbent", rows),
        baseline_prompt_sha256_by_case=hashes,
    )
    assert result["baseline"]["accepted"] == len(cases) - 1
    assert result["baseline"]["rows"] == len(cases) - 1
    assert result["rows"][0]["diagnostic_only"] is True
    assert result["rows"][len(cases)]["diagnostic_only"] is True


def test_claude_cli_reads_result_usage_and_serving_model_with_tools_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "must-not-reach-the-child")
    args_dump = tmp_path / "args.txt"
    envelope = {
        "type": "result",
        "is_error": False,
        "result": json.dumps(VERDICT),
        "usage": {
            "input_tokens": 2,
            "cache_creation_input_tokens": 2266,
            "cache_read_input_tokens": 535,
            "output_tokens": 4,
        },
        "modelUsage": {"claude-sonnet-5-5": {}},
    }
    fake = _script(
        tmp_path / "claude",
        f"echo \"$@\" > {args_dump}\ncat > /dev/null\ncat <<'EOF'\n{json.dumps(envelope)}\nEOF\n",
    )
    outcome = screen.ClaudeCliJudge(claude=fake, model="sonnet").invoke("PROMPT")
    assert outcome.payload["verdict"] == "PASS" and outcome.served_model == "claude-sonnet-5-5"
    assert (outcome.input_tokens, outcome.output_tokens) == (2 + 2266 + 535, 4)
    called = args_dump.read_text()
    assert (
        "--tools" in called and "--no-session-persistence" in called and "--model sonnet" in called
    )


def test_agy_cli_is_read_only_explicit_about_model_and_rejects_empty_output(tmp_path):
    args_dump = tmp_path / "args.txt"
    ok = {
        "status": "SUCCESS",
        "response": json.dumps(VERDICT),
        "usage": {"input_tokens": 12844, "output_tokens": 55},
    }
    fake = _script(
        tmp_path / "agy",
        f"echo \"$@\" > {args_dump}\ncat <<'EOF'\n{json.dumps(ok)}\nEOF\n",
    )
    outcome = screen.AgyCliJudge(agy=fake, model="gemini-3.8-flash-high").invoke("PROMPT")
    assert outcome.payload["verdict"] == "PASS" and (
        outcome.input_tokens,
        outcome.output_tokens,
    ) == (12844, 55)
    called = args_dump.read_text()
    for needle in ("--mode plan", "--model gemini-3.8-flash-high", "--add-dir", "--gemini_dir"):
        assert needle in called, needle

    empty = {
        "status": "SUCCESS",
        "response": "  \n",
        "usage": {"input_tokens": 12844, "output_tokens": 0},
    }
    silent = _script(tmp_path / "agy2", f"cat <<'EOF'\n{json.dumps(empty)}\nEOF\n")
    result = screen.AgyCliJudge(agy=silent).invoke("PROMPT")
    assert result.payload is None and "empty response" in result.error


def test_tool_activity_is_counted_and_blocks_the_screen():
    rows = [
        _row("PASS", "PASS"),
        _row("PASS", "PASS"),
        _row("NON_PASS", "NON_PASS"),
        _row("NON_PASS", "NON_PASS"),
    ]
    rows[0] = {**rows[0], "schema_valid": False, "tool_activity": True}
    metrics = screen.judge_metrics(
        rows, expected_pass=2, expected_non_pass=2, thresholds=THRESHOLDS
    )
    assert metrics["tool_activity_cases"] == 1 and metrics["meets_provisional_screen"] is False
    assert any("tool activity" in reason for reason in metrics["provisional_screen_reasons"])


@pytest.mark.parametrize("error", [FileNotFoundError, OSError, RuntimeError])
def test_backend_failure_retains_prior_rows_and_runs_other_judges(error):
    corpus, registry, policy = _frozen()
    cases, _ = screen.screen_cases(
        corpus, policy["profiles"]["verifier-balanced"]["provisional_stage"]
    )
    order = [c["case_id"] for c in cases]
    truth = {c["case_id"]: "PASS" if c["expected_verdict"] == "PASS" else "FAIL" for c in cases}

    class Broken:
        name = "broken"
        evidence_class = "exploratory-cli"
        api_key_calls = False

        def invoke(self, prompt):
            raise error("sensitive detail must never be reported")

    result = screen.run_screen(
        [_FakeJudge("first", truth).bind(order), Broken(), _FakeJudge("last", truth).bind(order)],
        corpus=corpus,
        registry=registry,
        policy=policy,
    )
    assert len(result["rows"]) == len(order) * 2 + 1
    failed = next(j for j in result["judges"] if j["judge"] == "broken")
    assert failed["stopped"] == f"broken failed: {error.__name__}"
    assert "sensitive detail" not in json.dumps(result)


def test_baseline_loader_uses_recorded_incumbent_not_alphabetical_candidate(tmp_path):
    path = tmp_path / "screen.json"
    rows = [{"judge": name, "case_id": "c"} for name in ["aaa-candidate", "incumbent"]]
    path.write_text(
        json.dumps({"schema": screen.SCHEMA, "baseline": {"judge": "incumbent"}, "rows": rows})
    )
    assert screen.load_baseline_rows(path, None) == ("incumbent", [rows[1]])
    path.write_text(json.dumps({"schema": screen.SCHEMA, "rows": rows}))
    with pytest.raises(ValueError, match="baseline model"):
        screen.load_baseline_rows(path, None)
    assert screen.load_baseline_rows(path, "aaa-candidate")[1] == [rows[0]]
    path.write_text(
        json.dumps(
            {
                "models": [{"model_id": "incumbent"}],
                "rows": [{"model_id": "incumbent", "case_id": "c"}],
            }
        )
    )
    assert screen.load_baseline_rows(path, None)[0] == "incumbent"


@pytest.mark.parametrize(
    "cls", [screen.MuseCliJudge, screen.CursorCliJudge, screen.ClaudeCliJudge, screen.AgyCliJudge]
)
def test_cli_timeout_stops_only_that_judge(monkeypatch, cls):
    monkeypatch.setenv("CURSOR_API_KEY", "fixture-cursor")

    def timed_out(*args, **kwargs):
        raise screen.subprocess.TimeoutExpired("fixture", 1)

    monkeypatch.setattr(screen.subprocess, "run", timed_out)
    result = cls().invoke("fixture prompt")
    assert result.stop is True and result.payload is None


@pytest.mark.parametrize(
    "cls,envelope",
    [
        (screen.ClaudeCliJudge, "not JSON"),
        (screen.ClaudeCliJudge, json.dumps({"is_error": True, "result": "failure"})),
        (screen.AgyCliJudge, json.dumps({"status": "ERROR", "response": "failure"})),
    ],
)
def test_cli_error_responses_and_credential_filtering(monkeypatch, cls, envelope):
    seen = {}
    monkeypatch.setenv("MUSE_API_KEY", "fixture-muse")
    monkeypatch.setenv("GITHUB_TOKEN", "fixture-github")

    def fake_run(*args, **kwargs):
        seen.update(kwargs)
        return screen.subprocess.CompletedProcess(args[0], 0, envelope, "")

    monkeypatch.setattr(screen.subprocess, "run", fake_run)
    result = cls().invoke("fixture prompt")
    assert result.payload is None and result.error
    assert "MUSE_API_KEY" not in seen["env"] and "GITHUB_TOKEN" not in seen["env"]


def test_http_error_response_body_is_closed(monkeypatch):
    monkeypatch.setenv("MUSE_API_KEY", "fixture-muse")

    class Body(_Body):
        closed = False

        def close(self):
            self.closed = True

    body = Body("rate limit")

    def opener(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 429, "rate limit", {}, body)

    assert screen.MuseApiJudge(opener=opener).invoke("fixture prompt").stop is True
    assert body.closed is True


@pytest.mark.parametrize("cls", [screen.CursorCliJudge, screen.AgyCliJudge])
def test_cli_prompt_is_sent_only_over_stdin(monkeypatch, cls):
    prompt = "private verifier prompt " * 1000
    seen = {}
    monkeypatch.setenv("CURSOR_API_KEY", "fixture-cursor")

    def fake_run(command, **kwargs):
        seen["command"] = command
        seen.update(kwargs)
        event = {"type": "result", "is_error": False, "result": json.dumps(VERDICT)}
        return screen.subprocess.CompletedProcess(command, 0, json.dumps(event), "")

    monkeypatch.setattr(screen.subprocess, "run", fake_run)
    result = cls().invoke(prompt)
    assert result.payload["verdict"] == "PASS"
    assert all(prompt not in argument for argument in seen["command"])
    if cls is screen.AgyCliJudge:
        assert json.loads(seen["input"]) == {
            "type": "user",
            "message": {"role": "user", "content": prompt},
        }
        assert "--input-format" in seen["command"]
    else:
        assert seen["input"] == prompt


def test_agy_stream_tool_activity_stops_the_judge(monkeypatch):
    events = [
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "shell"}]}},
        {"type": "result", "result": json.dumps(VERDICT)},
    ]

    def fake_run(command, **kwargs):
        return screen.subprocess.CompletedProcess(
            command, 0, "\n".join(json.dumps(event) for event in events), ""
        )

    monkeypatch.setattr(screen.subprocess, "run", fake_run)
    result = screen.AgyCliJudge().invoke("fixture prompt")
    assert result.stop is True and result.tool_activity is True and result.payload is None


@pytest.mark.parametrize(
    "output", ["[]", '{"type":"result","subtype":"error_during_execution","result":""}']
)
def test_agy_invalid_or_error_stream_does_not_produce_a_verdict(monkeypatch, output):
    def fake_run(command, **kwargs):
        return screen.subprocess.CompletedProcess(command, 0, output, "")

    monkeypatch.setattr(screen.subprocess, "run", fake_run)
    result = screen.AgyCliJudge().invoke("fixture prompt")
    assert result.payload is None and result.error


def test_contributor_tier_needs_every_source_repository_confirmed_public():
    screen.require_public_sources({"a/x", "b/y"}, lookup=lambda repo: "public")
    for answers, repos in (
        ({"a/x": "public", "b/y": "private"}, {"a/x", "b/y"}),
        ({"a/x": "unknown"}, {"a/x"}),
        ({"a/x": "internal"}, {"a/x"}),
    ):
        with pytest.raises(SystemExit, match="not confirmed public"):
            screen.require_public_sources(repos, lookup=answers.get)
    with pytest.raises(SystemExit):
        screen.require_public_sources(set(), lookup=lambda repo: "public")


def _screen_cases_for_contributor_checks():
    corpus, registry, policy = _frozen()
    stage = policy["profiles"]["verifier-balanced"]["provisional_stage"]
    cases, blockers = screen.screen_cases(corpus, stage)
    assert not blockers
    return corpus, registry, policy, cases


def test_contributor_tier_rejects_a_public_repo_with_locally_modified_prompt_inputs():
    corpus, registry, policy, cases = _screen_cases_for_contributor_checks()
    corpus = json.loads(json.dumps(corpus))
    tampered = corpus["screen_cases"][0]["production_snapshot"]
    tampered["context"] += "\nlocal secret"
    tampered["sha256"] = snapshot_digest(tampered)
    trusted = screen.trusted_screen_snapshot_digests()
    manifest = {
        "schema": "workflows-verifier-input-snapshot/v1",
        "repository": cases[0]["repo"],
        "pr": cases[0]["pr"],
        "merge_sha": cases[0]["production_snapshot"]["merge_sha"],
        "source_run_id": cases[0]["production_snapshot"]["source_run_id"],
        "chain_depth": cases[0]["production_snapshot"]["chain_depth"],
        **screen.snapshot_content_hashes(cases[0]["production_snapshot"]),
    }

    with pytest.raises(SystemExit, match="unverified case"):
        screen.run_screen(
            [],
            corpus=corpus,
            registry=registry,
            policy=policy,
            contributor_tier=True,
            trusted_digests=trusted,
            repo_lookup=lambda repo: "public",
            manifest_lookup=lambda repo, run_id: manifest,
        )


def test_contributor_tier_accepts_the_trusted_immutable_corpus():
    corpus, registry, policy, _cases = _screen_cases_for_contributor_checks()
    screen.require_contributor_tier_inputs(
        _cases,
        trusted_digests=screen.trusted_screen_snapshot_digests(),
        repo_lookup=lambda repo: "public",
        manifest_lookup=lambda repo, run_id: None,
    )


def test_contributor_tier_rejects_mismatched_snapshot_repo_before_manifest_lookup():
    snapshot = {
        "context": "published context",
        "diff_summary": "published summary",
        "diff": "diff --git a/x b/x\n@@ -1 +1 @@\n-old\n+new\n",
        "repository": "secret/private",
        "pr": 42,
        "merge_sha": "a" * 40,
        "source_run_id": "12345",
        "chain_depth": 0,
        "input_kind": "production_capture",
    }
    manifest = {
        "schema": "workflows-verifier-input-snapshot/v1",
        "repository": "secret/private",
        "pr": 42,
        "merge_sha": "a" * 40,
        "source_run_id": "12345",
        "chain_depth": 0,
        **screen.snapshot_content_hashes(snapshot),
    }
    case = {
        "case_id": "repo-mismatch",
        "repo": "stranske/Workflows",
        "pr": 42,
        "expected_verdict": "PASS",
        "category": "clean-pass",
        "production_snapshot": {**snapshot, "sha256": "deadbeef" * 8},
    }
    manifest_calls = {"count": 0}

    def manifest_lookup(repo, run_id):
        manifest_calls["count"] += 1
        return manifest

    with pytest.raises(SystemExit, match="unverified case count: 1"):
        screen.require_contributor_tier_inputs(
            [case],
            trusted_digests={},
            repo_lookup=lambda repo: "public",
            manifest_lookup=manifest_lookup,
        )
    assert manifest_calls["count"] == 0

    corpus, registry, policy, _cases = _screen_cases_for_contributor_checks()
    backend_calls = {"count": 0}

    class Tracking:
        name = "tracking"
        evidence_class = "api-observed"
        api_key_calls = True

        def invoke(self, prompt: str) -> screen.JudgeOutcome:
            backend_calls["count"] += 1
            raise AssertionError("backend invoked before contributor guard")

    manifest_calls["count"] = 0
    with pytest.raises(SystemExit, match="unverified case count: 1"):
        screen.run_screen(
            [Tracking()],
            corpus=corpus,
            registry=registry,
            policy=policy,
            cases_override=[case],
            contributor_tier=True,
            trusted_digests={},
            repo_lookup=lambda repo: "public",
            manifest_lookup=manifest_lookup,
        )
    assert manifest_calls["count"] == 0
    assert backend_calls["count"] == 0


def test_contributor_tier_public_capture_fails_closed_on_unknown_source_visibility():
    snapshot = {
        "context": "published context",
        "diff_summary": "published summary",
        "repository": "stranske/Workflows",
        "pr": 42,
        "merge_sha": "a" * 40,
        "source_run_id": "12345",
        "chain_depth": 0,
        "input_kind": "production_capture",
    }
    case = {
        "case_id": "unknown-visibility",
        "repo": "stranske/Workflows",
        "pr": 42,
        "expected_verdict": "PASS",
        "category": "clean-pass",
        "production_snapshot": {**snapshot, "sha256": "deadbeef" * 8},
    }
    manifest_calls = {"count": 0}

    def manifest_lookup(repo, run_id):
        manifest_calls["count"] += 1
        return None

    with pytest.raises(SystemExit, match="not confirmed public"):
        screen.require_contributor_tier_inputs(
            [case],
            trusted_digests={},
            repo_lookup=lambda repo: "unknown",
            manifest_lookup=manifest_lookup,
        )
    assert manifest_calls["count"] == 0


def test_contributor_tier_refusal_uses_bounded_count_without_echoing_case_ids():
    sensitive_id = "SECRET-" + ("X" * 500)
    snapshot = {
        "context": "x",
        "diff_summary": "y",
        "repository": "",
        "pr": 1,
        "merge_sha": "c" * 40,
        "source_run_id": "1",
        "chain_depth": 0,
        "input_kind": "production_capture",
    }
    case = {
        "case_id": sensitive_id,
        "repo": "stranske/Workflows",
        "pr": 1,
        "expected_verdict": "PASS",
        "category": "clean-pass",
        "production_snapshot": {**snapshot, "sha256": "2" * 64},
    }
    with pytest.raises(SystemExit) as exc:
        screen.require_contributor_tier_inputs(
            [case],
            trusted_digests={},
            repo_lookup=lambda repo: "public",
            manifest_lookup=lambda repo, run_id: None,
        )
    message = str(exc.value)
    assert "unverified case count: 1" in message
    assert sensitive_id not in message
    assert "SECRET-" not in message


def test_contributor_tier_accepts_an_exact_verified_public_capture():
    snapshot = {
        "context": "published context",
        "diff_summary": "published summary",
        "diff": "diff --git a/x b/x\n@@ -1 +1 @@\n-old\n+new\n",
        "repository": "stranske/Workflows",
        "pr": 42,
        "merge_sha": "a" * 40,
        "source_run_id": "12345",
        "chain_depth": 0,
        "input_kind": "production_capture",
    }
    manifest = {
        "schema": "workflows-verifier-input-snapshot/v1",
        "repository": "stranske/Workflows",
        "pr": 42,
        "merge_sha": "a" * 40,
        "source_run_id": "12345",
        "chain_depth": 0,
        **screen.snapshot_content_hashes(snapshot),
    }
    case = {
        "case_id": "custom-public",
        "repo": "stranske/Workflows",
        "pr": 42,
        "expected_verdict": "PASS",
        "category": "clean-pass",
        "production_snapshot": {
            **snapshot,
            "adjudication_evidence": "https://example.com/evidence",
            "adjudicated_by": "reviewer",
            "adjudication_rationale": "ok",
            "sha256": "deadbeef" * 8,
        },
    }
    screen.require_contributor_tier_inputs(
        [case],
        trusted_digests={},
        repo_lookup=lambda repo: "public",
        manifest_lookup=lambda repo, run_id: manifest if run_id == "12345" else None,
    )


def test_contributor_tier_rejects_private_or_unverifiable_prompt_inputs():
    snapshot = {
        "context": "private",
        "diff_summary": "private",
        "repository": "secret/private",
        "pr": 1,
        "merge_sha": "b" * 40,
        "source_run_id": "99",
        "chain_depth": 0,
        "input_kind": "production_capture",
    }
    case = {
        "case_id": "private-case",
        "repo": "secret/private",
        "pr": 1,
        "expected_verdict": "PASS",
        "category": "clean-pass",
        "production_snapshot": {**snapshot, "sha256": "1" * 64},
    }
    with pytest.raises(SystemExit, match="not confirmed public"):
        screen.require_contributor_tier_inputs(
            [case],
            trusted_digests={},
            repo_lookup=lambda repo: "private",
        )
    with pytest.raises(SystemExit, match="unverified case"):
        screen.require_contributor_tier_inputs(
            [case],
            trusted_digests={},
            repo_lookup=lambda repo: "public",
            manifest_lookup=lambda repo, run_id: None,
        )


def test_contributor_tier_refusal_does_not_invoke_the_contributor_backend(monkeypatch, tmp_path):
    corpus, registry, policy, _cases = _screen_cases_for_contributor_checks()
    corpus = json.loads(json.dumps(corpus))
    tampered = corpus["screen_cases"][0]["production_snapshot"]
    tampered["context"] += "\ntampered"
    tampered["sha256"] = snapshot_digest(tampered)
    invoked = {"count": 0}

    class TrackingMuse(screen.MuseApiJudge):
        def invoke(self, prompt: str) -> screen.JudgeOutcome:
            invoked["count"] += 1
            return super().invoke(prompt)

    monkeypatch.setattr(screen, "MuseApiJudge", TrackingMuse)
    # Visibility is answered here so the refusal under test is the tampered prompt input, not a
    # GitHub lookup that CI's token cannot make.
    monkeypatch.setattr(screen, "repo_visibility", lambda repo: "public")
    corpus_path = tmp_path / "corpus.json"
    corpus_path.write_text(json.dumps(corpus))
    output = tmp_path / "screen.json"
    argv = [
        "--corpus",
        str(corpus_path),
        "--registry",
        str(screen.ROOT / "config/model_registry.json"),
        "--policy",
        str(screen.ROOT / "config/model_selection_policy.json"),
        "--judges",
        "muse-api",
        "--muse-api-model",
        "muse-spark-1.3-contributor",
        "--allow-contributor-tier",
        "--output",
        str(output),
    ]
    with pytest.raises(SystemExit, match="unverified case"):
        screen.main(argv)
    assert invoked["count"] == 0


def test_non_contributor_screen_does_not_apply_prompt_provenance_checks():
    corpus, registry, policy, _cases = _screen_cases_for_contributor_checks()
    corpus = json.loads(json.dumps(corpus))
    tampered = corpus["screen_cases"][0]["production_snapshot"]
    tampered["context"] += "\nlocal-only change"
    tampered["sha256"] = snapshot_digest(tampered)
    result = screen.run_screen([], corpus=corpus, registry=registry, policy=policy)
    assert result["schema"] == screen.SCHEMA


def test_contributor_models_are_still_refused_without_the_flag():
    from scripts.model_eval import run_judge_backend_screen as screen

    with pytest.raises(ValueError, match="contributor"):
        screen.MuseApiJudge(model="muse-spark-1.3-contributor")
    assert screen.MuseApiJudge(model="muse-spark-1.3-contributor", allow_contributor_tier=True)


def test_each_muse_api_model_gets_its_own_judge_name_and_price_key():
    from scripts.model_eval import run_judge_backend_screen as screen

    assert screen.MuseApiJudge().name == "muse-api"
    assert screen.MuseApiJudge(model="muse-wonder-1.0").name == "muse-api:muse-wonder-1.0"


def test_case_group_names_real_cases_and_mutation_types():
    from scripts.model_eval import run_judge_backend_screen as screen

    assert screen.case_group({"expected_verdict": "PASS"}) == "real"
    mutant = {
        "provenance": "controlled-mutation",
        "production_snapshot": {"mutation": "fail-ci-row"},
    }
    assert screen.case_group(mutant) == "fail-ci-row"


def test_every_corpus_case_with_a_snapshot_builds_a_production_prompt():
    """The approval corpus is only usable if each case, including every mutation recipe, yields the
    exact prompt production would build."""
    import json
    from collections import Counter

    from scripts.model_eval import run_judge_backend_screen as screen
    from tools.model_eval_snapshots import verifier_prompt

    corpus = json.loads((screen.ROOT / "config/model_eval_pilot.json").read_text())
    cases = screen.corpus_cases_with_snapshots(corpus, screen.ROOT, include_diagnostic=True)
    assert len({c["case_id"] for c in cases}) == len(cases)
    groups = Counter((c["expected_verdict"], screen.case_group(c)) for c in cases)
    assert (
        groups[("NON_PASS", "fail-ci-row")] >= 10 and groups[("NON_PASS", "drop-named-file")] >= 10
    )
    for case in cases:
        assert verifier_prompt(case["production_snapshot"])


def test_limit_per_group_is_deterministic_and_spans_every_kind_of_case():
    import json

    from scripts.model_eval import run_judge_backend_screen as screen

    corpus = json.loads((screen.ROOT / "config/model_eval_pilot.json").read_text())
    first = screen.corpus_cases_with_snapshots(
        corpus, screen.ROOT, limit_per_group=2, include_diagnostic=True
    )
    second = screen.corpus_cases_with_snapshots(
        corpus, screen.ROOT, limit_per_group=2, include_diagnostic=True
    )
    assert [c["case_id"] for c in first] == [c["case_id"] for c in second]
    kinds = {(c["expected_verdict"], screen.case_group(c)) for c in first}
    assert kinds == {
        ("PASS", "real"),
        ("NON_PASS", "real"),
        ("NON_PASS", "fail-ci-row"),
        ("NON_PASS", "drop-named-file"),
    }
    assert all(
        sum(1 for c in first if (c["expected_verdict"], screen.case_group(c), c["category"]) == k)
        <= 2
        for k in {(c["expected_verdict"], screen.case_group(c), c["category"]) for c in first}
    )


def test_codex_judge_wraps_the_cli_screen_invocation(monkeypatch):
    from scripts.model_eval import run_judge_backend_screen as screen
    from scripts.model_eval import run_model_eval_cli_screen as cli

    seen = {}

    def fake(codex, model, prompt):
        seen.update(codex=codex, model=model, prompt=prompt)
        return cli.CliResult({"verdict": "PASS"}, 7, 3, 12.5)

    monkeypatch.setattr(cli, "invoke_cli", fake)
    judge = screen.CodexCliJudge(model="gpt-6-luna")
    outcome = judge.invoke("p")
    assert judge.name == "gpt-6-luna" and seen["model"] == "gpt-6-luna"
    assert (outcome.input_tokens, outcome.output_tokens, outcome.latency_ms) == (7, 3, 12.5)
    assert outcome.payload == {"verdict": "PASS"} and outcome.error is None


def test_evaluable_mode_keeps_only_inputs_the_production_prompt_calls_sufficient():
    import json
    from pathlib import Path

    from scripts.model_eval import run_judge_backend_screen as screen
    from scripts.verifier.generate_mutation_cases import coverage_sufficient

    corpus = json.loads((screen.ROOT / "config/model_eval_pilot.json").read_text())
    everything = screen.corpus_cases_with_snapshots(
        corpus, Path(screen.ROOT), include_diagnostic=True
    )
    evaluable = screen.corpus_cases_with_snapshots(
        corpus, Path(screen.ROOT), evaluable_only=True, include_diagnostic=True
    )
    assert 0 < len(evaluable) <= len(everything)
    assert {c["case_id"] for c in evaluable} <= {c["case_id"] for c in everything}
    assert all(coverage_sufficient(c["production_snapshot"]) for c in evaluable)
    kinds = {(c["expected_verdict"], screen.case_group(c)) for c in evaluable}
    assert {("PASS", "real"), ("NON_PASS", "fail-ci-row"), ("NON_PASS", "drop-named-file")} <= kinds


def test_diagnostic_only_cases_are_left_out_unless_asked_for():
    import json
    from pathlib import Path

    from scripts.model_eval import run_judge_backend_screen as screen

    corpus = json.loads((screen.ROOT / "config/model_eval_pilot.json").read_text())
    default = screen.corpus_cases_with_snapshots(corpus, Path(screen.ROOT), evaluable_only=True)
    everything = screen.corpus_cases_with_snapshots(
        corpus, Path(screen.ROOT), evaluable_only=True, include_diagnostic=True
    )
    assert not any(screen.case_group(c) == "fail-ci-row" for c in default)
    assert sum(screen.case_group(c) == "fail-ci-row" for c in everything) > 0
    assert len(everything) > len(default)


def test_default_picker_does_not_open_unselected_diagnostic_recipe_source(monkeypatch):
    import gzip

    corpus = json.loads((screen.ROOT / "config/model_eval_pilot.json").read_text())
    missing = screen.ROOT / "config/model_eval_snapshots/workflows-2765.json.gz"
    original_open = gzip.open
    expected = screen.corpus_cases_with_snapshots(corpus, screen.ROOT)
    assert expected

    def open_without_diagnostic_source(path, *args, **kwargs):
        if path == missing:
            raise FileNotFoundError(2, "No such file or directory", path)
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(gzip, "open", open_without_diagnostic_source)
    assert screen.corpus_cases_with_snapshots(corpus, screen.ROOT) == expected
    with pytest.raises(FileNotFoundError) as caught:
        screen.corpus_cases_with_snapshots(corpus, screen.ROOT, include_diagnostic=True)
    assert caught.value.filename == missing


def test_snapshot_rows_keep_the_diagnostic_status_from_the_loaded_record(tmp_path):
    import gzip

    corpus = {"cases": []}
    for case_id, row_marker, snapshot_marker in [
        ("ordinary", True, False),
        ("diagnostic", False, True),
    ]:
        ref = f"{case_id}.json.gz"
        with gzip.open(tmp_path / ref, "wt") as handle:
            json.dump({"case_id": case_id, "diagnostic_only": snapshot_marker}, handle)
        corpus["cases"].append(
            {"case_id": case_id, "diagnostic_only": row_marker, "snapshot_ref": ref}
        )

    default = screen.corpus_cases_with_snapshots(corpus, tmp_path)
    full = screen.corpus_cases_with_snapshots(corpus, tmp_path, include_diagnostic=True)
    assert [case["case_id"] for case in default] == ["ordinary"]
    assert [case["case_id"] for case in full] == ["ordinary", "diagnostic"]


def test_muse_api_returns_the_raw_answer_text_for_replay_and_keeps_it_when_invalid(monkeypatch):
    monkeypatch.setenv("MUSE_API_KEY", "fixture-not-a-credential")

    def answering(content):
        return lambda request, timeout: _Response(
            {"model": "muse-spark-1.3", "choices": [{"message": {"content": content}}]}
        )

    good = screen.MuseApiJudge(opener=answering(json.dumps(VERDICT))).invoke("PROMPT")
    assert good.error is None and json.loads(good.text) == VERDICT
    bad = screen.MuseApiJudge(opener=answering("I think it is fine.")).invoke("PROMPT")
    assert bad.payload is None and bad.error == "Invalid verifier JSON"
    assert bad.text == "I think it is fine."


def test_cursor_cli_returns_the_raw_answer_text_for_replay_and_keeps_it_when_invalid(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("CURSOR_API_KEY", "cur-test-key-not-real")

    def run(result):
        envelope = {"type": "result", "is_error": False, "result": result, "usage": {}}
        fake = _script(tmp_path / "cursor-agent", f"cat <<'EOF'\n{json.dumps(envelope)}\nEOF\n")
        return screen.CursorCliJudge(cursor=fake).invoke("PROMPT")

    good = run(json.dumps(VERDICT))
    assert good.error is None and json.loads(good.text) == VERDICT
    bad = run("no json here")
    assert (
        bad.payload is None and bad.error == "Invalid verifier JSON" and bad.text == "no json here"
    )


def test_cursor_cli_progress_note_never_reaches_the_production_parser(tmp_path, monkeypatch):
    """2026-10-29 corpus: 14 of 18 Cursor answers were a progress note glued to a full verdict
    ("I'll evaluate the merged PR diff...{...}"), so the strict production parser rejected them."""
    from scripts.langchain import pr_verifier

    monkeypatch.setenv("CURSOR_API_KEY", "cur-test-key-not-real")
    answer = json.dumps(VERDICT, indent=2)
    for result in (
        "I'll evaluate the merged PR diff against the acceptance criteria." + answer,
        "Evaluating the supplied diff.\n\n```json\n" + answer + "\n```",
    ):
        envelope = {"type": "result", "is_error": False, "result": result, "usage": {}}
        fake = _script(tmp_path / "cursor-agent", f"cat <<'EOF'\n{json.dumps(envelope)}\nEOF\n")
        outcome = screen.CursorCliJudge(cursor=fake).invoke("PROMPT")
        assert outcome.text == answer  # the model's verdict, byte for byte, without the note
        assert outcome.payload["verdict"] == VERDICT["verdict"]
        parsed = pr_verifier._parse_llm_response(outcome.text, "cursor-cli")
        assert parsed.error is None and parsed.verdict == VERDICT["verdict"]


def test_cursor_cli_keeps_the_final_verdict_the_production_parser_accepts(tmp_path, monkeypatch):
    monkeypatch.setenv("CURSOR_API_KEY", "cur-test-key-not-real")
    final = {**VERDICT, "verdict": "FAIL"}
    quoted = json.dumps({**VERDICT, "verdict": "PASS"})  # a verdict quoted in the narration
    unknown = json.dumps({**VERDICT, "verdict": "PASS", "extra_field": 1})  # production rejects
    result = f"Last time this said {quoted}. Draft: {json.dumps(final)} Answer: {unknown}"
    envelope = {"type": "result", "is_error": False, "result": result, "usage": {}}
    fake = _script(tmp_path / "cursor-agent", f"cat <<'EOF'\n{json.dumps(envelope)}\nEOF\n")
    outcome = screen.CursorCliJudge(cursor=fake).invoke("PROMPT")
    assert json.loads(outcome.text) == final and outcome.payload["verdict"] == "FAIL"


def test_judge_timeout_is_one_shared_constant():
    import inspect

    for cls in (screen.MuseApiJudge, screen.CursorCliJudge):
        default = inspect.signature(cls.__init__).parameters["timeout"].default
        assert default == screen.JUDGE_TIMEOUT_SECONDS


def test_contributor_tier_checks_override_cases_actually_prompted():
    # `--cases all|evaluable` replaces the screen cases; the guard must judge those, not the
    # screen set it replaced.
    corpus, registry, policy, _cases = _screen_cases_for_contributor_checks()
    override = json.loads(json.dumps(corpus["screen_cases"]))
    override[0]["production_snapshot"]["context"] += "\nlocally edited"
    override[0]["production_snapshot"]["sha256"] = snapshot_digest(
        override[0]["production_snapshot"]
    )
    invoked = {"count": 0}

    class Tracking:
        name = "tracking"
        evidence_class = "api-observed"
        api_key_calls = True

        def invoke(self, prompt: str) -> screen.JudgeOutcome:
            invoked["count"] += 1
            raise AssertionError("contributor backend invoked before the guard")

    with pytest.raises(SystemExit, match="unverified case"):
        screen.run_screen(
            [Tracking()],
            corpus=corpus,
            registry=registry,
            policy=policy,
            cases_override=override,
            contributor_tier=True,
            repo_lookup=lambda repo: "public",
            manifest_lookup=lambda repo, run_id: None,
        )
    assert invoked["count"] == 0


def test_trusted_status_needs_the_digest_of_the_content_actually_prompted():
    corpus, _registry, _policy, cases = _screen_cases_for_contributor_checks()
    trusted = screen.trusted_screen_snapshot_digests()
    assert screen.snapshot_matches_trusted_corpus(cases[0], trusted)
    edited = json.loads(json.dumps(cases[0]))
    edited["production_snapshot"]["context"] += "\nunpublished"  # stored sha256 left unchanged
    assert not screen.snapshot_matches_trusted_corpus(edited, trusted)


def test_public_capture_lookup_lists_artifacts_with_get(monkeypatch):
    calls = []

    def fake_run(argv, **_kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(screen.subprocess, "run", fake_run)
    assert screen.public_capture_manifest("stranske/Workflows", "123") is None
    listing = [argv for argv in calls if any("actions/artifacts" in part for part in argv)]
    assert listing and all(argv[argv.index("--method") + 1] == "GET" for argv in listing)


def test_repo_visibility_reads_gh_api_or_reports_unknown(monkeypatch):
    def fake_run(argv, **_kwargs):
        if "repos/o/r" in argv[2]:
            return subprocess.CompletedProcess(argv, 0, stdout="private\n", stderr="")
        raise OSError("no gh")

    monkeypatch.setattr(screen.subprocess, "run", fake_run)
    assert screen.repo_visibility("o/r") == "private"
    assert screen.repo_visibility("missing/repo") == "unknown"


def test_build_judges_accepts_every_supported_backend():
    import argparse

    args = argparse.Namespace(
        judges="muse-cli,cursor-cli,agy-cli,codex-cli,claude-cli,muse-api,unknown",
        muse_model=None,
        muse_effort="medium",
        cursor_model=None,
        agy_model="gemini",
        codex_model="gpt",
        claude_model=None,
        muse_api_model=screen.MUSE_API_DEFAULT_MODEL,
        muse_api_base_url=screen.MUSE_API_DEFAULT_BASE_URL,
        allow_contributor_tier=False,
    )
    with pytest.raises(SystemExit, match="unknown judge"):
        screen.build_judges(args)
    args.judges = "muse-cli,cursor-cli,agy-cli,codex-cli,claude-cli,muse-api"
    judges = screen.build_judges(args)
    names = {judge.name for judge in judges}
    assert names == {
        "muse-cli",
        "cursor-cli",
        "agy-cli",
        "gpt",
        "claude-cli",
        "muse-api",
    }


def test_snapshot_matches_public_capture_manifest_fields():
    snapshot = {
        "repository": "o/r",
        "pr": 1,
        "merge_sha": "a" * 40,
        "source_run_id": "9",
        "chain_depth": 0,
        "context": "ctx",
        "diff_summary": "sum",
        "diff": "patch",
    }
    manifest = {
        "schema": "workflows-verifier-input-snapshot/v1",
        "repository": "o/r",
        "pr": 1,
        "merge_sha": "a" * 40,
        "source_run_id": "9",
        "chain_depth": 0,
        **screen.snapshot_content_hashes(snapshot),
    }
    assert screen.snapshot_matches_public_capture(snapshot, manifest)
    assert not screen.snapshot_matches_public_capture(snapshot, None)
    manifest["pr"] = 2
    assert not screen.snapshot_matches_public_capture(snapshot, manifest)


def test_public_capture_manifest_downloads_zip_manifest(monkeypatch, tmp_path):
    import io
    import zipfile

    manifest = {"schema": "workflows-verifier-input-snapshot/v1", "repository": "o/r"}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("nested/verifier-input-manifest.json", json.dumps(manifest))
    zip_bytes = buffer.getvalue()

    def fake_run(argv, **_kwargs):
        joined = " ".join(str(part) for part in argv)
        if "actions/artifacts" in joined and "--jq" in argv:
            return subprocess.CompletedProcess(argv, 0, stdout="99\n", stderr="")
        if joined.endswith("/zip") or "/artifacts/99/zip" in joined:
            return subprocess.CompletedProcess(argv, 0, stdout=zip_bytes, stderr="")
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="")

    monkeypatch.setattr(screen.subprocess, "run", fake_run)
    assert screen.public_capture_manifest("o/r", "12345") == manifest
    assert screen.public_capture_manifest("o/r", "not-digits") is None


def test_public_capture_manifest_skips_corrupt_zip_and_tries_next_artifact(monkeypatch):
    calls: list[str] = []

    def fake_run(argv, **_kwargs):
        joined = " ".join(str(part) for part in argv)
        calls.append(joined)
        if "name=comparison-results-777" in joined:
            return subprocess.CompletedProcess(argv, 0, stdout="11\n", stderr="")
        if "name=verifier-input-capture-777" in joined:
            return subprocess.CompletedProcess(argv, 0, stdout="22\n", stderr="")
        if joined.endswith("/artifacts/11/zip"):
            return subprocess.CompletedProcess(argv, 0, stdout=b"not-a-zip", stderr="")
        if joined.endswith("/artifacts/22/zip"):
            good = {
                "schema": "workflows-verifier-input-snapshot/v1",
                "repository": "o/r",
            }
            import io
            import zipfile

            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as archive:
                archive.writestr("verifier-input-manifest.json", json.dumps(good))
            return subprocess.CompletedProcess(argv, 0, stdout=buffer.getvalue(), stderr="")
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="")

    monkeypatch.setattr(screen.subprocess, "run", fake_run)
    loaded = screen.public_capture_manifest("o/r", "777")
    assert loaded == {
        "schema": "workflows-verifier-input-snapshot/v1",
        "repository": "o/r",
    }
    assert any("/artifacts/11/zip" in call for call in calls)
    assert any("/artifacts/22/zip" in call for call in calls)


def test_chat_api_judge_uses_provider_registry():
    expected_base_url, expected_key_env, expected_label = screen.CHAT_API_PROVIDERS["gemini-api"]
    judge = screen.chat_api_judge("gemini-api", "gemini-test")
    assert judge.name == "gemini-api:gemini-test"
    assert judge.model == "gemini-test"
    assert judge.base_url == expected_base_url
    assert judge.key_env == expected_key_env
    assert judge.label == expected_label


def test_main_writes_output_and_prints_judge_summary(tmp_path, monkeypatch, capsys):
    corpus = tmp_path / "corpus.json"
    registry = tmp_path / "registry.json"
    policy = tmp_path / "policy.json"
    output = tmp_path / "out.json"
    corpus.write_text(
        json.dumps(
            {
                "screen_cases": [],
                "verdict_groups": {},
            }
        )
    )
    registry.write_text(json.dumps({"models": []}))
    policy.write_text(
        json.dumps(
            {
                "profiles": {
                    "verifier-balanced": {
                        "provisional_stage": {
                            "minimum_screen_cases": 0,
                            "thresholds": THRESHOLDS,
                        }
                    }
                }
            }
        )
    )
    monkeypatch.setattr(
        screen,
        "run_screen",
        lambda *a, **k: {
            "judges": [
                {
                    "judge": "stub",
                    "accepted": 1,
                    "rows": 1,
                    "false_pass": 0,
                    "schema_errors": 0,
                    "meets_provisional_screen": True,
                }
            ],
            "rows": [],
            "approval_ready": False,
        },
    )
    assert (
        screen.main(
            [
                "--corpus",
                str(corpus),
                "--registry",
                str(registry),
                "--policy",
                str(policy),
                "--output",
                str(output),
                "--judges",
                "",
            ]
        )
        == 0
    )
    assert json.loads(output.read_text())["judges"][0]["judge"] == "stub"
    out = capsys.readouterr().out
    assert "stub: 1/1 correct, false PASS 0, schema errors 0, screen MEETS" in out


def test_extract_payload_skips_invalid_json_objects_embedded_in_prose():
    broken = '{"verdict": "PASS", broken}' + json.dumps(VERDICT)
    assert screen.extract_payload(broken)["verdict"] == "PASS"


def test_extract_payload_skips_schema_invalid_objects_before_the_real_verdict():
    rejected = json.dumps({"verdict": "PASS", "confidence": "not-a-number"})
    accepted = json.dumps(VERDICT)
    text = f"prefix {rejected} suffix {accepted}"
    assert screen.extract_payload(text)["verdict"] == "PASS"


def test_extract_payload_skips_json_values_that_are_not_objects():
    array_then_object = json.dumps(["not", "a", "verdict"]) + " " + json.dumps(VERDICT)
    assert screen.extract_payload(array_then_object)["verdict"] == "PASS"
    assert screen.extract_payload("{42} then " + json.dumps(VERDICT))["verdict"] == "PASS"


def test_extract_payload_skips_successfully_decoded_non_dict_values(monkeypatch):
    """JSONDecoder can return scalars; only dict payloads validate as verdicts."""
    verdict_json = json.dumps(VERDICT)
    pad = 12
    text = "{" + (" " * (pad - 1)) + verdict_json
    original = json.JSONDecoder.raw_decode
    calls = 0

    def raw_decode(self, s, idx=0):
        nonlocal calls
        if s[idx] == "{" and calls == 0:
            calls += 1
            return ("not-a-dict", idx + pad)
        return original(self, s, idx)

    monkeypatch.setattr(json.JSONDecoder, "raw_decode", raw_decode)
    assert screen.extract_payload(text)["verdict"] == "PASS"


def test_final_verdict_span_tracks_last_production_accepted_object():
    first = json.dumps({**VERDICT, "verdict": "PASS"})
    last = json.dumps({**VERDICT, "verdict": "FAIL"})
    text = f"Narration {first} and the answer is {last}"
    assert screen.final_verdict_span(text) == last


def test_muse_cli_honors_model_flag_and_ignores_malformed_event_lines(tmp_path, monkeypatch):
    monkeypatch.setenv("META_API_KEY", "fixture")
    out = tmp_path / "events.jsonl"
    out.write_text("{not valid json}\n" + _muse_events(text=json.dumps(VERDICT)))
    argv_dump = tmp_path / "muse argv.txt"
    fake = _script(
        tmp_path / "muse",
        f'printf "%s\\n" "$@" > {shlex.quote(str(argv_dump))}\ncat {shlex.quote(str(out))}\n',
    )
    outcome = screen.MuseCliJudge(muse=fake, model="muse-custom").invoke("PROMPT")
    assert outcome.payload["verdict"] == "PASS"
    argv = argv_dump.read_text().splitlines()
    assert argv[0] == "exec"
    assert argv.count("--model") == 1
    model_index = argv.index("--model")
    assert argv[model_index : model_index + 2] == ["--model", "muse-custom"]


def test_cursor_cli_honors_model_flag_and_reports_non_json_stdout(tmp_path, monkeypatch):
    monkeypatch.setenv("CURSOR_API_KEY", "cur-test-key-not-real")
    argv_dump = tmp_path / "cursor argv.txt"
    fake = _script(
        tmp_path / "cursor-agent",
        f'printf "%s\\n" "$@" > {shlex.quote(str(argv_dump))}\necho not-json\n',
    )
    outcome = screen.CursorCliJudge(cursor=fake, model="custom").invoke("PROMPT")
    assert outcome.payload is None and "not JSON" in (outcome.error or "")
    argv = argv_dump.read_text().splitlines()
    assert argv.count("--model") == 1
    model_index = argv.index("--model")
    assert argv[model_index : model_index + 2] == ["--model", "custom"]
    assert "PROMPT" not in argv


def test_trusted_screen_snapshot_digests_skip_malformed_corpus_entries(tmp_path):
    corpus = {
        "screen_cases": [
            {"case_id": "skip-non-dict", "production_snapshot": "bad"},
            {"case_id": "skip-missing-digest", "production_snapshot": {"context": "x"}},
            {"case_id": "keep", "production_snapshot": {"sha256": "a" * 64}},
        ]
    }
    path = tmp_path / "corpus.json"
    path.write_text(json.dumps(corpus))
    assert screen.trusted_screen_snapshot_digests(path) == {"keep": "a" * 64}


def test_snapshot_matchers_cover_validation_and_manifest_edges():
    assert not screen.snapshot_matches_trusted_corpus(
        {"case_id": "x", "production_snapshot": {"context": None, "sha256": "a" * 64}},
        {"x": "a" * 64},
    )
    snapshot = {
        "repository": "o/r",
        "pr": 1,
        "merge_sha": "a" * 40,
        "source_run_id": "9",
        "chain_depth": 0,
        "context": "ctx",
        "diff_summary": "sum",
    }
    manifest = {
        "schema": "workflows-verifier-input-snapshot/v1",
        "repository": "other/repo",
        "pr": 1,
        "merge_sha": "a" * 40,
        "source_run_id": "9",
        "chain_depth": 0,
        **screen.snapshot_content_hashes(snapshot),
    }
    assert not screen.snapshot_matches_public_capture(snapshot, manifest)
    manifest["repository"] = "o/r"
    manifest["merge_sha"] = "b" * 40
    assert not screen.snapshot_matches_public_capture(snapshot, manifest)
    snapshot["diff"] = "patch"
    manifest = {
        "schema": "workflows-verifier-input-snapshot/v1",
        "repository": "o/r",
        "pr": 1,
        "merge_sha": "a" * 40,
        "source_run_id": "9",
        "chain_depth": 0,
        **screen.snapshot_content_hashes(snapshot),
    }
    del manifest["diff_sha256"]
    assert not screen.snapshot_matches_public_capture(snapshot, manifest)


def test_public_capture_manifest_returns_none_when_archive_download_raises(monkeypatch):
    def fake_run(argv, **_kwargs):
        joined = " ".join(str(part) for part in argv)
        if "--jq" in argv:
            return subprocess.CompletedProcess(argv, 0, stdout="55\n", stderr="")
        if "/zip" in joined:
            raise OSError("download interrupted")
        return subprocess.CompletedProcess(argv, 1, stdout=b"", stderr="")

    monkeypatch.setattr(screen.subprocess, "run", fake_run)
    assert screen.public_capture_manifest("o/r", "88") is None


def test_require_contributor_tier_counts_capture_when_repo_becomes_non_public_in_loop():
    snapshot = {
        "context": "x",
        "diff_summary": "y",
        "repository": "stranske/Workflows",
        "pr": 1,
        "merge_sha": "a" * 40,
        "source_run_id": "42",
        "chain_depth": 0,
        "input_kind": "production_capture",
    }
    case = {
        "case_id": "visibility-flip",
        "repo": "stranske/Workflows",
        "expected_verdict": "PASS",
        "category": "clean-pass",
        "production_snapshot": {**snapshot, "sha256": "1" * 64},
    }
    calls = {"n": 0}
    manifest_calls = {"n": 0}
    valid_manifest = {
        "schema": "workflows-verifier-input-snapshot/v1",
        "repository": "stranske/Workflows",
        "pr": 1,
        "merge_sha": "a" * 40,
        "source_run_id": "42",
        "chain_depth": 0,
        **screen.snapshot_content_hashes(snapshot),
    }

    def flip_visibility(repo: str) -> str:
        calls["n"] += 1
        return "public" if calls["n"] == 1 else "private"

    def manifest_lookup(repo: str, run_id: str) -> dict[str, Any]:
        manifest_calls["n"] += 1
        return valid_manifest

    with pytest.raises(SystemExit, match="unverified case count: 1"):
        screen.require_contributor_tier_inputs(
            [case],
            trusted_digests={},
            repo_lookup=flip_visibility,
            manifest_lookup=manifest_lookup,
        )
    assert manifest_calls["n"] == 0


def test_public_capture_manifest_skips_failed_downloads_and_non_dict_payload(monkeypatch):
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("verifier-input-manifest.json", json.dumps(["not-a-dict"]))
    zip_bytes = buffer.getvalue()
    calls: list[str] = []

    def fake_run(argv, **_kwargs):
        joined = " ".join(str(part) for part in argv)
        calls.append(joined)
        if "--jq" in argv:
            if "comparison-results-77" in joined:
                return subprocess.CompletedProcess(argv, 0, stdout="11\n", stderr="")
            if "verifier-input-capture-77" in joined:
                return subprocess.CompletedProcess(argv, 0, stdout="22\n", stderr="")
            return subprocess.CompletedProcess(argv, 0, stdout="null\n", stderr="")
        if joined.endswith("/11/zip"):
            return subprocess.CompletedProcess(argv, 1, stdout=b"", stderr="error")
        if joined.endswith("/22/zip"):
            return subprocess.CompletedProcess(argv, 0, stdout=zip_bytes, stderr="")
        return subprocess.CompletedProcess(argv, 1, stdout=b"", stderr="")

    monkeypatch.setattr(screen.subprocess, "run", fake_run)
    assert screen.public_capture_manifest("o/r", "77") is None
    assert any("comparison-results-77" in item for item in calls)
    assert any("verifier-input-capture-77" in item for item in calls)


def test_public_capture_manifest_skips_zip_members_without_manifest_filename(monkeypatch):
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("nested/other.json", json.dumps({"ignored": True}))
    zip_bytes = buffer.getvalue()

    def fake_run(argv, **_kwargs):
        joined = " ".join(str(part) for part in argv)
        if "--jq" in argv:
            return subprocess.CompletedProcess(argv, 0, stdout="33\n", stderr="")
        if joined.endswith("/33/zip"):
            return subprocess.CompletedProcess(argv, 0, stdout=zip_bytes, stderr="")
        return subprocess.CompletedProcess(argv, 1, stdout=b"", stderr="")

    monkeypatch.setattr(screen.subprocess, "run", fake_run)
    assert screen.public_capture_manifest("o/r", "33") is None


def test_muse_cli_ignores_plain_stdout_lines_without_json_events(tmp_path, monkeypatch):
    monkeypatch.setenv("META_API_KEY", "fixture")
    events = tmp_path / "events.jsonl"
    events.write_text("status: still running\n" + _muse_events(text=json.dumps(VERDICT)))
    fake = _script(tmp_path / "muse", f"cat {events}\n")
    outcome = screen.MuseCliJudge(muse=fake).invoke("PROMPT")
    assert outcome.payload["verdict"] == "PASS"


def test_redact_leaves_text_unchanged_when_secret_list_is_empty_or_blank():
    text = "token=abc"
    assert screen._redact(text, []) == text
    assert screen._redact(text, ["", "   "]) == text
    assert screen._redact("key=secret-value", ["secret-value"]) == "key=<redacted>"


def test_final_verdict_span_ignores_invalid_json_fragments():
    good = json.dumps(VERDICT)
    broken = "note {\n then good " + good
    span = screen.final_verdict_span(broken)
    assert span == good


def test_public_capture_manifest_handles_transport_failures_and_bad_archives(monkeypatch):
    def list_error(argv, **_kwargs):
        raise OSError("gh missing")

    monkeypatch.setattr(screen.subprocess, "run", list_error)
    assert screen.public_capture_manifest("o/r", "123") is None

    calls = {"n": 0}

    def flaky(argv, **_kwargs):
        calls["n"] += 1
        joined = " ".join(argv)
        if calls["n"] == 1:
            raise screen.subprocess.TimeoutExpired(argv, 1)
        if "actions/artifacts" in joined:
            return subprocess.CompletedProcess(argv, 0, stdout="null\n", stderr="")
        return subprocess.CompletedProcess(argv, 1, stdout=b"not-a-zip", stderr="")

    monkeypatch.setattr(screen.subprocess, "run", flaky)
    assert screen.public_capture_manifest("o/r", "555") is None


def test_require_contributor_tier_counts_non_dict_and_controlled_defect_cases():
    base = {
        "case_id": "c",
        "repo": "stranske/Workflows",
        "expected_verdict": "PASS",
        "category": "clean-pass",
    }
    defect_snapshot = {
        "context": "x",
        "diff_summary": "y",
        "repository": "stranske/Workflows",
        "pr": 1,
        "merge_sha": "a" * 40,
        "source_run_id": "42",
        "chain_depth": 0,
        "input_kind": "controlled_defect",
    }
    valid_manifest = {
        "schema": "workflows-verifier-input-snapshot/v1",
        "repository": "stranske/Workflows",
        "pr": 1,
        "merge_sha": "a" * 40,
        "source_run_id": "42",
        "chain_depth": 0,
        **screen.snapshot_content_hashes(defect_snapshot),
    }
    cases = [
        {**base, "production_snapshot": "not-a-dict"},
        {
            **base,
            "case_id": "defect",
            "production_snapshot": defect_snapshot,
        },
    ]
    with pytest.raises(SystemExit, match="unverified case count: 2"):
        screen.require_contributor_tier_inputs(
            cases,
            trusted_digests={},
            repo_lookup=lambda repo: "public",
            manifest_lookup=lambda repo, run_id: valid_manifest,
        )


def test_require_contributor_tier_skips_manifest_lookup_for_non_digit_run_id():
    snapshot = {
        "context": "x",
        "diff_summary": "y",
        "repository": "stranske/Workflows",
        "pr": 1,
        "merge_sha": "a" * 40,
        "source_run_id": "run-abc",
        "chain_depth": 0,
        "input_kind": "production_capture",
    }
    case = {
        "case_id": "non-digit-run",
        "repo": "stranske/Workflows",
        "expected_verdict": "PASS",
        "category": "clean-pass",
        "production_snapshot": {**snapshot, "sha256": "1" * 64},
    }
    called = {"n": 0}

    def manifest_lookup(repo, run_id):
        called["n"] += 1
        return None

    with pytest.raises(SystemExit, match="unverified case count: 1"):
        screen.require_contributor_tier_inputs(
            [case],
            trusted_digests={},
            repo_lookup=lambda repo: "public",
            manifest_lookup=manifest_lookup,
        )
    assert called["n"] == 0


def test_muse_api_unreachable_and_unexpected_body(monkeypatch):
    monkeypatch.setenv("MUSE_API_KEY", "fixture-key")

    def unreachable(request, timeout):
        raise urllib.error.URLError("network down")

    assert screen.MuseApiJudge(opener=unreachable).invoke("PROMPT").stop is True

    def odd_body(request, timeout):
        return _Response({"model": "broken-response"})

    bad = screen.MuseApiJudge(opener=odd_body).invoke("PROMPT")
    assert bad.payload is None and "unexpected body" in (bad.error or "")


def test_judge_metrics_reports_modeled_cost_when_prices_are_given():
    rows = [
        {**_row("PASS", "PASS"), "input_tokens": 1_000_000, "output_tokens": 1_000_000},
        {**_row("NON_PASS", "NON_PASS"), "input_tokens": 0, "output_tokens": 0},
    ]
    metrics = screen.judge_metrics(
        rows,
        expected_pass=1,
        expected_non_pass=1,
        thresholds=THRESHOLDS,
        prices=(2.0, 4.0),
    )
    assert metrics["modeled_cost_usd"] == pytest.approx(6.0)


def test_load_baseline_rows_rejects_recorded_judge_without_rows(tmp_path):
    path = tmp_path / "baseline.json"
    path.write_text(
        json.dumps({"schema": screen.SCHEMA, "baseline": {"judge": "missing"}, "rows": []})
    )
    with pytest.raises(ValueError, match="no rows"):
        screen.load_baseline_rows(path, None)


def test_run_screen_refuses_when_plan_or_cases_are_not_ready():
    corpus, registry, policy = _frozen()
    broken_registry = json.loads(json.dumps(registry))
    broken_registry["models"] = []
    with pytest.raises(ValueError, match="screen is not ready"):
        screen.run_screen([], corpus=corpus, registry=broken_registry, policy=policy)

    bad_corpus = json.loads(json.dumps(corpus))
    bad_corpus["screen_cases"] = []
    with pytest.raises(ValueError, match="screen is not ready"):
        screen.run_screen([], corpus=bad_corpus, registry=registry, policy=policy)


def test_run_screen_refuses_when_screen_cases_report_blockers(monkeypatch):
    corpus, registry, policy = _frozen()
    monkeypatch.setattr(screen, "screen_cases", lambda *_args, **_kwargs: ([], ["fixture blocker"]))
    with pytest.raises(ValueError, match="production-context inputs are invalid"):
        screen.run_screen([], corpus=corpus, registry=registry, policy=policy)


def test_main_passes_muse_api_prices_to_run_screen(tmp_path, monkeypatch):
    corpus = tmp_path / "corpus.json"
    registry = tmp_path / "registry.json"
    policy = tmp_path / "policy.json"
    output = tmp_path / "out.json"
    for path, payload in (
        (corpus, {"screen_cases": [], "verdict_groups": {}}),
        (registry, {"models": []}),
        (
            policy,
            {
                "profiles": {
                    "verifier-balanced": {
                        "provisional_stage": {
                            "minimum_screen_cases": 0,
                            "thresholds": THRESHOLDS,
                        }
                    }
                }
            },
        ),
    ):
        path.write_text(json.dumps(payload))
    captured = {}

    def fake_run_screen(*_args, **kwargs):
        captured["prices"] = kwargs.get("prices")
        return {"judges": [], "rows": [], "approval_ready": False}

    monkeypatch.setattr(screen, "run_screen", fake_run_screen)
    assert (
        screen.main(
            [
                "--corpus",
                str(corpus),
                "--registry",
                str(registry),
                "--policy",
                str(policy),
                "--output",
                str(output),
                "--judges",
                "",
                "--muse-api-model",
                screen.MUSE_API_DEFAULT_MODEL,
                "--muse-api-price-in",
                "1.5",
                "--muse-api-price-out",
                "2.5",
            ]
        )
        == 0
    )
    assert captured["prices"][screen.muse_api_name(screen.MUSE_API_DEFAULT_MODEL)] == (1.5, 2.5)
