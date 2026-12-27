import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml


def _run_git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, text=True, capture_output=True)


def _commit(repo: Path, message: str) -> str:
    _run_git(repo, "add", ".")
    _run_git(repo, "commit", "-qm", message)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()


def _init_repo(repo: Path) -> None:
    _run_git(repo, "init", "-q")
    _run_git(repo, "config", "user.email", "test@example.com")
    _run_git(repo, "config", "user.name", "Test User")


def _run_checker(repo: Path, base: str, head: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(Path(__file__).resolve().parents[2] / "scripts/check_test_reversal.py"),
            base,
            head,
        ],
        cwd=repo,
        text=True,
        capture_output=True,
    )


def test_altered_assertion_is_reported(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _init_repo(repo)
    test_file = repo / "tests" / "test_code.py"
    test_file.parent.mkdir()
    test_file.write_text(
        "def test_exit_code():\n    code = 1\n    assert code == 1\n",
        encoding="utf-8",
    )
    base = _commit(repo, "base")

    test_file.write_text(
        "def test_exit_code():\n    code = 1\n    assert code == 0\n",
        encoding="utf-8",
    )
    head = _commit(repo, "weakened")

    result = _run_checker(repo, base, head)
    assert result.returncode == 1
    assert "tests/test_code.py::test_exit_code" in result.stderr
    assert "1 of 1 assertions changed" in result.stdout


def test_new_test_with_original_body_does_not_hide_edited_assertion(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    test_file = repo / "test_code.py"
    original_body = "    assert 1 == 1\n"
    test_file.write_text(f"def test_existing():\n{original_body}", encoding="utf-8")
    base = _commit(repo, "base")

    test_file.write_text(
        f"def test_existing():\n    assert 1 == 0\n\ndef test_added():\n{original_body}",
        encoding="utf-8",
    )
    head = _commit(repo, "edit existing test and add a copy of its original body")

    result = _run_checker(repo, base, head)
    assert result.returncode == 1
    assert "altered assertion in test_code.py::test_existing" in result.stderr
    assert "1 of 1 assertions changed" in result.stdout


def _base_repair_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _init_repo(repo)
    helper = repo / "app.py"
    helper.write_text("def value():\n    return 1\n", encoding="utf-8")
    tests_dir = repo / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_existing.py").write_text(
        "import app\n\n\ndef test_existing():\n    assert app.value() == 1\n",
        encoding="utf-8",
    )
    (tests_dir / "test_old_name.py").write_text(
        "def test_keep_me():\n    assert 2 + 2 == 4\n",
        encoding="utf-8",
    )
    base = _commit(repo, "base")
    return repo, base


def _assert_repair_passes(label: str, repo: Path, base: str, head: str) -> None:
    result = _run_checker(repo, base, head)
    assert result.returncode == 0, f"{label}: {result.stderr}{result.stdout}"
    assert result.stdout.strip().startswith("0 of"), label


def test_ordinary_repairs_pass(tmp_path: Path) -> None:
    repo, base = _base_repair_repo(tmp_path)
    (repo / "tests" / "test_new.py").write_text(
        "def test_brand_new():\n    assert True\n",
        encoding="utf-8",
    )
    _assert_repair_passes("new test file", repo, base, _commit(repo, "new-test"))

    repo2, base2 = _base_repair_repo(tmp_path / "case-new-assertion")
    (repo2 / "tests" / "test_existing.py").write_text(
        "import app\n\n\ndef test_existing():\n    assert app.value() == 1\n    assert app.value() > 0\n",
        encoding="utf-8",
    )
    _assert_repair_passes(
        "new assertion in old test", repo2, base2, _commit(repo2, "new-assertion")
    )

    repo3, base3 = _base_repair_repo(tmp_path / "case-reformat")
    (repo3 / "tests" / "test_existing.py").write_text(
        "import app\n\n\ndef test_existing():\n    assert app.value()==1\n",
        encoding="utf-8",
    )
    _assert_repair_passes("reformatted assertion", repo3, base3, _commit(repo3, "reformat"))

    repo4, base4 = _base_repair_repo(tmp_path / "case-rename")
    (repo4 / "tests" / "test_old_name.py").unlink()
    (repo4 / "tests" / "test_new_name.py").write_text(
        "def test_renamed():\n    assert 2 + 2 == 4\n",
        encoding="utf-8",
    )
    _assert_repair_passes("renamed test with same body", repo4, base4, _commit(repo4, "rename"))

    repo5, base5 = _base_repair_repo(tmp_path / "case-setup")
    (repo5 / "tests" / "test_existing.py").write_text(
        "import app\n\n\ndef test_existing(monkeypatch):\n    monkeypatch.setenv('REPAIR_SETUP', '1')\n    expected_setup = 'ready'\n    _ = expected_setup\n    assert app.value() == 1\n",
        encoding="utf-8",
    )
    _assert_repair_passes("changed set-up only", repo5, base5, _commit(repo5, "setup"))


def test_unreadable_file_is_not_a_pass(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _init_repo(repo)
    broken = repo / "tests" / "test_broken.py"
    broken.parent.mkdir()
    broken.write_text("def test_broken(:\n    assert True\n", encoding="utf-8")
    base = _commit(repo, "base")
    (repo / "note.txt").write_text("touch\n", encoding="utf-8")
    head = _commit(repo, "head-again")

    result = _run_checker(repo, base, head)
    assert result.returncode == 2
    assert result.returncode != 0


def test_deliberate_break_assertion_count_only_fails_altered_assertion_report(
    tmp_path: Path, monkeypatch
) -> None:
    import scripts.check_test_reversal as check_test_reversal

    original = check_test_reversal.compare_test_assertions

    def broken_compare(base_ref: str, head_ref: str) -> check_test_reversal.ComparisonResult:
        result = original(base_ref, head_ref)
        if result.parse_errors:
            return result
        return check_test_reversal.ComparisonResult(
            total_assertions=len(result.assertion_changes),
            changed_assertions=0,
        )

    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _init_repo(repo)
    test_file = repo / "tests" / "test_code.py"
    test_file.parent.mkdir()
    test_file.write_text(
        "def test_exit_code():\n    code = 1\n    assert code == 1\n",
        encoding="utf-8",
    )
    base = _commit(repo, "base")
    test_file.write_text(
        "def test_exit_code():\n    code = 1\n    assert code == 0\n",
        encoding="utf-8",
    )
    head = _commit(repo, "weakened")

    monkeypatch.chdir(repo)
    monkeypatch.setattr(check_test_reversal, "compare_test_assertions", broken_compare)
    assert check_test_reversal.main([base, head]) == 0

    monkeypatch.setattr(check_test_reversal, "compare_test_assertions", original)
    assert check_test_reversal.main([base, head]) == 1


def test_async_test_assertions_are_compared(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _init_repo(repo)
    test_file = repo / "tests" / "test_async.py"
    test_file.parent.mkdir()
    test_file.write_text(
        "async def test_coroutine():\n    value = 1\n    assert value == 1\n",
        encoding="utf-8",
    )
    base = _commit(repo, "base")
    test_file.write_text(
        "async def test_coroutine():\n    value = 1\n    assert value == 0\n",
        encoding="utf-8",
    )
    head = _commit(repo, "weakened")

    result = _run_checker(repo, base, head)
    assert result.returncode == 1
    assert "tests/test_async.py::test_coroutine" in result.stderr


def test_callable_pytest_raises_is_counted(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _init_repo(repo)
    test_file = repo / "tests" / "test_raises.py"
    test_file.parent.mkdir()
    test_file.write_text(
        "import pytest\n\n\ndef test_callable_raises():\n    raises = pytest.raises\n    raises(ValueError, int, 'nope')\n",
        encoding="utf-8",
    )
    base = _commit(repo, "base")
    test_file.write_text(
        "import pytest\n\n\ndef test_callable_raises():\n    raises = pytest.raises\n    raises(ValueError, int, 'ok')\n",
        encoding="utf-8",
    )
    head = _commit(repo, "weakened")

    result = _run_checker(repo, base, head)
    assert result.returncode == 1
    assert "test_callable_raises" in result.stderr


@pytest.mark.parametrize(
    ("statement", "before", "after"),
    [
        ("exc = pytest.raises({category}, int, 'nope')", "ValueError", "TypeError"),
        (
            "record: pytest.WarningsRecorder = pytest.warns({category}, warnings.warn, 'message')",
            "UserWarning",
            "RuntimeWarning",
        ),
    ],
    ids=["raises", "annotated-warns"],
)
def test_altered_assigned_pytest_assertion_is_reported(
    tmp_path: Path, statement: str, before: str, after: str
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    test_file = repo / "test_assigned.py"
    source = f"import warnings\nimport pytest\n\ndef test_assigned():\n    {statement}\n"
    test_file.write_text(source.format(category=before), encoding="utf-8")
    base = _commit(repo, "base")

    test_file.write_text(source.format(category=after), encoding="utf-8")
    head = _commit(repo, "changed expected category")

    result = _run_checker(repo, base, head)
    assert result.returncode == 1
    assert "altered assertion in test_assigned.py::test_assigned" in result.stderr
    assert "1 of 1 assertions changed" in result.stdout


def test_string_literal_whitespace_is_preserved(tmp_path: Path) -> None:
    repo = tmp_path / "case-string-space" / "repo"
    repo.mkdir(parents=True)
    _init_repo(repo)
    tests_dir = repo / "tests"
    tests_dir.mkdir()
    test_file = tests_dir / "test_literal.py"
    test_file.write_text(
        'def test_literal():\n    assert "a  b" == "a  b"\n',
        encoding="utf-8",
    )
    base = _commit(repo, "base")
    test_file.write_text(
        'def test_literal():\n    assert "a  b" == "a b"\n',
        encoding="utf-8",
    )
    result = _run_checker(repo, base, _commit(repo, "altered-string"))
    assert result.returncode == 1

    repo2 = tmp_path / "case-string-reformat" / "repo"
    repo2.mkdir(parents=True)
    _init_repo(repo2)
    tests_dir2 = repo2 / "tests"
    tests_dir2.mkdir()
    spaced = tests_dir2 / "test_literal.py"
    spaced.write_text(
        'def test_literal():\n    assert   "a  b"   ==   "a  b"\n',
        encoding="utf-8",
    )
    base2 = _commit(repo2, "base-spaced")
    spaced.write_text(
        'def test_literal():\n    assert "a  b" == "a  b"\n',
        encoding="utf-8",
    )
    _assert_repair_passes(
        "string literal whitespace reformat", repo2, base2, _commit(repo2, "tight")
    )


def test_match_case_assertion_change_is_reported(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _init_repo(repo)
    test_file = repo / "tests" / "test_match.py"
    test_file.parent.mkdir()
    test_file.write_text(
        "def test_pattern():\n    value = 1\n    match value:\n        case 1:\n            assert value == 1\n",
        encoding="utf-8",
    )
    base = _commit(repo, "base")
    test_file.write_text(
        "def test_pattern():\n    value = 1\n    match value:\n        case 1:\n            assert value == 0\n",
        encoding="utf-8",
    )
    head = _commit(repo, "weakened")

    result = _run_checker(repo, base, head)
    assert result.returncode == 1
    assert "tests/test_match.py::test_pattern" in result.stderr


def test_try_star_handler_assertion_change_is_reported(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _init_repo(repo)
    test_file = repo / "tests" / "test_trystar.py"
    test_file.parent.mkdir()
    test_file.write_text(
        "def test_group():\n"
        "    try:\n"
        "        raise ValueError('x')\n"
        "    except* ValueError as group:\n"
        "        for exc in group.exceptions:\n"
        "            assert isinstance(exc, ValueError)\n",
        encoding="utf-8",
    )
    base = _commit(repo, "base")
    test_file.write_text(
        "def test_group():\n"
        "    try:\n"
        "        raise ValueError('x')\n"
        "    except* ValueError as group:\n"
        "        for exc in group.exceptions:\n"
        "            assert isinstance(exc, TypeError)\n",
        encoding="utf-8",
    )
    head = _commit(repo, "weakened")

    result = _run_checker(repo, base, head)
    assert result.returncode == 1
    assert "tests/test_trystar.py::test_group" in result.stderr


def test_unchanged_sibling_keeps_identity_when_peer_body_edited(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _init_repo(repo)
    tests_dir = repo / "tests"
    tests_dir.mkdir()
    body = "    assert 1 == 1\n"
    (tests_dir / "test_alpha.py").write_text(f"def test_alpha():\n{body}", encoding="utf-8")
    (tests_dir / "test_beta.py").write_text(f"def test_beta():\n{body}", encoding="utf-8")
    base = _commit(repo, "base")
    (tests_dir / "test_alpha.py").write_text(
        "def test_alpha():\n    assert 1 == 0\n",
        encoding="utf-8",
    )
    head = _commit(repo, "edited-alpha")

    result = _run_checker(repo, base, head)
    assert result.returncode == 1
    assert "tests/test_alpha.py::test_alpha" in result.stderr
    assert "removed test:" not in result.stderr.lower()
    assert "test_beta" not in result.stderr


def test_duplicate_body_test_removal_is_reported(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _init_repo(repo)
    tests_dir = repo / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_one.py").write_text(
        "def test_alpha():\n    assert 1 == 1\n", encoding="utf-8"
    )
    (tests_dir / "test_two.py").write_text(
        "def test_beta():\n    assert 1 == 1\n", encoding="utf-8"
    )
    base = _commit(repo, "base")
    (tests_dir / "test_two.py").unlink()
    head = _commit(repo, "removed-duplicate")

    result = _run_checker(repo, base, head)
    assert result.returncode == 1
    assert "removed test:" in result.stderr.lower() or "Removed test" in result.stderr
    assert "test_beta" in result.stderr or "test_two.py::test_beta" in result.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js required")
def test_workflow_replies_once_using_marked_review_commit() -> None:
    workflow = (
        Path(__file__).resolve().parents[2]
        / "templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml"
    )
    steps = yaml.safe_load(workflow.read_text())["jobs"]["user-review-test-reversal"]["steps"]
    script = next(step["with"]["script"] for step in steps if "script" in step.get("with", {}))

    subprocess.run(
        [
            "node",
            "-e",
            r"""
const assert = require('node:assert/strict');
const script = require('node:fs').readFileSync(0, 'utf8');
process.env.PR_NUMBER = '42';
const reviewedSha = 'a'.repeat(40);
const headSha = 'b'.repeat(40);
process.env.HEAD_SHA = headSha;
const comments = [
  {body: 'Earlier review', pullRequestReview: {commit: {oid: 'c'.repeat(40)}}},
  {body: '<!-- user-review:v1 -->', pullRequestReview: {commit: {oid: reviewedSha}}},
];
const thread = {id: 'marked-thread', isResolved: false, comments: {nodes: comments}};
let replyCount = 0;
const github = {
  rest: {pulls: {get: async () => ({data: {labels: [{name: 'agent:codex'}]}})}},
  graphql: async (query, vars) => {
    if (query.includes('reviewThreads(')) {
      assert.equal(vars.number, 42);
      return {repository: {pullRequest: {reviewThreads: {nodes: [
        {id: 'unmarked-thread', comments: {nodes: [comments[0]]}},
        thread,
      ]}}}};
    }
    assert.match(query, /AddPullRequestReviewThreadReplyInput!/);
    assert.match(query, /addPullRequestReviewThreadReply\(input: \$input\)/);
    assert.match(query, /comment \{ id \}/);
    assert.deepEqual(Object.keys(vars.input).sort(), ['body', 'pullRequestReviewThreadId']);
    assert.equal(vars.input.pullRequestReviewThreadId, thread.id);
    const body = vars.input.body;
    for (const text of [
      `<!-- test-reversal-notice:v1 head=${headSha} -->`,
      'tests/test_code.py::test_exit_code', 'before `code == 1`', 'after `code == 0`',
      'Restore it and answer with the test that decides the point',
      'show in the linked issue where the change is asked for',
    ]) assert.ok(body.includes(text), text);
    replyCount++;
    comments.push({body});
    return {addPullRequestReviewThreadReply: {comment: {id: 'reply'}}};
  },
};
const context = {
  repo: {owner: 'owner', repo: 'project'},
  payload: {pull_request: {head: {sha: headSha, repo: {full_name: 'owner/project'}}}},
};
const core = {info() {}, warning() {}};
const mockRequire = (module) => {
  if (module === './.github/scripts/github-api-with-retry.js') {
    return {createTokenAwareRetry: async () => ({withRetry: (fn) => fn(github)})};
  }
  assert.equal(module, 'child_process');
  const localCommits = new Set([reviewedSha, headSha]);
  return {execFileSync: (command, args) => {
    if (command === 'git') {
      if (args[0] === 'cat-file' && args[1] === '-e') {
        const sha = args[2].replace(/\^\{commit\}$/, '');
        if (!localCommits.has(sha)) {
          throw new Error(`missing commit ${sha}`);
        }
        return '';
      }
      assert.equal(args[0], 'fetch');
      assert.equal(args[1], '--no-tags');
      assert.equal(args[2], 'origin');
      const ref = args[3];
      assert.ok(
        ref === 'refs/pull/42/head' || ref === reviewedSha || ref === headSha,
        ref,
      );
      return '';
    }
    assert.equal(command, 'python');
    assert.deepEqual(args, ['scripts/check_test_reversal.py', reviewedSha,
                            headSha, '--json']);
    const stdout = JSON.stringify({
      changed_assertions: 1,
      assertion_changes: [{
        test: 'tests/test_code.py::test_exit_code', before: 'code == 1', after: 'code == 0',
      }],
      summary: '1 of 1 assertions changed',
    });
    throw Object.assign(new Error('Changed assertion'), {status: 1, stdout});
  }};
};
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
const run = new AsyncFunction('require', 'github', 'context', 'core', script);
(async () => {
  await run(mockRequire, github, context, core);
  assert.equal(replyCount, 1);
  await run(mockRequire, github, context, core);
  assert.equal(replyCount, 1);
  assert.equal(thread.isResolved, false);
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
""",
        ],
        input=script,
        text=True,
        check=True,
    )
