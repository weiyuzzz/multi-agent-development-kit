"""Supervise one claimed assignment in a fresh read-only Codex App Server thread."""

import json
import os
import secrets
import sys
import time
from contextlib import closing
from datetime import UTC, datetime

from ..context import worker_task
from ..dispatch_watch import _digest
from ..errors import PolicyViolation
from ..session_control import Target
from ..worker_host.claim import _check_slot, _head, _snapshot
from ..worker_host.store import StateStore, identity_key
from . import session

MAX_BYTES = 6000
CONFIRM_SECONDS = 300


def _prepare(adapter, credential, args):
    revision, key, status, packet, events = _snapshot(adapter, credential, args.device)
    if status != "would_claim" or packet["assignment_id"] != args.assignment_id:
        raise PolicyViolation("No matching active assignment")
    task = worker_task(packet)
    if "delivery_repository" in packet:
        task["delivery_repository"] = packet["delivery_repository"]
    envelope = {
        "project": key[0],
        "worker": key[1],
        "revision": revision,
        "execution_authorized": False,
        "task": task,
    }
    text = json.dumps(envelope, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if len(text.encode()) > MAX_BYTES:
        raise PolicyViolation("Oversized assignment context")
    sensitive = [
        credential,
        *(
            os.environ.get(name)
            for name in {args.token_env, "GH_TOKEN", "GITHUB_TOKEN", "MADK_AGENT_CREDENTIAL"}
        ),
    ]
    if any(value and json.dumps(value, ensure_ascii=False)[1:-1] in text for value in sensitive):
        raise PolicyViolation("Unsafe assignment context")
    if _head(adapter) != revision:
        raise PolicyViolation("Project changed")
    return key, packet, events, text


def _verify_claim(store, key, packet, events):
    with closing(store.connect()) as db:
        db.execute("BEGIN")
        _check_slot(db, key)
        row = db.execute(
            "SELECT * FROM github_claims_v1 WHERE project=? AND worker=?", key
        ).fetchone()
        if (
            not row
            or row["assignment"] != packet["assignment_id"]
            or row["digest"] != _digest(packet)
        ):
            raise PolicyViolation("Missing or changed claim")
        n = row["revision"]
        if not 0 < n <= len(events) or _digest(events[:n]) != row["history"]:
            raise PolicyViolation("Claim history changed")


def _confirm(packet, worker):
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        return False
    challenge = f"LAUNCH {packet['assignment_id']} {secrets.token_hex(16)}"
    print(
        f"Start a read-only Codex thread for {worker} on {packet['issue_ref']}? "
        f"Packet SHA-256 {_digest(packet)}. Type {challenge} within {CONFIRM_SECONDS}s",
        file=sys.stderr,
        flush=True,
    )
    return sys.stdin.readline(160).rstrip("\r\n") == challenge


def _emit(receipt, status, **extra):
    print(json.dumps(dict(receipt, status=status, **extra), sort_keys=True), flush=True)


def _monitor(store, target, text, receipt, checks):
    parent = store.root / "codex-launch-v1"
    parent.mkdir(mode=0o700, exist_ok=True)
    if (
        parent.is_symlink()
        or (parent / identity_key(target.project_id, target.assignment_id)).exists()
    ):
        raise PolicyViolation("Already launched or uncertain prior session")
    count = 0
    try:
        # session() exclusively creates the per-assignment directory before starting a process.
        with session(parent, target) as pilot:
            pilot.check()
            pilot._append(text)
            for index in range(checks):
                if index:
                    time.sleep(2)
                with closing(store.connect()) as db:
                    _check_slot(db, (target.project_id, target.agent_id))
                pilot.check()
                count += 1
                _emit(
                    receipt, "heartbeat", sequence=count, observed_at=datetime.now(UTC).isoformat()
                )
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - redact server failures
        _emit(receipt, "unknown", heartbeats=count)
        return 2
    # Only report a stopped child after transport cleanup has waited for process exit.
    _emit(receipt, "stopped", heartbeats=count, stopped_at=datetime.now(UTC).isoformat())
    return 0


def run(adapter, credential, args):
    if not credential or adapter.project_branch or adapter.agents_path or adapter.config_path:
        raise PolicyViolation("Use a Worker credential and default project paths")
    if not 1 <= args.heartbeats <= 60:
        raise PolicyViolation("Use 1–60 heartbeat checks")
    try:
        key, packet, events, text = _prepare(adapter, credential, args)
        receipt = {
            "assignment_id": args.assignment_id,
            "worker": key[1],
            "dry_run": not args.launch,
            "context_bytes": len(text.encode()),
            "execution_authorized": False,
            "lease_released": False,
        }
        if not args.launch:
            _emit(receipt, "preview", human_confirmation_required=True)
            return 0
        if not args.state_dir or not (args.state_dir / "worker-host.sqlite3").is_file():
            raise PolicyViolation("Existing local claim required")
        store = StateStore(args.state_dir)
        with store.host_lock(*key):
            _verify_claim(store, key, packet, events)
            binding = (key, packet["assignment_id"], _digest(packet))
            deadline = time.monotonic() + CONFIRM_SECONDS
            if not _confirm(packet, key[1]):
                _emit(receipt, "declined")
                return 2
            if time.monotonic() >= deadline:
                raise PolicyViolation("Confirmation expired")
            # Revalidate against a fresh snapshot. Unrelated appends may advance HEAD.
            key, packet, events, text = _prepare(adapter, credential, args)
            if (key, packet["assignment_id"], _digest(packet)) != binding:
                raise PolicyViolation("Assignment changed during confirmation")
            _verify_claim(store, key, packet, events)
            if time.monotonic() >= deadline:
                raise PolicyViolation("Confirmation expired")
            receipt["context_bytes"] = len(text.encode())
            target = Target(*key, args.assignment_id, "local-" + secrets.token_hex(12))
            receipt["local_session"] = target.session_id
            return _monitor(store, target, text, receipt, args.heartbeats)
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - redact operator and remote data
        raise PolicyViolation(
            "Session launch blocked. Recheck identity, claim, project evidence and local state."
        ) from None
