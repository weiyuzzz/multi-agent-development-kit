"""Opt-in, two-party approval for an already claimed task. No remote commands."""

import argparse
import hashlib
import json
import os
import secrets
import sys
import tempfile
import time
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .. import worker
from ..device import resilient_reads
from . import resident, supervised
from .runner import require

VERSION = "madk-pair-v1"
LIMIT = 512 * 1024


def encode(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def public(key):
    return key.public_key().public_bytes_raw().hex()


def local_key(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = root / "signing.key"
    require(not path.is_symlink(), "Unsafe key path")
    if not path.exists():
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(Ed25519PrivateKey.generate().private_bytes_raw())
    require(os.name == "nt" or not path.stat().st_mode & 0o077, "Private key permissions")
    return Ed25519PrivateKey.from_private_bytes(path.read_bytes())


class Channel:
    def __init__(self, path, key, peer, binding):
        require(peer != public(key), "Distinct device keys required")
        self.peer = Ed25519PublicKey.from_public_bytes(bytes.fromhex(peer))
        self.path, self.key, self.binding = path, key, binding

    def send(self, name, body):
        message = {
            "version": VERSION,
            "channel": name,
            "binding": self.binding,
            "utc": int(time.time()),
            "body": body,
        }
        data = encode({"message": message, "signature": self.key.sign(encode(message)).hex()})
        require(len(data) <= LIMIT, "Message too large")
        target = self.path / (name + ".json")
        with tempfile.NamedTemporaryFile(dir=self.path, delete=False) as f:
            f.write(data)
        os.replace(f.name, target)
        return message

    def read(self, name):
        path = self.path / (name + ".json")
        if not path.is_file() or path.is_symlink():
            return None
        try:
            with path.open("rb") as f:
                data = f.read(LIMIT + 1)
            if len(data) > LIMIT:
                return None
            envelope = json.loads(data)
            msg = envelope["message"]
            self.peer.verify(bytes.fromhex(envelope["signature"]), encode(msg))
            if (
                msg["version"] == VERSION
                and msg["channel"] == name
                and msg["binding"] == self.binding
                and 0 <= time.time() - msg["utc"] < 300
            ):
                return msg
        except (KeyError, ValueError, TypeError, InvalidSignature, RecursionError):
            pass
        return None


def decision(request):
    return {
        "approve": hashlib.sha256(encode(request)).hexdigest(),
        "action": request["body"]["action"],
    }


def review_files(work, root, changes):
    result = {}
    for name, digest in changes.items():
        supervised._safe(name)
        require(name.endswith(".py") and not (root / name).exists(), "Only new Python files")
        with (work / name).open("rb") as f:
            data = f.read(65537)
        require(
            len(data) <= 65536 and hashlib.sha256(data).hexdigest() == digest, "Review mismatch"
        )
        result[name] = data.decode("utf-8")
    return result


class ApprovalExpired(Exception):
    pass


def ask(channel, preview, packet, root, work):
    action = preview["action"]
    require(action in ("execute", "deliver"), "Unsupported action")
    body = {k: v for k, v in preview.items() if k != "workspace"}
    body.update(nonce=secrets.token_hex(32), criteria=packet["acceptance_criteria"])
    if action == "deliver":
        body["files"] = review_files(work, root, preview["changes"])
    start = time.monotonic()
    request = channel.send("request", body)
    while time.monotonic() - start < 300 and 0 <= time.time() - request["utc"] < 300:
        reply = channel.read("approval")
        if reply and reply["body"] == decision(request) and time.time() - request["utc"] < 300:
            channel.send(
                "request",
                {
                    "action": "running",
                    "step": action,
                    "assignment_id": preview["assignment_id"],
                },
            )
            return
        time.sleep(2)
    # Release the host lock on timeout. Never carry approval into another stage.
    raise ApprovalExpired("Approval expired")


def run_claim(args, channel, row):
    require(row["issue_ref"].split("#")[0] == args.business, "Business mismatch")
    args.assignment_id = row["assignment_id"]
    args.confirm = True
    adapter = worker.GitHubProjectAdapter(worker.GhClient(background=True), args.project_repository)
    credential = worker.device_secret(adapter, args.device)

    def gate(preview, packet, root, work):
        require(
            preview["packet_sha256"] == row["packet_sha256"]
            and packet["created_by_leader"] == args.leader
            and packet["project_id"] == args.project_id
            and preview["issue"] == row["issue_ref"],
            "Assignment mismatch",
        )
        ask(channel, preview, packet, root, work)

    for args.action in ("execute", "deliver"):
        for attempt in range(3):
            try:
                supervised.stage(adapter, credential, args, paired=gate)
                break
            except ApprovalExpired:
                if attempt == 2:
                    raise
                time.sleep(5)
    channel.send("request", {"action": "delivered", "assignment_id": args.assignment_id})


@resilient_reads()
def serve(args, channel):
    args.command = "worker"
    last = completed = None
    with resident._exclusive(args.state_dir / "paired-lock"):
        while True:
            data = resident.snapshot(resident._root(args))
            row = data["latest"]
            if row["utc"] != last:
                info = {
                    k: row[k] for k in ("utc", "status", "cycle", "pid", "revision") if k in row
                }
                info.update(stale=data["stale"], running=data["running"])
                channel.send("heartbeat", info)
                last = row["utc"]
            if (
                row.get("assignment_id") != completed
                and not data["stale"]
                and row["status"] in ("already_claimed", "awaiting_confirmation")
            ):
                try:
                    run_claim(args, channel, row)
                    completed = row["assignment_id"]
                except Exception as exc:
                    channel.send(
                        "request",
                        {
                            "action": "blocked",
                            "reason": type(exc).__name__,
                            "assignment_id": row["assignment_id"],
                        },
                    )
                    raise
            time.sleep(5)


def console(args, channel):
    last = signed = None
    while True:
        msg = channel.read("request")
        heartbeat = channel.read("heartbeat")
        state = encode([msg, heartbeat])
        if state != last:
            last = state
            print(json.dumps({"worker": heartbeat, "request": msg}, indent=2), flush=True)
            if msg and msg != signed and msg["body"]["action"] in ("execute", "deliver"):
                body = msg["body"]
                prompt = (
                    ("RUN" if body["action"] == "execute" else "DELIVER") + " " + body["nonce"][:10]
                )
                require(sys.stdin.isatty() and sys.stdout.isatty(), "Interactive console required")
                if input("Approve with " + prompt + " or press Enter to stop: ") != prompt:
                    return
                adapter = worker.GitHubProjectAdapter(worker.GhClient(), args.project_repository)
                secret = worker.device_secret(adapter, args.leader)
                identity = adapter.check_identity(secret, args.leader)
                require(
                    identity["is_leader"] and identity["project_id"] == args.project_id,
                    "Leader required",
                )
                require(channel.read("request") == msg, "Request expired or changed")
                channel.send("approval", decision(msg))
                signed = msg
                print("Approval sent. Waiting for signed status.", flush=True)
        time.sleep(2)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["key", "serve", "console"])
    parser.add_argument("--state-dir", type=Path, required=True)
    for name in (
        "peer",
        "project-repository",
        "business",
        "project-id",
        "leader",
        "device",
        "sync",
    ):
        parser.add_argument("--" + name)
    args = parser.parse_args()
    root = args.state_dir.resolve()

    if args.mode == "key":
        print(public(local_key(root / "paired")))
        return
    require(all(vars(args).values()), "Supply all pairing arguments")
    sync = Path(args.sync).resolve()
    require(
        sync.is_dir() and not root.is_relative_to(sync) and not sync.is_relative_to(root),
        "Separate sync directory required",
    )
    require((root / "paired" / "signing.key").is_file(), "Pair local key first")
    key = local_key(root / "paired")
    binding = {
        k: vars(args)[k]
        for k in ("project_repository", "project_id", "business", "device", "leader")
    }
    channel = Channel(sync, key, args.peer, binding)
    args.timeout = 1200
    if args.mode == "serve":
        (root / "paired-lock").mkdir(mode=0o700, exist_ok=True)
        serve(args, channel)
    else:
        console(args, channel)


if __name__ == "__main__":
    main()
