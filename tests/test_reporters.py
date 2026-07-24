from __future__ import annotations

import io
import json

from codereview.models import CodeIssue, IssueCategory, ReviewResult, Severity
from codereview.reporters import build
from codereview.reporters.json_report import JsonReporter
from codereview.reporters.markdown import MarkdownReporter
from codereview.reporters.terminal import TerminalReporter


def sample_result() -> ReviewResult:
    return ReviewResult(
        issues=[
            CodeIssue(
                file="src/app.py",
                category=IssueCategory.SECURITY,
                severity=Severity.CRITICAL,
                message="Deserialising untrusted input",
                tool="bandit",
                line=12,
                code="B301",
                suggestion="Use json instead of pickle",
            ),
            CodeIssue(
                file="src/app.py",
                category=IssueCategory.STYLE,
                severity=Severity.LOW,
                message="Line too long | 120 > 100",
                tool="ruff",
                line=40,
                code="E501",
            ),
        ],
        files_reviewed=["src/app.py"],
        errors=["mypy: unavailable, skipped"],
        duration_seconds=1.25,
    )


def render(reporter, result) -> str:
    buffer = io.StringIO()
    reporter.render(result, buffer)
    return buffer.getvalue()


class TestJsonReporter:
    def test_output_is_valid_json(self):
        data = json.loads(render(JsonReporter(), sample_result()))
        assert data["total_issues"] == 2
        assert data["issues"][0]["code"] == "B301"

    def test_includes_counts_and_errors(self):
        data = json.loads(render(JsonReporter(), sample_result()))
        assert data["counts_by_severity"]["critical"] == 1
        assert data["counts_by_tool"] == {"bandit": 1, "ruff": 1}
        assert data["errors"] == ["mypy: unavailable, skipped"]

    def test_empty_result_still_parses(self):
        data = json.loads(render(JsonReporter(), ReviewResult()))
        assert data["issues"] == []


class TestTerminalReporter:
    def test_lists_each_finding(self):
        output = render(TerminalReporter(colour=False), sample_result())
        assert "Deserialising untrusted input" in output
        assert "B301" in output
        assert "12" in output

    def test_shows_suggestions(self):
        output = render(TerminalReporter(colour=False), sample_result())
        assert "fix: Use json instead of pickle" in output

    def test_reports_a_clean_run(self):
        output = render(TerminalReporter(colour=False), ReviewResult())
        assert "No issues found" in output

    def test_colour_disabled_emits_no_escapes(self):
        assert "\033" not in render(TerminalReporter(colour=False), sample_result())

    def test_colour_enabled_emits_escapes(self):
        assert "\033" in render(TerminalReporter(colour=True), sample_result())

    def test_summary_counts_are_included(self):
        output = render(TerminalReporter(colour=False), sample_result())
        assert "2 issue(s) in 1 file(s)" in output


class TestMarkdownReporter:
    def test_includes_a_summary_table(self):
        output = render(MarkdownReporter(), sample_result())
        assert "| Severity | Count |" in output
        assert "| Line | Severity | Issue | Tool |" in output

    def test_escapes_pipes_in_messages(self):
        output = render(MarkdownReporter(), sample_result())
        assert "Line too long \\| 120 > 100" in output

    def test_reports_a_clean_run(self):
        assert "No issues found" in render(MarkdownReporter(), ReviewResult())

    def test_errors_go_in_a_details_block(self):
        output = render(MarkdownReporter(), sample_result())
        assert "<details><summary>Warnings</summary>" in output


class TestRegistry:
    def test_builds_each_known_format(self):
        for name in ("terminal", "json", "markdown"):
            assert build(name).name == name

    def test_unknown_format_raises(self):
        try:
            build("xml")
        except KeyError as exc:
            assert "unknown format" in str(exc)
        else:  # pragma: no cover
            raise AssertionError("expected KeyError")
