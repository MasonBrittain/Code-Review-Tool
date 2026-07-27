"""SARIF and GitHub Actions output."""

from __future__ import annotations

import io
import json
from pathlib import Path

from codereview.models import CodeIssue, IssueCategory, ReviewResult, Severity
from codereview.reporters.github import GitHubReporter
from codereview.reporters.sarif import SarifReporter


def result_at(root: Path) -> ReviewResult:
    return ReviewResult(
        issues=[
            CodeIssue(
                file=str(root / "src" / "app.py"),
                category=IssueCategory.SECURITY,
                severity=Severity.CRITICAL,
                message="Deserialises untrusted input",
                tool="bandit",
                line=12,
                column=4,
                code="B301",
                suggestion="Use json instead",
            ),
            CodeIssue(
                file=str(root / "src" / "app.py"),
                category=IssueCategory.STYLE,
                severity=Severity.LOW,
                message="Line too long",
                tool="ruff",
                line=None,
                code="E501",
            ),
        ],
        files_reviewed=[str(root / "src" / "app.py")],
        errors=["mypy: unavailable, skipped"],
    )


def render(reporter, result) -> str:
    buffer = io.StringIO()
    reporter.render(result, buffer)
    return buffer.getvalue()


class TestSarif:
    def test_emits_a_valid_envelope(self, tmp_path):
        data = json.loads(render(SarifReporter(root=tmp_path), result_at(tmp_path)))
        assert data["version"] == "2.1.0"
        assert len(data["runs"]) == 1
        assert data["runs"][0]["tool"]["driver"]["name"] == "codereview"

    def test_one_result_per_finding(self, tmp_path):
        data = json.loads(render(SarifReporter(root=tmp_path), result_at(tmp_path)))
        assert len(data["runs"][0]["results"]) == 2

    def test_maps_severity_onto_sarif_levels(self, tmp_path):
        results = json.loads(render(SarifReporter(root=tmp_path), result_at(tmp_path)))[
            "runs"
        ][0]["results"]
        assert results[0]["level"] == "error"
        assert results[1]["level"] == "note"

    def test_paths_are_relative(self, tmp_path):
        data = json.loads(render(SarifReporter(root=tmp_path), result_at(tmp_path)))
        location = data["runs"][0]["results"][0]["locations"][0]["physicalLocation"]
        assert location["artifactLocation"]["uri"] == "src/app.py"

    def test_file_level_finding_anchors_to_line_one(self, tmp_path):
        # SARIF rejects startLine 0, so a finding with no line must not emit one.
        data = json.loads(render(SarifReporter(root=tmp_path), result_at(tmp_path)))
        region = data["runs"][0]["results"][1]["locations"][0]["physicalLocation"]["region"]
        assert region["startLine"] == 1

    def test_rules_are_deduplicated_and_indexed(self, tmp_path):
        data = json.loads(render(SarifReporter(root=tmp_path), result_at(tmp_path)))
        run = data["runs"][0]
        rule_ids = [rule["id"] for rule in run["tool"]["driver"]["rules"]]
        assert rule_ids == ["bandit/B301", "ruff/E501"]
        for entry in run["results"]:
            assert rule_ids[entry["ruleIndex"]] == entry["ruleId"]

    def test_carries_security_severity_for_ranking(self, tmp_path):
        data = json.loads(render(SarifReporter(root=tmp_path), result_at(tmp_path)))
        rule = data["runs"][0]["tool"]["driver"]["rules"][0]
        assert rule["properties"]["security-severity"] == "9.5"

    def test_suggestion_is_included_in_the_message(self, tmp_path):
        data = json.loads(render(SarifReporter(root=tmp_path), result_at(tmp_path)))
        assert "Use json instead" in data["runs"][0]["results"][0]["message"]["text"]

    def test_errors_become_notifications(self, tmp_path):
        data = json.loads(render(SarifReporter(root=tmp_path), result_at(tmp_path)))
        invocation = data["runs"][0]["invocations"][0]
        assert invocation["executionSuccessful"] is False
        assert len(invocation["toolExecutionNotifications"]) == 1

    def test_clean_result_is_still_valid(self, tmp_path):
        data = json.loads(render(SarifReporter(root=tmp_path), ReviewResult()))
        assert data["runs"][0]["results"] == []


class TestGitHubAnnotations:
    def test_emits_workflow_commands(self, tmp_path):
        output = render(GitHubReporter(root=tmp_path), result_at(tmp_path))
        assert "::error file=src/app.py,line=12,col=4" in output
        assert "::notice file=src/app.py,line=1" in output

    def test_message_includes_the_suggestion(self, tmp_path):
        output = render(GitHubReporter(root=tmp_path), result_at(tmp_path))
        assert "Deserialises untrusted input — Use json instead" in output

    def test_escapes_newlines_in_messages(self, tmp_path):
        result = ReviewResult(
            issues=[
                CodeIssue(
                    file=str(tmp_path / "a.py"),
                    category=IssueCategory.BUG,
                    severity=Severity.HIGH,
                    message="line one\nline two",
                    tool="ai",
                    line=1,
                )
            ]
        )
        output = render(GitHubReporter(root=tmp_path), result)
        assert "line one%0Aline two" in output
        assert "line one\nline two" not in output

    def test_escapes_separators_in_property_values(self, tmp_path):
        output = render(GitHubReporter(root=tmp_path), result_at(tmp_path))
        # A raw colon in title= would terminate the property list early.
        assert "title=bandit%3A critical" in output

    def test_errors_become_warnings(self, tmp_path):
        output = render(GitHubReporter(root=tmp_path), result_at(tmp_path))
        assert "::warning::mypy: unavailable, skipped" in output

    def test_always_writes_a_summary(self, tmp_path):
        output = render(GitHubReporter(root=tmp_path), ReviewResult())
        assert "::notice::codereview reviewed 0 file(s): no issues" in output

    def test_one_line_per_command(self, tmp_path):
        output = render(GitHubReporter(root=tmp_path), result_at(tmp_path))
        assert all(line.startswith("::") for line in output.splitlines() if line)
