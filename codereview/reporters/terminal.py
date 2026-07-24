"""Human-readable terminal output."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TextIO

from ..models import ReviewResult, Severity

_COLOURS: dict[Severity, str] = {
    Severity.CRITICAL: "\033[1;31m",
    Severity.HIGH: "\033[31m",
    Severity.MEDIUM: "\033[33m",
    Severity.LOW: "\033[36m",
    Severity.INFO: "\033[90m",
}
_BOLD = "\033[1m"
_DIM = "\033[90m"
_RESET = "\033[0m"


class TerminalReporter:
    """Groups findings by file and prints them with severity colouring."""

    name = "terminal"

    def __init__(self, *, colour: bool | None = None, root: Path | None = None) -> None:
        self.colour = supports_colour() if colour is None else colour
        self.root = root or Path.cwd()

    def render(self, result: ReviewResult, stream: TextIO | None = None) -> None:
        out = stream or sys.stdout

        if not result.issues:
            self._write(out, f"{self._c(_BOLD)}No issues found.{self._c(_RESET)}")
            self._write(out, self._footer(result))
            self._write_errors(result, out)
            return

        current_file: str | None = None
        for issue in result.issues:
            if issue.file != current_file:
                current_file = issue.file
                self._write(out, "")
                self._write(out, f"{self._c(_BOLD)}{self._relative(issue.file)}{self._c(_RESET)}")

            colour = self._c(_COLOURS[issue.severity])
            location = self._position(issue.line, issue.column)
            code = f" [{issue.code}]" if issue.code else ""

            self._write(
                out,
                f"  {location}  {colour}{issue.severity.value:<8}{self._c(_RESET)}"
                f" {issue.message}"
                f"{self._c(_DIM)}{code} ({issue.tool}){self._c(_RESET)}",
            )
            if issue.suggestion:
                self._write(
                    out,
                    f"          {self._c(_DIM)}fix: {issue.suggestion}{self._c(_RESET)}",
                )

        self._write(out, "")
        self._write(out, self._footer(result))
        self._write_errors(result, out)

    # -- helpers -----------------------------------------------------------

    def _footer(self, result: ReviewResult) -> str:
        counts = result.counts_by_severity()
        parts = [
            f"{self._c(_COLOURS[severity])}{counts[severity.value]} "
            f"{severity.value}{self._c(_RESET)}"
            for severity in Severity
            if counts[severity.value]
        ]
        summary = ", ".join(parts) if parts else "clean"
        files = len(result.files_reviewed)
        return (
            f"{result.total_issues} issue(s) in {files} file(s) — {summary}"
            f"{self._c(_DIM)}  [{result.duration_seconds:.2f}s]{self._c(_RESET)}"
        )

    def _write_errors(self, result: ReviewResult, out: TextIO) -> None:
        for error in result.errors:
            self._write(out, f"{self._c(_DIM)}warning: {error}{self._c(_RESET)}")

    def _relative(self, file: str) -> str:
        try:
            return str(Path(file).resolve().relative_to(self.root))
        except ValueError:
            return file

    @staticmethod
    def _position(line: int | None, column: int | None) -> str:
        if line is None:
            return " " * 8
        text = f"{line}:{column}" if column is not None else str(line)
        return text.rjust(8)

    def _c(self, code: str) -> str:
        return code if self.colour else ""

    @staticmethod
    def _write(out: TextIO, text: str) -> None:
        out.write(text + "\n")


def supports_colour(stream: TextIO | None = None) -> bool:
    """Whether ANSI colour should be emitted for ``stream``."""
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True

    stream = stream or sys.stdout
    if not hasattr(stream, "isatty") or not stream.isatty():
        return False
    if sys.platform == "win32":
        # Windows Terminal and modern conhost handle ANSI; legacy consoles set
        # neither of these variables.
        return bool(os.environ.get("WT_SESSION") or os.environ.get("TERM"))
    return True
