"""Cyclomatic complexity via radon.

Complexity is the one signal none of the other analyzers report as a number,
and "this function is CC 24" is directly actionable in a way that a style
warning is not.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..models import CodeIssue, IssueCategory, Severity
from .base import SubprocessAnalyzer

#: Thresholds follow radon's own A–F ranks. Anything under 11 is left alone.
_THRESHOLDS: tuple[tuple[int, Severity], ...] = (
    (41, Severity.CRITICAL),
    (21, Severity.HIGH),
    (11, Severity.MEDIUM),
)


class RadonAnalyzer(SubprocessAnalyzer):
    name = "radon"
    executable = "radon"
    package = "radon"

    #: Report functions at or above this complexity.
    min_complexity: int = 11

    def module_name(self) -> str | None:
        # radon's package exposes no runnable __main__; use the console script.
        return None

    def build_command(self, path: Path) -> list[str]:
        return ["cc", "--json", "--show-complexity", str(path)]

    def parse(self, payload: Any, path: Path) -> list[CodeIssue]:
        if not isinstance(payload, dict):
            return []

        issues: list[CodeIssue] = []
        for blocks in payload.values():
            if not isinstance(blocks, list):
                # radon reports a parse failure as {"error": "..."} for the file.
                continue
            for block in blocks:
                complexity = block.get("complexity")
                if not isinstance(complexity, int) or complexity < self.min_complexity:
                    continue

                issues.append(
                    CodeIssue(
                        file=str(path),
                        category=IssueCategory.COMPLEXITY,
                        severity=_severity_for(complexity),
                        message=(
                            f"{block.get('type', 'function')} "
                            f"'{block.get('name', '?')}' has a cyclomatic complexity "
                            f"of {complexity} (rank {block.get('rank', '?')})"
                        ),
                        line=block.get("lineno"),
                        column=block.get("col_offset"),
                        code=f"CC{complexity}",
                        tool=self.name,
                        suggestion=(
                            "Extract the independent branches into named helpers "
                            "so each has a single reason to change."
                        ),
                    )
                )
        return issues


def _severity_for(complexity: int) -> Severity:
    for threshold, severity in _THRESHOLDS:
        if complexity >= threshold:
            return severity
    return Severity.LOW
