from __future__ import annotations

import pytest

from codereview import config as config_module
from codereview.config import Config, ConfigError, find_config, load_config
from codereview.models import Severity


def test_toml_parser_is_usable_on_every_supported_version():
    """tomllib is stdlib from 3.11; on 3.10 the tomli fallback must match it."""
    parser = config_module.tomllib
    assert hasattr(parser, "load")
    assert issubclass(parser.TOMLDecodeError, Exception)


def test_defaults_when_no_file_found(tmp_path):
    assert load_config(start=tmp_path) == Config()


def test_reads_pyproject_table(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        "[tool.codereview]\n"
        'analyzers = ["ruff", "patterns"]\n'
        'fail_on = "critical"\n'
        "jobs = 4\n",
        encoding="utf-8",
    )
    config = load_config(start=tmp_path)
    assert config.analyzers == ("ruff", "patterns")
    assert config.fail_on is Severity.CRITICAL
    assert config.jobs == 4


def test_standalone_file_wins_over_pyproject(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.codereview]\nfail_on = "low"\n', encoding="utf-8"
    )
    (tmp_path / ".codereview.toml").write_text('fail_on = "critical"\n', encoding="utf-8")
    assert load_config(start=tmp_path).fail_on is Severity.CRITICAL


def test_searches_parent_directories(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.codereview]\nfail_on = "low"\n', encoding="utf-8"
    )
    nested = tmp_path / "src" / "pkg"
    nested.mkdir(parents=True)
    assert find_config(nested) == tmp_path / "pyproject.toml"


def test_pyproject_without_our_table_is_ignored(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\n', encoding="utf-8")
    assert load_config(start=tmp_path) == Config()


def test_rejects_unknown_option(tmp_path):
    path = tmp_path / ".codereview.toml"
    path.write_text("analysers = []\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="unknown option"):
        load_config(path)


def test_rejects_unknown_analyzer(tmp_path):
    path = tmp_path / ".codereview.toml"
    path.write_text('analyzers = ["flake9"]\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="unknown analyzer"):
        load_config(path)


def test_rejects_malformed_toml(tmp_path):
    path = tmp_path / ".codereview.toml"
    path.write_text("analyzers = [\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="could not read"):
        load_config(path)


def test_with_overrides_ignores_none():
    base = Config(jobs=8)
    assert base.with_overrides(jobs=None, fail_on=Severity.LOW) == Config(
        jobs=8, fail_on=Severity.LOW
    )


def test_accepts_bare_string_for_list_option(tmp_path):
    path = tmp_path / ".codereview.toml"
    path.write_text('exclude = "build"\n', encoding="utf-8")
    assert load_config(path).exclude == ("build",)
