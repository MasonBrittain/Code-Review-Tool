"""Output formats."""

from __future__ import annotations

from typing import Protocol, TextIO

from ..models import ReviewResult
from .github import GitHubReporter
from .json_report import JsonReporter
from .markdown import MarkdownReporter
from .sarif import SarifReporter
from .terminal import TerminalReporter, supports_colour


class Reporter(Protocol):
    """Anything that can turn a result into text."""

    name: str

    def render(self, result: ReviewResult, stream: TextIO | None = None) -> None: ...


REGISTRY = {
    "terminal": TerminalReporter,
    "json": JsonReporter,
    "markdown": MarkdownReporter,
    "sarif": SarifReporter,
    "github": GitHubReporter,
}


def build(name: str, **kwargs) -> Reporter:
    try:
        factory = REGISTRY[name]
    except KeyError:
        raise KeyError(
            f"unknown format {name!r}; available: {', '.join(sorted(REGISTRY))}"
        ) from None
    return factory(**kwargs)


__all__ = [
    "REGISTRY",
    "GitHubReporter",
    "JsonReporter",
    "MarkdownReporter",
    "Reporter",
    "SarifReporter",
    "TerminalReporter",
    "build",
    "supports_colour",
]
