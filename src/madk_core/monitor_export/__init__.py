"""One-shot export of the fixed #79 synthetic Worker response."""

import json
import os
import re
from contextlib import closing
from datetime import datetime
from http.client import HTTPConnection
from pathlib import Path
from tempfile import NamedTemporaryFile

from madk_core.web_read_api import serve

LIMIT = 1 << 20
_SUBJECT = {"alpha": "alice", "beta": "bob"}


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def _validate(raw: bytes, project: str):
    if len(raw) > LIMIT:
        raise ValueError("oversized snapshot")
    response = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    if type(response) is not dict:
        raise ValueError("expected single response")
    stamp = response.get("as_of")
    if type(stamp) is not str or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z", stamp
    ):
        raise ValueError("invalid timestamp")
    datetime.fromisoformat(stamp)
    # Narrower than the general Web schema: only the complete synthetic fixture
    # may leave this process. Reject extra rows, fields and mixed identifiers.
    expected = {
        "schema_version": "1.0",
        "project_id": project,
        "resource": "workers",
        "as_of": stamp,
        "data": [
            {
                "project_id": project,
                "agent_id": f"{project}-worker",
                "assignment_id": "task",
                "membership": "enabled",
                "availability": "unknown",
                "heartbeat_at": None,
                "freshness": "unknown",
                "quota_remaining_percent": "unknown",
            }
        ],
    }
    if response != expected:
        raise ValueError("unexpected synthetic response")


def _fetch(project: str) -> bytes:
    with serve() as demo, closing(HTTPConnection("127.0.0.1", demo.port, timeout=5)) as client:
        token = demo.grant(_SUBJECT[project])
        client.request(
            "GET", f"/v1/projects/{project}/workers", headers={"Authorization": f"Bearer {token}"}
        )
        with client.getresponse() as response:
            if response.status != 200 or response.getheader("Content-Type") != "application/json":
                raise ValueError("read denied")
            if response.length is None or not 0 < response.length <= LIMIT:
                raise ValueError("invalid length")
            # Fixed-length read raises IncompleteRead if the server disconnects.
            return response.read()


def export(project: str, output: Path) -> None:
    """Publish only a fully validated response and never replace an existing name."""
    if project not in _SUBJECT:
        raise ValueError("unknown project")
    if os.path.lexists(output):
        raise FileExistsError("destination exists")
    raw = _fetch(project)
    _validate(raw, project)
    staged = None
    try:
        with NamedTemporaryFile(dir=output.parent, delete=False) as stream:
            staged = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(staged, output)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)
