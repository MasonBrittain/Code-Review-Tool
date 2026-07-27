from __future__ import annotations

from pathlib import Path

import pytest

from codereview.config import Config
from codereview.discovery import Target


@pytest.fixture(autouse=True)
def isolate_cwd(tmp_path, monkeypatch):
    """Run each test in its own directory.

    Both the result cache and config discovery are relative to the working
    directory, so without this a test would read the real project's config and
    leave cache entries that the next test could pick up.
    """
    workdir = tmp_path / "_cwd"
    workdir.mkdir()
    monkeypatch.chdir(workdir)
    return workdir


@pytest.fixture
def config() -> Config:
    """A config that runs nothing by default; tests opt into analyzers."""
    return Config(analyzers=())


@pytest.fixture
def write_py(tmp_path: Path):
    def _write(name: str, source: str) -> Path:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
        return path

    return _write


@pytest.fixture
def target(write_py):
    def _target(source: str, name: str = "sample.py") -> Target:
        return Target(path=write_py(name, source))

    return _target
