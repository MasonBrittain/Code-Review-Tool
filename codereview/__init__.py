"""codereview — static and AI-assisted review for Python code.

Typical use::

    from codereview import CodeReviewer, discover, load_config

    config = load_config()
    result = CodeReviewer(config).review(discover(["src"], config))
    print(result.total_issues)
"""

from __future__ import annotations

__version__ = "0.2.0"

from .config import Config, ConfigError, load_config
from .discovery import Discovery, DiscoveryError, Target, discover
from .models import CodeIssue, IssueCategory, ReviewResult, Severity
from .runner import CodeReviewer

__all__ = [
    "CodeIssue",
    "CodeReviewer",
    "Config",
    "ConfigError",
    "Discovery",
    "DiscoveryError",
    "IssueCategory",
    "ReviewResult",
    "Severity",
    "Target",
    "__version__",
    "discover",
    "load_config",
]
