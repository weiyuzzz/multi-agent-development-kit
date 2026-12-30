"""Ownership history must mean the same thing before and after migration."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from test_github_adapter import PROJECT_REPOSITORY as REPO
from test_github_adapter import FakeGitHubClient, ownership_event

from madk_core.cli import main
from madk_core.errors import ConflictError, PolicyViolation
from madk_core.event_store import JsonlEventStore
from madk_core.github_adapter import GitHubProjectAdapter
from madk_core.github_client import GitHubFile

LOG = ".madk/events/events.jsonl"
MANIFEST = ".madk/events/manifest.json"


@pytest.mark.parametrize("ending", [b"", b"\n", b"\r\n", b"\r", b"  "])
def test_append_preserves_last_record_and_reopens(tmp_path, ending):
    path = tmp_path / "events.jsonl"
    first, second = ownership_event("a", "1"), ownership_event("b", "2")
    original = json.dumps(first).encode() + ending
    path.write_bytes(original)
    store = JsonlEventStore(path)
    with pytest.raises(ConflictError):
        store.append(second, expected_revision=0)
    assert path.read_bytes() == original
    assert store.append(second, expected_revision=1) == 2
    written = path.read_bytes()
    assert written.startswith(original)
    assert written.count(b"\n") == 2
    assert main(["validate-events", str(path)]) == 0
    assert JsonlEventStore(path).read_all() == [first, second]
    assert store.append(second, expected_revision=1) == 2
    assert path.read_bytes() == written


def test_unicode_inside_strings_is_not_a_record_boundary(tmp_path):
    rows = [
        ownership_event(str(k), str(k), payload_text="开始" + sep + "结束")
        for k, sep in enumerate(("\u0085", "\u2028", "\u2029", "\n"))
    ]
    text = "\r\n\n".join(json.dumps(row, ensure_ascii=False) for row in rows)
    path = tmp_path / "events.jsonl"
    path.write_bytes(text.encode())
    assert JsonlEventStore(path).read_all() == rows
    client = FakeGitHubClient()
    client.files[REPO, LOG] = GitHubFile(text, "legacy")
    adapter = GitHubProjectAdapter(client, REPO)
    assert adapter.read_events() == rows
    assert adapter.migrate_event_log()["event_count"] == len(rows)
    assert adapter.read_events() == rows
    assert client.files[REPO, LOG].content == text


INVALID = [
    '"event_id":"private-note"',
    r'"ev\u0065nt_id":"a"',
    r'"extra":{"key":1,"k\u0065y":2}',
    '"extra":NaN',
    '"extra":Infinity',
    '"extra":-Infinity',
    '"extra":1e999',
]


def corrupt(text, field):
    return "{" + field + "," + text[1:]


@pytest.mark.parametrize("field", INVALID)
def test_ambiguous_history_cannot_be_appended_or_migrated(tmp_path, capsys, field):
    path = tmp_path / "events.jsonl"
    text = "\r\n" + corrupt(json.dumps(ownership_event("a", "1")), field)
    path.write_bytes(text.encode())
    assert main(["validate-events", str(path)]) == 2
    error = capsys.readouterr().err
    assert "line 2" in error and "private-note" not in error
    with pytest.raises(ValueError):
        JsonlEventStore(path).append(ownership_event("b", "2"))
    assert path.read_bytes() == text.encode()
    client = FakeGitHubClient()
    client.files[REPO, LOG] = GitHubFile(text, "legacy")
    adapter = GitHubProjectAdapter(client, REPO)
    for operation in (adapter.read_events, adapter.migrate_event_log):
        with pytest.raises(PolicyViolation, match="line 2") as failure:
            operation()
        assert "private-note" not in str(failure.value)
    assert client.put_count == 0


@pytest.mark.parametrize("target", ["manifest", "partition"])
@pytest.mark.parametrize("field", ['"project_id":"private-note"', *INVALID[2:]])
def test_invalid_v2_history_stops_reads_and_writes(target, field):
    client = FakeGitHubClient()
    adapter = GitHubProjectAdapter(client, REPO)
    adapter._append_event(ownership_event("a", "1"))
    key = (REPO, MANIFEST)
    if target == "partition":
        part = json.loads(client.files[key].content)["active_partition_id"]
        key = (REPO, f".madk/events/partitions/{part}.json")
    blob = client.files[key]
    client.files[key] = GitHubFile(corrupt(blob.content, field), blob.sha)
    before = client.put_count
    with pytest.raises(PolicyViolation, match="invalid JSON") as failure:
        adapter.read_events()
    assert "private-note" not in str(failure.value)
    with pytest.raises(PolicyViolation):
        adapter._append_event(ownership_event("b", "2"))
    assert client.put_count == before


def test_non_finite_append_rejected_before_migration_or_local_write(tmp_path):
    bad = ownership_event("a", "1")
    bad["payload"]["amount"] = float("inf")
    path = tmp_path / "events.jsonl"
    path.write_bytes(b"")
    with pytest.raises(ValueError):
        JsonlEventStore(path).append(bad)
    assert not path.read_bytes()
    client = FakeGitHubClient()
    with pytest.raises(ValueError):
        GitHubProjectAdapter(client, REPO)._append_event(bad)
    assert client.put_count == 0


def test_truncated_tail_is_not_a_missing_delimiter(tmp_path):
    path = tmp_path / "events.jsonl"
    original = json.dumps(ownership_event("a", "1")).encode()[:-1]
    path.write_bytes(original)
    with pytest.raises(ValueError, match="line 1"):
        JsonlEventStore(path).append(ownership_event("b", "2"))
    assert path.read_bytes() == original


def test_two_writers_compete_for_an_unterminated_last_record(tmp_path):
    path = tmp_path / "events.jsonl"
    first = ownership_event("a", "1")
    path.write_text(json.dumps(first), encoding="utf-8")
    start = Barrier(2)

    def append(key):
        start.wait(timeout=10)
        try:
            return JsonlEventStore(path).append(ownership_event(key, key), expected_revision=1)
        except ConflictError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(append, ("b", "c")))
    assert results.count(2) == results.count(None) == 1
    key = ("b", "c")[results.index(2)]
    assert JsonlEventStore(path).read_all() == [first, ownership_event(key, key)]
