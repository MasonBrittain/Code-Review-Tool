"""Analyzer output parsing, exercised without invoking the real CLIs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from codereview.analyzers import REGISTRY, build
from codereview.analyzers.bandit import BanditAnalyzer
from codereview.analyzers.base import AnalyzerError, MissingTool, SubprocessAnalyzer
from codereview.analyzers.mypy import MypyAnalyzer
from codereview.analyzers.pylint import PylintAnalyzer
from codereview.analyzers.radon import RadonAnalyzer
from codereview.analyzers.ruff import RuffAnalyzer
from codereview.config import Config
from codereview.models import IssueCategory, Severity

PATH = Path("src/app.py")


def stub_output(analyzer: SubprocessAnalyzer, payload: str, monkeypatch):
    monkeypatch.setattr(analyzer, "resolve", lambda: ["true"])
    monkeypatch.setattr(analyzer, "run", lambda args: payload)
    return analyzer


class TestRuff:
    def test_parses_findings(self):
        payload = [
            {
                "code": "F401",
                "message": "`os` imported but unused",
                "location": {"row": 3, "column": 1},
                "fix": {"message": "Remove unused import"},
            }
        ]
        issues = RuffAnalyzer().parse(payload, PATH)
        assert issues[0].code == "F401"
        assert issues[0].line == 3
        assert issues[0].suggestion == "Remove unused import"

    @pytest.mark.parametrize(
        "code,category",
        [
            ("S301", IssueCategory.SECURITY),
            ("B006", IssueCategory.BUG),
            ("F821", IssueCategory.BUG),
            ("PERF401", IssueCategory.PERFORMANCE),
            ("C901", IssueCategory.COMPLEXITY),
            ("E501", IssueCategory.STYLE),
            ("SIM105", IssueCategory.READABILITY),
        ],
    )
    def test_maps_rule_prefixes(self, code, category):
        issues = RuffAnalyzer().parse([{"code": code, "message": "m", "location": {}}], PATH)
        assert issues[0].category is category

    def test_longest_prefix_wins(self):
        # C90 (complexity) must beat the shorter C (readability) prefix.
        issues = RuffAnalyzer().parse([{"code": "C901", "message": "m", "location": {}}], PATH)
        assert issues[0].category is IssueCategory.COMPLEXITY

    def test_handles_empty_output(self):
        assert RuffAnalyzer().parse([], PATH) == []


class TestPylint:
    def test_converts_zero_based_columns(self):
        payload = [{"type": "error", "message": "boom", "line": 4, "column": 0, "symbol": "e"}]
        assert PylintAnalyzer().parse(payload, PATH)[0].column == 1

    @pytest.mark.parametrize(
        "kind,severity",
        [
            ("fatal", Severity.CRITICAL),
            ("error", Severity.HIGH),
            ("warning", Severity.MEDIUM),
            ("convention", Severity.LOW),
        ],
    )
    def test_maps_severity(self, kind, severity):
        payload = [{"type": kind, "message": "m", "line": 1, "column": 0}]
        assert PylintAnalyzer().parse(payload, PATH)[0].severity is severity


class TestBandit:
    def test_all_findings_are_security(self):
        payload = {
            "results": [
                {
                    "issue_severity": "HIGH",
                    "issue_confidence": "HIGH",
                    "issue_text": "pickle is unsafe",
                    "line_number": 9,
                    "test_id": "B301",
                    "more_info": "https://example.test",
                }
            ]
        }
        issue = BanditAnalyzer().parse(payload, PATH)[0]
        assert issue.category is IssueCategory.SECURITY
        assert issue.severity is Severity.CRITICAL
        assert issue.code == "B301"

    def test_low_confidence_is_downgraded(self):
        base = {"issue_severity": "HIGH", "issue_text": "t", "line_number": 1}
        certain = BanditAnalyzer().parse({"results": [{**base, "issue_confidence": "HIGH"}]}, PATH)
        unsure = BanditAnalyzer().parse({"results": [{**base, "issue_confidence": "LOW"}]}, PATH)
        assert unsure[0].severity.rank > certain[0].severity.rank

    def test_no_results_key(self):
        assert BanditAnalyzer().parse({}, PATH) == []


class TestMypy:
    def test_parses_json_lines(self, monkeypatch):
        analyzer = MypyAnalyzer()
        lines = "\n".join(
            json.dumps(entry)
            for entry in [
                {
                    "severity": "error",
                    "message": "bad type",
                    "line": 2,
                    "column": 5,
                    "code": "arg-type",
                },
                {"severity": "note", "message": "see here", "line": 2},
            ]
        )
        stub_output(analyzer, lines, monkeypatch)
        issues = analyzer.analyze(PATH, "")
        assert len(issues) == 1  # notes are dropped
        assert issues[0].category is IssueCategory.TYPING
        assert issues[0].code == "arg-type"

    def test_rejects_unparseable_line(self, monkeypatch):
        analyzer = MypyAnalyzer()
        stub_output(analyzer, "not json\n", monkeypatch)
        with pytest.raises(AnalyzerError, match="unparseable"):
            analyzer.analyze(PATH, "")


class TestRadon:
    def test_reports_only_complex_blocks(self):
        payload = {
            "src/app.py": [
                {"name": "simple", "complexity": 3, "lineno": 1, "type": "function", "rank": "A"},
                {"name": "gnarly", "complexity": 25, "lineno": 40, "type": "function", "rank": "D"},
            ]
        }
        issues = RadonAnalyzer().parse(payload, PATH)
        assert len(issues) == 1
        assert "gnarly" in issues[0].message
        assert issues[0].severity is Severity.HIGH

    def test_scales_severity_with_complexity(self):
        def severity(value):
            payload = {"f": [{"name": "f", "complexity": value, "lineno": 1, "rank": "X"}]}
            return RadonAnalyzer().parse(payload, PATH)[0].severity

        assert severity(15) is Severity.MEDIUM
        assert severity(25) is Severity.HIGH
        assert severity(60) is Severity.CRITICAL

    def test_ignores_per_file_errors(self):
        assert RadonAnalyzer().parse({"src/app.py": {"error": "cannot parse"}}, PATH) == []


class TestSubprocessPlumbing:
    def test_missing_tool_is_reported_clearly(self, monkeypatch):
        analyzer = RuffAnalyzer()
        monkeypatch.setattr(analyzer, "module_name", lambda: None)
        monkeypatch.setattr(
            "codereview.analyzers.base.shutil.which", lambda name, path=None: None
        )
        with pytest.raises(MissingTool, match="pip install ruff"):
            analyzer.resolve()
        assert analyzer.available() is False

    def test_invalid_json_raises(self, monkeypatch):
        analyzer = RuffAnalyzer()
        stub_output(analyzer, "<<not json>>", monkeypatch)
        with pytest.raises(AnalyzerError, match="not valid JSON"):
            analyzer.analyze(PATH, "")

    def test_empty_output_yields_no_issues(self, monkeypatch):
        analyzer = RuffAnalyzer()
        stub_output(analyzer, "   \n", monkeypatch)
        assert analyzer.analyze(PATH, "") == []


class TestRegistry:
    def test_builds_every_registered_analyzer(self):
        built = build(list(REGISTRY), Config())
        assert [a.name for a in built] == list(REGISTRY)

    def test_unknown_name_raises(self):
        with pytest.raises(KeyError, match="unknown analyzer"):
            build(["flake9"], Config())
