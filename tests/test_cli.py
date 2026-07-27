from __future__ import annotations

import json

import pytest

from codereview.cli import EXIT_ERROR, EXIT_ISSUES, EXIT_OK, main

BAD_SOURCE = "def f(x=[]):\n    return x\n"
GOOD_SOURCE = "def f(x=None):\n    return x or []\n"


@pytest.fixture
def project(tmp_path):
    """A directory with no config file, so tests control the analyzer set."""
    (tmp_path / ".codereview.toml").write_text(
        'analyzers = ["patterns"]\nfail_on = "high"\n', encoding="utf-8"
    )
    return tmp_path


def write(project, name, source):
    path = project / name
    path.write_text(source, encoding="utf-8")
    return path


class TestExitCodes:
    def test_clean_file_exits_zero(self, project, capsys):
        path = write(project, "ok.py", GOOD_SOURCE)
        assert main([str(path), "-c", str(project / ".codereview.toml")]) == EXIT_OK

    def test_findings_at_threshold_exit_one(self, project, capsys):
        path = write(project, "bad.py", BAD_SOURCE)
        assert main([str(path), "-c", str(project / ".codereview.toml")]) == EXIT_ISSUES

    def test_threshold_above_findings_exits_zero(self, project, capsys):
        path = write(project, "bad.py", BAD_SOURCE)
        code = main(
            [str(path), "-c", str(project / ".codereview.toml"), "--fail-on", "critical"]
        )
        assert code == EXIT_OK

    def test_missing_path_exits_two(self, project, capsys):
        code = main([str(project / "nope.py"), "-c", str(project / ".codereview.toml")])
        assert code == EXIT_ERROR
        assert "no such file" in capsys.readouterr().err

    def test_bad_severity_exits_two(self, project, capsys):
        path = write(project, "ok.py", GOOD_SOURCE)
        code = main([str(path), "--fail-on", "apocalyptic"])
        assert code == EXIT_ERROR

    def test_disabling_everything_exits_two(self, project, capsys):
        path = write(project, "ok.py", GOOD_SOURCE)
        code = main(
            [
                str(path),
                "-c",
                str(project / ".codereview.toml"),
                "--disable",
                "patterns",
            ]
        )
        assert code == EXIT_ERROR


class TestOutput:
    def test_json_format_is_parseable(self, project, capsys):
        path = write(project, "bad.py", BAD_SOURCE)
        main([str(path), "-c", str(project / ".codereview.toml"), "-f", "json"])
        data = json.loads(capsys.readouterr().out)
        assert data["total_issues"] >= 1

    def test_markdown_format_has_a_heading(self, project, capsys):
        path = write(project, "bad.py", BAD_SOURCE)
        main([str(path), "-c", str(project / ".codereview.toml"), "-f", "markdown"])
        assert capsys.readouterr().out.startswith("# Code Review")

    def test_output_file_is_written(self, project, tmp_path, capsys):
        path = write(project, "bad.py", BAD_SOURCE)
        report = tmp_path / "out" / "report.json"
        main(
            [
                str(path),
                "-c",
                str(project / ".codereview.toml"),
                "-f",
                "json",
                "-o",
                str(report),
            ]
        )
        assert json.loads(report.read_text(encoding="utf-8"))["total_issues"] >= 1
        assert capsys.readouterr().out == ""

    def test_min_severity_hides_low_findings(self, project, capsys):
        path = write(project, "bad.py", "for k in d.keys():\n    pass\n")
        main(
            [
                str(path),
                "-c",
                str(project / ".codereview.toml"),
                "-f",
                "json",
                "--min-severity",
                "high",
            ]
        )
        assert json.loads(capsys.readouterr().out)["total_issues"] == 0


class TestSelection:
    def test_enable_overrides_config(self, project, capsys):
        path = write(project, "bad.py", BAD_SOURCE)
        main([str(path), "-f", "json", "--enable", "patterns"])
        tools = {i["tool"] for i in json.loads(capsys.readouterr().out)["issues"]}
        assert tools == {"patterns"}

    def test_empty_directory_is_not_an_error(self, project, capsys):
        empty = project / "empty"
        empty.mkdir()
        assert main([str(empty), "-c", str(project / ".codereview.toml")]) == EXIT_OK

    def test_ai_triage_implies_ai(self, project, capsys, monkeypatch):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        path = write(project, "bad.py", BAD_SOURCE)
        main([str(path), "-c", str(project / ".codereview.toml"), "--ai-triage", "-f", "json"])
        # No API key, so the analyzer reports itself unavailable rather than
        # silently not being in the run at all.
        errors = json.loads(capsys.readouterr().out)["errors"]
        assert any("ai" in error for error in errors)

    def test_version_flag(self, capsys):
        with pytest.raises(SystemExit) as exc:
            main(["--version"])
        assert exc.value.code == 0
        assert "codereview" in capsys.readouterr().out
