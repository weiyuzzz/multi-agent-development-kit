import json
import subprocess

import pytest

from madk_core.review_watch import submission as s

BRANCH = "feature/53-verify-submission"
REPO = s.inbox.REPO


@pytest.fixture
def checkout(tmp_path):
    def git(*args):
        return subprocess.check_output(
            [
                "git",
                "-C",
                str(tmp_path),
                "-c",
                "user.name=Demo",
                "-c",
                "user.email=demo@example.invalid",
                "-c",
                "commit.gpgSign=false",
                *args,
            ],
            encoding="utf-8",
        ).strip()

    git("init", "-q")
    git("symbolic-ref", "HEAD", "refs/heads/" + BRANCH)
    git("remote", "add", "origin", "https://github.com/" + REPO + ".git")
    git("commit", "--allow-empty", "-m", "first")
    initial = git("rev-parse", "HEAD")
    git("commit", "--allow-empty", "-m", "second")
    return (tmp_path, REPO, BRANCH, git("rev-parse", "HEAD")), initial


def feed(mp, sha, case, initial=None):
    calls = []
    tip = initial if case == "unpushed" else sha
    pr = {
        "number": 7,
        "draft": case != "open",
        "state": "closed" if case == "closed" else "open",
        "head": {"ref": BRANCH, "sha": sha, "repo": {"full_name": REPO}},
        "base": {"ref": "main", "repo": {"full_name": REPO}},
    }
    if case == "fork":
        pr["head"]["repo"]["full_name"] = "other"
    if case == "wrong_target":
        pr["base"]["ref"] = "other"
    if case == "wrong_branch":
        pr["head"]["ref"] = "other"
    if case == "wrong_sha":
        pr["head"]["sha"] = "b" * 40

    def get(path):
        calls.append(path)
        if case == "limit":
            raise s.inbox.Incomplete("rate_limited")
        if path.startswith("git/matching-refs/"):
            if case == "missing_branch":
                return [], False
            observed = "a" * 40 if case == "drift" and len(calls) > 1 else tip
            return [
                {"ref": "refs/heads/" + BRANCH, "object": {"type": "commit", "sha": observed}}
            ], False
        if path.startswith("pulls?"):
            assert "state=all" in path and "head=weiyuzzz%3Afeature%2F53-verify-submission" in path
            if case in ("missing_branch", "unpushed", "no_pr"):
                return [], False
            if case == "ambiguous":
                return [pr, pr], False
            if case == "page":
                return [pr], True
            return [pr], False
        assert path == "pulls/7"
        return pr, False

    mp.setattr(s.inbox, "_get", get)
    return calls


@pytest.mark.parametrize(
    "case",
    [
        "missing_branch",
        "unpushed",
        "no_pr",
        "draft",
        "closed",
        "open",
        "ambiguous",
        "drift",
        "fork",
        "wrong_target",
        "wrong_branch",
        "wrong_sha",
        "page",
        "limit",
    ],
)
def test_public(checkout, monkeypatch, case):
    args, initial = checkout
    calls = feed(monkeypatch, args[-1], case, initial)
    result = s.inspect(*args, live=True)
    expected = {
        "fork": "drift",
        "wrong_target": "drift",
        "wrong_branch": "drift",
        "wrong_sha": "drift",
        "page": "ambiguous",
        "limit": "rate_limited",
    }
    assert result["status"] == expected.get(case, case)
    assert not result["delivery_verified"] and not result["release_verified"]
    assert len(calls) <= 5
    if case == "limit":
        assert len(calls) == 1


def test_uncertain_write_readback(checkout, monkeypatch):
    args, _ = checkout
    calls = feed(monkeypatch, args[-1], "draft")
    assert s.inspect(*args)["status"] == "offline" and not calls
    first = s.inspect(*args, live=True)
    assert first["pr"] == 7
    assert first == s.inspect(*args, live=True, number=7)
    assert s.inspect(*args, live=True, number=8)["status"] == "drift"


def test_local_redaction(checkout, monkeypatch, capsys):
    args, _ = checkout
    calls = feed(monkeypatch, args[-1], "draft")
    root = args[0]
    assert s.inspect(root, "other", *args[2:], live=True)["status"] == "invalid"
    assert s.inspect(root, REPO, BRANCH, "123", live=True)["status"] == "invalid"
    assert s.inspect(root, REPO, "feature/other", args[-1], live=True)["status"] == "local_drift"
    (root / "private").write_bytes(b"secret")
    assert (
        s.main(
            [
                "--checkout",
                str(root),
                "--repository",
                REPO,
                "--branch",
                BRANCH,
                "--sha",
                args[-1],
                "--live",
                "--json",
            ]
        )
        == 1
    )
    out = capsys.readouterr().out
    assert json.loads(out)["status"] == "dirty" and "private" not in out and str(root) not in out
    assert not calls
