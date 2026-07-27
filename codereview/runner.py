"""Orchestration: run every enabled analyzer over every target, concurrently."""

from __future__ import annotations

import logging
import os
import tempfile
import time
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .analyzers import Analyzer, AnalyzerError, ClaudeAnalyzer, MissingTool, build
from .baseline import Baseline
from .cache import ResultCache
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
        *,
        cache: ResultCache | None = None,
        baseline: Baseline | None = None,
    ) -> None:
        self.config = config or Config()
        self.analyzers = (
            list(analyzers)
            if analyzers is not None
            else build(self.config.analyzers, self.config)
        )
        self.cache = cache if cache is not None else ResultCache.open(
            enabled=self.config.cache
        )
        self.baseline = baseline

    def review(self, targets: Discovery | Iterable[Target]) -> ReviewResult:
        started = time.perf_counter()
        target_list = list(targets)
        result = ReviewResult(model=self.config.ai_model)

        usable = self._usable_analyzers(result)
        if not usable or not target_list:
            result.files_reviewed = sorted(str(t.path) for t in target_list)
            result.duration_seconds = time.perf_counter() - started
            return result

        collected = self._run_all(usable, target_list, result)
        issues = self._filter(merge_issues(collected))
        issues = self._triage(issues, target_list, result)

        if self.baseline is not None:
            issues, result.suppressed = self.baseline.filter(issues)

        result.issues = issues
        result.files_reviewed = sorted(str(t.path) for t in target_list)
        result.cached_files = self.cache.hits
        result.usage = self._collected_usage()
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

    def _run_all(
        self,
        usable: Sequence[Analyzer],
        targets: Sequence[Target],
        result: ReviewResult,
    ) -> list[CodeIssue]:
        collected: list[CodeIssue] = []
        sources = self._read_sources(targets, result)
        if not sources:
            return collected

        workers = self._worker_count(len(sources) * len(usable))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(self._run_one, analyzer, target, source): (analyzer, target)
                for target, source in sources
                for analyzer in usable
            }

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

        return collected

    def _read_sources(
        self, targets: Sequence[Target], result: ReviewResult
    ) -> list[tuple[Target, str]]:
        sources: list[tuple[Target, str]] = []
        for target in targets:
            try:
                sources.append((target, target.read()))
            except OSError as exc:
                result.errors.append(f"could not read {target.path}: {exc}")
        return sources

    def _run_one(self, analyzer: Analyzer, target: Target, source: str) -> list[CodeIssue]:
        key = self.cache.key(source, analyzer.name, self.config.fingerprint(analyzer.name))
        issues = self.cache.get(key)

        if issues is None:
            issues = analyzer.analyze(target.path, source)
            self.cache.set(key, issues)
        else:
            # A cached entry was written against a copy of the file that may
            # have lived at a different path (a temp file, or a moved module).
            issues = [_repoint(issue, target.path) for issue in issues]

        return [issue for issue in issues if target.covers(issue.line)]

    def _triage(
        self,
        issues: list[CodeIssue],
        targets: Sequence[Target],
        result: ReviewResult,
    ) -> list[CodeIssue]:
        """Ask the AI analyzer to dismiss static-analysis false positives."""
        triager = self._triager()
        if triager is None or not issues:
            return issues

        by_file: dict[str, list[CodeIssue]] = {}
        for issue in issues:
            by_file.setdefault(issue.file, []).append(issue)

        surviving: list[CodeIssue] = []
        for target in targets:
            file_issues = by_file.pop(str(target.path), [])
            if not file_issues:
                continue
            try:
                surviving.extend(triager.triage(target.path, target.read(), file_issues))
            except (AnalyzerError, OSError) as exc:
                result.errors.append(f"triage on {target.path}: {exc}")
                surviving.extend(file_issues)

        for leftover in by_file.values():
            surviving.extend(leftover)

        return sorted(surviving, key=lambda i: i.sort_key)

    def _triager(self) -> ClaudeAnalyzer | None:
        if not self.config.ai_triage:
            return None
        for analyzer in self.analyzers:
            if isinstance(analyzer, ClaudeAnalyzer) and analyzer.available():
                return analyzer
        return None

    def _collected_usage(self):
        for analyzer in self.analyzers:
            if isinstance(analyzer, ClaudeAnalyzer):
                return analyzer.usage
        return ReviewResult().usage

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


def _repoint(issue: CodeIssue, path: Path) -> CodeIssue:
    if issue.file == str(path):
        return issue
    return CodeIssue(
        file=str(path),
        category=issue.category,
        severity=issue.severity,
        message=issue.message,
        tool=issue.tool,
        line=issue.line,
        column=issue.column,
        code=issue.code,
        suggestion=issue.suggestion,
    )
