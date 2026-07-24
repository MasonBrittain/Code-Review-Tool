"""Pylint wrapper."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..models import CodeIssue, IssueCategory, Severity
from .base import SubprocessAnalyzer

_TYPE_CATEGORY: dict[str, IssueCategory] = {
    "fatal": IssueCategory.BUG,
    "error": IssueCategory.BUG,
    "warning": IssueCategory.BUG,
    "convention": IssueCategory.STYLE,
    "refactor": IssueCategory.READABILITY,
    "information": IssueCategory.STYLE,
}

_TYPE_SEVERITY: dict[str, Severity] = {
    "fatal": Severity.CRITICAL,
    "error": Severity.HIGH,
    "warning": Severity.MEDIUM,
    "convention": Severity.LOW,
    "refactor": Severity.LOW,
    "information": Severity.INFO,
}


class PylintAnalyzer(SubprocessAnalyzer):
    name = "pylint"
    executable = "pylint"
    package = "pylint"
    timeout = 180

    def build_command(self, path: Path) -> list[str]:
        return [
            str(path),
            "--output-format=json",
            "--score=no",
            "--persistent=no",
        ]

    def parse(self, payload: Any, path: Path) -> list[CodeIssue]:
        if not isinstance(payload, list):
            return []

        issues: list[CodeIssue] = []
        for entry in payload:
            kind = (entry.get("type") or "").lower()
            issues.append(
                CodeIssue(
                    file=str(path),
                    category=_TYPE_CATEGORY.get(kind, IssueCategory.STYLE),
                    severity=_TYPE_SEVERITY.get(kind, Severity.INFO),
                    message=(entry.get("message") or "").strip(),
                    line=entry.get("line"),
                    # pylint columns are 0-based; every other tool here is 1-based.
                    column=_one_based(entry.get("column")),
                    code=entry.get("symbol") or entry.get("message-id"),
                    tool=self.name,
                )
            )
        return issues


def _one_based(column: int | None) -> int | None:
    return None if column is None else column + 1
