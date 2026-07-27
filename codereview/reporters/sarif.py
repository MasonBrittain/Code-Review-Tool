"""SARIF 2.1.0 output.

SARIF is what GitHub code scanning, Azure DevOps and most IDE problem panels
consume, so emitting it is what lets these findings show up inline on a pull
request rather than only in a job log.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, TextIO

from .. import __version__
from ..models import CodeIssue, ReviewResult, Severity

SARIF_VERSION = "2.1.0"
SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"

#: SARIF only has error/warning/note, so severities collapse.
_LEVELS: dict[Severity, str] = {
    Severity.CRITICAL: "error",
    Severity.HIGH: "error",
    Severity.MEDIUM: "warning",
    Severity.LOW: "note",
    Severity.INFO: "note",
}

#: GitHub ranks findings by this, on a 0.0-10.0 scale.
_SECURITY_SEVERITY: dict[Severity, str] = {
    Severity.CRITICAL: "9.5",
    Severity.HIGH: "7.5",
    Severity.MEDIUM: "5.0",
    Severity.LOW: "3.0",
    Severity.INFO: "1.0",
}


class SarifReporter:
    """Emit a single SARIF run containing every finding."""

    name = "sarif"

    def __init__(self, *, root: Path | None = None, indent: int | None = 2) -> None:
        self.root = (root or Path.cwd()).resolve()
        self.indent = indent

    def render(self, result: ReviewResult, stream: TextIO | None = None) -> None:
        out = stream or sys.stdout
        json.dump(self.build(result), out, indent=self.indent)
        out.write("\n")

    def build(self, result: ReviewResult) -> dict[str, Any]:
        rules: dict[str, dict[str, Any]] = {}
        results = [self._result(issue, rules) for issue in result.issues]

        return {
            "$schema": SCHEMA,
            "version": SARIF_VERSION,
            "runs": [
                {
                    "tool": {
                        "driver": {
                            "name": "codereview",
                            "version": __version__,
                            "informationUri": (
                                "https://github.com/MasonBrittain/Code-Review-Tool"
                            ),
                            "rules": list(rules.values()),
                        }
                    },
                    "results": results,
                    "invocations": [
                        {
                            "executionSuccessful": not result.errors,
                            "toolExecutionNotifications": [
                                {"level": "warning", "message": {"text": error}}
                                for error in result.errors
                            ],
                        }
                    ],
                }
            ],
        }

    def _result(self, issue: CodeIssue, rules: dict[str, dict[str, Any]]) -> dict[str, Any]:
        rule_id = self._rule_id(issue)
        if rule_id not in rules:
            rules[rule_id] = {
                "id": rule_id,
                "name": rule_id,
                "shortDescription": {"text": issue.code or issue.category.value},
                "properties": {
                    "tags": [issue.tool, issue.category.value],
                    "security-severity": _SECURITY_SEVERITY[issue.severity],
                },
            }

        text = issue.message
        if issue.suggestion:
            text = f"{text}\n\nSuggested fix: {issue.suggestion}"

        return {
            "ruleId": rule_id,
            "ruleIndex": list(rules).index(rule_id),
            "level": _LEVELS[issue.severity],
            "message": {"text": text},
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": {
                            "uri": self._uri(issue.file),
                            "uriBaseId": "%SRCROOT%",
                        },
                        "region": self._region(issue),
                    }
                }
            ],
            "properties": {"severity": issue.severity.value, "tool": issue.tool},
        }

    def _region(self, issue: CodeIssue) -> dict[str, int]:
        # SARIF requires 1-based positions and rejects zero, so a finding with
        # no line is anchored to the top of the file.
        region = {"startLine": max(1, issue.line or 1)}
        if issue.column:
            region["startColumn"] = max(1, issue.column)
        return region

    def _rule_id(self, issue: CodeIssue) -> str:
        suffix = issue.code or issue.category.value
        return f"{issue.tool}/{suffix}"

    def _uri(self, file: str) -> str:
        try:
            return Path(file).resolve().relative_to(self.root).as_posix()
        except (ValueError, OSError):
            return Path(file).as_posix()
