"""Analyzer registry.

Each analyzer is registered under the short name used by ``--enable`` and by
``[tool.codereview] analyzers``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from ..config import Config
from .ai import ClaudeAnalyzer
from .bandit import BanditAnalyzer
from .base import Analyzer, AnalyzerError, MissingTool, SubprocessAnalyzer
from .mypy import MypyAnalyzer
from .patterns import PatternAnalyzer
from .pylint import PylintAnalyzer
from .radon import RadonAnalyzer
from .ruff import RuffAnalyzer

REGISTRY: dict[str, Callable[[Config], Analyzer]] = {
    "ruff": RuffAnalyzer,
    "pylint": PylintAnalyzer,
    "bandit": BanditAnalyzer,
    "mypy": MypyAnalyzer,
    "radon": RadonAnalyzer,
    "patterns": PatternAnalyzer,
    "ai": ClaudeAnalyzer,
}


def build(names: Iterable[str], config: Config) -> list[Analyzer]:
    """Instantiate the named analyzers, preserving their order."""
    unknown = [name for name in names if name not in REGISTRY]
    if unknown:
        raise KeyError(
            f"unknown analyzer(s): {', '.join(unknown)}; "
            f"available: {', '.join(sorted(REGISTRY))}"
        )
    return [REGISTRY[name](config) for name in names]


__all__ = [
    "REGISTRY",
    "Analyzer",
    "AnalyzerError",
    "BanditAnalyzer",
    "ClaudeAnalyzer",
    "MissingTool",
    "MypyAnalyzer",
    "PatternAnalyzer",
    "PylintAnalyzer",
    "RadonAnalyzer",
    "RuffAnalyzer",
    "SubprocessAnalyzer",
    "build",
]
