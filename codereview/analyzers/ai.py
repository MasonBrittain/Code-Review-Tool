"""AI-assisted review using Claude.

Three things make this more reliable than asking for JSON in prose and then
scraping it back out:

* **Structured outputs.** The response format is constrained by a JSON schema,
  so there is no prose preamble to strip and no ``JSONDecodeError`` path.
* **Line-numbered source.** The model sees ``  42 | def f():`` rather than bare
  code, so the line numbers it reports are read off the input instead of
  counted by hand.
* **Prompt caching.** The rubric is a stable prefix marked ``ephemeral``, so a
  multi-file run pays for it once rather than once per file.

Large files are split into overlapping chunks so a single request never has to
hold a whole module, and each chunk's findings are mapped back to absolute line
numbers.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path

from ..config import Config
from ..models import CodeIssue, IssueCategory, Severity, Usage
from .base import Analyzer, AnalyzerError

log = logging.getLogger(__name__)

#: Opting into server-side fallbacks matters here: reviewing security code can
#: trip the safety classifiers, and a refusal would otherwise lose the file.
FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM_PROMPT = """You are reviewing Python code as a senior engineer would \
review a colleague's pull request.

Report defects that would change what a reader does: bugs and logic errors, \
security vulnerabilities, performance problems that matter at realistic input \
sizes, and genuine maintainability hazards.

Rules for what to report:
- Every finding must name a concrete failure: specific inputs or state, and \
the wrong behaviour that results. If you cannot describe how it goes wrong, \
it is not a finding.
- Do not report style, formatting, naming, import order, line length, or \
missing docstrings. Dedicated linters already cover those and their findings \
are merged with yours.
- Do not report the absence of tests, type annotations, or comments.
- Do not restate what the code does.
- Prefer three real defects to twenty speculative ones.

Rules for line numbers:
- The source is presented with a line number, a space, a pipe, and a space \
before each line. Report the number shown on the line the defect is on.
- Use the file-level line number 0 only when a finding genuinely applies to \
the whole file.

Severity means:
- critical: exploitable security flaw, or data loss or corruption.
- high: a bug that produces wrong results or crashes on realistic input.
- medium: a defect that degrades correctness, security posture or performance \
under conditions that plausibly occur.
- low: a real but minor problem.
- info: worth knowing, no action required.

Category means: bug, security, performance, or readability. Use readability \
only for structural problems that would genuinely mislead a maintainer."""

TRIAGE_SYSTEM_PROMPT = """You are triaging findings that automated linters \
reported against a Python file.

For each finding, decide whether it is a real problem in this specific code or \
a false positive produced by the linter's heuristics. Judge the code as \
written, not as it might be used elsewhere.

Mark a finding as a false positive only when the code is actually correct as \
written — for example a broad exception catch that is deliberate and \
documented, an unused argument required by an interface, or a complexity \
warning on a function that is genuinely a flat dispatch table.

When you are unsure, keep the finding. Dropping a real bug is far worse than \
leaving a questionable warning in place."""

#: Structured output schema. Constraints the API does not support (numeric
#: ranges, string lengths) are deliberately absent; the SDK strips them anyway.
FINDINGS_SCHEMA = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "line": {"type": "integer"},
                    "category": {
                        "type": "string",
                        "enum": ["bug", "security", "performance", "readability"],
                    },
                    "severity": {
                        "type": "string",
                        "enum": ["critical", "high", "medium", "low", "info"],
                    },
                    "message": {"type": "string"},
                    "failure": {"type": "string"},
                    "suggestion": {"type": "string"},
                },
                "required": [
                    "line",
                    "category",
                    "severity",
                    "message",
                    "failure",
                    "suggestion",
                ],
                "additionalProperties": False,
            },
        }
    },
    "required": ["findings"],
    "additionalProperties": False,
}

TRIAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "real": {"type": "boolean"},
                    "reason": {"type": "string"},
                },
                "required": ["id", "real", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["verdicts"],
    "additionalProperties": False,
}


@dataclass
class Chunk:
    """A slice of a file, carrying the offset needed to restore line numbers."""

    start_line: int
    text: str

    def absolute(self, line: int) -> int:
        return line if line <= 0 else line + self.start_line - 1


class ClaudeAnalyzer(Analyzer):
    """Review a file with Claude and normalise the findings."""

    name = "ai"

    def __init__(self, config: Config | None = None, api_key: str | None = None) -> None:
        super().__init__(config)
        self.api_key = api_key
        self.usage = Usage()
        self._client = None
        self._fallbacks_supported = True

    # -- lifecycle ---------------------------------------------------------

    def available(self) -> bool:
        if find_spec("anthropic") is None:
            return False
        return bool(self.api_key or self._env_key())

    @staticmethod
    def _env_key() -> str | None:
        return os.environ.get("ANTHROPIC_API_KEY")

    @property
    def client(self):
        if self._client is None:
            # Imported lazily so the package works without the optional extra.
            try:
                # pylint: disable=import-outside-toplevel,import-error
                import anthropic
            except ImportError as exc:
                raise AnalyzerError(
                    "the anthropic package is not installed. Install it with: "
                    "pip install 'codereview[ai]'"
                ) from exc

            key = self.api_key or self._env_key()
            if not key:
                raise AnalyzerError(
                    "ANTHROPIC_API_KEY is not set; export it or pass --api-key"
                )
            self._client = anthropic.Anthropic(api_key=key, max_retries=3)
        return self._client

    # -- review ------------------------------------------------------------

    def analyze(self, path: Path, source: str) -> list[CodeIssue]:
        issues: list[CodeIssue] = []
        for chunk in chunk_source(source, self.config.ai_max_chunk_lines):
            payload = self._request(
                system=SYSTEM_PROMPT,
                user=self._review_prompt(path, chunk),
                schema=FINDINGS_SCHEMA,
            )
            if payload is None:
                continue
            issues.extend(self._to_issues(payload.get("findings", []), path, chunk))
        return issues

    def triage(self, path: Path, source: str, issues: list[CodeIssue]) -> list[CodeIssue]:
        """Drop findings from other analyzers that Claude judges to be wrong.

        Static analyzers trade precision for recall. Asking a model that can
        read the surrounding code which warnings actually hold turns that
        trade back the other way.
        """
        candidates = [issue for issue in issues if issue.tool != self.name]
        if not candidates:
            return issues

        payload = self._request(
            system=TRIAGE_SYSTEM_PROMPT,
            user=self._triage_prompt(path, source, candidates),
            schema=TRIAGE_SCHEMA,
        )
        if payload is None:
            return issues

        dismissed = _dismissed_ids(payload.get("verdicts", []))
        if not dismissed:
            return issues

        # Identity, not equality: two findings can be equal in value and only
        # one of them dismissed.
        keep = {
            id(issue) for index, issue in enumerate(candidates) if index not in dismissed
        }
        surviving = [
            issue for issue in issues if issue.tool == self.name or id(issue) in keep
        ]
        log.debug("triage dropped %d finding(s) in %s", len(issues) - len(surviving), path)
        return surviving

    # -- prompts -----------------------------------------------------------

    def _review_prompt(self, path: Path, chunk: Chunk) -> str:
        scope = (
            f"This is one section of the file, starting at line {chunk.start_line}."
            if chunk.start_line > 1
            else "This is the whole file."
        )
        return (
            f"Review `{path.name}`. {scope}\n\n"
            "```\n"
            f"{chunk.text}\n"
            "```"
        )

    def _triage_prompt(self, path: Path, source: str, issues: list[CodeIssue]) -> str:
        listing = "\n".join(
            f"{index}. line {issue.line or 0} [{issue.tool}"
            f"{f'/{issue.code}' if issue.code else ''}] {issue.message}"
            for index, issue in enumerate(issues)
        )
        return (
            f"File `{path.name}`:\n\n"
            "```\n"
            f"{number_lines(source)}\n"
            "```\n\n"
            "Reported findings:\n"
            f"{listing}\n\n"
            "Return one verdict per finding, using the numbers above as ids."
        )

    # -- API ---------------------------------------------------------------

    def _request(self, *, system: str, user: str, schema: dict) -> dict | None:
        """One structured-output call, returning the parsed object."""
        # anthropic is an optional extra, so it is imported at the point of use
        # and may legitimately be absent — `available()` gates this method.
        # pylint: disable=import-outside-toplevel,import-error
        import anthropic

        params = {
            "model": self.config.ai_model,
            "max_tokens": self.config.ai_max_tokens,
            # The rubric is identical for every file in a run, so caching it
            # turns N full-price prefixes into one.
            "system": [
                {
                    "type": "text",
                    "text": system,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            "output_config": {
                "format": {"type": "json_schema", "schema": schema},
                "effort": self.config.ai_effort,
            },
            "messages": [{"role": "user", "content": user}],
        }

        try:
            message = self._send(params, use_fallbacks=self._fallbacks_supported)
        except anthropic.BadRequestError as exc:
            if self._fallbacks_supported and _is_fallback_rejection(exc):
                # Older API surface, or a provider without server-side
                # fallbacks. Drop the parameter and keep going.
                log.debug("server-side fallbacks unavailable, disabling: %s", exc)
                self._fallbacks_supported = False
                message = self._send(params, use_fallbacks=False)
            else:
                raise AnalyzerError(f"Claude rejected the request: {exc}") from exc
        except anthropic.APIError as exc:
            raise AnalyzerError(f"Claude API call failed: {exc}") from exc

        self.usage.add(message.usage)

        if message.stop_reason == "refusal":
            detail = getattr(message.stop_details, "category", None) or "unspecified"
            raise AnalyzerError(f"Claude declined to review this file ({detail})")
        if message.stop_reason == "max_tokens":
            raise AnalyzerError(
                "Claude's response hit max_tokens; raise ai_max_tokens or lower "
                "ai_max_chunk_lines"
            )

        return _parse_structured(message)

    def _send(self, params: dict, *, use_fallbacks: bool):
        """Stream the request so a long response cannot hit an HTTP timeout."""
        if use_fallbacks:
            with self.client.beta.messages.stream(
                **params,
                betas=[FALLBACK_BETA],
                fallbacks="default",
            ) as stream:
                return stream.get_final_message()

        with self.client.messages.stream(**params) as stream:
            return stream.get_final_message()

    # -- conversion --------------------------------------------------------

    def _to_issues(self, findings: list, path: Path, chunk: Chunk) -> list[CodeIssue]:
        issues: list[CodeIssue] = []
        for finding in findings:
            if not isinstance(finding, dict):
                continue
            try:
                category = IssueCategory.parse(str(finding.get("category", "bug")))
                severity = Severity.parse(str(finding.get("severity", "medium")))
            except ValueError as exc:
                log.warning("skipping malformed finding from Claude: %s", exc)
                continue

            line = chunk.absolute(_as_int(finding.get("line")))
            message = str(finding.get("message", "")).strip()
            failure = str(finding.get("failure", "")).strip()
            if failure:
                message = f"{message} ({failure})"

            issues.append(
                CodeIssue(
                    file=str(path),
                    category=category,
                    severity=severity,
                    message=message,
                    line=line or None,
                    tool=self.name,
                    suggestion=str(finding.get("suggestion", "")).strip() or None,
                )
            )
        return issues


# -- helpers ---------------------------------------------------------------


def number_lines(source: str, start: int = 1) -> str:
    """Prefix each line with its number so reported positions are read, not counted."""
    lines = source.splitlines()
    width = len(str(start + len(lines) - 1))
    return "\n".join(
        f"{start + offset:>{width}} | {line}" for offset, line in enumerate(lines)
    )


def chunk_source(source: str, max_lines: int, overlap: int = 30) -> list[Chunk]:
    """Split a file into overlapping, line-numbered chunks.

    The overlap keeps a defect that straddles a boundary visible in at least
    one chunk; the merge step in the runner removes the resulting duplicates.
    """
    lines = source.splitlines()
    if not lines:
        return []
    if len(lines) <= max_lines:
        return [Chunk(start_line=1, text=number_lines(source))]

    step = max(1, max_lines - overlap)
    chunks: list[Chunk] = []
    for start in range(0, len(lines), step):
        window = lines[start : start + max_lines]
        if not window:
            break
        chunks.append(
            Chunk(
                start_line=start + 1,
                text=number_lines("\n".join(window), start=start + 1),
            )
        )
        if start + max_lines >= len(lines):
            break
    return chunks


def _parse_structured(message) -> dict | None:
    """Read the JSON object that ``output_config.format`` guarantees."""
    text = "".join(
        block.text for block in message.content if getattr(block, "type", None) == "text"
    )
    if not text.strip():
        return None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AnalyzerError(f"Claude returned malformed structured output: {exc}") from exc
    return payload if isinstance(payload, dict) else None


def _dismissed_ids(verdicts: list) -> set[int]:
    """Indices the model judged to be false positives."""
    return {
        verdict["id"]
        for verdict in verdicts
        if isinstance(verdict, dict)
        and verdict.get("real") is False
        and isinstance(verdict.get("id"), int)
    }


def _is_fallback_rejection(exc: Exception) -> bool:
    text = str(exc).lower()
    return "fallback" in text or "beta" in text


def _as_int(value: object) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value)
    return 0
