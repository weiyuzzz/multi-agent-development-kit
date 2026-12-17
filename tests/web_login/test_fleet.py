import json
import time
from pathlib import Path

import jsonschema
import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from madk_core.windows_monitor.live import identity, publish
from madk_core.windows_monitor.relay import atomic, receive, seed, signed, valid

from .test_account_pool import BIND, POOL, admin, headers


def test_switch_and_stale_binding(tmp_path):
    client = admin(tmp_path)
    now = int(time.time())
    auth = headers(client)
    tag = "a" * 24
    change = {**BIND, "identity": tag, "device": "local"}
    sample = {
        "identity": tag,
        "checked": now,
        "heartbeat": now,
        "windows": {},
        "execution": "unknown",
    }
    publish(tmp_path, sample)
    assert client.post(POOL, json=change, headers=auth).status_code == 200
    assert client.get("/api/usage").json["devices"]["account"] == "sample"
    publish(tmp_path, {**sample, "identity": "b" * 24})
    row = client.get("/api/usage").json["devices"]
    assert "account" not in row and row["otherAccounts"] == ["sample"]
    assert client.post(POOL, json={**change, "version": 1}, headers=auth).status_code == 409
    publish(tmp_path, {**sample, "heartbeat": now - 90})
    row = client.get("/api/usage").json["devices"]
    assert "account" not in row and "identity" not in row
    jsonschema.validate(
        change, json.loads(Path("schemas/web-access/account-pool-command.schema.json").read_text())
    )


def test_signed_device(tmp_path):
    client = admin(tmp_path)
    key = seed(tmp_path)
    pin = Ed25519PrivateKey.from_private_bytes(key).public_key().public_bytes_raw().hex()
    now = int(time.time())
    sample = {
        "identity": "1" * 24,
        "heartbeat": now,
        "checked": now,
        "execution": "completed",
        "windows": {},
    }
    file = tmp_path / "test.json"
    data = signed("pc-2", sample, key)
    atomic(file, data)
    assert receive(file, tmp_path, "pc-2", pin, now)
    assert not receive(file, tmp_path, "pc-2", pin, now)
    assert client.get("/api/usage").json["devices"]["remote"][0]["device"] == "pc-2"
    assert pin.encode() not in client.get("/api/usage").data
    with pytest.raises(InvalidSignature):
        receive(file, tmp_path, "pc-3", pin, now)
    with pytest.raises(ValueError):
        receive(file, tmp_path, "pc-2", pin, now + 61)
    sample["heartbeat"] += 1
    atomic(file, data)
    with pytest.raises(InvalidSignature):
        receive(file, tmp_path, "pc-2", pin, now + 1)
    for bad in ("local", "../one", "con", "a/b", "COM1"):
        assert not valid(bad)


def test_device_scoped_login():
    account = {"account": {"type": "chatgpt", "email": "A@example.invalid"}}
    first = identity(account, b"a" * 32)
    assert len(first) == 24 and "@" not in first
    assert first != identity(account, b"b" * 32)
    account["account"]["email"] = "a@example.invalid"
    assert first == identity(account, b"a" * 32)
    assert identity({"account": None}, b"a" * 32) is None
