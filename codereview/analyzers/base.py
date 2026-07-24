"""Analyzer protocol plus the subprocess plumbing every CLI wrapper shares."""

from __future__ import annotations

import json
import logging
import shutil
import subprocess  # nosec B404 - running linters is the point of this module
import sys
from abc import ABC, abstractmethod
from collections.abc import Sequence
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from ..config import Config
from ..models import CodeIssue

log = logging.getLogger(__name__)

#: Analyzers get their own timeout so one wedged subprocess cannot hang a run.
DEFAULT_TIMEOUT = 120


class AnalyzerError(RuntimeError):
    """Raised when an analyzer cannot run at all."""


class MissingTool(AnalyzerError):
    """Raised when the underlying CLI is not installed."""

    def __init__(self, tool: str, package: str) -> None:
        super().__init__(f"{tool} is not installed. Install it with: pip install {package}")
        self.tool = tool
        self.package = package


class Analyzer(ABC):
    """Base class for everything that can produce findings."""

    #: Short name used in config, CLI flags and the ``tool`` field on issues.
    name: str = "analyzer"

    def __init__(self, config: Config | None = None) -> None:
        self.config = config or Config()

    @abstractmethod
    def analyze(self, path: Path, source: str) -> list[CodeIssue]:
        """Return findings for a single file."""

    def available(self) -> bool:
        """Whether this analyzer can run in the current environment."""
        return True

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<{type(self).__name__} name={self.name!r}>"


class SubprocessAnalyzer(Analyzer):
    """Shared behaviour for analyzers that shell out to a CLI and parse JSON.

    Every one of these needs the same four things: locate the executable, build
    an argument list, run it without letting a non-zero exit code (which these
    tools use to mean "found problems") look like a failure, and parse JSON out
    of stdout. Subclasses supply only the parts that actually differ.
    """

    #: Executable to invoke. Defaults to :attr:`name`.
    executable: str = ""
    #: pip package that provides the executable, used in the "not installed" hint.
    package: str = ""
    timeout: int = DEFAULT_TIMEOUT

    @abstractmethod
    def build_command(self, path: Path) -> list[str]:
        """Arguments to pass after the executable."""

    @abstractmethod
    def parse(self, payload: Any, path: Path) -> list[CodeIssue]:
        """Convert the tool's parsed JSON output into issues."""

    def analyze(self, path: Path, source: str) -> list[CodeIssue]:
        del source  # These tools read the file themselves.
        stdout = self.run(self.build_command(path))
        if not stdout.strip():
            return []
        try:
            payload = json.loads(stdout)
        except json.JSONDecodeError as exc:
            raise AnalyzerError(
                f"{self.name} produced output that is not valid JSON: {exc}"
            ) from exc
        return self.parse(payload, path)

    @property
    def command_name(self) -> str:
        return self.executable or self.name

    def resolve(self) -> list[str]:
        """Return the argv prefix used to launch the tool.

        Prefer ``python -m <tool>`` so the analyzer follows whichever interpreter
        is running us. That matters in virtualenvs where the bare executable may
        be missing from PATH even though the package is installed.
        """
        module = self.module_name()
        if module and _module_available(module):
            return [sys.executable, "-m", module]

        # Look beside the running interpreter first. Console scripts installed
        # into a virtualenv live there even when its bin/Scripts directory is
        # absent from PATH, which is the usual case for an activated-by-shim run.
        scripts_dir = str(Path(sys.executable).parent)
        located = shutil.which(self.command_name, path=scripts_dir) or shutil.which(
            self.command_name
        )
        if located:
            return [located]

        raise MissingTool(self.command_name, self.package or self.command_name)

    def module_name(self) -> str | None:
        """Importable module that exposes a ``__main__``, if there is one."""
        return self.command_name

    def available(self) -> bool:
        try:
            self.resolve()
        except MissingTool:
            return False
        return True

    def run(self, args: Sequence[str]) -> str:
        command = [*self.resolve(), *args]
        log.debug("running %s", " ".join(command))
        try:
            # The argv is built from a resolved absolute executable path and our
            # own flags, never from user-supplied strings, and shell=False.
            completed = subprocess.run(  # nosec B603
                command,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise AnalyzerError(f"{self.name} timed out after {self.timeout}s") from exc

        # These linters exit non-zero to signal "issues found", so the exit code
        # only matters when there is nothing on stdout to parse.
        if completed.returncode != 0 and not completed.stdout.strip():
            detail = completed.stderr.strip().splitlines()
            hint = detail[-1] if detail else f"exit code {completed.returncode}"
            raise AnalyzerError(f"{self.name} failed: {hint}")

        return completed.stdout


def _module_available(module: str) -> bool:
    try:
        return find_spec(module) is not None
    except (ImportError, ValueError):
        return False
