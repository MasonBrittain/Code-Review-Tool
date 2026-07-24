from __future__ import annotations

from pathlib import Path

from codereview.analyzers.base import Analyzer, AnalyzerError
from codereview.baseline import Baseline
from codereview.config import Config
from codereview.discovery import Target
from codereview.models import CodeIssue, IssueCategory, Severity
from codereview.runner import CodeReviewer


def make_issue(line=1, severity=Severity.MEDIUM, message="problem", tool="stub") -> CodeIssue:
    return CodeIssue(
        file="",
        category=IssueCategory.BUG,
        severity=severity,
        message=message,
        tool=tool,
        line=line,
    )


class StubAnalyzer(Analyzer):
    """Returns fixed issues, re-pointed at whatever file it is given."""

    def __init__(self, issues, *, error=None, is_available=True, name="stub"):
        super().__init__(Config())
        self.name = name
        self._issues = issues
        self._error = error
        self._available = is_available
        self.calls: list[Path] = []

    def available(self) -> bool:
        return self._available

    def analyze(self, path: Path, source: str) -> list[CodeIssue]:
        self.calls.append(path)
        if self._error is not None:
            raise self._error
        return [
            CodeIssue(
                file=str(path),
                category=i.category,
                severity=i.severity,
                message=i.message,
                tool=i.tool,
                line=i.line,
            )
            for i in self._issues
        ]


def target_for(tmp_path: Path, name: str = "a.py", source: str = "x = 1\n") -> Target:
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return Target(path=path)


class TestReview:
    def test_collects_issues_from_every_analyzer(self, tmp_path):
        reviewer = CodeReviewer(
            Config(analyzers=(), cache=False),
            [
                StubAnalyzer([make_issue(line=1, message="first")]),
                StubAnalyzer([make_issue(line=2, message="second")]),
            ],
        )
        result = reviewer.review([target_for(tmp_path)])
        assert {i.message for i in result.issues} == {"first", "second"}

    def test_runs_every_analyzer_on_every_file(self, tmp_path):
        analyzer = StubAnalyzer([])
        reviewer = CodeReviewer(Config(analyzers=(), cache=False), [analyzer])
        reviewer.review([target_for(tmp_path, "a.py"), target_for(tmp_path, "b.py")])
        assert sorted(p.name for p in analyzer.calls) == ["a.py", "b.py"]

    def test_deduplicates_identical_findings(self, tmp_path):
        issue = make_issue(message="unused import os")
        reviewer = CodeReviewer(
            Config(analyzers=(), cache=False), [StubAnalyzer([issue]), StubAnalyzer([issue])]
        )
        assert len(reviewer.review([target_for(tmp_path)]).issues) == 1

    def test_analyzer_failure_becomes_a_warning(self, tmp_path):
        reviewer = CodeReviewer(
            Config(analyzers=(), cache=False),
            [
                StubAnalyzer([], error=AnalyzerError("boom")),
                StubAnalyzer([make_issue(message="survived")]),
            ],
        )
        result = reviewer.review([target_for(tmp_path)])
        assert [i.message for i in result.issues] == ["survived"]
        assert any("boom" in error for error in result.errors)

    def test_unavailable_analyzer_is_skipped(self, tmp_path):
        analyzer = StubAnalyzer([make_issue()], is_available=False)
        result = CodeReviewer(Config(analyzers=(), cache=False), [analyzer]).review(
            [target_for(tmp_path)]
        )
        assert result.issues == []
        assert analyzer.calls == []
        assert any("unavailable" in error for error in result.errors)

    def test_min_severity_filters_output(self, tmp_path):
        reviewer = CodeReviewer(
            Config(analyzers=(), cache=False, min_severity=Severity.HIGH),
            [
                StubAnalyzer(
                    [
                        make_issue(line=1, severity=Severity.LOW, message="nit"),
                        make_issue(line=2, severity=Severity.CRITICAL, message="bad"),
                    ]
                )
            ],
        )
        result = reviewer.review([target_for(tmp_path)])
        assert [i.message for i in result.issues] == ["bad"]

    def test_diff_mode_drops_findings_outside_changed_lines(self, tmp_path):
        path = tmp_path / "a.py"
        path.write_text("a = 1\nb = 2\n", encoding="utf-8")
        target = Target(path=path, changed_lines={2})
        reviewer = CodeReviewer(
            Config(analyzers=(), cache=False),
            [
                StubAnalyzer(
                    [
                        make_issue(line=1, message="untouched"),
                        make_issue(line=2, message="changed"),
                    ]
                )
            ],
        )
        result = reviewer.review([target])
        assert [i.message for i in result.issues] == ["changed"]

    def test_unreadable_file_is_reported_not_raised(self, tmp_path):
        missing = Target(path=tmp_path / "gone.py")
        result = CodeReviewer(
            Config(analyzers=(), cache=False), [StubAnalyzer([])]
        ).review([missing])
        assert result.issues == []
        assert any("could not read" in error for error in result.errors)

    def test_records_duration_and_files(self, tmp_path):
        result = CodeReviewer(Config(analyzers=(), cache=False), [StubAnalyzer([])]).review(
            [target_for(tmp_path)]
        )
        assert result.duration_seconds >= 0
        assert len(result.files_reviewed) == 1

    def test_no_targets_is_not_an_error(self):
        result = CodeReviewer(Config(analyzers=(), cache=False), [StubAnalyzer([])]).review([])
        assert result.total_issues == 0
        assert result.errors == []


class TestReviewSource:
    def test_reviews_a_snippet(self):
        from codereview.analyzers.patterns import PatternAnalyzer

        reviewer = CodeReviewer(Config(analyzers=(), cache=False), [PatternAnalyzer()])
        result = reviewer.review_source("def f(x=[]):\n    return x\n")
        assert any(i.code == "mutable-default-argument" for i in result.issues)


class TestCaching:
    def test_second_run_reuses_the_cached_result(self, tmp_path):
        analyzer = StubAnalyzer([make_issue(message="cached")])
        config = Config(analyzers=())
        target = target_for(tmp_path)

        CodeReviewer(config, [analyzer]).review([target])
        second = CodeReviewer(config, [analyzer]).review([target])

        assert len(analyzer.calls) == 1
        assert [i.message for i in second.issues] == ["cached"]
        assert second.cached_files == 1

    def test_changed_content_is_reanalysed(self, tmp_path):
        analyzer = StubAnalyzer([make_issue()])
        config = Config(analyzers=())

        CodeReviewer(config, [analyzer]).review([target_for(tmp_path, "a.py", "x = 1\n")])
        CodeReviewer(config, [analyzer]).review([target_for(tmp_path, "a.py", "x = 2\n")])

        assert len(analyzer.calls) == 2

    def test_disabled_cache_always_reanalyses(self, tmp_path):
        analyzer = StubAnalyzer([make_issue()])
        config = Config(analyzers=(), cache=False)
        target = target_for(tmp_path)

        CodeReviewer(config, [analyzer]).review([target])
        CodeReviewer(config, [analyzer]).review([target])

        assert len(analyzer.calls) == 2

    def test_cached_findings_point_at_the_current_file(self, tmp_path):
        analyzer = StubAnalyzer([make_issue()])
        config = Config(analyzers=())

        CodeReviewer(config, [analyzer]).review([target_for(tmp_path, "a.py", "x = 1\n")])
        second = CodeReviewer(config, [analyzer]).review(
            [target_for(tmp_path, "b.py", "x = 1\n")]
        )

        assert second.issues[0].file.endswith("b.py")


class TestBaselineIntegration:
    def test_baseline_suppresses_known_findings(self, tmp_path):
        analyzer = StubAnalyzer([make_issue(message="known")])
        config = Config(analyzers=(), cache=False)
        target = target_for(tmp_path)

        first = CodeReviewer(config, [analyzer]).review([target])
        baseline = Baseline.from_issues(first.issues)

        second = CodeReviewer(config, [analyzer], baseline=baseline).review([target])
        assert second.issues == []
        assert second.suppressed == 1

    def test_new_findings_still_surface(self, tmp_path):
        target = target_for(tmp_path)
        old = StubAnalyzer([make_issue(message="known")])
        baseline = Baseline.from_issues(
            CodeReviewer(Config(analyzers=(), cache=False), [old]).review([target]).issues
        )

        both = StubAnalyzer(
            [make_issue(line=1, message="known"), make_issue(line=2, message="new")]
        )
        result = CodeReviewer(
            Config(analyzers=(), cache=False), [both], baseline=baseline
        ).review([target])

        assert [i.message for i in result.issues] == ["new"]
