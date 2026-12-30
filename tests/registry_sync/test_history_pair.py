"""The inbox and usage index must describe the same local history (Refs #417)."""

import shutil
import sqlite3
from contextlib import closing

import pytest
from test_sync import STAMP, fixture, push, view

from madk_core.registry_sync import PendingSyncError, RegistrySync
from madk_core.registry_sync.__main__ import main
from madk_core.usage_index import UsageIndex


def mixed(root, problem):
    original = RegistrySync(root)
    events = fixture("alpha")
    push(original, "alpha", events[:4], 4)
    assert len(view(original)["usage"]["active_usage"]) == 1
    other = RegistrySync(root / "other")
    batch = events[:4]
    if problem == "older":
        batch = events[:2]
    elif problem == "other-project":
        push(other, "beta", fixture("beta"), 7)
    elif problem == "gap":
        batch = events[:4] + events[6:]
    else:
        # Keep the project, revisions, all event IDs and the final event unchanged.
        batch[2] = (
            3,
            dict(
                events[5][1],
                event_id="alpha-evt-3",
                idempotency_key="alpha-key-3",
                expected_revision=2,
            ),
        )
    push(other, "alpha", batch, batch[-1][0])
    shutil.copyfile(root / "other/usage.sqlite3", root / "usage.sqlite3")
    return original


@pytest.mark.parametrize("problem", ["older", "other-project", "gap", "same-tip"])
def test_reports_reject_mixed_event_files(tmp_path, problem):
    existing = mixed(tmp_path, problem)
    for sync in (existing, RegistrySync(tmp_path)):
        with pytest.raises(ValueError, match="histories differ"):
            view(sync)
        with pytest.raises(ValueError, match="histories differ"):
            sync.suspension_audit(
                "shared-account", [("alpha", 4, "alpha-evt-4")], generated_at=STAMP
            )
        with pytest.raises(ValueError, match="histories differ"):
            sync.recover()


def test_mismatch_stops_watch_before_network_and_cli_redacts(tmp_path, monkeypatch, capsys):
    mixed(tmp_path, "same-tip")
    args = ["--state-dir", str(tmp_path)]
    monkeypatch.setattr("madk_core.device.GhClient.get_json", lambda *_: pytest.fail("network"))
    for action in (
        ["show", "alpha"],
        ["audit-suspension", "shared-account", "--expect", "alpha", "4", "alpha-evt-4"],
        ["watch", "--rounds", "1", "--github-user-id", "1", "--source", "alpha", "org/a", "2"],
    ):
        with pytest.raises(SystemExit) as failure:
            main(args + action)
        assert failure.value.code == 1
        output = capsys.readouterr()
        assert not output.out and "rebuild" in output.err.lower()
        assert all(key not in output.err for key in ("alpha", "shared-account", str(tmp_path)))


def test_only_first_pending_batch_can_explain_an_interrupted_commit(tmp_path):
    sync = RegistrySync(tmp_path)
    events = fixture("alpha")
    push(sync, "alpha", events[:2], 2)
    sync.enqueue("alpha", events[2:3], through_revision=3, synced_at=STAMP)
    sync.enqueue("alpha", events[3:4], through_revision=4, synced_at=STAMP)
    index = UsageIndex(tmp_path / "usage.sqlite3")
    index.ingest("alpha", events[3:4], through_revision=4, synced_at=STAMP)
    with pytest.raises(ValueError, match="histories differ"):
        sync.recover()
    with closing(sqlite3.connect(sync.path)) as db:
        assert db.execute("SELECT count(*) FROM jobs WHERE state='pending'").fetchone() == (2,)
        assert db.execute("SELECT count(*) FROM applied_events").fetchone() == (2,)


def test_partial_pending_batch_cannot_be_a_committed_sqlite_transaction(tmp_path):
    sync = RegistrySync(tmp_path)
    events = fixture("alpha")
    push(sync, "alpha", events[:2], 2)
    sync.enqueue("alpha", events[2:4], through_revision=4, synced_at=STAMP)
    UsageIndex(tmp_path / "usage.sqlite3").ingest(
        "alpha", events[2:3], through_revision=3, synced_at=STAMP
    )
    with pytest.raises(ValueError, match="histories differ"):
        sync.recover()
    with pytest.raises(PendingSyncError):
        view(sync)


def test_new_batch_cannot_legitimize_a_mixed_pair(tmp_path):
    sync = mixed(tmp_path, "gap")
    with pytest.raises(ValueError, match="histories differ"):
        sync.enqueue("alpha", fixture("alpha")[6:], through_revision=7, synced_at=STAMP)
    with closing(sqlite3.connect(sync.path)) as db:
        assert not db.execute("SELECT 1 FROM jobs WHERE state='pending'").fetchone()


def test_restart_with_overlap_and_out_of_order_pending_events(tmp_path):
    sync = RegistrySync(tmp_path)
    events = fixture("alpha")
    push(sync, "alpha", events[:2] + events[4:5], 5)
    batch = list(reversed(events[:5]))
    sync.enqueue("alpha", batch, through_revision=5, synced_at=STAMP)
    sync.enqueue("alpha", events[5:], through_revision=7, synced_at=STAMP)
    UsageIndex(tmp_path / "usage.sqlite3").ingest(
        "alpha", batch, through_revision=5, synced_at=STAMP
    )
    resumed = RegistrySync(tmp_path)
    with pytest.raises(PendingSyncError):
        view(resumed)
    assert resumed.has_pending()
    assert [job["state"] for job in resumed.recover()] == ["applied", "applied"]
    assert not resumed.has_pending()
    assert resumed.recover() == []
    assert view(resumed)["sync"]["cursor"] == 7
    assert len(view(resumed)["usage"]["active_usage"]) == 1
