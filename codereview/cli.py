"""Command line entry point."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from . import __version__
from .analyzers import build as build_analyzers
from .config import ALL_ANALYZERS, Config, ConfigError, load_config
from .discovery import DiscoveryError, discover
from .models import ReviewResult, Severity
from .reporters import build as build_reporter
from .runner import CodeReviewer

#: Exit codes, chosen so CI can tell "found problems" from "could not run".
EXIT_OK = 0
EXIT_ISSUES = 1
EXIT_ERROR = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codereview",
        description="Static and AI-assisted review for Python code.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "exit codes:\n"
            f"  {EXIT_OK}  no findings at or above --fail-on\n"
            f"  {EXIT_ISSUES}  findings at or above --fail-on\n"
            f"  {EXIT_ERROR}  the tool itself could not run\n"
        ),
    )

    parser.add_argument(
        "paths",
        nargs="*",
        help="files or directories to review (default: the current directory)",
    )
    parser.add_argument("--version", action="version", version=f"codereview {__version__}")

    selection = parser.add_argument_group("selection")
    selection.add_argument(
        "--diff",
        metavar="REF",
        help="review only lines changed since REF (e.g. --diff main)",
    )
    selection.add_argument(
        "--enable",
        metavar="NAME",
        action="append",
        choices=ALL_ANALYZERS,
        help=f"run only these analyzers; repeatable. Choices: {', '.join(ALL_ANALYZERS)}",
    )
    selection.add_argument(
        "--disable",
        metavar="NAME",
        action="append",
        choices=ALL_ANALYZERS,
        help="skip these analyzers; repeatable",
    )
    selection.add_argument(
        "--exclude",
        metavar="GLOB",
        action="append",
        help="skip paths matching this glob; repeatable",
    )
    selection.add_argument(
        "--ai",
        action="store_true",
        help="shorthand for --enable ai (requires ANTHROPIC_API_KEY)",
    )

    output = parser.add_argument_group("output")
    output.add_argument(
        "-f",
        "--format",
        default="terminal",
        choices=("terminal", "json", "markdown"),
        help="output format (default: terminal)",
    )
    output.add_argument(
        "-o",
        "--output",
        metavar="FILE",
        help="write the report to FILE instead of stdout",
    )
    output.add_argument(
        "--fail-on",
        metavar="SEVERITY",
        default=None,
        help="exit non-zero when a finding is at or above this severity (default: high)",
    )
    output.add_argument(
        "--min-severity",
        metavar="SEVERITY",
        default=None,
        help="hide findings below this severity (default: info, i.e. show everything)",
    )
    output.add_argument("--no-color", action="store_true", help="disable ANSI colour")
    output.add_argument("-q", "--quiet", action="store_true", help="suppress warnings")
    output.add_argument("-v", "--verbose", action="store_true", help="log analyzer commands")

    behaviour = parser.add_argument_group("behaviour")
    behaviour.add_argument("-c", "--config", metavar="FILE", help="path to a config file")
    behaviour.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=None,
        help="number of concurrent analyzer runs (default: auto)",
    )
    behaviour.add_argument("--ai-model", metavar="ID", help="Claude model to use for --ai")
    behaviour.add_argument("--api-key", metavar="KEY", help="Anthropic API key for --ai")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )

    try:
        config = _resolve_config(args)
    except (ConfigError, ValueError) as exc:
        print(f"codereview: {exc}", file=sys.stderr)
        return EXIT_ERROR

    try:
        targets = discover(args.paths, config, diff_ref=args.diff)
    except DiscoveryError as exc:
        print(f"codereview: {exc}", file=sys.stderr)
        return EXIT_ERROR

    if not targets:
        if not args.quiet:
            reason = f" changed since {args.diff}" if args.diff else ""
            print(f"codereview: no Python files{reason} to review", file=sys.stderr)
        return EXIT_OK

    reviewer = CodeReviewer(config, build_analyzers(config.analyzers, config))
    if args.api_key:
        for analyzer in reviewer.analyzers:
            if analyzer.name == "ai":
                analyzer.api_key = args.api_key

    result = reviewer.review(targets)
    if args.quiet:
        result.errors = []

    _emit(result, args)

    return EXIT_ISSUES if result.exceeds(config.fail_on) else EXIT_OK


def _resolve_config(args: argparse.Namespace) -> Config:
    config = load_config(Path(args.config) if args.config else None)

    analyzers = list(args.enable) if args.enable else list(config.analyzers)
    if args.ai and "ai" not in analyzers:
        analyzers.append("ai")
    for name in args.disable or []:
        if name in analyzers:
            analyzers.remove(name)
    if not analyzers:
        raise ValueError("every analyzer was disabled; nothing to run")

    exclude = tuple(config.exclude) + tuple(args.exclude or ())

    return config.with_overrides(
        analyzers=tuple(analyzers),
        exclude=exclude,
        fail_on=Severity.parse(args.fail_on) if args.fail_on else None,
        min_severity=Severity.parse(args.min_severity) if args.min_severity else None,
        jobs=args.jobs,
        ai_model=args.ai_model,
    )


def _emit(result: ReviewResult, args: argparse.Namespace) -> None:
    kwargs = {}
    if args.format == "terminal":
        kwargs["colour"] = False if args.no_color or args.output else None

    reporter = build_reporter(args.format, **kwargs)

    if args.output:
        path = Path(args.output)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            reporter.render(result, handle)
    else:
        reporter.render(result, sys.stdout)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
