"""Configuration loading for the code reviewer.

Settings are read from ``[tool.codereview]`` in ``pyproject.toml`` or from a
standalone ``.codereview.toml``, then overridden by command line flags.
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any

import tomllib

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


@dataclass
class Config:  # pylint: disable=too-many-instance-attributes
    """Resolved settings for a single review run."""

    analyzers: tuple[str, ...] = DEFAULT_ANALYZERS
    exclude: tuple[str, ...] = DEFAULT_EXCLUDES
    include: tuple[str, ...] = ("**/*.py",)
    fail_on: Severity = Severity.HIGH
    min_severity: Severity = Severity.INFO
    jobs: int = 0  # 0 means "one worker per analyzer, capped by the runner"
    ai_model: str = "claude-opus-5"
    ai_max_tokens: int = 16000
    source: Path | None = None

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


def _config_from_table(table: dict[str, Any], *, source: Path) -> Config:
    unknown = set(table) - {f.name for f in fields(Config)}
    if unknown:
        raise ConfigError(f"{source}: unknown option(s) {', '.join(sorted(unknown))}")

    kwargs: dict[str, Any] = {"source": source}

    if "analyzers" in table:
        kwargs["analyzers"] = _validated_analyzers(table["analyzers"], source)
    for key in ("exclude", "include"):
        if key in table:
            kwargs[key] = tuple(_string_list(table[key], key, source))
    for key in ("fail_on", "min_severity"):
        if key in table:
            kwargs[key] = Severity.parse(str(table[key]))
    for key in ("jobs", "ai_max_tokens"):
        if key in table:
            kwargs[key] = int(table[key])
    if "ai_model" in table:
        kwargs["ai_model"] = str(table["ai_model"])

    return Config(**kwargs)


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
