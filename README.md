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
| `--format json` | Piping into another tool. Includes counts, per-tool totals and AI token usage. |
| `--format markdown` | Pasting into a pull request comment. |
| `--format sarif` | GitHub code scanning, Azure DevOps, IDE problem panels. |
| `--format github` | Inline annotations on a pull request from a GitHub Actions job. |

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
cache = true              # reuse results for unchanged files
baseline = ".codereview-baseline.json"

ai_model = "claude-opus-5"
ai_effort = "high"        # low | medium | high | xhigh | max
ai_max_tokens = 16000
ai_max_chunk_lines = 400  # split files longer than this
ai_triage = false         # let Claude dismiss false positives
```

Command line flags override the file.

## Adopting on an existing codebase

Pointing this at an established project produces a wall of findings, which is
the fastest way to have it switched off. Record what's already there, then let
CI fail only on what you add:

```bash
codereview --write-baseline .codereview-baseline.json   # once
codereview --baseline .codereview-baseline.json          # every run after
```

Baseline entries deliberately ignore line numbers, so adding an import at the
top of a file doesn't resurrect every finding below it. Re-record at any time —
`--write-baseline` ignores an existing baseline so a fixed finding doesn't stay
recorded.

## CI

`.github/workflows/ci.yml` runs the test suite on Python 3.10–3.13 and reviews
this repository with its own tool. Adapt the second job for your project:

```yaml
- run: pip install codereview
- run: codereview src/ --format github          # inline PR annotations
- run: codereview src/ --format sarif -o out.sarif
- uses: github/codeql-action/upload-sarif@v3
  with: { sarif_file: out.sarif }
- run: codereview src/ --fail-on high           # the gate
```

Use `--diff origin/${{ github.base_ref }}` to annotate only what the pull
request changed.

## AI review

```bash
export ANTHROPIC_API_KEY=sk-ant-...
codereview src/app.py --ai
```

Or pass the key directly with `--api-key`. Findings from Claude appear with
`ai` in the tool column alongside everything else.

The AI pass is built to be worth its cost:

- **Structured outputs.** The response is constrained by a JSON schema, so
  there's no prose to strip and no parse-failure path.
- **Line-numbered source.** The model reads line numbers off its input rather
  than counting them, so reported positions are accurate.
- **Prompt caching.** The review rubric is a cached prefix, so a multi-file run
  pays for it once instead of once per file.
- **Chunking.** Files over `ai_max_chunk_lines` are reviewed in overlapping
  slices, and findings are mapped back to absolute line numbers.
- **Result caching.** Unchanged files are not re-sent, so a re-run costs
  nothing. `--no-cache` disables it; `--clear-cache` starts fresh.
- **Refusal handling.** Reviewing security code can trip the API's safety
  classifiers, so requests opt into server-side fallbacks rather than losing
  the file.

`--format json` reports token usage and an estimated cost for the run.

### Triage mode

```bash
codereview src/ --ai-triage
```

Static analyzers trade precision for recall. Triage mode passes their findings
back to Claude along with the file, and drops the ones it judges to be false
positives — a deliberate broad `except`, an unused argument required by an
interface. When the model is unsure it keeps the finding, since dropping a real
bug is worse than leaving a questionable warning.

### Cost control

| Setting | Effect |
| --- | --- |
| `--ai-effort low` | Cheapest and fastest. Good for a quick pass. |
| `--ai-effort high` | Default. |
| `--ai-effort max` | Most thorough, most expensive. |
| `--diff REF` | Only sends files that changed. |
| result cache | Re-running an unchanged file costs nothing. |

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

CI runs both on every push and pull request, and uploads the tool's findings
about itself to code scanning.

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
