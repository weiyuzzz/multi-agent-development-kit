"""Cross-run provenance for the administrator's Registry Sync directory."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import jsonschema
import pytest
from test_pull import ALPHA, BETA, ROOT, ReadOnly

from madk_core.registry_sync import RegistrySync
from madk_core.registry_sync.pull import sweep

COPY = ("alpha", "org/alpha", "45")
WHEN = "2026-03-01T00:00:00Z"


class Replacement(ReadOnly):
    """A recreated repository has the same path and history, but a new ID."""

    def get_json(self, path):
        result = super().get_json(path)
        if path == "/repos/org/alpha":
            result["id"] = 45
        return result


def release(client):
    row = dict(
        json.loads(client.data["alpha"][-1]),
        event_type="lease.released",
        event_id="alpha-evt-8",
        aggregate_type="execution_lease",
        aggregate_id="alpha-lease",
        payload={"assignment_id": "alpha-task", "reason": "pr_created"},
        idempotency_key="alpha-key-8",
        expected_revision=7,
    )
    client.data["alpha"].append(json.dumps(row))
    return row


def statuses(root, client, *sources):
    result = sweep(RegistrySync(root), client, 99, sources)
    assert result["authorization"] is False
    return [row["status"] for row in result["projects"]]


def assert_held(root):
    view = RegistrySync(root).report("alpha")
    assert view["sync"]["cursor"] == 7
    assert [r["lease_id"] for r in view["usage"]["active_usage"]] == ["alpha-lease"]


def test_recreated_repository_cannot_release_another_sources_lease(tmp_path):
    first, copy = ReadOnly(), Replacement()
    assert statuses(tmp_path, first, ALPHA) == ["imported"]
    release(copy)
    assert statuses(tmp_path, copy, COPY, BETA) == ["unavailable", "imported"]
    assert_held(tmp_path)
    assert RegistrySync(tmp_path).report("alpha")["sync"]["status"] == "offline"
    assert statuses(tmp_path, first, ALPHA) == ["imported"]
    assert_held(tmp_path)
    release(first)
    assert statuses(tmp_path, first, ALPHA) == ["imported"]
    assert not RegistrySync(tmp_path).report("alpha")["usage"]["active_usage"]


def test_repository_cannot_be_reused_for_another_project_across_sweeps(tmp_path):
    class Moved(ReadOnly):
        def get_json(self, path):
            result = super().get_json(path)
            if path == "/repos/org/beta":
                result["id"] = 10
            return result

    assert statuses(tmp_path, ReadOnly(), ALPHA) == ["imported"]
    assert statuses(tmp_path, Moved(), ("beta", "org/beta", "10")) == ["unavailable"]
    assert RegistrySync(tmp_path).report("beta")["sync"]["cursor"] == 0
    assert statuses(tmp_path, ReadOnly(), BETA) == ["imported"]
    assert_held(tmp_path)


def test_failed_fetch_does_not_pin_a_source(tmp_path):
    client = Replacement()
    client.offline = True
    assert statuses(tmp_path, client, COPY) == ["unavailable"]
    assert statuses(tmp_path, ReadOnly(), ALPHA) == ["imported"]


def test_same_repository_after_rename_and_interrupted_delivery(tmp_path):
    class Renamed(ReadOnly):
        def get_json(self, path):
            result = super().get_json(path.replace("ORG/RENAMED", "org/alpha"))
            if path == "/repos/ORG/RENAMED":
                result["full_name"] = "Org/Renamed"
            return result

        def get_contents(self, repo, path, *, ref):
            assert repo == "ORG/RENAMED"
            return super().get_contents("org/alpha", path, ref=ref)

    rows = list(enumerate(map(json.loads, ReadOnly().data["alpha"]), 1))
    RegistrySync(tmp_path).enqueue(
        "alpha", rows, through_revision=7, synced_at=WHEN, repository_id="10"
    )
    # The first job is still pending when the next sweep starts.
    assert statuses(tmp_path, Replacement(), COPY) == ["unavailable"]
    assert_held(tmp_path)
    assert statuses(tmp_path, Renamed(), ("alpha", "ORG/RENAMED", "10")) == ["imported"]
    assert_held(tmp_path)


@pytest.mark.parametrize("invalid", [10, "", "010", "10.0"])
def test_invalid_binding_is_not_persisted(tmp_path, invalid):
    sync = RegistrySync(tmp_path)
    rows = list(enumerate(map(json.loads, ReadOnly().data["alpha"]), 1))
    with pytest.raises(ValueError, match="source"):
        sync.enqueue("alpha", rows, through_revision=7, synced_at=WHEN, repository_id=invalid)
    assert not sync.recover()
    assert statuses(tmp_path, ReadOnly(), ALPHA) == ["imported"]


def test_local_queue_cannot_extend_a_bound_stream(tmp_path):
    assert statuses(tmp_path, ReadOnly(), ALPHA) == ["imported"]
    sync = RegistrySync(tmp_path)
    with pytest.raises(ValueError, match="source"):
        sync.enqueue("alpha", [(8, release(ReadOnly()))], through_revision=8, synced_at=WHEN)
    assert not sync.recover()
    assert_held(tmp_path)


def test_legacy_input_is_not_silently_adopted(tmp_path):
    sync = RegistrySync(tmp_path)
    rows = list(enumerate(map(json.loads, ReadOnly().data["alpha"]), 1))
    sync.enqueue("alpha", rows, through_revision=7, synced_at=WHEN)
    sync.recover()
    before = sync.path.read_bytes()
    assert_held(tmp_path)
    assert before == sync.path.read_bytes()
    copy = Replacement()
    release(copy)
    assert statuses(tmp_path, copy, COPY, BETA) == ["unavailable", "imported"]
    assert statuses(tmp_path, copy, COPY) == ["unavailable"]
    assert_held(tmp_path)
    sync.enqueue("alpha", rows, through_revision=7, synced_at=WHEN)
    assert sync.recover()[0]["state"] == "applied"


def test_binding_and_inbox_roll_back_together(tmp_path):
    sync = RegistrySync(tmp_path)
    with closing(sqlite3.connect(sync.path)) as db:
        db.execute(
            "CREATE TRIGGER fail BEFORE INSERT ON jobs BEGIN SELECT RAISE(ABORT,'full'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="full"):
            statuses(tmp_path, Replacement(), COPY)
        assert db.execute("PRAGMA user_version").fetchone() == (1,)
        db.execute("DROP TRIGGER fail")
    assert statuses(tmp_path, ReadOnly(), ALPHA) == ["imported"]
    with closing(sqlite3.connect(sync.path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (2,)
        db.row_factory = sqlite3.Row
        row = dict(db.execute("SELECT * FROM github_sources").fetchone())
        assert row == {"project_id": "alpha", "repository_id": "10"}
        schema = ROOT / "schemas/registry-sync/github-source.schema.json"
        jsonschema.validate(row, json.loads(schema.read_text()))


def test_competing_first_batches_have_one_durable_source(tmp_path):
    sync = RegistrySync(tmp_path)
    rows = list(enumerate(map(json.loads, ReadOnly().data["alpha"]), 1))
    barrier = Barrier(2)

    def submit(source):
        other = RegistrySync(tmp_path)
        barrier.wait(timeout=10)
        try:
            other.enqueue("alpha", rows, through_revision=7, synced_at=WHEN, repository_id=source)
        except ValueError as exc:
            assert "source" in str(exc)
            return None
        return source

    with ThreadPoolExecutor(max_workers=2) as pool:
        (winner,) = filter(None, pool.map(submit, ["10", "45"]))
    assert len(sync.recover()) == 1
    client, source = (Replacement(), COPY) if winner == "10" else (ReadOnly(), ALPHA)
    release(client)
    assert statuses(tmp_path, client, source) == ["unavailable"]
    assert_held(tmp_path)
