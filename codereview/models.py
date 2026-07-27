"""Core data types shared by analyzers, the runner and the reporters."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class Severity(str, Enum):
    """How badly a finding should be treated."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"

    @property
    def rank(self) -> int:
        """Numeric ordering, highest severity first (critical == 0)."""
        return _SEVERITY_RANK[self]

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Severity):
            return NotImplemented
        return self.rank < other.rank

    @classmethod
    def parse(cls, value: str) -> Severity:
        try:
            return cls(value.strip().lower())
        except ValueError as exc:
            valid = ", ".join(s.value for s in cls)
            raise ValueError(f"unknown severity {value!r} (expected one of: {valid})") from exc


_SEVERITY_RANK: dict[Severity, int] = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
}


class IssueCategory(str, Enum):
    """What kind of problem a finding describes."""

    BUG = "bug"
    SECURITY = "security"
    READABILITY = "readability"
    PERFORMANCE = "performance"
    STYLE = "style"
    TYPING = "typing"
    COMPLEXITY = "complexity"

    @classmethod
    def parse(cls, value: str) -> IssueCategory:
        try:
            return cls(value.strip().lower())
        except ValueError as exc:
            valid = ", ".join(c.value for c in cls)
            raise ValueError(f"unknown category {value!r} (expected one of: {valid})") from exc


@dataclass(frozen=True)
class CodeIssue:  # pylint: disable=too-many-instance-attributes
    """A single finding, normalised across every analyzer."""

    file: str
    category: IssueCategory
    severity: Severity
    message: str
    tool: str
    line: int | None = None
    column: int | None = None
    code: str | None = None
    suggestion: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["category"] = self.category.value
        data["severity"] = self.severity.value
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CodeIssue:
        payload = dict(data)
        payload["category"] = IssueCategory.parse(payload["category"])
        payload["severity"] = Severity.parse(payload["severity"])
        return cls(**payload)

    @property
    def location(self) -> str:
        if self.line is None:
            return self.file
        if self.column is None:
            return f"{self.file}:{self.line}"
        return f"{self.file}:{self.line}:{self.column}"

    @property
    def dedup_key(self) -> tuple[str, int | None, str]:
        """Identity used to merge findings that several tools reported.

        Prefer the shared concept when the rule is one we recognise across
        tools — ruff's ``B006`` and pylint's ``dangerous-default-value`` are the
        same defect described in different words, so message similarity alone
        would never match them.
        """
        concept = EQUIVALENT_RULES.get((self.tool, self.code or ""))
        return (self.file, self.line, concept or _normalise(self.message))

    @property
    def merge_rank(self) -> tuple[int, int, str]:
        """Ordering used to pick the best of several reports of one finding."""
        return (self.severity.rank, 0 if self.suggestion else 1, self.tool)

    @property
    def sort_key(self) -> tuple[str, int, int, int, str]:
        return (
            self.file,
            self.severity.rank,
            self.line if self.line is not None else 1 << 30,
            self.column if self.column is not None else 0,
            self.tool,
        )


#: Rules from different tools that describe the same defect. Without this, the
#: same problem is reported two or three times per line in different wording.
EQUIVALENT_RULES: dict[tuple[str, str], str] = {}


def _register(concept: str, *rules: tuple[str, str]) -> None:
    for rule in rules:
        EQUIVALENT_RULES[rule] = concept


_register(
    "mutable-default",
    ("patterns", "mutable-default-argument"),
    ("ruff", "B006"),
    ("pylint", "dangerous-default-value"),
)
_register(
    "range-len",
    ("patterns", "range-len"),
    ("pylint", "consider-using-enumerate"),
)
_register(
    "silenced-exception",
    ("patterns", "silenced-exception"),
    ("bandit", "B110"),
)
_register(
    "bare-except",
    ("patterns", "bare-except"),
    ("ruff", "E722"),
    ("pylint", "bare-except"),
)
_register(
    "explicit-dict-keys",
    ("patterns", "explicit-dict-keys"),
    ("ruff", "SIM118"),
    ("pylint", "consider-iterating-dictionary"),
)
_register(
    "type-equality",
    ("patterns", "type-equality"),
    ("ruff", "E721"),
    ("pylint", "unidiomatic-typecheck"),
)
_register(
    "redundant-comprehension",
    ("patterns", "redundant-list-comprehension"),
    ("ruff", "C401"),
    ("ruff", "C403"),
    ("ruff", "C404"),
    ("ruff", "C405"),
    ("ruff", "C409"),
    ("ruff", "C410"),
)


_PUNCTUATION = re.compile(r"[^a-z0-9 ]+")
_WHITESPACE = re.compile(r"\s+")


def _normalise(message: str) -> str:
    """Lowercase, strip punctuation and collapse whitespace for fuzzy matching."""
    lowered = _PUNCTUATION.sub(" ", message.lower())
    return _WHITESPACE.sub(" ", lowered).strip()


#: Claude API prices in US dollars per million tokens, by model. Cache writes
#: cost 1.25x input and cache reads 0.1x, per the published pricing.
MODEL_PRICES: dict[str, tuple[float, float]] = {
    "claude-opus-5": (5.00, 25.00),
    "claude-opus-4-8": (5.00, 25.00),
    "claude-sonnet-5": (3.00, 15.00),
    "claude-haiku-4-5": (1.00, 5.00),
}


@dataclass
class Usage:
    """Token counters for the AI pass, so a run can report what it cost."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    requests: int = 0

    def add(self, usage: Any) -> None:
        """Accumulate one API response's usage block."""
        self.requests += 1
        self.input_tokens += getattr(usage, "input_tokens", 0) or 0
        self.output_tokens += getattr(usage, "output_tokens", 0) or 0
        self.cache_read_tokens += getattr(usage, "cache_read_input_tokens", 0) or 0
        self.cache_write_tokens += getattr(usage, "cache_creation_input_tokens", 0) or 0

    def __bool__(self) -> bool:
        return self.requests > 0

    def estimated_cost(self, model: str) -> float | None:
        """Approximate USD cost, or None when the model's price is unknown."""
        price = MODEL_PRICES.get(model)
        if price is None:
            return None
        per_input, per_output = price
        return (
            self.input_tokens * per_input
            + self.cache_write_tokens * per_input * 1.25
            + self.cache_read_tokens * per_input * 0.10
            + self.output_tokens * per_output
        ) / 1_000_000

    def to_dict(self, model: str | None = None) -> dict[str, Any]:
        data = asdict(self)
        if model:
            cost = self.estimated_cost(model)
            data["estimated_cost_usd"] = None if cost is None else round(cost, 4)
        return data


@dataclass
class ReviewResult:  # pylint: disable=too-many-instance-attributes
    """Everything a review run produced."""

    issues: list[CodeIssue] = field(default_factory=list)
    files_reviewed: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    duration_seconds: float = 0.0
    usage: Usage = field(default_factory=Usage)
    cached_files: int = 0
    suppressed: int = 0
    model: str | None = None

    @property
    def total_issues(self) -> int:
        return len(self.issues)

    def counts_by_severity(self) -> dict[str, int]:
        counts = {sev.value: 0 for sev in Severity}
        for issue in self.issues:
            counts[issue.severity.value] += 1
        return counts

    def counts_by_category(self) -> dict[str, int]:
        counts = {cat.value: 0 for cat in IssueCategory}
        for issue in self.issues:
            counts[issue.category.value] += 1
        return counts

    def counts_by_tool(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for issue in self.issues:
            counts[issue.tool] = counts.get(issue.tool, 0) + 1
        return dict(sorted(counts.items()))

    def worst_severity(self) -> Severity | None:
        if not self.issues:
            return None
        return min(issue.severity for issue in self.issues)

    def exceeds(self, threshold: Severity) -> bool:
        """True when any finding is at or above ``threshold``."""
        return any(issue.severity.rank <= threshold.rank for issue in self.issues)

    def issues_for(self, file: str) -> list[CodeIssue]:
        return [issue for issue in self.issues if issue.file == file]

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "total_issues": self.total_issues,
            "files_reviewed": self.files_reviewed,
            "duration_seconds": round(self.duration_seconds, 3),
            "counts_by_severity": self.counts_by_severity(),
            "counts_by_category": self.counts_by_category(),
            "counts_by_tool": self.counts_by_tool(),
            "errors": self.errors,
            "issues": [issue.to_dict() for issue in self.issues],
        }
        if self.cached_files:
            data["cached_files"] = self.cached_files
        if self.suppressed:
            data["suppressed_by_baseline"] = self.suppressed
        if self.usage:
            data["usage"] = self.usage.to_dict(self.model or "")
        return data


def merge_issues(issues: Iterable[CodeIssue]) -> list[CodeIssue]:
    """Drop duplicates, keeping the highest-severity report of each finding.

    Several analyzers routinely flag the same line — ruff and pylint both
    complain about unused imports, for instance. Keeping every copy triples the
    noise without adding information.
    """
    best: dict[tuple[str, int | None, str], CodeIssue] = {}
    for issue in issues:
        existing = best.get(issue.dedup_key)
        if existing is None or issue.merge_rank < existing.merge_rank:
            best[issue.dedup_key] = issue
    return sorted(best.values(), key=lambda i: i.sort_key)
