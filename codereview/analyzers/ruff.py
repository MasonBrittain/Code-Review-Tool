"""Ruff — fast lint pass covering most of flake8, isort and pyupgrade."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..models import CodeIssue, IssueCategory, Severity
from .base import SubprocessAnalyzer

#: Rule prefixes mapped onto our own taxonomy. Longest prefix wins.
_PREFIX_CATEGORY: dict[str, IssueCategory] = {
    "S": IssueCategory.SECURITY,
    "B": IssueCategory.BUG,
    "E9": IssueCategory.BUG,
    "F": IssueCategory.BUG,
    "PERF": IssueCategory.PERFORMANCE,
    "C4": IssueCategory.PERFORMANCE,
    "C90": IssueCategory.COMPLEXITY,
    "ANN": IssueCategory.TYPING,
    "TCH": IssueCategory.TYPING,
    "SIM": IssueCategory.READABILITY,
    "C": IssueCategory.READABILITY,
    "N": IssueCategory.READABILITY,
    "D": IssueCategory.READABILITY,
    "RET": IssueCategory.READABILITY,
    "ARG": IssueCategory.READABILITY,
    "E": IssueCategory.STYLE,
    "W": IssueCategory.STYLE,
    "I": IssueCategory.STYLE,
    "Q": IssueCategory.STYLE,
    "COM": IssueCategory.STYLE,
    "UP": IssueCategory.STYLE,
}

_CATEGORY_SEVERITY: dict[IssueCategory, Severity] = {
    IssueCategory.SECURITY: Severity.HIGH,
    IssueCategory.BUG: Severity.HIGH,
    IssueCategory.PERFORMANCE: Severity.MEDIUM,
    IssueCategory.COMPLEXITY: Severity.MEDIUM,
    IssueCategory.TYPING: Severity.LOW,
    IssueCategory.READABILITY: Severity.LOW,
    IssueCategory.STYLE: Severity.LOW,
}


class RuffAnalyzer(SubprocessAnalyzer):
    name = "ruff"
    executable = "ruff"
    package = "ruff"

    def build_command(self, path: Path) -> list[str]:
        return [
            "check",
            "--output-format=json",
            "--no-cache",
            "--force-exclude",
            str(path),
        ]

    def parse(self, payload: Any, path: Path) -> list[CodeIssue]:
        if not isinstance(payload, list):
            return []

        issues: list[CodeIssue] = []
        for entry in payload:
            code = entry.get("code") or ""
            category = _category_for(code)
            location = entry.get("location") or {}
            fix = entry.get("fix") or {}

            issues.append(
                CodeIssue(
                    file=str(path),
                    category=category,
                    severity=_CATEGORY_SEVERITY.get(category, Severity.LOW),
                    message=entry.get("message", "").strip(),
                    line=location.get("row"),
                    column=location.get("column"),
                    code=code or None,
                    tool=self.name,
                    suggestion=(fix.get("message") or "").strip() or None,
                )
            )
        return issues


def _category_for(code: str) -> IssueCategory:
    """Match the most specific rule prefix we know about."""
    for prefix in sorted(_PREFIX_CATEGORY, key=len, reverse=True):
        if code.startswith(prefix):
            return _PREFIX_CATEGORY[prefix]
    return IssueCategory.STYLE
