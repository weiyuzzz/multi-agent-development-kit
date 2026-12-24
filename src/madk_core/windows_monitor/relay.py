"""One-way file transport for signed, read-only observations."""

import argparse
import json
import os
import re
import secrets
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


def valid(name):
    return bool(
        re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", name)
        and name != "local"
        and not re.fullmatch("con|prn|aux|nul|com[0-9]|lpt[0-9]", name)
    )


def seed(root):
    path = root / "observer.key"
    if not path.exists():
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
            out.write(secrets.token_bytes(32))
    if path.is_symlink() or path.stat().st_size != 32:
        raise ValueError("Invalid observer key")
    return path.read_bytes()


def atomic(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(json.dumps(data).encode())
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def encode(name, data):
    return json.dumps(
        ["madk-status-v1", name, data], sort_keys=True, separators=(",", ":")
    ).encode()


def signed(name, data, key):
    signer = Ed25519PrivateKey.from_private_bytes(key)
    return {"data": data, "signature": signer.sign(encode(name, data)).hex()}


def receive(source, root, name, pin, now):
    if not valid(name) or source.is_symlink() or not source.is_file():
        raise ValueError("Invalid source")
    with source.open("rb") as f:
        raw = f.read(4097)
    if len(raw) > 4096:
        raise ValueError("Oversize report")
    report = json.loads(raw)
    data = report["data"]
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(pin)).verify(
        bytes.fromhex(report["signature"]), encode(name, data)
    )
    beat = data["heartbeat"]
    if type(beat) is not int or not 0 <= now - beat <= 60:
        raise ValueError("Expired report")
    if not isinstance(data.get("windows"), dict) or set(data["windows"]) - {"300", "10080"}:
        raise ValueError("Unexpected limits")
    for window in data["windows"].values():
        if (
            not isinstance(window, dict)
            or set(window) != {"remaining", "reset"}
            or type(window["remaining"]) is not int
            or not 0 <= window["remaining"] <= 100
            or type(window["reset"]) is not int
            or not 0 < window["reset"] < 253402300800
        ):
            raise ValueError("Invalid limit")
    if (
        data.get("execution") not in ("unknown", "active", "completed", "aborted")
        or type(data.get("checked")) is not int
        or not 0 < data["checked"] <= beat
    ):
        raise ValueError("Invalid status")
    if data.get("identity") is not None and not re.fullmatch("[0-9a-f]{24}", data["identity"]):
        raise ValueError("Invalid login")
    path = root / "devices" / name
    for folder in (path.parent, path):
        if folder.is_symlink():
            raise ValueError("Unsafe destination")
        folder.mkdir(exist_ok=True)
    target = path / "local-status.json"
    if target.exists():
        old = json.loads(target.read_bytes())
        if old.get("sender") != pin:
            raise ValueError("Different sender")
        if old["heartbeat"] >= beat:
            return False
    atomic(
        target,
        {
            **{
                k: data.get(k) for k in ("heartbeat", "checked", "execution", "windows", "identity")
            },
            "sender": pin,
        },
    )
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--receive", type=Path, help="Watch a single signed report file")
    parser.add_argument("--device")
    parser.add_argument("--pin")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if not args.receive:
        key = Ed25519PrivateKey.from_private_bytes(seed(args.directory))
        print(key.public_key().public_bytes_raw().hex())
        return
    if (
        not args.device
        or not valid(args.device)
        or not re.fullmatch("[0-9a-f]{64}", args.pin or "")
    ):
        parser.error("Specify --device and a verified --pin")
    previous = None
    while not (args.directory / f"{args.device}.stop").exists():
        try:
            receive(args.receive, args.directory, args.device, args.pin, time.time())
            status = "verified"
        except (ValueError, OSError, KeyError, TypeError, InvalidSignature, RecursionError):
            status = "rejected"
        if status != previous:
            print(status, flush=True)
            previous = status
        if args.once:
            raise SystemExit(int(status != "verified"))
        time.sleep(5)


if __name__ == "__main__":
    main()
