import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from madk_core.errors import ConflictError
from madk_core.global_registry import GlobalRegistry, main

ROOT = Path(__file__).resolve().parents[1]
ACCOUNT = json.loads(
    (ROOT / "examples/global-registry/.madk-global/accounts/codex-example.json").read_text()
)
DEVICE = {
    "schema_version": "1.0",
    "account_id": ACCOUNT["account_id"],
    "device_id": "device-a",
    "display_name": "Device A",
}
QUOTA = {
    "schema_version": "1.0",
    "account_id": ACCOUNT["account_id"],
    "project_id": "demo",
    "session_id": "s1",
    "observation_id": "obs1",
    "observed_at": "2026-01-01T11:00:00+01:00",
    "received_at": "2026-01-01T10:01:00Z",
    "value": 50,
    "unit": "percent",
    "source": "manual",
    "confidence": "reported",
}


def schema(name):
    data = json.loads((ROOT / "schemas" / (name + ".schema.json")).read_text())
    return Draft202012Validator(data, format_checker=FormatChecker())


@pytest.fixture
def registry(tmp_path):
    store = GlobalRegistry(tmp_path / ".madk-global")
    assert store.register("account", ACCOUNT)
    return store


def test_round_trip_cli(tmp_path, capsys):
    root = str(tmp_path / ".madk-global")
    path = tmp_path / "input.json"
    for kind, row in [("account", ACCOUNT), ("device", DEVICE), ("quota", QUOTA)]:
        path.write_text(json.dumps(row))
        for created in (True, False):
            main([root, "register", kind, str(path)])
            assert json.loads(capsys.readouterr().out) == {"created": created}
        main([root, "list", kind])
        (stored,) = json.loads(capsys.readouterr().out)
        schema("quota-observation" if kind == "quota" else kind).validate(stored)
        if kind != "quota":
            assert stored == row
        else:
            assert stored == dict(
                row,
                observed_at="2026-01-01T10:00:00.000000Z",
                received_at="2026-01-01T10:01:00.000000Z",
            )
    main([root, "latest", ACCOUNT["account_id"]])
    (result,) = json.loads(capsys.readouterr().out)
    assert result["value"] == 50 and "session_id" not in result


def test_identity_and_device_links(registry):
    assert registry.register("device", DEVICE)
    assert registry.register("device", dict(DEVICE, device_id="device-b"))
    with pytest.raises(ConflictError):
        registry.register("account", dict(ACCOUNT, account_id="alias"))
    with pytest.raises(ConflictError):
        registry.register("account", dict(ACCOUNT, status="removed"))
    with pytest.raises(ConflictError):
        registry.register("device", dict(DEVICE, display_name="other"))
    assert len(registry.read("device")) == 2
    for kind, record in [("device", DEVICE), ("quota", QUOTA)]:
        with pytest.raises(ValueError):
            registry.register(kind, dict(record, account_id="missing"))


def test_replay_and_late_arrival(registry):
    assert registry.register("quota", QUOTA)
    assert not registry.register("quota", dict(QUOTA, received_at="2026-01-02T12:00:00Z"))
    with pytest.raises(ConflictError):
        registry.register("quota", dict(QUOTA, value=12))
    legacy = dict(
        QUOTA,
        observation_id="older",
        remaining_percent=15,
        observed_at="2025-12-31T22:00:00Z",
        received_at="2026-01-03T12:00:00Z",
    )
    del legacy["value"], legacy["unit"]
    assert registry.register("quota", legacy)
    assert registry.register(
        "quota", dict(QUOTA, observation_id="tokens", unit="tokens", value=1024)
    )
    assert len(registry.read("quota")) == 3
    percent, tokens = registry.latest(ACCOUNT["account_id"])
    assert percent["value"] == 50 and percent["received_at"] == "2026-01-01T10:01:00.000000Z"
    assert tokens["value"] == 1024
    registry.register("quota", dict(QUOTA, observation_id="other", value=45))
    assert registry.latest(ACCOUNT["account_id"])[0]["state"] == "conflict"


def test_unknown_and_clock_conflict(registry):
    registry.register("quota", dict(QUOTA, confidence="unknown", value=None))
    assert registry.latest(ACCOUNT["account_id"])[0]["state"] == "unknown"
    registry.register(
        "quota", dict(QUOTA, observation_id="future", observed_at="2026-01-05T12:00:00Z")
    )
    assert registry.latest(ACCOUNT["account_id"])[0]["state"] == "conflict"


@pytest.mark.parametrize(
    "kind,row",
    [
        ("device", dict(DEVICE, credential_sha256="forbidden")),
        ("account", dict(ACCOUNT, status="bad")),
        ("quota", dict(QUOTA, value=True)),
        ("quota", dict(QUOTA, value=101)),
        ("quota", dict(QUOTA, confidence="unknown")),
        ("quota", dict(QUOTA, remaining_percent=12)),
        ("quota", dict(QUOTA, observed_at="2026-01-01T10:00:00")),
        ("quota", dict(QUOTA, observed_at="2026-01-01T10:00:00.1234567Z")),
        ("quota", dict(QUOTA, received_at="2026-01-01T11:00:00.1234567+01:00")),
        ("quota", dict(QUOTA, reset_at="2026-01-01T10:05:00.1234567Z")),
    ],
)
def test_invalid_records(registry, kind, row):
    assert not schema("quota-observation" if kind == "quota" else kind).is_valid(row)
    with pytest.raises(ValueError):
        registry.register(kind, row)


def test_lock_and_interrupted_write(registry, monkeypatch):
    lock = registry.root / ".register.lock"
    lock.mkdir()
    with pytest.raises(ConflictError):
        registry.register("device", DEVICE)
    lock.rmdir()

    def fail(*args):
        raise OSError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr("os.link", fail)
        with pytest.raises(OSError):
            registry.register("device", DEVICE)
    assert not lock.exists()
    assert registry.read("device") == {}
    assert registry.register("device", DEVICE)


def test_existing_layout_and_dangling_reference(tmp_path):
    accounts = tmp_path / "accounts"
    accounts.mkdir()
    original = accounts / "codex-example.json"
    original.write_text(json.dumps(ACCOUNT))
    store = GlobalRegistry(tmp_path)
    assert not store.register("account", ACCOUNT)
    assert store.register("device", DEVICE)
    original.unlink()
    with pytest.raises(ValueError, match="Unknown account"):
        store.read("device")


def test_cli_rejects_extra_fields_without_echo(tmp_path, capsys):
    path = tmp_path / "input.json"
    path.write_text(json.dumps(dict(ACCOUNT, unexpected="private-placeholder")))
    with pytest.raises(SystemExit) as error:
        main([str(tmp_path), "register", "account", str(path)])
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out and "private-placeholder" not in captured.err
    assert not (tmp_path / "accounts").exists()


def test_record_quota_cli(registry, capsys):
    main(
        [
            str(registry.root),
            "record-quota",
            "--account-id",
            ACCOUNT["account_id"],
            "--remaining",
            "12.5",
            "--project-id",
            "demo",
            "--session-id",
            "s1",
            "--source",
            "operator",
            "--observed-at",
            "2025-02-01T12:30:00+08:00",
            "--reset-at",
            "2025-02-01T18:00:00+08:00",
        ]
    )
    key = json.loads(capsys.readouterr().out)["observation_id"]
    row = registry.read("quota")[key]
    schema("quota-observation").validate(row)
    assert row["observed_at"] == "2025-02-01T04:30:00.000000Z"
    assert row["reset_at"] == "2025-02-01T10:00:00.000000Z"
    assert row["value"] == 12.5 and row["unit"] == "percent"
    assert row["source"] == "operator" and row["confidence"] == "reported"
    assert row["project_id"] == "demo" and row["session_id"] == "s1"
    assert registry.latest(ACCOUNT["account_id"])[0]["reset_at"] == row["reset_at"]
    assert not registry.register("quota", row)
    with pytest.raises(ConflictError):
        registry.register("quota", dict(row, reset_at="2025-02-02T00:00:00Z"))
    registry.register("quota", dict(row, observation_id="second", reset_at="2025-02-02T00:00:00Z"))
    assert registry.latest(ACCOUNT["account_id"])[0]["state"] == "conflict"


@pytest.mark.parametrize(
    "bad",
    [
        {"account_id": "missing"},
        {"source": " "},
        {"remaining": None},
        {"remaining": -1},
        {"remaining": 101},
        {"remaining": float("nan")},
        {"remaining": float("inf")},
        {"remaining": True},
        {"reset_at": "2026-01-01T11:00:00"},
        {"reset_at": "2026-01-01T12:00:00+00:60"},
        {"reset_at": "2026-01-01T11:00:00+01:00"},
        {"reset_at": "2026-01-01T09:59:59Z"},
        {"reset_at": "2026-02-31T00:00:00Z"},
    ],
)
def test_invalid_manual_quota_does_not_append(registry, bad):
    args = {
        "account_id": ACCOUNT["account_id"],
        "project_id": "demo",
        "session_id": "s1",
        "source": "manual",
        "remaining": 0,
        "observed_at": "2026-01-01T10:00:00Z",
        "reset_at": "2026-01-01T11:00:00Z",
    }
    with pytest.raises(ValueError):
        registry.record_quota(**(args | bad))
    assert not registry.read("quota")
