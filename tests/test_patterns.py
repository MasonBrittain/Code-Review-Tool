"""The AST checks — including the false positives the old line-matcher had."""

from __future__ import annotations

from pathlib import Path

from codereview.analyzers.patterns import PatternAnalyzer
from codereview.models import IssueCategory, Severity


def codes(source: str, name: str = "sample.py") -> list[str]:
    issues = PatternAnalyzer().analyze(Path(name), source)
    return [issue.code for issue in issues]


class TestStringConcatInLoop:
    def test_flags_accumulation(self):
        assert "string-concat-in-loop" in codes(
            "out = ''\nfor item in items:\n    out += str(item)\n"
        )

    def test_flags_f_string(self):
        assert "string-concat-in-loop" in codes(
            "out = ''\nfor i in range(3):\n    out += f'{i}'\n"
        )

    def test_ignores_numeric_accumulation(self):
        assert "string-concat-in-loop" not in codes(
            "total = 0\nfor n in numbers:\n    total += n\n"
        )

    def test_ignores_comment_mentioning_the_pattern(self):
        # The predecessor matched raw lines and fired on this.
        assert codes("# for x in y: result += 'a'\nvalue = 1\n") == []

    def test_ignores_string_literal_containing_the_pattern(self):
        assert codes("doc = \"for item in items: out += 'x'\"\n") == []

    def test_ignores_concat_outside_a_loop(self):
        assert "string-concat-in-loop" not in codes("out = ''\nout += 'a'\n")


class TestMutableDefaults:
    def test_flags_list_default(self):
        assert "mutable-default-argument" in codes("def f(items=[]):\n    return items\n")

    def test_flags_dict_default(self):
        assert "mutable-default-argument" in codes("def f(opts={}):\n    return opts\n")

    def test_flags_keyword_only_default(self):
        assert "mutable-default-argument" in codes("def f(*, opts=[]):\n    return opts\n")

    def test_allows_none_default(self):
        assert "mutable-default-argument" not in codes("def f(items=None):\n    return items\n")

    def test_reported_as_a_high_severity_bug(self):
        issue = PatternAnalyzer().analyze(Path("a.py"), "def f(x=[]):\n    return x\n")[0]
        assert issue.severity is Severity.HIGH
        assert issue.category is IssueCategory.BUG


class TestExceptionHandling:
    def test_flags_bare_except(self):
        assert "bare-except" in codes("try:\n    go()\nexcept:\n    pass\n")

    def test_flags_silenced_exception(self):
        assert "silenced-exception" in codes("try:\n    go()\nexcept ValueError:\n    pass\n")

    def test_allows_handled_exception(self):
        assert codes("try:\n    go()\nexcept ValueError:\n    log()\n") == []


class TestComprehensions:
    def test_flags_set_of_list_comprehension(self):
        assert "redundant-list-comprehension" in codes("s = set([x for x in items])")

    def test_allows_set_comprehension(self):
        assert codes("s = {x for x in items}") == []

    def test_allows_set_of_generator(self):
        assert codes("s = set(x for x in items)") == []


class TestLoopPatterns:
    def test_flags_range_len(self):
        assert "range-len" in codes("for i in range(len(items)):\n    use(items[i])\n")

    def test_allows_plain_range(self):
        assert "range-len" not in codes("for i in range(10):\n    use(i)\n")

    def test_flags_explicit_keys(self):
        assert "explicit-dict-keys" in codes("for key in mapping.keys():\n    use(key)\n")

    def test_flags_nested_pairwise_comparison(self):
        assert "quadratic-membership" in codes(
            "for a in xs:\n    for b in ys:\n        if a == b:\n            hit(a)\n"
        )

    def test_ignores_unrelated_nested_loops(self):
        assert "quadratic-membership" not in codes(
            "for a in xs:\n    for b in ys:\n        emit(a, b)\n"
        )

    def test_flags_membership_against_long_list_literal(self):
        assert "membership-against-list" in codes(
            "for x in xs:\n    if x in ['a', 'b', 'c', 'd']:\n        hit(x)\n"
        )

    def test_ignores_membership_against_set_literal(self):
        assert "membership-against-list" not in codes(
            "for x in xs:\n    if x in {'a', 'b', 'c', 'd'}:\n        hit(x)\n"
        )


class TestTypeComparison:
    def test_flags_type_equality(self):
        assert "type-equality" in codes("if type(x) == int:\n    pass\n")

    def test_allows_isinstance(self):
        assert codes("if isinstance(x, int):\n    pass\n") == []


class TestSyntaxErrors:
    def test_reports_unparseable_file_as_critical(self):
        issues = PatternAnalyzer().analyze(Path("broken.py"), "def f(:\n")
        assert len(issues) == 1
        assert issues[0].code == "syntax-error"
        assert issues[0].severity is Severity.CRITICAL

    def test_records_the_offending_line(self):
        issues = PatternAnalyzer().analyze(Path("broken.py"), "x = 1\ndef f(:\n")
        assert issues[0].line == 2
