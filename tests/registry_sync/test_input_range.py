"""One invalid project must not strand other projects behind its queued batch."""

import json

import pytest
from test_pull import ALPHA, BETA
from test_registry_watch import Tracked
from test_sync import STAMP, fixture, push, quota, view

from madk_core.registry_sync import PendingSyncError, RegistrySync
from madk_core.registry_sync.pull import sweep, watch
from madk_core.usage_index import UsageIndex

EARLY = "0001-01-01T00:00:00+00:01"
LATE = "9999-12-31T23:59:59-00:01"


@pytest.mark.parametrize("field,stamp", [("occurred_at", EARLY), ("recorded_at", LATE)])
def test_recover_rejects_whole_bad_batch_and_accepts_correction(tmp_path, field, stamp):
    sync = RegistrySync(tmp_path)
    alpha = fixture("alpha")
    push(sync, "alpha", alpha[:5], 5)
    original = view(sync)["usage"]["active_usage"]
    assert len(original) == 1
    # Revision 6 would be committed if the invalid revision 7 did not roll it back.
    bad = [alpha[5], (7, dict(alpha[6][1], **{field: stamp}))]
    sync.enqueue("alpha", bad, through_revision=7, synced_at=STAMP)
    sync.enqueue("beta", fixture("beta"), through_revision=7, synced_at=STAMP)

    resumed = RegistrySync(tmp_path)
    outcomes = resumed.recover()
    assert [o["state"] for o in outcomes] == ["rejected", "applied"]
    assert stamp not in outcomes[0]["error"]
    assert not resumed.has_pending()
    assert view(resumed)["sync"]["cursor"] == 5
    assert view(resumed)["usage"]["active_usage"] == original
    assert view(resumed, "beta")["sync"]["cursor"] == 7
    push(resumed, "alpha", alpha, 7)
    push(resumed, "alpha", alpha, 7)
    assert RegistrySync(tmp_path).recover() == []
    assert view(resumed)["sync"]["cursor"] == 7
    assert len(view(resumed)["usage"]["active_usage"]) == 1
    audit = resumed.suspension_audit(
        "shared-account",
        [("alpha", 7, "alpha-evt-7"), ("beta", 7, "beta-evt-7")],
        generated_at=STAMP,
    )
    assert audit["status"] == "blocked"
    assert "rejected_input" in audit["projects"][0]["reasons"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("occurred_at", LATE),
        ("recorded_at", EARLY),
        ("observed_at", EARLY),
        ("received_at", LATE),
        ("observed_at", "2026-02-01T10:10:00.1234567Z"),
        pytest.param("remaining_percent", 10**400, id="oversized-quota"),
    ],
)
@pytest.mark.parametrize("continuous", [False, True])
def test_bad_source_does_not_prevent_peer_catchup(tmp_path, field, value, continuous):
    client = Tracked()
    sync = RegistrySync(tmp_path)
    sources = [ALPHA, BETA]
    rounds = watch(sync, client, 99, sources)

    def statuses():
        result = next(rounds) if continuous else sweep(sync, client, 99, sources)
        assert result["authorization"] is False
        return [p["status"] for p in result["projects"]]

    original = client.data.copy()
    for project in original:
        client.data[project] = original[project][:5]
    assert statuses() == ["imported", "imported"]
    row = json.loads(original["alpha"][6])
    target = row if field in ("occurred_at", "recorded_at") else row["payload"]
    target[field] = value
    client.data["alpha"] = original["alpha"][:6] + [json.dumps(row)]
    client.data["beta"] = original["beta"]
    client.heads.update({"org/alpha": "b" * 40, "org/beta": "c" * 40})
    assert statuses() == ["unavailable", "imported"]
    assert view(sync)["sync"]["status"] == "offline"
    assert view(sync)["sync"]["cursor"] == 5
    assert len(view(sync)["usage"]["active_usage"]) == 1
    assert view(sync, "beta")["sync"]["cursor"] == 7
    client.data["alpha"] = original["alpha"]
    client.heads["org/alpha"] = "d" * 40
    assert statuses() == ["imported", "imported"]
    assert view(sync)["sync"]["cursor"] == 7
    assert len(view(sync)["usage"]["active_usage"]) == 1


def test_representable_utc_boundaries_keep_values(tmp_path):
    sync = RegistrySync(tmp_path)
    readings = [
        quota(4, 0, observed_at="0001-01-01T00:01:00+00:01"),
        quota(5, 100, observed_at=STAMP, received_at="9999-12-31T23:58:59-00:01"),
    ]
    push(sync, "alpha", fixture("alpha")[:3] + readings[:1], 4)
    first = view(sync)["quotas"][0]
    assert first["observed_at"] == "0001-01-01T00:00:00.000000Z" and first["value"] == 0
    push(sync, "alpha", readings[1:], 5)
    last = view(sync)["quotas"][0]
    assert last["received_at"] == "9999-12-31T23:59:59.000000Z" and last["value"] == 100


def test_unrelated_overflow_after_index_commit_is_still_pending(tmp_path, monkeypatch):
    sync = RegistrySync(tmp_path)
    sync.enqueue("alpha", fixture("alpha"), through_revision=7, synced_at=STAMP)
    ingest = UsageIndex.ingest

    def interrupted(*args, **kwargs):
        ingest(*args, **kwargs)
        raise OverflowError("after commit")

    with monkeypatch.context() as patch:
        patch.setattr(UsageIndex, "ingest", interrupted)
        with pytest.raises(OverflowError, match="after commit"):
            sync.recover()
    with pytest.raises(PendingSyncError):
        view(sync)
    assert [o["state"] for o in RegistrySync(tmp_path).recover()] == ["applied"]
    assert len(view(sync)["usage"]["active_usage"]) == 1
