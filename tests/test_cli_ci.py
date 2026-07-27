"""CLI surface added for CI use: SARIF/annotation output, baselines, cache."""

from __future__ import annotations

import json

import pytest

from codereview.cli import EXIT_ERROR, EXIT_ISSUES, EXIT_OK, main

BAD_SOURCE = "def f(x=[]):\n    return x\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / ".codereview.toml").write_text(
        'analyzers = ["patterns"]\nfail_on = "high"\n', encoding="utf-8"
    )
    return tmp_path


@pytest.fixture
def config_arg(project):
    return ["-c", str(project / ".codereview.toml")]


def write(project, name, source=BAD_SOURCE):
    path = project / name
    path.write_text(source, encoding="utf-8")
    return path


class TestCiFormats:
    def test_sarif_output_is_valid(self, project, config_arg, capsys):
        path = write(project, "bad.py")
        main([str(path), *config_arg, "-f", "sarif"])
        data = json.loads(capsys.readouterr().out)
        assert data["version"] == "2.1.0"
        assert data["runs"][0]["results"]

    def test_github_output_is_workflow_commands(self, project, config_arg, capsys):
        path = write(project, "bad.py")
        main([str(path), *config_arg, "-f", "github"])
        lines = [line for line in capsys.readouterr().out.splitlines() if line]
        assert all(line.startswith("::") for line in lines)
        assert any(line.startswith("::error") for line in lines)


class TestBaseline:
    def test_write_baseline_creates_a_file_and_exits_zero(self, project, config_arg, capsys):
        path = write(project, "bad.py")
        baseline = project / "baseline.json"
        assert main([str(path), *config_arg, "--write-baseline", str(baseline)]) == EXIT_OK
        assert json.loads(baseline.read_text(encoding="utf-8"))["fingerprints"]

    def test_baseline_suppresses_known_findings(self, project, config_arg, capsys):
        path = write(project, "bad.py")
        baseline = project / "baseline.json"
        main([str(path), *config_arg, "--write-baseline", str(baseline)])
        capsys.readouterr()

        code = main([str(path), *config_arg, "--baseline", str(baseline), "-f", "json"])
        data = json.loads(capsys.readouterr().out)
        assert code == EXIT_OK
        assert data["total_issues"] == 0
        assert data["suppressed_by_baseline"] >= 1

    def test_new_findings_still_fail(self, project, config_arg, capsys):
        path = write(project, "bad.py", "x = 1\n")
        baseline = project / "baseline.json"
        main([str(path), *config_arg, "--write-baseline", str(baseline)])
        capsys.readouterr()

        path.write_text(BAD_SOURCE, encoding="utf-8")
        assert main([str(path), *config_arg, "--baseline", str(baseline)]) == EXIT_ISSUES

    def test_missing_baseline_exits_two(self, project, config_arg, capsys):
        path = write(project, "bad.py")
        code = main([str(path), *config_arg, "--baseline", str(project / "absent.json")])
        assert code == EXIT_ERROR
        assert "--write-baseline" in capsys.readouterr().err

    def test_write_baseline_ignores_an_existing_one(self, project, config_arg, capsys):
        # Otherwise re-recording after a fix would keep stale fingerprints.
        path = write(project, "bad.py")
        baseline = project / "baseline.json"
        main([str(path), *config_arg, "--write-baseline", str(baseline)])
        first = set(json.loads(baseline.read_text(encoding="utf-8"))["fingerprints"])

        main([str(path), *config_arg, "--baseline", str(baseline),
              "--write-baseline", str(baseline)])
        assert set(json.loads(baseline.read_text(encoding="utf-8"))["fingerprints"]) == first


class TestCacheFlags:
    def test_cache_directory_is_created(self, project, capsys, isolate_cwd):
        path = write(project, "bad.py")
        main([str(path), "--enable", "patterns", "-f", "json"])
        assert (isolate_cwd / ".codereview_cache").is_dir()

    def test_no_cache_skips_the_directory(self, project, capsys, isolate_cwd):
        path = write(project, "bad.py")
        main([str(path), "--enable", "patterns", "--no-cache", "-f", "json"])
        assert not (isolate_cwd / ".codereview_cache").exists()

    def test_cached_run_returns_the_same_findings(self, project, capsys, isolate_cwd):
        path = write(project, "bad.py")
        main([str(path), "--enable", "patterns", "-f", "json"])
        first = json.loads(capsys.readouterr().out)["issues"]

        main([str(path), "--enable", "patterns", "-f", "json"])
        second = json.loads(capsys.readouterr().out)["issues"]
        assert first == second

    def test_clear_cache_runs_clean(self, project, capsys, isolate_cwd):
        path = write(project, "bad.py")
        main([str(path), "--enable", "patterns", "-f", "json"])
        capsys.readouterr()

        assert main([str(path), "--enable", "patterns", "--clear-cache"]) == EXIT_ISSUES


class TestAiFlags:
    def test_rejects_an_unknown_effort_level(self, project, config_arg, capsys):
        path = write(project, "bad.py")
        with pytest.raises(SystemExit):
            main([str(path), *config_arg, "--ai-effort", "ludicrous"])

    def test_accepts_a_known_effort_level(self, project, config_arg, capsys):
        path = write(project, "bad.py")
        assert main([str(path), *config_arg, "--ai-effort", "low"]) == EXIT_ISSUES
