"""Regression for #250, including real Git object ancestry and content."""

import subprocess
from pathlib import Path

import pytest

from scripts.verify_main import verify


def test_merged_flag_does_not_prove_integration(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def git(*args):
        return subprocess.check_output(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            text=True,
        ).strip()

    git("init", "-q", "-b", "main")
    Path("file").write_text("unchanged")
    git("add", ".")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    git("checkout", "-qb", "topic")
    Path("addition").write_text("required")
    git("add", ".")
    git("commit", "-qm", "topic")
    head = git("rev-parse", "HEAD")
    git("checkout", "-q", "main")
    Path("other").write_text("concurrent")
    git("add", ".")
    git("commit", "-qm", "other")
    parent = git("rev-parse", "HEAD")
    git("merge", "--no-ff", "-qm", "integrate", head)
    merge = git("rev-parse", "HEAD")
    git("commit", "--allow-empty", "-qm", "later")
    tip = git("rev-parse", "HEAD")
    pr = {
        "number": 250,
        "state": "closed",
        "merged": True,
        "base": {"repo": {"full_name": "a/b"}, "ref": "main"},
        "head": {"sha": head},
        "merge_commit_sha": merge,
    }

    def check(payload=pr, main=tip):
        return verify(payload, "a/b", main)

    assert check({"pull_request": pr})["tree"] == git("rev-parse", "HEAD^{tree}")
    with pytest.raises(ValueError, match="not reachable"):
        check(main=base)
    with pytest.raises(ValueError, match="target"):
        check(dict(pr, base=dict(pr["base"], ref="obsolete")))
    with pytest.raises(ValueError, match="parents"):
        check(dict(pr, head={"sha": base}))
    empty = git("commit-tree", parent + "^{tree}", "-p", parent, "-p", head, "-m", "dropped")
    with pytest.raises(ValueError, match="differs"):
        check(dict(pr, merge_commit_sha=empty), empty)
    squash = git("commit-tree", merge + "^{tree}", "-p", parent, "-m", "squash")
    assert check(dict(pr, merge_commit_sha=squash), squash)["base"] == parent
    with pytest.raises(ValueError, match="identity"):
        check(dict(pr, head={"sha": "--help"}))


def test_workflow_reads_main_only():
    import yaml

    workflow = yaml.load(
        (Path(__file__).resolve().parents[1] / ".github/workflows/verify-main.yml").read_text(
            encoding="utf8"
        ),
        Loader=yaml.BaseLoader,
    )
    assert set(workflow["on"]) == {"pull_request", "workflow_dispatch"}
    assert workflow["on"]["pull_request"] == {"types": ["closed"]}
    assert workflow["on"]["workflow_dispatch"]["inputs"]["pr"]["required"] == "true"
    assert workflow["permissions"] == {"contents": "read", "pull-requests": "read"}
    job = workflow["jobs"]["verify"]
    assert job["if"] == (
        "github.event.pull_request.merged == true || "
        "(github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main')"
    )
    checkout, manual, check = job["steps"]
    assert checkout["with"] == {"ref": "main", "fetch-depth": "0", "persist-credentials": "false"}
    assert manual["if"] == "github.event_name == 'workflow_dispatch'"
    assert '[[ "$PR" =~ ^[1-9][0-9]*$ ]] || exit 1' in manual["run"]
    assert 'gh api "repos/$GITHUB_REPOSITORY/pulls/$PR"' in manual["run"]
    assert 'payload="$GITHUB_EVENT_PATH"' in check["run"]
    assert 'payload="$RUNNER_TEMP/pr.json"' in check["run"]
    assert (
        'python3 scripts/verify_main.py "$payload" --repository "$GITHUB_REPOSITORY"'
        in check["run"]
    )
