"""Backwards-compatible shim for the pre-package layout.

Everything now lives in the ``codereview`` package. This module re-exports the
old names so existing imports keep working:

    from CodeReview import CodeReviewer, Severity   # still fine

New code should import from the package instead::

    from codereview import CodeReviewer, Severity

Run ``codereview --help`` for the command line interface.
"""

from __future__ import annotations

import warnings

from codereview import (
    CodeIssue,
    CodeReviewer,
    Config,
    IssueCategory,
    ReviewResult,
    Severity,
    discover,
    load_config,
)
from codereview.analyzers import (
    Analyzer,
    BanditAnalyzer,
    ClaudeAnalyzer,
    PatternAnalyzer,
    PylintAnalyzer,
)
from codereview.analyzers import Analyzer as StaticAnalyzer
from codereview.analyzers import PatternAnalyzer as PerformanceAnalyzer
from codereview.cli import main

warnings.warn(
    "Importing from CodeReview is deprecated; import from the 'codereview' "
    "package instead. This shim will be removed in a future release.",
    DeprecationWarning,
    stacklevel=2,
)

__all__ = [
    "Analyzer",
    "BanditAnalyzer",
    "ClaudeAnalyzer",
    "CodeIssue",
    "CodeReviewer",
    "Config",
    "IssueCategory",
    "PatternAnalyzer",
    "PerformanceAnalyzer",
    "PylintAnalyzer",
    "ReviewResult",
    "Severity",
    "StaticAnalyzer",
    "discover",
    "load_config",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
