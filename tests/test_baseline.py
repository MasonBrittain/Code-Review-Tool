from __future__ import annotations

import pytest

from codereview.baseline import Baseline, BaselineError, fingerprint
from codereview.models import CodeIssue, IssueCategory, Severity


def issue(**overrides) -> CodeIssue:
    defaults = {
        "file": "src/app.py",
        "category": IssueCategory.BUG,
        "severity": Severity.HIGH,
        "message": "unused import os",
        "tool": "ruff",
        "line": 3,
        "code": "F401",
    }
    defaults.update(overrides)
    return CodeIssue(**defaults)


class TestFingerprint:
    def test_ignores_line_number(self):
        # Adding an import at the top shifts every line below it; a baseline
        # that breaks on that is worse than no baseline.
        assert fingerprint(issue(line=3)) == fingerprint(issue(line=99))

    def test_ignores_column(self):
        assert fingerprint(issue(column=1)) == fingerprint(issue(column=40))

    def test_distinguishes_message(self):
        assert fingerprint(issue()) != fingerprint(issue(message="unused import sys"))

    def test_distinguishes_tool(self):
        assert fingerprint(issue()) != fingerprint(issue(tool="pylint"))

    def test_distinguishes_file(self):
        assert fingerprint(issue()) != fingerprint(issue(file="src/other.py"))


class TestFiltering:
    def test_suppresses_recorded_findings(self):
        baseline = Baseline.from_issues([issue()])
        remaining, suppressed = baseline.filter([issue()])
        assert remaining == []
        assert suppressed == 1

    def test_keeps_new_findings(self):
        baseline = Baseline.from_issues([issue()])
        fresh = issue(message="division by zero", code="B001")
        remaining, suppressed = baseline.filter([issue(), fresh])
        assert remaining == [fresh]
        assert suppressed == 1

    def test_survives_a_line_shift(self):
        baseline = Baseline.from_issues([issue(line=3)])
        remaining, _ = baseline.filter([issue(line=42)])
        assert remaining == []

    def test_empty_baseline_suppresses_nothing(self):
        remaining, suppressed = Baseline().filter([issue()])
        assert remaining == [issue()]
        assert suppressed == 0


class TestPersistence:
    def test_round_trips_through_a_file(self, tmp_path):
        path = tmp_path / "baseline.json"
        Baseline.from_issues([issue()]).save(path)

        loaded = Baseline.load(path)
        assert len(loaded) == 1
        assert loaded.contains(issue())

    def test_creates_parent_directories(self, tmp_path):
        path = tmp_path / "nested" / "baseline.json"
        Baseline.from_issues([issue()]).save(path)
        assert path.is_file()

    def test_missing_file_reports_how_to_create_one(self, tmp_path):
        with pytest.raises(BaselineError, match="--write-baseline"):
            Baseline.load(tmp_path / "absent.json")

    def test_wrong_shape_is_rejected(self, tmp_path):
        path = tmp_path / "baseline.json"
        path.write_text('{"something": "else"}', encoding="utf-8")
        with pytest.raises(BaselineError, match="not a codereview baseline"):
            Baseline.load(path)

    def test_malformed_json_is_rejected(self, tmp_path):
        path = tmp_path / "baseline.json"
        path.write_text("{{{", encoding="utf-8")
        with pytest.raises(BaselineError, match="could not read"):
            Baseline.load(path)

    def test_save_without_a_path_raises(self):
        with pytest.raises(BaselineError, match="no baseline path"):
            Baseline.from_issues([issue()]).save()
