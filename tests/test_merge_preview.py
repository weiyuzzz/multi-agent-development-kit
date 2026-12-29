"""Real local Git history, with no network or changes to a user's checkout."""

import pytest

from madk_core import merge_preview
from madk_core.auto_review import _test_candidate
from madk_core.errors import PolicyViolation
from madk_core.workspace import _git


@pytest.mark.parametrize("conflict", [False, True])
def test_independent_integration_tree(tmp_path, monkeypatch, conflict):
    def git(*args):
        return _git(tmp_path, *args)

    git("init", "--quiet", "--initial-branch=main")
    git("config", "user.name", "Regression")
    git("config", "user.email", "ci@example.invalid")
    git("config", "commit.gpgsign", "false")
    git("config", "core.hooksPath", str(tmp_path / "none"))
    (tmp_path / "lib.py").write_text("version = 1\n")
    git("add", ".")
    git("commit", "-qm", "common")
    git("branch", "topic")
    (tmp_path / "lib.py").write_text("version = 2\n")
    git("commit", "-qam", "first delivery")
    base = git("rev-parse", "HEAD")
    git("switch", "-q", "topic")
    if conflict:
        (tmp_path / "lib.py").write_text("version = 3\n")
    (tmp_path / "test_version.py").write_text(
        "import unittest, lib\nclass Integration(unittest.TestCase):\n"
        "    def test_version(self): self.assertEqual(lib.version, 2)\n"
    )
    git("add", ".")
    git("commit", "-qm", "second delivery")
    head = git("rev-parse", "HEAD")

    def local(root, *args):
        if args[0] == "fetch":
            assert args[-3:] == ("https://github.com/owner/project.git", base, head)
            args = (*args[:-3], str(tmp_path), base, head)
        return _git(root, *args)

    monkeypatch.setattr(merge_preview, "_git", local)
    if conflict:
        with pytest.raises(PolicyViolation, match="merge-tree"), merge_preview.candidate(
            "owner/project", base, head
        ):
            pytest.fail("Conflicting tree accepted")
        return
    review = {
        "base": "main",
        "base_sha": base,
        "checkpoint": head,
        "merge_tree_sha": git("merge-tree", "--write-tree", base, head),
    }
    packet = {"tests": ["python -B -m unittest -v"]}
    assert _test_candidate(review, "owner/project", packet, 30)[0]["result"] == "1 passed"
    assert git("rev-parse", "HEAD") == head
    assert not git("status", "--porcelain")
    with pytest.raises(PolicyViolation, match="tree changed"):
        _test_candidate(dict(review, merge_tree_sha="0" * 40), "owner/project", packet, 30)
