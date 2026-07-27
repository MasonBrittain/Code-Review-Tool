"""On-disk result cache keyed by file content.

Re-running the reviewer over an unchanged file re-pays for it — in wall clock
for the static analyzers, and in API tokens for the AI pass. The cache key
covers the file's bytes plus everything about the run that could change the
answer, so a stale entry cannot survive a config change.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from . import __version__
from .models import CodeIssue

log = logging.getLogger(__name__)

CACHE_DIRNAME = ".codereview_cache"
#: Entries older than this are pruned. Long enough to span a work week.
MAX_AGE_SECONDS = 7 * 24 * 60 * 60


@dataclass
class ResultCache:
    """Maps (file content, analyzer, settings) to that analyzer's findings."""

    directory: Path
    enabled: bool = True
    hits: int = 0
    misses: int = 0

    @classmethod
    def open(cls, root: Path | None = None, *, enabled: bool = True) -> ResultCache:
        directory = (root or Path.cwd()) / CACHE_DIRNAME
        cache = cls(directory=directory, enabled=enabled)
        if enabled:
            cache._prepare()
        return cache

    def _prepare(self) -> None:
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            gitignore = self.directory / ".gitignore"
            if not gitignore.exists():
                gitignore.write_text("*\n", encoding="utf-8")
        except OSError as exc:
            # A read-only checkout is a reason to skip caching, not to fail.
            log.debug("cache unavailable at %s: %s", self.directory, exc)
            self.enabled = False

    def key(self, source: str, analyzer: str, fingerprint: str) -> str:
        digest = hashlib.sha256()
        for part in (__version__, analyzer, fingerprint, source):
            digest.update(part.encode("utf-8"))
            digest.update(b"\0")
        return digest.hexdigest()

    def get(self, key: str) -> list[CodeIssue] | None:
        if not self.enabled:
            return None

        path = self._path(key)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.misses += 1
            return None

        try:
            issues = [CodeIssue.from_dict(entry) for entry in payload["issues"]]
        except (KeyError, TypeError, ValueError) as exc:
            # Written by a version whose schema differed; treat as a miss.
            log.debug("discarding unreadable cache entry %s: %s", key[:12], exc)
            self.misses += 1
            return None

        self.hits += 1
        return issues

    def set(self, key: str, issues: list[CodeIssue]) -> None:
        if not self.enabled:
            return

        payload = {
            "version": __version__,
            "written_at": time.time(),
            "issues": [issue.to_dict() for issue in issues],
        }
        self._write_atomic(self._path(key), json.dumps(payload))

    def prune(self, max_age: float = MAX_AGE_SECONDS) -> int:
        """Delete entries older than ``max_age`` seconds. Returns the count."""
        if not self.enabled:
            return 0

        cutoff = time.time() - max_age
        removed = 0
        for path in self.directory.glob("*.json"):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
        return removed

    def clear(self) -> None:
        if not self.directory.is_dir():
            return
        for path in self.directory.glob("*.json"):
            try:
                path.unlink()
            except OSError:
                continue

    def _path(self, key: str) -> Path:
        # Shard by prefix so no single directory accumulates thousands of files.
        return self.directory / f"{key[:2]}{key[2:]}.json"

    @staticmethod
    def _write_atomic(path: Path, text: str) -> None:
        """Write via a temp file so a killed run cannot leave a partial entry."""
        temp: Path | None = None
        try:
            descriptor, name = tempfile.mkstemp(
                dir=path.parent, prefix=".tmp-", suffix=".json"
            )
            temp = Path(name)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(text)
            os.replace(temp, path)
        except OSError as exc:
            log.debug("could not write cache entry: %s", exc)
            if temp is not None:
                temp.unlink(missing_ok=True)
