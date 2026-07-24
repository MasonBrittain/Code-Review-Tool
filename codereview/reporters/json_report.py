"""Machine-readable JSON output."""

from __future__ import annotations

import json
import sys
from typing import TextIO

from ..models import ReviewResult


class JsonReporter:
    """Emit the full result as a single JSON document."""

    name = "json"

    def __init__(self, *, indent: int | None = 2) -> None:
        self.indent = indent

    def render(self, result: ReviewResult, stream: TextIO | None = None) -> None:
        out = stream or sys.stdout
        json.dump(result.to_dict(), out, indent=self.indent, sort_keys=False)
        out.write("\n")
