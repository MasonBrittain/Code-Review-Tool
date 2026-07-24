"""GitHub Actions workflow-command output.

Lines in this format are picked up by the runner and rendered as annotations on
the changed files in a pull request, which puts each finding next to the code
it is about instead of at the bottom of a job log.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TextIO

from ..models import ReviewResult, Severity

_COMMANDS: dict[Severity, str] = {
    Severity.CRITICAL: "error",
    Severity.HIGH: "error",
    Severity.MEDIUM: "warning",
    Severity.LOW: "notice",
    Severity.INFO: "notice",
}


class GitHubReporter:
    """Emit ``::error file=...,line=...::message`` workflow commands."""

    name = "github"

    def __init__(self, *, root: Path | None = None) -> None:
        self.root = (root or Path.cwd()).resolve()

    def render(self, result: ReviewResult, stream: TextIO | None = None) -> None:
        out = stream or sys.stdout

        for issue in result.issues:
            properties = [
                f"file={self._relative(issue.file)}",
                f"line={max(1, issue.line or 1)}",
                f"title={_escape_property(f'{issue.tool}: {issue.severity.value}')}",
            ]
            if issue.column:
                properties.insert(2, f"col={issue.column}")

            text = issue.message
            if issue.suggestion:
                text = f"{text} — {issue.suggestion}"

            out.write(
                f"::{_COMMANDS[issue.severity]} {','.join(properties)}"
                f"::{_escape_data(text)}\n"
            )

        for error in result.errors:
            out.write(f"::warning::{_escape_data(error)}\n")

        self._summary(result, out)

    def _summary(self, result: ReviewResult, out: TextIO) -> None:
        counts = result.counts_by_severity()
        parts = [
            f"{counts[severity.value]} {severity.value}"
            for severity in Severity
            if counts[severity.value]
        ]
        summary = ", ".join(parts) if parts else "no issues"
        out.write(
            f"::notice::codereview reviewed {len(result.files_reviewed)} file(s): {summary}\n"
        )

    def _relative(self, file: str) -> str:
        try:
            return Path(file).resolve().relative_to(self.root).as_posix()
        except (ValueError, OSError):
            return Path(file).as_posix()


def _escape_data(text: str) -> str:
    """Escape a workflow command's message body."""
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_property(text: str) -> str:
    """Property values additionally need commas and colons escaped."""
    return _escape_data(text).replace(":", "%3A").replace(",", "%2C")
