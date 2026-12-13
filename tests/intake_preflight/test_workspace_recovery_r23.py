import json
from pathlib import Path

import pytest
import test_assigned_r21 as fixtures

from madk_core.intake_preflight import assigned, recovery

checkout = fixtures.checkout
prepared_case = fixtures.case
from madk_core.intake_preflight.git_checkout import git


def arguments(case):
    original, _, target, _ = case
    args = []
    for key in (
        "mapping",
        "project",
        "source",
        "destination",
        "revision",
        "worker",
        "branch",
        "baseline",
        "issue",
        "worker-id",
    ):
        flag = "--" + key
        args.extend([flag, original[original.index(flag) + 1]])
    marker = next((target.parent / "cache").glob("prepared-*"))
    return args + [
        "--marker",
        str(marker),
        "--assignment-id",
        fixtures.ASSIGNMENT,
        "--confirm-binding",
    ]


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def verify(case, capsys, state, extra=(), bound=True):
    args = arguments(case)
    if not bound:
        args.pop()
    before = snapshot(case[2].parent)
    capsys.readouterr()
    for _ in range(2):
        code = recovery.main(args + list(extra))
        result = json.loads(capsys.readouterr().out)
        assert result["state"] == state
        assert code == int(state != "clean")
        assert not result["execution_authorized"] and not result["release_verified"]
        assert snapshot(case[2].parent) == before


@pytest.mark.parametrize(
    "fault", ["clean", "dirty", "local_commits", "drift", "identity", "unbound", "project"]
)
def test_review(prepared_case, capsys, fault):
    case = prepared_case
    original, _, target, _ = case
    assert assigned.main(original + ["--confirm-verified"]) == 0
    repo = target / "repo"
    extra = []
    if fault == "dirty":
        (repo / "unpublished").write_text("keep")
    if fault == "local_commits":
        git(repo, *fixtures.COMMIT, "--allow-empty", "-m", "unpublished")
    if fault == "drift":
        git(repo, "switch", "-c", "other")
    if fault == "identity":
        extra = ["--worker", "other"]
    if fault == "project":
        git(repo, "remote", "set-url", "origin", "wrong")
    verify(case, capsys, fault, extra, bound=fault != "unbound")


@pytest.mark.parametrize("stage", ["marker_only", "partial"])
def test_interrupt(prepared_case, monkeypatch, capsys, stage):
    case = prepared_case
    original, _, target, _ = case
    original_mkdir = Path.mkdir

    def mkdir(path, *args, **kwargs):
        if path == target.resolve() and stage == "marker_only":
            raise KeyboardInterrupt
        return original_mkdir(path, *args, **kwargs)

    def stop(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(Path, "mkdir", mkdir)
        patch.setattr(assigned, "clone", stop)
        assert assigned.main(original + ["--confirm-verified"]) == 130
    verify(case, capsys, stage)
