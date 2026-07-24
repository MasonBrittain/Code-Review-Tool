"""Bandit security scanner."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..models import CodeIssue, IssueCategory, Severity
from .base import SubprocessAnalyzer

_SEVERITY: dict[str, Severity] = {
    "HIGH": Severity.CRITICAL,
    "MEDIUM": Severity.HIGH,
    "LOW": Severity.MEDIUM,
}

#: Bandit reports both a severity and a confidence. A high-severity finding it
#: is unsure about should not outrank one it is certain of.
_CONFIDENCE_PENALTY: dict[str, int] = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}


class BanditAnalyzer(SubprocessAnalyzer):
    name = "bandit"
    executable = "bandit"
    package = "bandit"

    def build_command(self, path: Path) -> list[str]:
        return ["--format", "json", "--quiet", str(path)]

    def parse(self, payload: Any, path: Path) -> list[CodeIssue]:
        if not isinstance(payload, dict):
            return []

        issues: list[CodeIssue] = []
        for entry in payload.get("results", []):
            severity = _severity_for(
                entry.get("issue_severity", ""),
                entry.get("issue_confidence", ""),
            )
            issues.append(
                CodeIssue(
                    file=str(path),
                    category=IssueCategory.SECURITY,
                    severity=severity,
                    message=(entry.get("issue_text") or "").strip(),
                    line=entry.get("line_number"),
                    column=entry.get("col_offset"),
                    code=entry.get("test_id"),
                    tool=self.name,
                    suggestion=entry.get("more_info") or None,
                )
            )
        return issues


def _severity_for(severity: str, confidence: str) -> Severity:
    base = _SEVERITY.get(severity.upper(), Severity.LOW)
    penalty = _CONFIDENCE_PENALTY.get(confidence.upper(), 1)
    ordered = list(Severity)
    index = min(ordered.index(base) + penalty, len(ordered) - 1)
    return ordered[index]
