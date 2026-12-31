"""Exercise the actual lifecycle writers, then expose only pinned management reads."""

import json
from copy import deepcopy
from pathlib import Path

import jsonschema
import pytest
import test_goal_lifecycle as flow
from test_goal_lifecycle import LEADER, PROJECT, SHA, WORKER_B_CREDENTIAL, A, host, install
from test_goal_lifecycle import managed as managed_fixture
from test_leader_transfer import approve
from test_leader_transfer import stopped as stopped_fixture

from madk_core.github_client import GitHubFile
from madk_core.leader_transfer import transfer
from madk_core.usage_ledger import receipts

managed = managed_fixture
stopped = stopped_fixture
HEAD = "f" * 40


class Pinned:
    def __init__(self, adapter):
        self.remote = adapter.client
        self.meta = {
            "full_name": PROJECT,
            "id": 7,
            "permissions": {"admin": True},
            "private": True,
            "visibility": "private",
            "default_branch": "main",
        }
        self.reads = []
        self.change = {}

    def get_json(self, path, *, params=None):
        root = "/repos/" + PROJECT
        if path == root:
            assert params is None
            return self.meta | (self.change if self.reads else {})
        if path.startswith(root + "/git/ref/heads/"):
            branch = path.split("/heads/")[1]
            head = "a" * 40 if self.reads and self.change.get("moved") else HEAD
            return {"ref": "refs/heads/" + branch, "object": {"type": "commit", "sha": head}}
        assert path == root + "/contents/.madk/assignments" and params == {"ref": HEAD}
        return [
            {"type": "file", "name": name.split("/")[-1]}
            for repo, name in self.remote.files
            if repo == PROJECT and name.startswith(".madk/assignments/")
        ]

    def get_contents(self, repo, path, *, ref):
        assert repo == PROJECT and ref == HEAD and "agents" not in path
        self.reads.append(path)
        return self.remote.get_contents(repo, path, ref=ref)


def review(adapter, **options):
    return receipts.review(Pinned(adapter), PROJECT, "project-a", enabled=True, **options)


def complete(adapter, args, key, sid, *, reject=False):
    flow.release(adapter, key, sid)
    args.assignment_id, args.checkpoint, args.spent = key, SHA, 3
    args.feedback = "Fix the missing validation" if reject else ""
    args.decision = [["AC-0", "rejected" if reject else "accepted", "ci", sid]]
    if not reject:
        adapter.client.pr.update(state="closed", merged_at="now", merged=True)
    assert host.decide(adapter, LEADER, args)["status"] == ("rework" if reject else "accepted")


def send(adapter, args, sid, monkeypatch, markers):
    key = host.cycle(adapter, LEADER, args)["assignment_id"]
    packet = adapter.get_assignment_packet(A, key)
    original = flow.handoff_report
    with monkeypatch.context() as patch:
        patch.setattr(
            flow, "handoff_report", lambda: dict(original(), completed=["private-note", *markers])
        )
        flow.submit(adapter, packet, sid)
    return key


def markers(tokens, letter="b"):
    return [f"Codex turn tokens (input + output): {tokens}", f"Goal turns 2 evidence {letter * 64}"]


def test_disabled_and_unreported(managed, capsys):
    adapter, args = managed
    assert receipts.review(None, None, None) == {"status": "disabled"}
    receipts.main(["--repository", PROJECT, "--project", "project-a"])
    assert json.loads(capsys.readouterr().out) == {"status": "disabled"}
    host.cycle(adapter, LEADER, args)
    result = review(adapter)
    assert result["pending"] == {"attempts": 1, "measured": 0, "reported_tokens": None}
    assert result["outcomes"][0]["rows"] == [
        {"status": "open", "stage": "execution", "released": False, "tokens": None}
    ]


def test_rework_remains_pending_until_accepted(managed, monkeypatch, capsys):
    adapter, args = managed
    cfg = adapter.load_project_config()
    cfg["policies"]["outcome_control"]["tasks"][A]["workers"] = ["worker-a"]
    install(adapter.client, cfg)
    key = send(adapter, args, "session-one", monkeypatch, markers(23))
    assert review(adapter)["pending"]["reported_tokens"] == 23
    complete(adapter, args, key, "session-one", reject=True)
    assert review(adapter)["outcomes"][0]["rows"][0]["status"] == "rejected"
    second = send(adapter, args, "session-two", monkeypatch, markers(42, "c"))
    assert review(adapter)["pending"]["reported_tokens"] == 65
    complete(adapter, args, second, "session-two")
    before = deepcopy(adapter.client.files)
    result = review(adapter)
    assert result["accepted"] == {"attempts": 2, "measured": 2, "reported_tokens": 65}
    assert result["pending"] == {"attempts": 0, "measured": 0, "reported_tokens": 0}
    (item,) = result["outcomes"]
    assert item["accepted"] and item["rows"] == [
        {"tokens": 23, "stage": "execution", "released": True, "status": "rejected"},
        {"tokens": 42, "stage": "rework", "released": True, "status": "accepted"},
    ]
    assert result == review(adapter, revision=HEAD)
    cli = ["--enable", "--repository", PROJECT, "--project", "project-a"]
    monkeypatch.setattr(receipts, "GhClient", lambda **kwargs: Pinned(adapter))
    for summary in (False, True):
        receipts.main(cli + (["--summary"] if summary else []))
        raw = capsys.readouterr().out
        assert not any(
            s in raw
            for s in [PROJECT, "private", "session-", key, second, "b" * 64, HEAD, A, "project-a"]
        )
        actual = json.loads(raw)
        assert actual == (
            {k: v for k, v in result.items() if k != "outcomes"} if summary else result
        )
        schema = Path("schemas/usage-ledger/receipts-v1.json")
        jsonschema.validate(actual, json.loads(schema.read_text()))
    assert adapter.client.files == before


def test_handoff_followed_by_takeover(stopped, monkeypatch):
    adapter, args, _ = stopped
    assert review(adapter)["outcomes"][0]["rows"][0]["status"] == "handoff"
    approve(stopped)
    key = transfer(adapter, LEADER, args)["assignment_id"]
    packet = adapter.get_assignment_packet(A, key)
    original = flow.handoff_report
    monkeypatch.setattr(flow, "handoff_report", lambda: dict(original(), completed=markers(37)))
    flow.submit(adapter, packet, "session-next", WORKER_B_CREDENTIAL)
    complete(adapter, args, key, "session-next")
    result = review(adapter)
    assert result["accepted"] == {"attempts": 2, "measured": 1, "reported_tokens": 37}
    first, second = result["outcomes"][0]["rows"]
    assert first["tokens"] is None and first["released"] and first["status"] == "handoff"
    assert second["status"] == "accepted" and second["tokens"] == 37


@pytest.mark.parametrize(
    "bad",
    [
        {"visibility": "public"},
        {"private": False},
        {"permissions": {"admin": False}},
        {"full_name": "wrong/repo"},
    ],
)
def test_admin_and_private_required_before_reads(managed, bad):
    client = Pinned(managed[0])
    client.meta.update(bad)
    with pytest.raises(ValueError):
        receipts.review(client, PROJECT, "project-a", enabled=True)
    assert not client.reads


@pytest.mark.parametrize(
    "change",
    [{"permissions": {"admin": False}}, {"id": 8}, {"default_branch": "changed"}, {"moved": True}],
)
def test_authority_rechecked_before_output(managed, change):
    adapter, args = managed
    host.cycle(adapter, LEADER, args)
    client = Pinned(adapter)
    client.change = change
    with pytest.raises(ValueError):
        receipts.review(client, PROJECT, "project-a", enabled=True)
    assert client.reads


@pytest.mark.parametrize(
    "lines,expected",
    [
        ([], None),
        (markers("unknown"), None),
        (markers(0), 0),
        (markers(32)[:1], None),
        (markers(10)[1:], None),
    ],
)
def test_missing_evidence_is_not_zero(lines, expected):
    assert receipts._usage(lines, set()) == expected


@pytest.mark.parametrize(
    "lines",
    [
        markers(-1),
        markers(2**53),
        markers("01"),
        markers(1) + markers(1)[:1],
        markers(1) + markers(1)[1:],
        ["Goal turns 1 evidence invalid"],
    ],
)
def test_ambiguous_markers(lines):
    with pytest.raises(ValueError):
        receipts._usage(lines, set())


def test_repeated_goal_digest_rejected(managed, monkeypatch):
    adapter, args = managed
    first = send(adapter, args, "s1", monkeypatch, markers(10))
    complete(adapter, args, first, "s1", reject=True)
    send(adapter, args, "s2", monkeypatch, markers(10))
    with pytest.raises(ValueError):
        review(adapter, summary=True)


@pytest.mark.parametrize(
    "change", ["duplicate", "tamper", "session", "decision", "removed", "project", "revision"]
)
def test_inconsistent_source_never_prints_partial_data(managed, change, monkeypatch, capsys):
    adapter, args = managed
    key = send(adapter, args, "s1", monkeypatch, markers(11))
    complete(adapter, args, key, "s1")
    path = (PROJECT, ".madk/deliveries/" + key + ".json")
    blob = adapter.client.files[path]
    if change == "removed":
        del adapter.client.files[path]
    if change == "duplicate":
        adapter.client.files[path] = GitHubFile(
            '{"completed":["private"],' + blob.content.lstrip()[1:], blob.sha
        )
    if change == "tamper":
        adapter.client.files[path] = GitHubFile(
            blob.content.replace("output): 11", "output): 12"), blob.sha
        )
    if change == "session":
        doc = json.loads(blob.content)
        doc["from_session_id"] = "wrong"
        adapter.client.files[path] = GitHubFile(json.dumps(doc), blob.sha)
    if change == "decision":
        cfg = adapter.load_project_config()
        cfg["policies"]["outcome_control"]["batches"][-1]["decisions"][0]["sha"] = "c" * 40
        install(adapter.client, cfg)
    client = Pinned(adapter)
    monkeypatch.setattr(receipts, "GhClient", lambda **kwargs: client)
    with pytest.raises(SystemExit) as error:
        receipts.main(
            [
                "--enable",
                "--repository",
                PROJECT,
                "--project",
                "other" if change == "project" else "project-a",
                "--revision",
                "0" * 40 if change == "revision" else HEAD,
            ]
        )
    assert error.value.code == 2
    output = capsys.readouterr()
    assert not output.out and "private" not in output.err and key not in output.err
    if change == "revision":
        assert not client.reads


def test_release_after_takeover_cannot_authorize_it(stopped):
    adapter, args, _ = stopped
    approve(stopped)
    transfer(adapter, LEADER, args)
    cfg = adapter.load_project_config()
    events = adapter.read_events()
    pinned = receipts.GitHubProjectAdapter(Pinned(adapter), PROJECT, project_branch=HEAD)
    packets = receipts._packets(pinned, cfg)
    receipts._history(cfg, packets, events)
    release = next(e for e in events if e["event_type"] == "lease.released")
    events.remove(release)
    events.append(release)
    with pytest.raises(ValueError):
        receipts._history(cfg, packets, events)


def test_duplicate_nested_project_fields_rejected():
    pytest.importorskip("yaml")
    receipts._check_yaml("policies:\n  lifecycle: {}")
    with pytest.raises(ValueError):
        receipts._check_yaml("policies:\n  lifecycle: {}\n  lifecycle: {}")


def test_zero_and_missing_receipts_have_different_coverage():
    rows = [{"tokens": None}, {"tokens": 0}]
    assert receipts._rollup(rows) == {"attempts": 2, "measured": 1, "reported_tokens": 0}
    assert receipts._rollup(rows[:1]) == {"attempts": 1, "measured": 0, "reported_tokens": None}


def test_legacy_unicode_note_matches_partition_review(managed):
    adapter, args = managed
    host.cycle(adapter, LEADER, args)
    expected = review(adapter)
    events = adapter.read_events()
    events[0]["payload"]["note"] = "第一行\u2028第二行"
    text = "\n".join(json.dumps(event, ensure_ascii=False) for event in events)
    files = adapter.client.files
    del files[PROJECT, ".madk/events/manifest.json"]
    files[PROJECT, ".madk/events/events.jsonl"] = GitHubFile(text, "legacy")
    assert review(adapter) == expected
