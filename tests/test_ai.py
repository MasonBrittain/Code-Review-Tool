"""AI analyzer behaviour, exercised against a fake Anthropic client."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from codereview.analyzers.ai import (
    FINDINGS_SCHEMA,
    ClaudeAnalyzer,
    chunk_source,
    number_lines,
)
from codereview.analyzers.base import AnalyzerError
from codereview.config import Config
from codereview.models import CodeIssue, IssueCategory, Severity, Usage

PATH = Path("src/app.py")


class FakeUsage(SimpleNamespace):
    pass


class FakeMessage:
    def __init__(self, payload, *, stop_reason="end_turn", stop_details=None):
        text = payload if isinstance(payload, str) else json.dumps(payload)
        self.content = [SimpleNamespace(type="text", text=text)]
        self.stop_reason = stop_reason
        self.stop_details = stop_details
        self.usage = FakeUsage(
            input_tokens=100,
            output_tokens=50,
            cache_read_input_tokens=900,
            cache_creation_input_tokens=0,
        )


class FakeStream:
    def __init__(self, message):
        self._message = message

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self._message


class FakeMessages:
    def __init__(self, messages):
        self._messages = list(messages)
        self.calls: list[dict] = []

    def stream(self, **params):
        self.calls.append(params)
        message = self._messages.pop(0) if self._messages else FakeMessage({"findings": []})
        if isinstance(message, Exception):
            raise message
        return FakeStream(message)


class FakeClient:
    def __init__(self, messages):
        self.messages = FakeMessages(messages)
        self.beta = SimpleNamespace(messages=self.messages)


def analyzer_with(messages, **config_kwargs) -> ClaudeAnalyzer:
    analyzer = ClaudeAnalyzer(Config(**config_kwargs), api_key="test-key")
    analyzer._client = FakeClient(messages)  # noqa: SLF001
    return analyzer


class TestLineNumbering:
    def test_prefixes_each_line(self):
        assert number_lines("a\nb") == "1 | a\n2 | b"

    def test_pads_to_a_consistent_width(self):
        numbered = number_lines("\n".join(str(i) for i in range(12)))
        assert numbered.startswith(" 1 | 0")
        assert "12 | 11" in numbered

    def test_honours_a_starting_offset(self):
        assert number_lines("a\nb", start=10) == "10 | a\n11 | b"


class TestChunking:
    def test_small_file_is_one_chunk(self):
        chunks = chunk_source("a\nb\nc", max_lines=400)
        assert len(chunks) == 1
        assert chunks[0].start_line == 1

    def test_large_file_is_split(self):
        source = "\n".join(f"line{i}" for i in range(250))
        chunks = chunk_source(source, max_lines=100, overlap=10)
        assert len(chunks) > 1

    def test_chunks_overlap(self):
        source = "\n".join(f"line{i}" for i in range(250))
        chunks = chunk_source(source, max_lines=100, overlap=10)
        assert chunks[1].start_line < 101

    def test_every_line_is_covered(self):
        source = "\n".join(f"line{i}" for i in range(250))
        chunks = chunk_source(source, max_lines=100, overlap=10)
        assert chunks[-1].start_line + 100 >= 250

    def test_empty_source_produces_no_chunks(self):
        assert chunk_source("", max_lines=400) == []

    def test_chunk_maps_line_back_to_absolute(self):
        chunks = chunk_source("\n".join(str(i) for i in range(250)), max_lines=100, overlap=10)
        second = chunks[1]
        assert second.absolute(1) == second.start_line

    def test_file_level_line_zero_stays_zero(self):
        chunk = chunk_source("a\nb", max_lines=400)[0]
        assert chunk.absolute(0) == 0


class TestAnalyze:
    def test_converts_findings(self):
        analyzer = analyzer_with(
            [
                FakeMessage(
                    {
                        "findings": [
                            {
                                "line": 12,
                                "category": "security",
                                "severity": "critical",
                                "message": "Deserialises untrusted input",
                                "failure": "a crafted pickle runs arbitrary code",
                                "suggestion": "Use json",
                            }
                        ]
                    }
                )
            ]
        )
        issues = analyzer.analyze(PATH, "x = 1\n")
        assert len(issues) == 1
        assert issues[0].severity is Severity.CRITICAL
        assert issues[0].category is IssueCategory.SECURITY
        assert issues[0].line == 12
        assert issues[0].tool == "ai"

    def test_failure_scenario_is_appended_to_the_message(self):
        analyzer = analyzer_with(
            [
                FakeMessage(
                    {
                        "findings": [
                            {
                                "line": 1,
                                "category": "bug",
                                "severity": "high",
                                "message": "Division by zero",
                                "failure": "b == 0 raises ZeroDivisionError",
                                "suggestion": "Guard the divisor",
                            }
                        ]
                    }
                )
            ]
        )
        assert "b == 0 raises ZeroDivisionError" in analyzer.analyze(PATH, "x = 1\n")[0].message

    def test_empty_findings_list(self):
        analyzer = analyzer_with([FakeMessage({"findings": []})])
        assert analyzer.analyze(PATH, "x = 1\n") == []

    def test_malformed_finding_is_skipped_not_fatal(self):
        analyzer = analyzer_with(
            [
                FakeMessage(
                    {
                        "findings": [
                            {"line": 1, "category": "nonsense", "severity": "high",
                             "message": "m", "failure": "f", "suggestion": "s"},
                            {"line": 2, "category": "bug", "severity": "high",
                             "message": "real", "failure": "f", "suggestion": "s"},
                        ]
                    }
                )
            ]
        )
        issues = analyzer.analyze(PATH, "x = 1\n")
        assert len(issues) == 1
        assert issues[0].message.startswith("real")

    def test_line_zero_becomes_file_level(self):
        analyzer = analyzer_with(
            [
                FakeMessage(
                    {
                        "findings": [
                            {"line": 0, "category": "bug", "severity": "low",
                             "message": "m", "failure": "f", "suggestion": "s"}
                        ]
                    }
                )
            ]
        )
        assert analyzer.analyze(PATH, "x = 1\n")[0].line is None


class TestRequestShape:
    def test_uses_structured_output(self):
        analyzer = analyzer_with([FakeMessage({"findings": []})])
        analyzer.analyze(PATH, "x = 1\n")
        params = analyzer._client.messages.calls[0]  # noqa: SLF001
        assert params["output_config"]["format"]["schema"] == FINDINGS_SCHEMA

    def test_marks_the_system_prompt_cacheable(self):
        analyzer = analyzer_with([FakeMessage({"findings": []})])
        analyzer.analyze(PATH, "x = 1\n")
        system = analyzer._client.messages.calls[0]["system"]  # noqa: SLF001
        assert system[0]["cache_control"] == {"type": "ephemeral"}

    def test_passes_the_configured_model_and_effort(self):
        analyzer = analyzer_with(
            [FakeMessage({"findings": []})], ai_model="claude-sonnet-5", ai_effort="low"
        )
        analyzer.analyze(PATH, "x = 1\n")
        params = analyzer._client.messages.calls[0]  # noqa: SLF001
        assert params["model"] == "claude-sonnet-5"
        assert params["output_config"]["effort"] == "low"

    def test_sends_line_numbered_source(self):
        analyzer = analyzer_with([FakeMessage({"findings": []})])
        analyzer.analyze(PATH, "import os\nx = 1\n")
        prompt = analyzer._client.messages.calls[0]["messages"][0]["content"]  # noqa: SLF001
        assert "1 | import os" in prompt

    def test_opts_into_server_side_fallbacks(self):
        analyzer = analyzer_with([FakeMessage({"findings": []})])
        analyzer.analyze(PATH, "x = 1\n")
        assert analyzer._client.messages.calls[0]["fallbacks"] == "default"  # noqa: SLF001

    def test_one_request_per_chunk(self):
        source = "\n".join(f"x{i} = {i}" for i in range(250))
        analyzer = analyzer_with(
            [FakeMessage({"findings": []}) for _ in range(10)], ai_max_chunk_lines=100
        )
        analyzer.analyze(PATH, source)
        assert len(analyzer._client.messages.calls) > 1  # noqa: SLF001


class TestErrorHandling:
    def test_refusal_is_reported(self):
        analyzer = analyzer_with(
            [
                FakeMessage(
                    {"findings": []},
                    stop_reason="refusal",
                    stop_details=SimpleNamespace(category="cyber"),
                )
            ]
        )
        with pytest.raises(AnalyzerError, match="declined"):
            analyzer.analyze(PATH, "x = 1\n")

    def test_truncated_response_is_reported(self):
        analyzer = analyzer_with([FakeMessage({"findings": []}, stop_reason="max_tokens")])
        with pytest.raises(AnalyzerError, match="max_tokens"):
            analyzer.analyze(PATH, "x = 1\n")

    def test_malformed_json_is_reported(self):
        analyzer = analyzer_with([FakeMessage("not json at all")])
        with pytest.raises(AnalyzerError, match="malformed structured output"):
            analyzer.analyze(PATH, "x = 1\n")

    def test_unavailable_without_a_key(self, monkeypatch):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        assert ClaudeAnalyzer(Config()).available() is False

    def test_available_with_a_key(self):
        assert ClaudeAnalyzer(Config(), api_key="k").available() is True


class TestTriage:
    def _issues(self):
        return [
            CodeIssue(
                file=str(PATH),
                category=IssueCategory.BUG,
                severity=Severity.MEDIUM,
                message="broad except",
                tool="pylint",
                line=5,
            ),
            CodeIssue(
                file=str(PATH),
                category=IssueCategory.SECURITY,
                severity=Severity.HIGH,
                message="pickle is unsafe",
                tool="bandit",
                line=9,
            ),
        ]

    def test_drops_dismissed_findings(self):
        analyzer = analyzer_with(
            [
                FakeMessage(
                    {
                        "verdicts": [
                            {"id": 0, "real": False, "reason": "deliberate"},
                            {"id": 1, "real": True, "reason": "genuine"},
                        ]
                    }
                )
            ]
        )
        surviving = analyzer.triage(PATH, "x = 1\n", self._issues())
        assert [i.tool for i in surviving] == ["bandit"]

    def test_keeps_everything_when_nothing_is_dismissed(self):
        analyzer = analyzer_with(
            [
                FakeMessage(
                    {"verdicts": [{"id": 0, "real": True, "reason": "r"},
                                  {"id": 1, "real": True, "reason": "r"}]}
                )
            ]
        )
        assert len(analyzer.triage(PATH, "x = 1\n", self._issues())) == 2

    def test_never_triages_its_own_findings(self):
        own = CodeIssue(
            file=str(PATH),
            category=IssueCategory.BUG,
            severity=Severity.HIGH,
            message="from claude",
            tool="ai",
            line=1,
        )
        analyzer = analyzer_with([FakeMessage({"verdicts": []})])
        assert own in analyzer.triage(PATH, "x = 1\n", [own])

    def test_no_request_when_there_is_nothing_to_triage(self):
        analyzer = analyzer_with([])
        analyzer.triage(PATH, "x = 1\n", [])
        assert analyzer._client.messages.calls == []  # noqa: SLF001


class TestUsage:
    def test_accumulates_across_requests(self):
        analyzer = analyzer_with(
            [FakeMessage({"findings": []}), FakeMessage({"findings": []})],
            ai_max_chunk_lines=1,
        )
        analyzer.analyze(PATH, "a = 1\nb = 2\n")
        assert analyzer.usage.requests >= 2
        assert analyzer.usage.cache_read_tokens > 0

    def test_cost_estimate_for_a_known_model(self):
        usage = Usage(input_tokens=1_000_000, output_tokens=1_000_000, requests=1)
        assert usage.estimated_cost("claude-opus-5") == pytest.approx(30.0)

    def test_cache_reads_are_cheaper_than_fresh_input(self):
        fresh = Usage(input_tokens=1_000_000, requests=1).estimated_cost("claude-opus-5")
        cached = Usage(cache_read_tokens=1_000_000, requests=1).estimated_cost("claude-opus-5")
        assert cached < fresh

    def test_unknown_model_has_no_estimate(self):
        assert Usage(input_tokens=10, requests=1).estimated_cost("some-other-model") is None

    def test_empty_usage_is_falsey(self):
        assert not Usage()
