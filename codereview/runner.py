"""Orchestration: run every enabled analyzer over every target, concurrently."""

from __future__ import annotations

import logging
import os
import tempfile
import time
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .analyzers import Analyzer, AnalyzerError, MissingTool, build
from .config import Config
from .discovery import Discovery, Target
from .models import CodeIssue, ReviewResult, Severity, merge_issues

log = logging.getLogger(__name__)

#: Analyzers shell out or make network calls, so they are IO-bound; more
#: workers than cores still helps, but not without bound.
MAX_WORKERS = 16


class CodeReviewer:
    """Runs a set of analyzers across a set of files."""

    def __init__(
        self,
        config: Config | None = None,
        analyzers: Sequence[Analyzer] | None = None,
    ) -> None:
        self.config = config or Config()
        self.analyzers = list(analyzers) if analyzers is not None else build(
            self.config.analyzers, self.config
        )

    def review(self, targets: Discovery | Iterable[Target]) -> ReviewResult:
        started = time.perf_counter()
        target_list = list(targets)
        result = ReviewResult()

        usable = self._usable_analyzers(result)
        if not usable or not target_list:
            result.files_reviewed = [str(t.path) for t in target_list]
            result.duration_seconds = time.perf_counter() - started
            return result

        collected: list[CodeIssue] = []
        workers = self._worker_count(len(target_list) * len(usable))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {}
            for target in target_list:
                try:
                    source = target.read()
                except OSError as exc:
                    result.errors.append(f"could not read {target.path}: {exc}")
                    continue

                for analyzer in usable:
                    future = pool.submit(self._run_one, analyzer, target, source)
                    futures[future] = (analyzer, target)

            for future in as_completed(futures):
                analyzer, target = futures[future]
                try:
                    collected.extend(future.result())
                except AnalyzerError as exc:
                    result.errors.append(f"{analyzer.name} on {target.path}: {exc}")
                # One analyzer crashing must not lose the findings from the
                # others, so the catch here is deliberately broad.
                except Exception as exc:  # pylint: disable=broad-exception-caught
                    log.exception("%s crashed on %s", analyzer.name, target.path)
                    result.errors.append(f"{analyzer.name} on {target.path}: {exc}")

        result.issues = self._filter(merge_issues(collected))
        result.files_reviewed = sorted(str(t.path) for t in target_list)
        result.duration_seconds = time.perf_counter() - started
        return result

    def review_source(self, source: str, *, path: str | Path = "<string>") -> ReviewResult:
        """Review an in-memory snippet by writing it to a temporary file."""
        suffix = Path(path).suffix or ".py"
        with tempfile.NamedTemporaryFile(
            "w", suffix=suffix, delete=False, encoding="utf-8"
        ) as handle:
            handle.write(source)
            temp_path = Path(handle.name)

        try:
            return self.review([Target(path=temp_path)])
        finally:
            temp_path.unlink(missing_ok=True)

    # -- internals ---------------------------------------------------------

    def _run_one(self, analyzer: Analyzer, target: Target, source: str) -> list[CodeIssue]:
        issues = analyzer.analyze(target.path, source)
        return [issue for issue in issues if target.covers(issue.line)]

    def _usable_analyzers(self, result: ReviewResult) -> list[Analyzer]:
        usable: list[Analyzer] = []
        for analyzer in self.analyzers:
            try:
                if analyzer.available():
                    usable.append(analyzer)
                else:
                    result.errors.append(f"{analyzer.name}: unavailable, skipped")
            except MissingTool as exc:
                result.errors.append(str(exc))
        return usable

    def _worker_count(self, task_count: int) -> int:
        if self.config.jobs > 0:
            return max(1, self.config.jobs)
        cpus = os.cpu_count() or 4
        return max(1, min(MAX_WORKERS, task_count, cpus * 2))

    def _filter(self, issues: list[CodeIssue]) -> list[CodeIssue]:
        threshold = self.config.min_severity
        if threshold is Severity.INFO:
            return issues
        return [issue for issue in issues if issue.severity.rank <= threshold.rank]
