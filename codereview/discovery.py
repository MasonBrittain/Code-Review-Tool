"""Turning command line paths into the set of files (and lines) to review."""

from __future__ import annotations

import re
import subprocess  # nosec B404 - used only to shell out to git
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path

from .config import Config


@dataclass
class Target:
    """One file to review, plus the lines we care about."""

    path: Path
    #: Lines changed relative to a git ref. ``None`` means "review everything".
    changed_lines: set[int] | None = None

    def covers(self, line: int | None) -> bool:
        if self.changed_lines is None:
            return True
        if line is None:
            # File-level findings stay attached to a file with any change in it.
            return True
        return line in self.changed_lines

    def read(self) -> str:
        return self.path.read_text(encoding="utf-8", errors="replace")


@dataclass
class Discovery:
    """The result of resolving user-supplied paths."""

    targets: list[Target] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def __iter__(self) -> Iterator[Target]:
        return iter(self.targets)

    def __len__(self) -> int:
        return len(self.targets)


class DiscoveryError(RuntimeError):
    """Raised when the requested paths cannot be resolved."""


def discover(
    paths: Sequence[str | Path],
    config: Config,
    *,
    diff_ref: str | None = None,
    root: Path | None = None,
) -> Discovery:
    """Resolve ``paths`` into reviewable files.

    When ``diff_ref`` is set, the result is narrowed to files changed against
    that git ref, and each target carries the specific lines that changed.
    """
    root = (root or Path.cwd()).resolve()

    if diff_ref is not None:
        return _discover_diff(paths, config, diff_ref, root)

    targets = [Target(path=path) for path in _expand(paths or [root], config, root)]
    return Discovery(targets=targets)


def _discover_diff(
    paths: Sequence[str | Path],
    config: Config,
    diff_ref: str,
    root: Path,
) -> Discovery:
    changed = changed_lines_since(diff_ref, root=root)
    candidates = {path: lines for path, lines in changed.items() if path.is_file()}

    if paths:
        requested = set(_expand(paths, config, root))
        candidates = {p: lines for p, lines in candidates.items() if p in requested}

    return Discovery(
        targets=[
            Target(path=path, changed_lines=candidates[path]) for path in sorted(candidates)
        ]
    )


def _expand(paths: Sequence[str | Path], config: Config, root: Path) -> list[Path]:
    collected: list[Path] = []
    seen: set[Path] = set()

    for raw in paths:
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = root / candidate
        candidate = candidate.resolve()

        if candidate.is_file():
            found: Iterable[Path] = [candidate]
        elif candidate.is_dir():
            found = _walk(candidate, config)
        else:
            raise DiscoveryError(f"no such file or directory: {raw}")

        for path in found:
            if path not in seen:
                seen.add(path)
                collected.append(path)

    return sorted(collected)


def _walk(directory: Path, config: Config) -> Iterator[Path]:
    for pattern in config.include:
        for path in directory.glob(pattern):
            if path.is_file() and not is_excluded(path, config.exclude, directory):
                yield path


def is_excluded(path: Path, patterns: Sequence[str], root: Path) -> bool:
    """True when any path component or the relative path matches an exclusion."""
    try:
        relative = path.relative_to(root)
    except ValueError:
        relative = path

    parts = relative.parts
    text = relative.as_posix()

    for pattern in patterns:
        if any(fnmatch(part, pattern) for part in parts):
            return True
        if fnmatch(text, pattern):
            return True
    return False


_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def changed_lines_since(ref: str, *, root: Path) -> dict[Path, set[int]]:
    """Map each changed Python file to the line numbers touched since ``ref``."""
    diff = _git(["diff", "--unified=0", "--no-color", f"{ref}...HEAD"], root=root)
    if not diff.strip():
        # No merge base (e.g. a shallow clone) or nothing committed yet — fall
        # back to a plain two-dot diff, which also picks up the worktree.
        diff = _git(["diff", "--unified=0", "--no-color", ref], root=root)

    changed: dict[Path, set[int]] = {}
    current: Path | None = None

    for line in diff.splitlines():
        if line.startswith("+++ "):
            name = line[4:].strip()
            if name == "/dev/null":
                current = None
            else:
                current = (root / name.removeprefix("b/")).resolve()
                if current.suffix != ".py":
                    current = None
                else:
                    changed.setdefault(current, set())
            continue

        if current is None:
            continue

        match = _HUNK.match(line)
        if match:
            start = int(match.group(1))
            count = int(match.group(2) or 1)
            changed[current].update(range(start, start + count))

    return {path: lines for path, lines in changed.items() if lines}


def _git(args: list[str], *, root: Path) -> str:
    try:
        # `git` is resolved from PATH by design so the caller's installation is
        # used; every argument is built here, never interpolated from input.
        completed = subprocess.run(  # nosec B603 B607
            ["git", *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise DiscoveryError("git is not installed or not on PATH") from exc

    if completed.returncode != 0 and not completed.stdout:
        raise DiscoveryError(
            f"git {' '.join(args)} failed: {completed.stderr.strip() or 'unknown error'}"
        )
    return completed.stdout
