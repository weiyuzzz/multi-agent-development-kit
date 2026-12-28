import json
import subprocess
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from test_github_adapter import (
    BUSINESS_REPOSITORY,
    ISSUE_REF,
    LEADER_CREDENTIAL,
    PROJECT_REPOSITORY,
    WORKER_B_CREDENTIAL,
    WORKER_CREDENTIAL,
    FakeGitHubClient,
    assignment_packet,
)
from test_workspace import git

from madk_core import worker
from madk_core.cli import main
from madk_core.github_adapter import GitHubProjectAdapter
from madk_core.github_client import GitHubApiError


def sha(root):
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()


class Api(FakeGitHubClient):
    def __init__(self):
        super().__init__()
        self.pulls = []
        self.lose_response = False

    def get_json(self, path, *, params=None):
        if path == f"/repos/{BUSINESS_REPOSITORY}":
            return {"full_name": BUSINESS_REPOSITORY, "default_branch": "main"}
        if path.endswith("/pulls"):
            return self.pulls
        if "/compare/" in path:
            tip, checkpoint = path.rsplit("/", 1)[1].split("...")
            reachable = (
                subprocess.run(
                    [
                        "git",
                        "--git-dir",
                        str(self.remote),
                        "merge-base",
                        "--is-ancestor",
                        checkpoint,
                        tip,
                    ],
                    check=False,
                ).returncode
                == 0
            )
            self.compare_status = (
                "identical" if tip == checkpoint else "behind" if reachable else "diverged"
            )
        if "/commits/" in path or "/branches/" in path:
            self.branch_head_sha = self.commit_sha = subprocess.check_output(
                [
                    "git",
                    "--git-dir",
                    str(self.remote),
                    "rev-parse",
                    "refs/heads/" + self.branch_name,
                ],
                text=True,
            ).strip()
        return super().get_json(path, params=params)

    def post_json(self, path, payload):
        if path.endswith("/pulls"):
            response = payload | {
                "head": {
                    "sha": self.get_json(
                        f"/repos/{BUSINESS_REPOSITORY}/branches/feat%2Fissue-12-api-endpoint"
                    )["commit"]["sha"],
                    "ref": payload["head"],
                    "repo": {"full_name": BUSINESS_REPOSITORY},
                },
                "base": {"ref": payload["base"]},
                "state": "open",
                "html_url": "https://example.invalid/pr/1",
            }
            self.pulls.append(response)
            if self.lose_response:
                raise GitHubApiError("lost PR response")
            return response
        return super().post_json(path, payload)


@pytest.fixture
def fixture(tmp_path, monkeypatch, request):
    client = Api()
    client.remote = tmp_path / "remote.git"
    adapter = GitHubProjectAdapter(client, PROJECT_REPOSITORY)
    if hasattr(request, "param"):
        from test_outcome_context import install

        install(client, request.param)
    packet = assignment_packet()
    adapter.publish_assignment(packet, actor_credential=LEADER_CREDENTIAL)
    git(tmp_path, "init", "--bare", str(client.remote))
    git(tmp_path, "init", "-b", packet["branch"], str(tmp_path / "initial"))
    git(tmp_path / "initial", "commit", "--allow-empty", "-m", "base")
    git(tmp_path / "initial", "push", str(client.remote), "HEAD", "HEAD:refs/heads/main")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    monkeypatch.setattr(worker, "GhClient", lambda *, background=False: client)
    monkeypatch.setattr(
        worker,
        "device_secret",
        lambda adapter, name: {"worker-a": WORKER_CREDENTIAL, "worker-b": WORKER_B_CREDENTIAL}[
            name
        ],
    )
    monkeypatch.setattr(worker, "_remote_url", lambda repo: str(client.remote))
    monkeypatch.setattr(worker, "_check_origin", lambda root, repo: None)
    return adapter


def start(name):
    return [
        "start",
        "session-" + name,
        "--device",
        "worker-" + name,
        "--project-repository",
        PROJECT_REPOSITORY,
        "--issue",
        ISSUE_REF,
    ]


def commit(root, filename):
    path = root / filename
    path.parent.mkdir(exist_ok=True)
    path.write_text("pass\n")
    git(root, "add", filename)
    git(root, "commit", "-m", "step")
    return sha(root)


HANDOFF = [
    "handoff",
    "session-a",
    "--completed",
    "route",
    "--remaining",
    "tests",
    "--test",
    "manual",
    "checked",
]
SUBMIT = ["submit", "session-b", "--completed", "tests", "--test", "python -m pytest -q", "passed"]


def test_supervised_end_to_end(fixture, capsys):
    client = fixture.client
    assert main(start("a")) == 0
    first = json.loads(capsys.readouterr().out)
    root = Path(first["workspace"])
    checklist = Path(first["checklist_path"])
    rows = first["acceptance_checklist"]
    assert rows[0]["passes"] is False and not checklist.is_relative_to(root)
    rows[0]["passes"] = True
    checklist.write_text(json.dumps(rows))
    assert main(start("a")) == 0
    assert json.loads(capsys.readouterr().out)["acceptance_checklist"] == rows
    checkpoint = commit(root, "src/api.py")
    writes = client.put_count
    checklist.unlink()
    assert main(HANDOFF) == 2
    checklist.write_text("[]")
    assert main(HANDOFF + ["--publish", checkpoint]) == 2
    assert client.put_count == writes
    checklist.write_text(json.dumps(rows))
    assert main(HANDOFF) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["preview"]["changed_files"] == ["src/api.py"]
    assert preview["preview"]["completed"][-1].endswith(": unknown")
    assert main(HANDOFF + ["--context-tokens", "-1"]) == 2
    assert main(HANDOFF + ["--context-tokens", "321"]) == 0
    measured = json.loads(capsys.readouterr().out)
    assert measured["preview"]["completed"][-1].endswith(": 321")
    assert client.put_count == writes
    assert main(HANDOFF + ["--publish", first["head"]]) == 2
    assert client.put_count == writes
    assert main(HANDOFF + ["--publish", ""]) == 2
    assert main(HANDOFF + ["--completed", " ", "--publish", checkpoint]) == 2
    assert not list(Path.home().rglob("delivery.json"))
    notes = ["--next-step", "Run CLI", "--next-step", "Inspect output", "--known-pitfall", "Use UTF-8"]
    assert main(HANDOFF + notes + ["--publish", checkpoint]) == 0
    assert main(HANDOFF + notes + ["--publish", checkpoint]) == 0
    assert len(client.comments) == 2
    assert main(HANDOFF + ["--publish", checkpoint, "--remaining", "different"]) == 2
    fixture.publish_assignment(
        assignment_packet()
        | {"preferred_worker_agent_id": "worker-b", "assignment_id": "replacement"},
        actor_credential=LEADER_CREDENTIAL,
    )
    assert main(HANDOFF + ["--publish", checkpoint]) == 2
    assert main(start("b")) == 2
    capsys.readouterr()
    assert main(start("b") + ["--previous-stopped"]) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["handoff"]["checkpoint_commit"] == second["head"] == checkpoint
    assert second["handoff"]["next_steps"] == ["Run CLI", "Inspect output"]
    assert second["handoff"]["known_pitfalls"] == ["Use UTF-8"]
    assert second["handoff"]["acceptance_checklist"] == rows
    assert second["acceptance_checklist"][0]["passes"] is False
    assert not second["lease_granted"]
    final = commit(Path(second["workspace"]), "tests/test_api.py")
    second["acceptance_checklist"][0]["passes"] = True
    Path(second["checklist_path"]).write_text(json.dumps(second["acceptance_checklist"]))
    assert main(SUBMIT) == 0
    assert not client.pulls
    client.lose_response = True
    assert main(SUBMIT + ["--publish", final]) == 2
    assert main(SUBMIT + ["--publish", final]) == 0
    assert main(SUBMIT + ["--publish", final]) == 0
    review = fixture.verify_delivery("replacement", actor_credential=LEADER_CREDENTIAL)
    assert review["delivery_persisted"] and not review["lease_released"]
    assert review["report"]["checkpoint_commit"] == final
    assert review["report"]["acceptance_checklist"] == second["acceptance_checklist"]
    assert len(client.pulls) == 1
    assert client.pulls[0]["head"]["sha"] == final
    for path in Path.home().glob(".madk/runs/*/*.json"):
        if path.stem in {"context", "delivery"}:
            schema = (
                Path(__file__).resolve().parents[1] / "schemas" / f"worker-{path.stem}.schema.json"
            )
            Draft202012Validator(json.loads(schema.read_text())).validate(
                json.loads(path.read_text())
            )
    client.pulls[0]["body"] = "edited externally"
    assert main(SUBMIT + ["--publish", final]) == 2
    assert len(client.pulls) == 1


def test_reject_unauthorized_or_partial(fixture):
    writes = fixture.client.put_count
    assert main(start("b")) == 2
    fixture.client.comments.clear()
    assert main(start("a")) == 2
    assert fixture.client.put_count == writes


def test_dirty_and_concurrent_push(fixture, capsys, tmp_path):
    assert main(start("a")) == 0
    root = Path(json.loads(capsys.readouterr().out)["workspace"])
    head = commit(root, "src/api.py")
    (root / "dirty").write_text("x")
    assert main(HANDOFF + ["--publish", head]) == 2
    (root / "dirty").unlink()
    original = tmp_path / "initial"
    commit(original, "external.py")
    git(original, "push", str(fixture.client.remote), "HEAD")
    assert main(HANDOFF + ["--publish", head]) == 2
    assert "Remote branch moved" in capsys.readouterr().err
    assert len(fixture.client.comments) == 1


def test_missing_plan_stops_before_smoke_and_session(fixture, monkeypatch, capsys):
    from test_outcome_context import install, project

    config = project()
    del config["policies"]["dispatch"]
    install(fixture.client, config)
    writes = fixture.client.put_count
    monkeypatch.setattr(worker, "_smoke", lambda *args: pytest.fail("unexpected smoke"))
    assert main(start("a")) == 2
    assert "policies.dispatch" in capsys.readouterr().err
    assert fixture.client.put_count == writes


def test_existing_pr_blocks_start(fixture):
    fixture.client.pulls.append({"state": "closed"})
    writes = fixture.client.put_count
    assert main(start("a")) == 2
    assert fixture.client.put_count == writes

def test_legacy_session_and_missing_checklist(tmp_path):
    from madk_core.errors import PolicyViolation
    from madk_core.worker import _checklist

    path = tmp_path / "context.json"
    path.write_text('{"schema_version": "1.0"}')
    assert _checklist(tmp_path, assignment_packet())[0]["passes"] is False
    path.write_text('{"schema_version": "1.0", "checklist_version": "1.0"}')
    with pytest.raises(PolicyViolation, match="acceptance.json"):
        _checklist(tmp_path, assignment_packet())
