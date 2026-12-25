from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from scripts.consumer_sync import sync_integration_coverage_omit as sync_omit

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_PYPROJECT = REPO_ROOT / "templates" / "integration-repo" / "pyproject.toml"


def test_template_declares_synced_tooling_omits() -> None:
    patterns = sync_omit.required_omit_patterns(TEMPLATE_PYPROJECT)
    for required in ("tests/*", "tools/*", "scripts/*", ".github/scripts/*"):
        assert required in patterns


def test_merge_omit_patterns_preserves_order_and_uniqueness() -> None:
    assert sync_omit.merge_omit_patterns(["tests/*", "tools/*"], ["tools/*", "scripts/*"]) == [
        "tests/*",
        "tools/*",
        "scripts/*",
    ]


def test_apply_coverage_omit_merges_into_existing_run_table(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text(
        "[tool.coverage.run]\n"
        'omit = ["tests/*"]\n'
        "branch = true\n"
        "[tool.coverage.report]\n"
        "precision = 2\n",
        encoding="utf-8",
    )
    required = ["tests/*", "tools/*", "scripts/*", ".github/scripts/*"]

    missing = sync_omit.apply_coverage_omit(target, required, apply=True)

    assert missing == ["tools/*", "scripts/*", ".github/scripts/*"]
    data = tomllib.loads(target.read_text(encoding="utf-8"))
    assert data["tool"]["coverage"]["run"]["omit"] == required
    assert data["tool"]["coverage"]["run"]["branch"] is True
    assert data["tool"]["coverage"]["report"]["precision"] == 2


def test_apply_coverage_omit_is_idempotent(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text(
        "[tool.coverage.run]\n"
        'omit = ["tests/*", "tools/*", "scripts/*", ".github/scripts/*"]\n'
        "branch = true\n",
        encoding="utf-8",
    )
    required = ["tests/*", "tools/*", "scripts/*", ".github/scripts/*"]

    assert sync_omit.apply_coverage_omit(target, required, apply=True) == []
    assert sync_omit.apply_coverage_omit(target, required, apply=True) == []


def test_apply_coverage_omit_creates_run_table_when_absent(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text('[project]\nname = "example"\nversion = "0.1.0"\n', encoding="utf-8")
    required = ["tools/*", "scripts/*"]

    missing = sync_omit.apply_coverage_omit(target, required, apply=True)

    assert missing == required
    data = tomllib.loads(target.read_text(encoding="utf-8"))
    assert data["tool"]["coverage"]["run"]["omit"] == required


def test_main_apply_updates_consumer_from_template(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text('[tool.coverage.run]\nomit = ["tests/*"]\nbranch = true\n', encoding="utf-8")

    rc = sync_omit.main(
        ["--template", str(TEMPLATE_PYPROJECT), "--pyproject", str(target), "--apply"]
    )

    assert rc == 0
    data = tomllib.loads(target.read_text(encoding="utf-8"))
    for required in ("tests/*", "tools/*", "scripts/*", ".github/scripts/*"):
        assert required in data["tool"]["coverage"]["run"]["omit"]
    assert data["tool"]["coverage"]["run"]["branch"] is True


def test_main_check_mode_exits_nonzero_when_patterns_missing(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text('[tool.coverage.run]\nomit = ["tests/*"]\n', encoding="utf-8")

    rc = sync_omit.main(["--template", str(TEMPLATE_PYPROJECT), "--pyproject", str(target)])

    assert rc == 1


def test_main_errors_when_paths_missing(tmp_path: Path) -> None:
    assert sync_omit.main(["--template", str(tmp_path / "missing.toml"), "--pyproject", "x"]) == 2
    assert (
        sync_omit.main(
            ["--template", str(TEMPLATE_PYPROJECT), "--pyproject", str(tmp_path / "missing.toml")]
        )
        == 2
    )


def test_required_omit_patterns_rejects_empty_template(tmp_path: Path) -> None:
    template = tmp_path / "pyproject.toml"
    template.write_text("[tool.coverage.run]\nbranch = true\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="no \\[tool.coverage.run\\] omit"):
        sync_omit.required_omit_patterns(template)


def test_report_before_run_keeps_distinct_omit_lists(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text(
        "[tool.coverage.report]\n"
        'omit = ["legacy/*"]\n'
        "precision = 2\n"
        "\n"
        "[tool.coverage.run]\n"
        'omit = ["tests/*"]\n'
        "branch = true\n",
        encoding="utf-8",
    )
    required = ["tests/*", "tools/*", "scripts/*"]

    assert sync_omit.apply_coverage_omit(target, required, apply=True) == ["tools/*", "scripts/*"]

    data = tomllib.loads(target.read_text(encoding="utf-8"))
    assert data["tool"]["coverage"]["report"] == {"omit": ["legacy/*"], "precision": 2}
    assert data["tool"]["coverage"]["run"] == {"omit": required, "branch": True}


def test_report_omit_before_run_without_omit_inserts_under_run(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text(
        "[tool.coverage.report]\n"
        'omit = ["legacy/*"]\n'
        "\n"
        "[tool.coverage.run]\n"
        "branch = true\n",
        encoding="utf-8",
    )
    required = ["tools/*", "scripts/*"]

    assert sync_omit.apply_coverage_omit(target, required, apply=True) == required

    data = tomllib.loads(target.read_text(encoding="utf-8"))
    assert data["tool"]["coverage"]["report"]["omit"] == ["legacy/*"]
    assert data["tool"]["coverage"]["run"] == {"omit": required, "branch": True}


def test_existing_patterns_with_backslash_quote_and_bracket_round_trip(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text(
        "[tool.coverage.run]\n"
        "omit = [\n"
        '    "build\\\\*",\n'
        '    "foo\\"bar/*",\n'
        "    'gen/[ab]*',\n"
        "]\n"
        "branch = true\n",
        encoding="utf-8",
    )
    existing = ["build\\*", 'foo"bar/*', "gen/[ab]*"]
    assert (
        tomllib.loads(target.read_text(encoding="utf-8"))["tool"]["coverage"]["run"]["omit"]
        == existing
    )

    assert sync_omit.apply_coverage_omit(target, ["tools/*"], apply=True) == ["tools/*"]

    run = tomllib.loads(target.read_text(encoding="utf-8"))["tool"]["coverage"]["run"]
    assert run == {"omit": [*existing, "tools/*"], "branch": True}


def test_apply_is_idempotent_after_mutation(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    original = '[tool.coverage.run]\nomit = ["tests/*"]\nbranch = true\n'
    target.write_text(original, encoding="utf-8")
    required = ["tests/*", "tools/*", "scripts/*"]

    assert sync_omit.apply_coverage_omit(target, required, apply=True) == ["tools/*", "scripts/*"]
    after_first = target.read_bytes()
    assert after_first != original.encode("utf-8")

    assert sync_omit.apply_coverage_omit(target, required, apply=True) == []
    assert target.read_bytes() == after_first


def test_commented_run_header_replaces_existing_omit_in_place(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text(
        "[tool.coverage.report] # report settings\n"
        'omit = ["legacy/*"]\n'
        "\n"
        "[tool.coverage.run] # measurement settings [custom]\n"
        'omit = ["tests/*"]\n'
        "branch = true\n",
        encoding="utf-8",
    )
    required = ["tests/*", "tools/*", "scripts/*"]

    assert sync_omit.apply_coverage_omit(target, required, apply=True) == ["tools/*", "scripts/*"]

    updated = target.read_text(encoding="utf-8")
    assert "[tool.coverage.run] # measurement settings [custom]" in updated
    data = tomllib.loads(updated)
    assert data["tool"]["coverage"]["report"] == {"omit": ["legacy/*"]}
    assert data["tool"]["coverage"]["run"] == {"omit": required, "branch": True}


def test_commented_run_header_without_omit_inserts_under_header(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text(
        "[tool.coverage.run] # measurement settings\n"
        "branch = true\n"
        "\n"
        "[tool.coverage.report]\n"
        'omit = ["legacy/*"]\n',
        encoding="utf-8",
    )
    required = ["tools/*", "scripts/*"]

    assert sync_omit.apply_coverage_omit(target, required, apply=True) == required

    updated = target.read_text(encoding="utf-8")
    assert "[tool.coverage.run] # measurement settings\n" in updated
    data = tomllib.loads(updated)
    assert data["tool"]["coverage"]["run"] == {"omit": required, "branch": True}
    assert data["tool"]["coverage"]["report"] == {"omit": ["legacy/*"]}


def test_omit_array_with_comments_and_hash_in_strings(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text(
        "[tool.coverage.run]\n"
        "omit = [ # don't break on ] or ' in opening comment\n"
        '    "tests/*", # don\'t measure tests\n'
        '    # ignore [generated] and "quoted" notes\n'
        "    'gen/[ab]*', # keep literal [pattern]\n"
        '    "dir#1/[cd]*",\n'
        "]\n"
        "branch = true\n",
        encoding="utf-8",
    )
    existing = ["tests/*", "gen/[ab]*", "dir#1/[cd]*"]
    assert (
        tomllib.loads(target.read_text(encoding="utf-8"))["tool"]["coverage"]["run"]["omit"]
        == existing
    )

    assert sync_omit.apply_coverage_omit(target, ["tools/*"], apply=True) == ["tools/*"]

    run = tomllib.loads(target.read_text(encoding="utf-8"))["tool"]["coverage"]["run"]
    assert run == {"omit": [*existing, "tools/*"], "branch": True}


def test_omit_array_with_multiline_strings(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text(
        "[tool.coverage.run]\n"
        "omit = [\n"
        '    """\ngen/[ab]*""",\n'
        "    '''\nvendor/[cd]*''',\n"
        "]\n"
        "branch = true\n",
        encoding="utf-8",
    )
    existing = ["gen/[ab]*", "vendor/[cd]*"]
    assert (
        tomllib.loads(target.read_text(encoding="utf-8"))["tool"]["coverage"]["run"]["omit"]
        == existing
    )

    assert sync_omit.apply_coverage_omit(target, ["tools/*"], apply=True) == ["tools/*"]

    run = tomllib.loads(target.read_text(encoding="utf-8"))["tool"]["coverage"]["run"]
    assert run == {"omit": [*existing, "tools/*"], "branch": True}


def test_multiline_string_with_table_like_line_inside_omit_array(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text(
        "[tool.coverage.run]\n"
        'omit = ["""\n'
        '[generated/*""",\n'
        "'''\n"
        "[vendor/*''',\n"
        "]\n"
        "branch = true\n"
        "\n"
        "[tool.coverage.report]\n"
        'omit = ["legacy/*"]\n',
        encoding="utf-8",
    )
    existing = ["[generated/*", "[vendor/*"]
    assert (
        tomllib.loads(target.read_text(encoding="utf-8"))["tool"]["coverage"]["run"]["omit"]
        == existing
    )

    assert sync_omit.apply_coverage_omit(target, ["tools/*"], apply=True) == ["tools/*"]

    data = tomllib.loads(target.read_text(encoding="utf-8"))
    assert data["tool"]["coverage"]["run"] == {"omit": [*existing, "tools/*"], "branch": True}
    assert data["tool"]["coverage"]["report"] == {"omit": ["legacy/*"]}


def test_multiline_string_before_omit_with_fake_header_and_fake_omit(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text(
        "[tool.coverage.run]\n"
        'note = """\n'
        "[tool.coverage.report]\n"
        'omit = ["fake/*"]\n'
        '"""\n'
        'omit = ["tests/*"]\n'
        "branch = true\n"
        "\n"
        "[tool.coverage.report]\n"
        'omit = ["legacy/*"]\n',
        encoding="utf-8",
    )

    assert sync_omit.apply_coverage_omit(target, ["tools/*"], apply=True) == ["tools/*"]

    data = tomllib.loads(target.read_text(encoding="utf-8"))
    assert data["tool"]["coverage"]["run"]["omit"] == ["tests/*", "tools/*"]
    assert data["tool"]["coverage"]["run"]["note"] == '[tool.coverage.report]\nomit = ["fake/*"]\n'
    assert data["tool"]["coverage"]["run"]["branch"] is True
    assert data["tool"]["coverage"]["report"] == {"omit": ["legacy/*"]}


def test_multiline_string_in_earlier_table_containing_run_header(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text(
        "[tool.example]\n"
        'snippet = """\n'
        "[tool.coverage.run]\n"
        'omit = ["fake/*"]\n'
        '"""\n'
        "\n"
        "[tool.coverage.run]\n"
        'omit = ["tests/*"]\n'
        "branch = true\n",
        encoding="utf-8",
    )

    assert sync_omit.apply_coverage_omit(target, ["tools/*"], apply=True) == ["tools/*"]

    data = tomllib.loads(target.read_text(encoding="utf-8"))
    assert data["tool"]["example"]["snippet"] == '[tool.coverage.run]\nomit = ["fake/*"]\n'
    assert data["tool"]["coverage"]["run"] == {"omit": ["tests/*", "tools/*"], "branch": True}


def test_nested_multiline_array_before_omit_in_run_table(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text(
        "[tool.coverage.run]\n"
        "extra = [\n"
        '    ["a"],\n'
        "]\n"
        'omit = ["tests/*"]\n'
        "branch = true\n"
        "\n"
        "[tool.coverage.report]\n"
        'omit = ["legacy/*"]\n',
        encoding="utf-8",
    )

    assert sync_omit.apply_coverage_omit(target, ["tools/*"], apply=True) == ["tools/*"]

    data = tomllib.loads(target.read_text(encoding="utf-8"))
    assert data["tool"]["coverage"]["run"] == {
        "extra": [["a"]],
        "omit": ["tests/*", "tools/*"],
        "branch": True,
    }
    assert data["tool"]["coverage"]["report"] == {"omit": ["legacy/*"]}


def test_multiline_strings_with_trailing_quotes_in_omit_array(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_text(
        "[tool.coverage.run]\n"
        "omit = [\n"
        '    """\n[gen/""""",\n'
        "    '''\n[vendor/''''',\n"
        "]\n"
        "branch = true\n",
        encoding="utf-8",
    )
    existing = ['[gen/""', "[vendor/''"]
    assert (
        tomllib.loads(target.read_text(encoding="utf-8"))["tool"]["coverage"]["run"]["omit"]
        == existing
    )

    assert sync_omit.apply_coverage_omit(target, ["tools/*"], apply=True) == ["tools/*"]

    run = tomllib.loads(target.read_text(encoding="utf-8"))["tool"]["coverage"]["run"]
    assert run == {"omit": [*existing, "tools/*"], "branch": True}


def test_inline_table_and_crlf_do_not_confuse_omit_scan(tmp_path: Path) -> None:
    target = tmp_path / "pyproject.toml"
    target.write_bytes(
        b"[tool.coverage.run] # crlf header\r\n"
        b'meta = { omit = ["inside/*"] }\r\n'
        b'omit = ["tests/*"] # keep comment\r\n'
        b"branch = true\r\n"
        b"\r\n"
        b"[tool.coverage.report]\r\n"
        b'omit = ["legacy/*"]\r\n'
    )

    assert sync_omit.apply_coverage_omit(target, ["tools/*"], apply=True) == ["tools/*"]

    updated = target.read_text(encoding="utf-8")
    assert "# keep comment" in updated
    data = tomllib.loads(updated)
    assert data["tool"]["coverage"]["run"] == {
        "meta": {"omit": ["inside/*"]},
        "omit": ["tests/*", "tools/*"],
        "branch": True,
    }
    assert data["tool"]["coverage"]["report"] == {"omit": ["legacy/*"]}
