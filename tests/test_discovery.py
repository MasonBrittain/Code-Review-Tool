from __future__ import annotations

import subprocess

import pytest

from codereview.config import Config
from codereview.discovery import DiscoveryError, Target, discover, is_excluded


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "pkg" / "b.py").write_text("y = 2\n", encoding="utf-8")
    (tmp_path / "pkg" / "notes.txt").write_text("hi\n", encoding="utf-8")
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "generated.py").write_text("z = 3\n", encoding="utf-8")
    return tmp_path


def names(discovery) -> list[str]:
    return sorted(t.path.name for t in discovery)


class TestDiscover:
    def test_walks_a_directory(self, tree):
        assert names(discover([tree], Config(), root=tree)) == ["a.py", "b.py"]

    def test_honours_exclusions(self, tree):
        config = Config(exclude=("build",))
        assert "generated.py" not in names(discover([tree], config, root=tree))

    def test_accepts_a_single_file(self, tree):
        found = discover([tree / "pkg" / "a.py"], Config(), root=tree)
        assert names(found) == ["a.py"]

    def test_deduplicates_overlapping_paths(self, tree):
        found = discover([tree / "pkg", tree / "pkg" / "a.py"], Config(), root=tree)
        assert names(found) == ["a.py", "b.py"]

    def test_defaults_to_the_root(self, tree):
        assert names(discover([], Config(exclude=("build",)), root=tree)) == ["a.py", "b.py"]

    def test_missing_path_raises(self, tree):
        with pytest.raises(DiscoveryError, match="no such file"):
            discover([tree / "nope.py"], Config(), root=tree)

    def test_non_python_files_are_skipped(self, tree):
        assert "notes.txt" not in names(discover([tree], Config(), root=tree))


class TestIsExcluded:
    def test_matches_a_path_component(self, tmp_path):
        assert is_excluded(tmp_path / ".venv" / "lib" / "x.py", [".venv"], tmp_path)

    def test_matches_a_glob(self, tmp_path):
        assert is_excluded(tmp_path / "gen" / "x_pb2.py", ["*_pb2.py"], tmp_path)

    def test_leaves_other_paths_alone(self, tmp_path):
        assert not is_excluded(tmp_path / "src" / "x.py", [".venv", "build"], tmp_path)


class TestTarget:
    def test_covers_everything_without_a_diff(self, tmp_path):
        target = Target(path=tmp_path / "a.py")
        assert target.covers(1) and target.covers(None)

    def test_restricts_to_changed_lines(self, tmp_path):
        target = Target(path=tmp_path / "a.py", changed_lines={3, 4})
        assert target.covers(3)
        assert not target.covers(2)

    def test_keeps_file_level_findings(self, tmp_path):
        target = Target(path=tmp_path / "a.py", changed_lines={3})
        assert target.covers(None)


class TestDiffMode:
    @pytest.fixture
    def repo(self, tmp_path):
        def git(*args):
            subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

        try:
            git("init", "-b", "main")
        except (subprocess.CalledProcessError, FileNotFoundError):
            pytest.skip("git is unavailable")

        git("config", "user.email", "test@example.com")
        git("config", "user.name", "Test")

        (tmp_path / "a.py").write_text("one = 1\ntwo = 2\n", encoding="utf-8")
        (tmp_path / "b.py").write_text("untouched = True\n", encoding="utf-8")
        git("add", ".")
        git("commit", "-m", "base")

        (tmp_path / "a.py").write_text("one = 1\ntwo = 2\nthree = 3\n", encoding="utf-8")
        return tmp_path

    def test_selects_only_changed_files(self, repo):
        found = discover([], Config(), diff_ref="HEAD", root=repo)
        assert names(found) == ["a.py"]

    def test_records_the_changed_line(self, repo):
        found = discover([], Config(), diff_ref="HEAD", root=repo)
        assert found.targets[0].changed_lines == {3}

    def test_empty_when_nothing_changed(self, repo):
        subprocess.run(["git", "checkout", "--", "a.py"], cwd=repo, check=True, capture_output=True)
        assert len(discover([], Config(), diff_ref="HEAD", root=repo)) == 0
