"""AI-assisted review using Claude.

This is a straight port of the original ``ClaudeAnalyzer`` onto the new
analyzer interface. The prompting and response handling are rewritten in a
follow-up change; keeping them as-is here keeps this diff reviewable.
"""

from __future__ import annotations

import json
import logging
import os
import re
from importlib.util import find_spec
from pathlib import Path

from ..config import Config
from ..models import CodeIssue, IssueCategory, Severity
from .base import Analyzer, AnalyzerError

log = logging.getLogger(__name__)

PROMPT = """You are an expert Python code reviewer. Analyze the following Python code for:
1. Bugs and logic errors
2. Security vulnerabilities
3. Readability and maintainability issues
4. Performance problems

For each issue found, provide:
- Category (bug/security/readability/performance)
- Severity (critical/high/medium/low/info)
- Line number (if applicable)
- Description of the issue
- Suggested fix

Format your response as a JSON array of issues. Each issue should have this structure:
{{
  "category": "bug|security|readability|performance",
  "severity": "critical|high|medium|low|info",
  "line": <line_number or null>,
  "message": "description of the issue",
  "suggestion": "how to fix it"
}}

Only return the JSON array, nothing else.

Code to review ({filename}):
```python
{code}
```"""


class ClaudeAnalyzer(Analyzer):
    """Review a file with Claude and normalise the findings."""

    name = "ai"

    def __init__(self, config: Config | None = None, api_key: str | None = None) -> None:
        super().__init__(config)
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        self._client = None

    def available(self) -> bool:
        return bool(self.api_key) and find_spec("anthropic") is not None

    @property
    def client(self):
        if self._client is None:
            # Imported lazily so the package stays usable without the optional
            # `ai` extra installed.
            try:
                import anthropic  # pylint: disable=import-outside-toplevel
            except ImportError as exc:
                raise AnalyzerError(
                    "the anthropic package is not installed. Install it with: "
                    "pip install 'codereview[ai]'"
                ) from exc
            if not self.api_key:
                raise AnalyzerError(
                    "ANTHROPIC_API_KEY is not set; export it or pass --api-key"
                )
            self._client = anthropic.Anthropic(api_key=self.api_key)
        return self._client

    def analyze(self, path: Path, source: str) -> list[CodeIssue]:
        import anthropic  # pylint: disable=import-outside-toplevel

        prompt = PROMPT.format(filename=path.name, code=source)

        try:
            message = self.client.messages.create(
                model=self.config.ai_model,
                max_tokens=self.config.ai_max_tokens,
                messages=[{"role": "user", "content": prompt}],
            )
        except anthropic.APIError as exc:
            raise AnalyzerError(f"Claude API call failed: {exc}") from exc

        text = "".join(block.text for block in message.content if block.type == "text")
        return self._parse_response(text, path)

    def _parse_response(self, text: str, path: Path) -> list[CodeIssue]:
        payload = _extract_json_array(text)
        if payload is None:
            raise AnalyzerError("Claude did not return a JSON array of findings")

        issues: list[CodeIssue] = []
        for entry in payload:
            if not isinstance(entry, dict):
                continue
            try:
                category = IssueCategory.parse(str(entry.get("category", "bug")))
                severity = Severity.parse(str(entry.get("severity", "medium")))
            except ValueError as exc:
                log.warning("skipping malformed finding from Claude: %s", exc)
                continue

            issues.append(
                CodeIssue(
                    file=str(path),
                    category=category,
                    severity=severity,
                    message=str(entry.get("message", "")).strip(),
                    line=_as_line(entry.get("line")),
                    tool=self.name,
                    suggestion=str(entry.get("suggestion") or "").strip() or None,
                )
            )
        return issues


def _extract_json_array(text: str) -> list | None:
    """Pull the JSON array out of a response that may be wrapped in prose."""
    fenced = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", text, re.DOTALL)
    candidates = [fenced.group(1)] if fenced else []

    bare = re.search(r"\[.*\]", text, re.DOTALL)
    if bare:
        candidates.append(bare.group(0))
    candidates.append(text)

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, list):
            return parsed
    return None


def _as_line(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value or None
    if isinstance(value, str) and value.strip().isdigit():
        return int(value) or None
    return None
