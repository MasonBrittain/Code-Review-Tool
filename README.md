# Code Review Tool

A Python code reviewer that runs several static analyzers in parallel, merges
their overlapping findings into one normalised report, and can optionally add an
AI review pass with Claude.

It is built to be usable from CI: it takes paths or a git ref, emits terminal,
JSON or Markdown output, and returns an exit code you can gate a build on.

## Install

Requires Python 3.10 or newer.

```bash
git clone https://github.com/MasonBrittain/Code-Review-Tool.git
cd Code-Review-Tool
pip install -e .
```

Optional extras:

```bash
pip install -e ".[ai]"     # Claude-powered review
pip install -e ".[types]"  # mypy analyzer
pip install -e ".[dev]"    # everything, plus pytest
```

## Usage

```bash
codereview                       # review the current directory
codereview src/ tests/           # review specific paths
codereview app.py --format json  # machine-readable output
codereview --diff main           # review only lines changed since main
codereview --ai                  # add a Claude review pass
```

### Reviewing only what changed

`--diff <ref>` restricts the review to lines that differ from a git ref, which
keeps a large existing codebase from burying the findings that belong to your
change:

```bash
codereview --diff origin/main --fail-on medium
```

Findings that have no line number (file-level warnings) are still reported for
any file that changed.

### Output formats

| Flag | Use for |
| --- | --- |
| `--format terminal` | Reading in a shell. Colourised, grouped by file. |
| `--format json` | Piping into another tool. Includes counts and per-tool totals. |
| `--format markdown` | Pasting into a pull request comment. |

Add `-o report.json` to write to a file instead of stdout.

### Exit codes

| Code | Meaning |
| ---: | --- |
| `0` | No findings at or above `--fail-on` |
| `1` | Findings at or above `--fail-on` (default: `high`) |
| `2` | The tool could not run — bad path, bad config, no analyzers enabled |

```bash
codereview src/ --fail-on critical || echo "build should fail"
```

## Analyzers

| Name | What it catches | Default |
| --- | --- | :---: |
| `ruff` | Lint, imports, unused code, modernisation | ✅ |
| `pylint` | Deeper correctness and design warnings | ✅ |
| `bandit` | Security issues (severity weighted by bandit's confidence) | ✅ |
| `radon` | Functions above a cyclomatic complexity threshold | ✅ |
| `patterns` | AST checks for anti-patterns the others miss | ✅ |
| `mypy` | Static type errors | opt-in |
| `ai` | Claude review for logic and design problems | opt-in |

Select analyzers per run:

```bash
codereview --enable ruff --enable bandit   # only these two
codereview --disable pylint                # everything else
codereview --enable mypy --enable ruff     # opt into type checking
```

`mypy` is off by default because it reports heavily on codebases without type
annotations. `ai` is off because it costs money and needs an API key.

### The `patterns` analyzer

These are AST-based, so they do not fire on comments or string literals:

- String built by repeated `+=` inside a loop (quadratic)
- Mutable default argument
- Bare `except:` and exceptions caught then discarded
- `for i in range(len(xs))` instead of `enumerate`
- Nested loops comparing elements pairwise where a set would do
- Membership tests against a list literal inside a loop
- `set([...])` / `dict([...])` wrapping a list comprehension
- `type(x) == T` instead of `isinstance`
- Iterating `mapping.keys()` explicitly

### Merged findings

Several analyzers routinely report the same defect in different words. The
runner merges them, keeping the report with the highest severity and preferring
one that carries a suggested fix. A mutable default argument, for example, is
reported once rather than three times by ruff, pylint and `patterns`.

## Configuration

Settings go in `pyproject.toml` under `[tool.codereview]`, or in a standalone
`.codereview.toml` (which wins if both exist). The tool searches upward from the
working directory.

```toml
[tool.codereview]
analyzers = ["ruff", "pylint", "bandit", "radon", "patterns"]
exclude = [".venv", "build", "migrations", "*_pb2.py"]
fail_on = "high"          # exit 1 at this severity or worse
min_severity = "info"     # hide anything below this
jobs = 8                  # concurrent analyzer runs; 0 = auto
ai_model = "claude-opus-5"
ai_max_tokens = 16000
```

Command line flags override the file.

## AI review

```bash
export ANTHROPIC_API_KEY=sk-ant-...
codereview src/app.py --ai
```

Or pass the key directly with `--api-key`. Findings from Claude appear with
`ai` in the tool column alongside everything else.

## Library use

```python
from codereview import CodeReviewer, discover, load_config

config = load_config()
result = CodeReviewer(config).review(discover(["src"], config))

print(result.total_issues, result.counts_by_severity())
for issue in result.issues:
    print(issue.location, issue.severity.value, issue.message)
```

`ReviewResult.to_dict()` gives the same structure as `--format json`.

## Severity levels

`critical` › `high` › `medium` › `low` › `info`. Each analyzer's native levels
are mapped onto these, so `--fail-on` behaves consistently no matter which tools
are enabled.

## Development

```bash
pip install -e ".[dev]"
pytest
codereview codereview   # the tool reviewing its own source
```

## Migrating from `CodeReview.py`

The old single-module layout is now the `codereview` package. `CodeReview.py`
remains as a shim that re-exports the old names and emits a `DeprecationWarning`,
so existing imports keep working:

```python
from CodeReview import CodeReviewer  # still works, deprecated
from codereview import CodeReviewer  # preferred
```

The main behavioural change is that `CodeReviewer.review()` now takes discovered
targets rather than a code string. To review a snippet directly, use
`CodeReviewer.review_source(code)`.

## License

MIT
