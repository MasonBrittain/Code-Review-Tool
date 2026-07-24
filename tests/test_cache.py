from __future__ import annotations

import time

from codereview.cache import ResultCache
from codereview.config import Config
from codereview.models import CodeIssue, IssueCategory, Severity


def issue(message="problem", line=1) -> CodeIssue:
    return CodeIssue(
        file="a.py",
        category=IssueCategory.BUG,
        severity=Severity.HIGH,
        message=message,
        tool="ruff",
        line=line,
        code="F401",
        suggestion="remove it",
    )


class TestRoundTrip:
    def test_stores_and_returns_issues(self, tmp_path):
        cache = ResultCache.open(tmp_path)
        key = cache.key("x = 1", "ruff", "ruff")
        cache.set(key, [issue()])
        assert cache.get(key) == [issue()]

    def test_miss_on_unknown_key(self, tmp_path):
        cache = ResultCache.open(tmp_path)
        assert cache.get(cache.key("x = 1", "ruff", "ruff")) is None

    def test_counts_hits_and_misses(self, tmp_path):
        cache = ResultCache.open(tmp_path)
        key = cache.key("x = 1", "ruff", "ruff")
        cache.get(key)
        cache.set(key, [])
        cache.get(key)
        assert (cache.hits, cache.misses) == (1, 1)

    def test_empty_result_is_cached_not_treated_as_miss(self, tmp_path):
        cache = ResultCache.open(tmp_path)
        key = cache.key("x = 1", "ruff", "ruff")
        cache.set(key, [])
        assert cache.get(key) == []


class TestKeying:
    def test_content_change_invalidates(self, tmp_path):
        cache = ResultCache.open(tmp_path)
        assert cache.key("x = 1", "ruff", "ruff") != cache.key("x = 2", "ruff", "ruff")

    def test_analyzer_change_invalidates(self, tmp_path):
        cache = ResultCache.open(tmp_path)
        assert cache.key("x = 1", "ruff", "ruff") != cache.key("x = 1", "pylint", "pylint")

    def test_settings_change_invalidates(self, tmp_path):
        cache = ResultCache.open(tmp_path)
        low = Config(ai_effort="low").fingerprint("ai")
        high = Config(ai_effort="high").fingerprint("ai")
        assert cache.key("x = 1", "ai", low) != cache.key("x = 1", "ai", high)

    def test_non_ai_fingerprint_ignores_ai_settings(self):
        assert Config(ai_effort="low").fingerprint("ruff") == Config(
            ai_effort="max"
        ).fingerprint("ruff")

    def test_identical_input_gives_identical_key(self, tmp_path):
        cache = ResultCache.open(tmp_path)
        assert cache.key("x = 1", "ruff", "ruff") == cache.key("x = 1", "ruff", "ruff")


class TestDisabled:
    def test_disabled_cache_never_stores(self, tmp_path):
        cache = ResultCache.open(tmp_path, enabled=False)
        key = cache.key("x = 1", "ruff", "ruff")
        cache.set(key, [issue()])
        assert cache.get(key) is None

    def test_disabled_cache_creates_no_directory(self, tmp_path):
        ResultCache.open(tmp_path, enabled=False)
        assert not (tmp_path / ".codereview_cache").exists()


class TestMaintenance:
    def test_directory_is_self_ignoring(self, tmp_path):
        ResultCache.open(tmp_path)
        assert (tmp_path / ".codereview_cache" / ".gitignore").read_text() == "*\n"

    def test_prune_removes_old_entries(self, tmp_path):
        cache = ResultCache.open(tmp_path)
        key = cache.key("x = 1", "ruff", "ruff")
        cache.set(key, [issue()])

        stale = next(cache.directory.glob("*.json"))
        old = time.time() - 60
        import os

        os.utime(stale, (old, old))

        assert cache.prune(max_age=30) == 1
        assert cache.get(key) is None

    def test_prune_keeps_fresh_entries(self, tmp_path):
        cache = ResultCache.open(tmp_path)
        cache.set(cache.key("x = 1", "ruff", "ruff"), [issue()])
        assert cache.prune(max_age=3600) == 0

    def test_clear_removes_everything(self, tmp_path):
        cache = ResultCache.open(tmp_path)
        key = cache.key("x = 1", "ruff", "ruff")
        cache.set(key, [issue()])
        cache.clear()
        assert cache.get(key) is None


class TestCorruption:
    def test_unparseable_entry_is_a_miss(self, tmp_path):
        cache = ResultCache.open(tmp_path)
        key = cache.key("x = 1", "ruff", "ruff")
        cache.set(key, [issue()])
        next(cache.directory.glob("*.json")).write_text("{{{", encoding="utf-8")
        assert cache.get(key) is None

    def test_entry_with_wrong_schema_is_a_miss(self, tmp_path):
        cache = ResultCache.open(tmp_path)
        key = cache.key("x = 1", "ruff", "ruff")
        cache.set(key, [issue()])
        entry = next(cache.directory.glob("*.json"))
        entry.write_text('{"issues": [{"nope": 1}]}', encoding="utf-8")
        assert cache.get(key) is None
