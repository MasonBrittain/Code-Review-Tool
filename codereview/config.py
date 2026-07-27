"""Configuration loading for the code reviewer.

Settings are read from ``[tool.codereview]`` in ``pyproject.toml`` or from a
standalone ``.codereview.toml``, then overridden by command line flags.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any

try:  # tomllib joined the standard library in 3.11
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - exercised on 3.10 only
    import tomli as tomllib

from .models import Severity

CONFIG_FILENAMES = (".codereview.toml", "pyproject.toml")

DEFAULT_EXCLUDES = (
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "build",
    "dist",
    "node_modules",
    ".codereview_cache",
)

#: Analyzers that run unless the caller says otherwise. mypy is implemented but
#: opt-in — on an untyped codebase it produces far more noise than signal.
DEFAULT_ANALYZERS = ("ruff", "pylint", "bandit", "radon", "patterns")

ALL_ANALYZERS = ("ruff", "pylint", "bandit", "mypy", "radon", "patterns", "ai")

#: Effort levels accepted by the Claude API, cheapest first.
AI_EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")


@dataclass
class Config:  # pylint: disable=too-many-instance-attributes
    """Resolved settings for a single review run."""

    analyzers: tuple[str, ...] = DEFAULT_ANALYZERS
    exclude: tuple[str, ...] = DEFAULT_EXCLUDES
    include: tuple[str, ...] = ("**/*.py",)
    fail_on: Severity = Severity.HIGH
    min_severity: Severity = Severity.INFO
    jobs: int = 0  # 0 means "one worker per analyzer, capped by the runner"
    cache: bool = True
    baseline: str | None = None
    ai_model: str = "claude-opus-5"
    ai_max_tokens: int = 16000
    ai_effort: str = "high"
    ai_triage: bool = False
    #: Files longer than this are reviewed in overlapping slices.
    ai_max_chunk_lines: int = 400
    source: Path | None = None

    def fingerprint(self, analyzer: str) -> str:
        """Settings that could change ``analyzer``'s output, for cache keying."""
        if analyzer != "ai":
            return analyzer
        return "|".join(
            (
                analyzer,
                self.ai_model,
                str(self.ai_max_tokens),
                self.ai_effort,
                str(self.ai_max_chunk_lines),
            )
        )

    def with_overrides(self, **overrides: Any) -> Config:
        """Return a copy with ``None`` values in ``overrides`` ignored."""
        applied = {key: value for key, value in overrides.items() if value is not None}
        return replace(self, **applied)

    def enabled(self, name: str) -> bool:
        return name in self.analyzers


class ConfigError(ValueError):
    """Raised when a config file exists but cannot be used."""


def find_config(start: Path) -> Path | None:
    """Walk upward from ``start`` looking for a file with our settings in it."""
    current = start.resolve()
    if current.is_file():
        current = current.parent

    for directory in (current, *current.parents):
        for name in CONFIG_FILENAMES:
            candidate = directory / name
            if candidate.is_file() and _read_table(candidate) is not None:
                return candidate
    return None


def load_config(path: Path | None = None, *, start: Path | None = None) -> Config:
    """Load configuration, falling back to defaults when nothing is found."""
    if path is None:
        path = find_config(start or Path.cwd())
    if path is None:
        return Config()

    table = _read_table(path)
    if table is None:
        raise ConfigError(f"{path} has no [tool.codereview] section")

    return _config_from_table(table, source=path)


def _read_table(path: Path) -> dict[str, Any] | None:
    """Return the codereview table from ``path``, or None if it has none."""
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"could not read {path}: {exc}") from exc

    if path.name == "pyproject.toml":
        table = data.get("tool", {}).get("codereview")
    else:
        table = data.get("tool", {}).get("codereview", data)

    return table if isinstance(table, dict) else None


#: How each option is turned from raw TOML into a Config value. Keeping this a
#: table rather than a chain of `if key in table` branches means adding an
#: option is one line here and one field on Config.
_COERCIONS: dict[str, Callable[[Any, str, Path], Any]] = {
    "analyzers": lambda v, k, s: _validated_analyzers(v, s),
    "exclude": lambda v, k, s: tuple(_string_list(v, k, s)),
    "include": lambda v, k, s: tuple(_string_list(v, k, s)),
    "fail_on": lambda v, k, s: Severity.parse(str(v)),
    "min_severity": lambda v, k, s: Severity.parse(str(v)),
    "jobs": lambda v, k, s: int(v),
    "ai_max_tokens": lambda v, k, s: int(v),
    "ai_max_chunk_lines": lambda v, k, s: int(v),
    "cache": lambda v, k, s: bool(v),
    "ai_triage": lambda v, k, s: bool(v),
    "ai_model": lambda v, k, s: str(v),
    "baseline": lambda v, k, s: str(v),
    "ai_effort": lambda v, k, s: _validated_effort(str(v), s),
}


def _config_from_table(table: dict[str, Any], *, source: Path) -> Config:
    unknown = set(table) - {f.name for f in fields(Config)}
    if unknown:
        raise ConfigError(f"{source}: unknown option(s) {', '.join(sorted(unknown))}")

    kwargs: dict[str, Any] = {"source": source}
    for key, value in table.items():
        coerce = _COERCIONS.get(key)
        if coerce is None:
            continue
        try:
            kwargs[key] = coerce(value, key, source)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{source}: invalid value for '{key}': {exc}") from exc

    return Config(**kwargs)


def _validated_effort(value: str, source: Path) -> str:
    if value not in AI_EFFORT_LEVELS:
        raise ConfigError(
            f"{source}: ai_effort must be one of {', '.join(AI_EFFORT_LEVELS)}"
        )
    return value


def _string_list(value: Any, key: str, source: Path) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return list(value)
    raise ConfigError(f"{source}: '{key}' must be a string or list of strings")


def _validated_analyzers(value: Any, source: Path) -> tuple[str, ...]:
    names = _string_list(value, "analyzers", source)
    unknown = [name for name in names if name not in ALL_ANALYZERS]
    if unknown:
        raise ConfigError(
            f"{source}: unknown analyzer(s) {', '.join(unknown)}; "
            f"available: {', '.join(ALL_ANALYZERS)}"
        )
    return tuple(names)
