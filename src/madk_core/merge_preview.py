"""Resolve the live target separately from GitHub's asynchronous PR snapshot."""

import re
import tempfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

from .errors import PolicyViolation
from .workspace import _git


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch("[a-f0-9]{40}", value):
        raise PolicyViolation("Full Git object ID required")
    return value


def target(client, repo, base):
    ref = client.get_json(f"/repos/{repo}/git/ref/heads/{quote(base, safe='/')}")
    if ref["ref"] != "refs/heads/" + base or ref["object"]["type"] != "commit":
        raise PolicyViolation("Unexpected target ref")
    return _sha(ref["object"]["sha"])


def _commit(client, repo, sha):
    obj = client.get_json(f"/repos/{repo}/git/commits/{_sha(sha)}")
    if obj["sha"] != sha:
        raise PolicyViolation("Unexpected commit identity")
    return [_sha(p["sha"]) for p in obj["parents"]], _sha(obj["tree"]["sha"])


@contextmanager
def candidate(repo, base, head):
    """Fetch immutable inputs only. Never check out a remote branch or write to the origin."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", repo) or repo.split("/")[1] in {
        ".",
        "..",
    }:
        raise PolicyViolation("Invalid preview repository")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        git = root / "objects.git"
        _git(root, "init", "--bare", "--quiet", "--template=", str(git))
        _git(git, "config", "core.hooksPath", str(root / "no-hooks"))
        _git(
            git,
            "fetch",
            "--no-tags",
            "--no-recurse-submodules",
            "--quiet",
            f"https://github.com/{repo}.git",
            _sha(base),
            _sha(head),
        )
        tree = _sha(_git(git, "merge-tree", "--write-tree", base, head))
        yield git, tree


def preview(client, repo, pr):
    base = target(client, repo, pr["base"]["ref"])
    reported = _sha(pr["base"]["sha"])
    head = _sha(pr["head"]["sha"])
    sha = pr.get("merge_commit_sha")
    if reported == base and sha and pr.get("mergeable") is True:
        parents, tree = _commit(client, repo, sha)
        if parents == [base, head]:
            return base, tree, "github"
    # GitHub may still show a clean pre-merge of the *previous* base. A conflict
    # or missing objects in this independent calculation must abort confirmation.
    with candidate(repo, base, head) as (_, tree):
        return base, tree, "git"


def verify_merge(client, repo, review, sha):
    parents, tree = _commit(client, repo, sha)
    if (
        parents != [review["base_sha"], review["checkpoint"]]
        or tree != review["merge_tree_sha"]
        or target(client, repo, review["base"]) != sha
    ):
        raise PolicyViolation("Merge parents, tree or target changed. Lease retained")
