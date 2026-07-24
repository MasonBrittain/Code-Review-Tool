"""Static type checking via mypy.

Opt-in: on a codebase without annotations mypy reports far more than it finds,
so it is excluded from the default analyzer set. Enable it with
``--enable mypy`` or by listing it under ``[tool.codereview] analyzers``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..models import CodeIssue, IssueCategory, Severity
from .base import AnalyzerError, SubprocessAnalyzer

_SEVERITY: dict[str, Severity] = {
    "error": Severity.HIGH,
    "warning": Severity.MEDIUM,
    "note": Severity.INFO,
}


class MypyAnalyzer(SubprocessAnalyzer):
    name = "mypy"
    executable = "mypy"
    package = "mypy"
    timeout = 300

    def build_command(self, path: Path) -> list[str]:
        return [
            "--output=json",
            "--no-error-summary",
            "--no-color-output",
            "--hide-error-context",
            str(path),
        ]

    def analyze(self, path: Path, source: str) -> list[CodeIssue]:
        # mypy emits JSON Lines rather than a single document, so the shared
        # json.loads() path in SubprocessAnalyzer does not apply.
        del source
        stdout = self.run(self.build_command(path))
        entries: list[dict[str, Any]] = []

        for line in stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError as exc:
                raise AnalyzerError(f"mypy produced unparseable output: {exc}") from exc
            if isinstance(entry, dict):
                entries.append(entry)

        return self.parse(entries, path)

    def parse(self, payload: Any, path: Path) -> list[CodeIssue]:
        if not isinstance(payload, list):
            return []

        issues: list[CodeIssue] = []
        for entry in payload:
            level = (entry.get("severity") or "error").lower()
            # Notes are follow-ups to the preceding error; on their own they are
            # rarely actionable and they double the reported count.
            if level == "note":
                continue

            issues.append(
                CodeIssue(
                    file=str(path),
                    category=IssueCategory.TYPING,
                    severity=_SEVERITY.get(level, Severity.MEDIUM),
                    message=(entry.get("message") or "").strip(),
                    line=entry.get("line"),
                    column=entry.get("column"),
                    code=entry.get("code"),
                    tool=self.name,
                    suggestion=(entry.get("hint") or "").strip() or None,
                )
            )
        return issues
