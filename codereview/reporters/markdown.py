"""Markdown output, suitable for pasting into a pull request comment."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TextIO

from ..models import ReviewResult, Severity

_ICONS: dict[Severity, str] = {
    Severity.CRITICAL: "🔴",
    Severity.HIGH: "🟠",
    Severity.MEDIUM: "🟡",
    Severity.LOW: "🔵",
    Severity.INFO: "⚪",
}


class MarkdownReporter:
    """Render a summary table plus per-file finding tables."""

    name = "markdown"

    def __init__(self, *, root: Path | None = None) -> None:
        self.root = root or Path.cwd()

    def render(self, result: ReviewResult, stream: TextIO | None = None) -> None:
        out = stream or sys.stdout
        lines = ["# Code Review", ""]

        if not result.issues:
            lines += [
                f"No issues found across {len(result.files_reviewed)} file(s) "
                f"in {result.duration_seconds:.2f}s.",
                "",
            ]
            lines += self._errors(result)
            out.write("\n".join(lines) + "\n")
            return

        counts = result.counts_by_severity()
        lines += [
            f"**{result.total_issues} issue(s)** across "
            f"**{len(result.files_reviewed)}** file(s) in {result.duration_seconds:.2f}s.",
            "",
            "| Severity | Count |",
            "| --- | ---: |",
        ]
        for severity in Severity:
            if counts[severity.value]:
                lines.append(
                    f"| {_ICONS[severity]} {severity.value.title()} | {counts[severity.value]} |"
                )
        lines.append("")

        current_file: str | None = None
        for issue in result.issues:
            if issue.file != current_file:
                current_file = issue.file
                lines += [
                    "",
                    f"## `{self._relative(issue.file)}`",
                    "",
                    "| Line | Severity | Issue | Tool |",
                    "| ---: | --- | --- | --- |",
                ]

            cell = [_escape(issue.message)]
            if issue.suggestion:
                cell.append(f"<br>_{_escape(issue.suggestion)}_")
            message = "".join(cell)

            lines.append(
                f"| {issue.line or '—'} "
                f"| {_ICONS[issue.severity]} {issue.severity.value} "
                f"| {message} "
                f"| `{issue.tool}`{f' `{issue.code}`' if issue.code else ''} |"
            )

        lines.append("")
        lines += self._errors(result)
        out.write("\n".join(lines) + "\n")

    def _errors(self, result: ReviewResult) -> list[str]:
        if not result.errors:
            return []
        return ["", "<details><summary>Warnings</summary>", ""] + [
            f"- {_escape(error)}" for error in result.errors
        ] + ["", "</details>", ""]

    def _relative(self, file: str) -> str:
        try:
            return Path(file).resolve().relative_to(self.root).as_posix()
        except ValueError:
            return file


def _escape(text: str) -> str:
    """Keep table cells from being broken by pipes or newlines."""
    return text.replace("|", "\\|").replace("\n", " ").strip()
