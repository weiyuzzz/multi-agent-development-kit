"""Legacy owner cancellation is not a transfer, review or release of a started lease."""

import base64
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest

from madk_core import github_cancel as recovery
from madk_core.decisions import _closed, gate
from madk_core.errors import PolicyViolation
from madk_core.historical import cancelled
from madk_core.models import OwnershipEvent
from madk_core.overview.github import _project
from madk_core.usage_index.supervised import supervised_reviews


REPO, CODE = "alice/control", "alice/demo"
BEFORE, AFTER = "b" * 40, "f" * 40
OWNER = {"id": 3, "login": "alice"}
PATH = ".madk/events/partitions/segment-000001.json"


def event(kind, category, actor, key, token, data):
    return OwnershipEvent.create(
        project_id="demo", event_type=kind, aggregate_type=category, aggregate_id=key,
        actor_id=actor, payload=data, idempotency_key=token,
    ).to_dict()


class Fixture:
    def __init__(self):
        self.project_repository = REPO
        self.project_branch = self.head = BEFORE
        self.client = self
        self.requests = []
        self.events = []
        self.outcomes = {}
        self.packets = {}
        self.docs = {}
        self.responses = {}
        for ref in (BEFORE, AFTER):
            self.responses[f"/repos/{REPO}/git/trees/{ref}"] = dict(truncated=False, tree=[
                dict(path=f".madk/{name}.json", type="blob", mode="100644")
                for name in ("project", "agents")
            ])
        self.files = {}
        self.writes = 0
        self.manifest = dict(project_id="demo", partition_size_limit_bytes=256000)
        self.registry = {"agents": [
            dict(agent_id="old", status="disabled", account_id="a"),
            dict(agent_id="now", status="enabled", account_id="b"),
            dict(agent_id="w", status="enabled", account_id="c"),
        ]}
        for n in (1, 2, 3):
            self.add(n)
        self.plan = dict(repository=REPO, revision=BEFORE, project_id="demo",
                         requests=self.requests[:2])
        self.cfg = dict(project_id="demo", leader={"agent_id": "now"}, policies={
            "dispatch": dict(version="1.0", paused=True, outcomes=self.outcomes),
        })
        self.part = dict(state="open", partition_id="segment-000001", events=self.events)
        for repo in (REPO, CODE):
            self.responses["/repos/" + repo] = dict(
                full_name=repo, private=repo == REPO, archived=False, default_branch="main",
                permissions=dict(admin=True, push=True), owner=dict(OWNER, type="User"),
            )
        self.responses["/user"] = OWNER.copy()

    def add(self, n):
        issue, key, sid, hid = f"{CODE}#{n}", f"a{n}", f"s{n}", f"h{n}"
        branch, sha = f"old/{n}", str(n) * 40
        self.requests.append(dict(
            issue_ref=issue, assignment_id=key, stopped_session=sid, handoff_id=hid,
            checkpoint_commit=sha, pull_number=n+10, evidence_comment_id=n+20,
            cleanup_confirmed=True,
        ))
        task = dict(issue_ref=issue, assignment_type="active", preferred_worker_agent_id="w",
                    points=1, branch=branch)
        self.packets[key] = dict(task, assignment_id=key, created_by_leader="old",
                                 project_id="demo", dependencies=[])
        binding = dict(agent_id="w", account_id="c", session_id=sid)
        proof = dict(issue_ref=issue, branch=branch, handoff_id=hid, from_session_id=sid,
                     checkpoint_commit=sha)
        self.docs[hid] = dict(proof, assignment_id=key, checkpoint_pushed=True, project_id="demo")
        self.events.extend([
            event("assignment.created", "assignment", "old", key, f"assignment:{key}:published", task),
            event("session.registered", "session", "w", sid, f"session:{sid}:registered", binding),
            event("assignment.handed_off", "assignment", "w", key, f"handoff:{hid}:recorded", proof),
        ])
        self.outcomes[issue] = dict(goal="retired", scope=["old"], acceptance_criteria=["done"],
                                    budget=1, spent=0, stalled=0, simulation_rounds=0,
                                    forecast_rises=0, state="ready", split=None)
        root = f"/repos/{CODE}"
        self.responses[root+f"/pulls/{n+10}"] = dict(
            number=n+10, merged=False, state="closed",
            head=dict(repo={"full_name": CODE}, sha=sha, ref=branch))
        self.responses[root+f"/git/matching-refs/heads/old%2F{n}"] = []
        self.responses[root+f"/issues/{n}"] = dict(
            number=n, state="open", labels=[{"name": "superseded"}, {"name": "stage:blocked"}])
        self.responses[root+f"/issues/comments/{n+20}"] = dict(
            id=n+20, user=OWNER, body=sha, issue_url=f"https://api.github.com{root}/issues/{n}")
        self.files[f".madk/sessions/{sid}.json"] = dict(binding, project_id="demo")

    def read(self, client, repo, rev):
        assert client is self and repo == REPO
        cfg, part = self.cfg, self.part
        if rev == AFTER:
            cfg, part = self.files[recovery.CONFIG], self.files[PATH]
        return self, cfg, self.registry, self.manifest, part, part["events"]

    def get_assignment_packet(self, issue, key, **kwargs):
        return self.packets[key]

    def get_handoff_report(self, key):
        return self.docs[key]

    def delivery_repository(self, packet, cfg):
        return CODE

    def _inspect_marker_comments(self, *args):
        return dict(comment_ids=[9], equivalent_comment_ids=[9])

    def get_contents(self, repo, path, *, ref):
        assert repo == REPO and ref == BEFORE
        return SimpleNamespace(content=json.dumps(self.files[path]))

    def get_json(self, path, *, params=None):
        if "/git/trees/" in path:
            assert params == {"recursive": "1"}
        if path == f"/repos/{REPO}/commits/main":
            return {"sha": self.head}
        return self.responses[path]

    def request_json(self, method, path, *, payload):
        assert (method, path) == ("POST", "/graphql")
        arg = payload["variables"]["input"]
        assert arg["expectedHeadOid"] == self.head == BEFORE
        assert arg["branch"] == dict(repositoryNameWithOwner=REPO, branchName="main")
        changes = arg["fileChanges"]["additions"]
        assert {c["path"] for c in changes} == {recovery.CONFIG, PATH}
        self.writes += 1
        for f in changes:
            self.files[f["path"]] = json.loads(base64.b64decode(f["contents"]))
        self.responses[f"/repos/{REPO}/commits/{AFTER}"] = dict(
            sha=AFTER, author=OWNER, parents=[{"sha": BEFORE}],
            files=[dict(filename=f["path"], status="modified") for f in changes])
        self.head = AFTER
        return {"data": {"createCommitOnBranch": {"commit": {"oid": AFTER}}}}


@pytest.fixture
def repo(monkeypatch):
    r = Fixture()
    monkeypatch.setattr(recovery, "_read_documents", r.read)
    return r


def apply(repo):
    preview = recovery.cancel(repo, repo.plan)
    assert preview["status"] == "preview" and repo.writes == 0
    return recovery.cancel(repo, repo.plan, preview["confirm"])


@pytest.mark.parametrize("name", ["agents", "project"])
@pytest.mark.parametrize("suffix", ["yml", "yaml"])
def test_shadowed_json_cannot_authorize_or_verify(repo, name, suffix):
    digest = recovery.cancel(repo, repo.plan)["confirm"]
    before = repo.responses[f"/repos/{REPO}/git/trees/{BEFORE}"]["tree"]
    before.append({"path": f".madk/{name}.{suffix}"})
    for confirm in (None, digest):
        with pytest.raises(PolicyViolation, match="regular JSON"):
            recovery.cancel(repo, repo.plan, confirm)
    assert repo.writes == 0
    shadow = before.pop()
    apply(repo)
    repo.responses[f"/repos/{REPO}/git/trees/{AFTER}"]["tree"].append(shadow)
    with pytest.raises(PolicyViolation, match="regular JSON"):
        recovery.cancel(repo, repo.plan, verify=True)
    assert repo.writes == 1


def test_incomplete_or_indirect_configuration_blocks_cancellation(repo):
    tree = repo.responses[f"/repos/{REPO}/git/trees/{BEFORE}"]
    tree["truncated"] = True
    with pytest.raises(PolicyViolation, match="incomplete"):
        recovery.cancel(repo, repo.plan)
    tree["truncated"] = False
    tree["tree"][0]["mode"] = "120000"
    with pytest.raises(PolicyViolation, match="regular JSON"):
        recovery.cancel(repo, repo.plan)
    tree["tree"].pop(0)
    with pytest.raises(PolicyViolation, match="regular JSON"):
        recovery.cancel(repo, repo.plan)
    assert repo.writes == 0


def test_atomic_and_terminal(repo):
    result = apply(repo)
    assert result["released"] == ["alice/demo#1", "alice/demo#2"]
    assert recovery.cancel(repo, repo.plan, verify=True) == result
    assert repo.writes == 1
    cfg = repo.files[recovery.CONFIG]
    assert cfg["policies"]["dispatch"]["paused"]
    assert [v["state"] for v in cfg["policies"]["dispatch"]["outcomes"].values()] == [
        "deferred", "deferred", "ready"]
    events = repo.files[PATH]["events"]
    assert events[:-2] == repo.events
    schema = json.loads(Path("schemas/event.schema.json").read_text())
    for e in events[-2:]:
        jsonschema.validate(e, schema)
    assert _closed(events, "now") == cancelled(events) == {"a1", "a2"}
    assert supervised_reviews(events)[0] == {"a3"}
    view = _project(cfg, repo.registry, repo.packets, events)
    assert [r["status"] for r in view["assignments"]] == ["cancelled", "cancelled", "handed_off"]
    with pytest.raises(PolicyViolation):
        recovery.cancel(repo, repo.plan, "again")
    assert repo.writes == 1


@pytest.mark.parametrize("change", [
    lambda r: r.responses["/user"].update(id=42),
    lambda r: r.responses["/repos/"+REPO].update(private=False),
    lambda r: r.responses["/repos/"+CODE+"/pulls/12"].update(merged=True),
    lambda r: r.responses["/repos/"+CODE+"/pulls/12"]["head"].update(sha=BEFORE),
    lambda r: r.responses["/repos/"+CODE+"/issues/2"].update(labels=[]),
    lambda r: r.responses["/repos/"+CODE+"/issues/comments/22"].update(body="missing"),
    lambda r: r.responses["/repos/"+CODE+"/git/matching-refs/heads/old%2F2"].append(
        {"ref": "refs/heads/old/2"}),
    lambda r: r.requests[1].update(stopped_session="s1"),
    lambda r: r.requests[1].update(cleanup_confirmed=False),
    lambda r: r.docs["h2"].update(acceptance_checklist=[]),
    lambda r: r.files[".madk/sessions/s2.json"].update(agent_id="other"),
    lambda r: r.outcomes["alice/demo#2"].update(state="accepted"),
    lambda r: r.registry["agents"][0].update(status="enabled"),
    lambda r: r.events[3]["payload"].update(baseline="managed"),
    lambda r: r.events.append(deepcopy(r.events[4])),
    lambda r: r.events.append(event("assignment.started", "assignment", "w", "a2", "s", {})),
    lambda r: r.manifest.update(partition_size_limit_bytes=10),
    lambda r: setattr(r, "head", AFTER),
])
def test_fail_closed_even_if_only_second_item_changed(repo, change):
    digest = recovery.cancel(repo, repo.plan)["confirm"]
    change(repo)
    with pytest.raises(PolicyViolation):
        recovery.cancel(repo, repo.plan, digest)
    assert not repo.writes


def test_uncertain_write_readback_and_tamper(repo, monkeypatch):
    digest = recovery.cancel(repo, repo.plan)["confirm"]
    original = repo.request_json
    def timeout(*args, **kwargs):
        original(*args, **kwargs)
        raise TimeoutError
    monkeypatch.setattr(repo, "request_json", timeout)
    with pytest.raises(TimeoutError):
        recovery.cancel(repo, repo.plan, digest)
    assert recovery.cancel(repo, repo.plan, verify=True)["status"] == "verified"
    assert repo.writes == 1
    events = repo.files[PATH]["events"]
    events[-1]["payload"]["stopped_session"] = "wrong"
    with pytest.raises(PolicyViolation):
        _closed(events, "now")
    with pytest.raises(PolicyViolation):
        recovery.cancel(repo, repo.plan, verify=True)


@pytest.mark.parametrize("field,value", [
    ("actor_id", "now"), ("aggregate_id", "handoff-a1"),
    ("expected_revision", 111), ("project_id", "other"),
    ("idempotency_key", "unverified"),
])
def test_invalid_owner_receipt_cannot_release(repo, field, value):
    apply(repo)
    events = repo.files[PATH]["events"]
    events[-2][field] = value
    with pytest.raises(PolicyViolation):
        _closed(events, "now")


def test_preview_changed_or_wrong_confirmation_has_no_effect(repo):
    digest = recovery.cancel(repo, repo.plan)["confirm"]
    with pytest.raises(PolicyViolation, match="confirmation mismatch"):
        recovery.cancel(repo, repo.plan, "wrong")
    repo.responses["/repos/" + CODE + "/issues/comments/21"]["body"] += " changed"
    with pytest.raises(PolicyViolation, match="confirmation mismatch"):
        recovery.cancel(repo, repo.plan, digest)
    assert repo.writes == 0


def test_cancelled_issue_cannot_be_redispatched_even_if_reset(repo):
    apply(repo)
    packet = repo.packets["a1"]
    repo.cfg["policies"]["dispatch"]["paused"] = False
    packet.update(goal="retired", scope=["old"], acceptance_criteria=["done"], tests=["check"], delivery=["PR"])
    with pytest.raises(PolicyViolation, match="cancelled outcome"):
        gate(repo.cfg, packet, repo.files[PATH]["events"])


def test_late_activity_and_wrong_stop_are_rejected(repo):
    apply(repo)
    events = repo.files[PATH]["events"]
    events.append(event("assignment.started", "assignment", "w", "a1", "late", {}))
    with pytest.raises(PolicyViolation):
        _closed(events, "now")
    events.pop()
    events[-2]["payload"]["cleanup_confirmed"] = False
    with pytest.raises(PolicyViolation):
        supervised_reviews(events)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(events[-2], json.loads(Path("schemas/event.schema.json").read_text()))
