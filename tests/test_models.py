from __future__ import annotations

import pytest

from codereview.models import (
    CodeIssue,
    IssueCategory,
    ReviewResult,
    Severity,
    merge_issues,
)


def issue(**overrides) -> CodeIssue:
    defaults = {
        "file": "a.py",
        "category": IssueCategory.BUG,
        "severity": Severity.MEDIUM,
        "message": "something is wrong",
        "tool": "test",
        "line": 1,
    }
    defaults.update(overrides)
    return CodeIssue(**defaults)


class TestSeverity:
    def test_ordering_is_critical_first(self):
        assert Severity.CRITICAL.rank < Severity.HIGH.rank < Severity.INFO.rank

    def test_min_returns_worst(self):
        assert min([Severity.LOW, Severity.CRITICAL, Severity.MEDIUM]) is Severity.CRITICAL

    def test_parse_is_case_insensitive(self):
        assert Severity.parse("  HIGH ") is Severity.HIGH

    def test_parse_rejects_unknown(self):
        with pytest.raises(ValueError, match="unknown severity"):
            Severity.parse("catastrophic")


class TestCodeIssue:
    def test_round_trips_through_dict(self):
        original = issue(suggestion="fix it", code="E501", column=4)
        assert CodeIssue.from_dict(original.to_dict()) == original

    def test_to_dict_uses_plain_strings(self):
        data = issue().to_dict()
        assert data["severity"] == "medium"
        assert data["category"] == "bug"

    def test_location_omits_missing_parts(self):
        assert issue(line=None).location == "a.py"
        assert issue(line=7, column=None).location == "a.py:7"
        assert issue(line=7, column=2).location == "a.py:7:2"


class TestMergeIssues:
    def test_keeps_highest_severity_duplicate(self):
        merged = merge_issues(
            [
                issue(severity=Severity.LOW, tool="ruff"),
                issue(severity=Severity.HIGH, tool="pylint"),
            ]
        )
        assert len(merged) == 1
        assert merged[0].severity is Severity.HIGH

    def test_matches_across_punctuation_differences(self):
        merged = merge_issues(
            [
                issue(message="Unused import: os"),
                issue(message="unused import os"),
            ]
        )
        assert len(merged) == 1

    def test_merges_equivalent_rules_across_tools(self):
        merged = merge_issues(
            [
                issue(tool="ruff", code="B006", message="Do not use mutable data structures"),
                issue(tool="pylint", code="dangerous-default-value", message="Dangerous default"),
                issue(
                    tool="patterns",
                    code="mutable-default-argument",
                    message="Default argument is a mutable list",
                    severity=Severity.HIGH,
                    suggestion="Default to None",
                ),
            ]
        )
        assert len(merged) == 1
        assert merged[0].tool == "patterns"

    def test_prefers_the_report_carrying_a_suggestion(self):
        merged = merge_issues(
            [
                issue(tool="ruff", code="E722", message="bare except"),
                issue(tool="patterns", code="bare-except", message="Bare except", suggestion="fix"),
            ]
        )
        assert merged[0].suggestion == "fix"

    def test_unrelated_rules_are_not_merged(self):
        merged = merge_issues(
            [
                issue(tool="ruff", code="B006", message="mutable default"),
                issue(tool="ruff", code="E501", message="line too long"),
            ]
        )
        assert len(merged) == 2

    def test_keeps_distinct_lines_apart(self):
        merged = merge_issues([issue(line=1), issue(line=2)])
        assert len(merged) == 2

    def test_sorts_by_file_then_severity(self):
        merged = merge_issues(
            [
                issue(file="b.py", line=1),
                issue(file="a.py", line=9, severity=Severity.LOW),
                issue(file="a.py", line=2, severity=Severity.CRITICAL),
            ]
        )
        assert [(i.file, i.severity) for i in merged] == [
            ("a.py", Severity.CRITICAL),
            ("a.py", Severity.LOW),
            ("b.py", Severity.MEDIUM),
        ]


class TestReviewResult:
    def test_counts_cover_every_member(self):
        result = ReviewResult(issues=[issue(), issue(line=2, severity=Severity.HIGH)])
        assert result.counts_by_severity()["medium"] == 1
        assert result.counts_by_severity()["critical"] == 0
        assert set(result.counts_by_category()) == {c.value for c in IssueCategory}

    def test_exceeds_is_inclusive_of_threshold(self):
        result = ReviewResult(issues=[issue(severity=Severity.HIGH)])
        assert result.exceeds(Severity.HIGH)
        assert result.exceeds(Severity.LOW)
        assert not result.exceeds(Severity.CRITICAL)

    def test_empty_result_never_exceeds(self):
        assert not ReviewResult().exceeds(Severity.INFO)

    def test_counts_by_tool(self):
        result = ReviewResult(
            issues=[issue(tool="ruff"), issue(line=2, tool="ruff"), issue(line=3, tool="bandit")]
        )
        assert result.counts_by_tool() == {"bandit": 1, "ruff": 2}
