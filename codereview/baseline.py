"""Baselines — grandfather existing findings so a team can adopt incrementally.

Pointing this tool at an established codebase produces hundreds of findings at
once, which is the fastest way to have it switched off. A baseline records what
was already there so CI only fails on findings the current change introduced.

Entries deliberately exclude the line number: adding an import at the top of a
file shifts every line below it, and a baseline that breaks on that is worse
than none at all.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from .models import CodeIssue

log = logging.getLogger(__name__)

BASELINE_VERSION = 1


class BaselineError(RuntimeError):
    """Raised when a baseline file exists but cannot be used."""


def fingerprint(issue: CodeIssue, root: Path | None = None) -> str:
    """Stable identity for a finding, independent of its line number."""
    try:
        relative = Path(issue.file).resolve().relative_to(root or Path.cwd()).as_posix()
    except (ValueError, OSError):
        relative = Path(issue.file).name

    digest = hashlib.sha256()
    for part in (relative, issue.tool, issue.code or "", issue.message):
        digest.update(part.encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()[:16]


@dataclass
class Baseline:
    """A set of finding fingerprints that should not fail the build."""

    entries: set[str] = field(default_factory=set)
    path: Path | None = None
    root: Path | None = None

    @classmethod
    def load(cls, path: Path, *, root: Path | None = None) -> Baseline:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise BaselineError(
                f"{path} does not exist; create it with --write-baseline"
            ) from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise BaselineError(f"could not read {path}: {exc}") from exc

        if not isinstance(payload, dict) or "fingerprints" not in payload:
            raise BaselineError(f"{path} is not a codereview baseline")

        return cls(
            entries=set(payload["fingerprints"]),
            path=path,
            root=root,
        )

    @classmethod
    def from_issues(
        cls,
        issues: Iterable[CodeIssue],
        *,
        path: Path | None = None,
        root: Path | None = None,
    ) -> Baseline:
        return cls(
            entries={fingerprint(issue, root) for issue in issues},
            path=path,
            root=root,
        )

    def save(self, path: Path | None = None) -> Path:
        destination = path or self.path
        if destination is None:
            raise BaselineError("no baseline path given")

        payload = {
            "version": BASELINE_VERSION,
            "fingerprints": sorted(self.entries),
        }
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return destination

    def contains(self, issue: CodeIssue) -> bool:
        return fingerprint(issue, self.root) in self.entries

    def filter(self, issues: list[CodeIssue]) -> tuple[list[CodeIssue], int]:
        """Split ``issues`` into new findings and a count of suppressed ones."""
        remaining = [issue for issue in issues if not self.contains(issue)]
        return remaining, len(issues) - len(remaining)

    def __len__(self) -> int:
        return len(self.entries)
