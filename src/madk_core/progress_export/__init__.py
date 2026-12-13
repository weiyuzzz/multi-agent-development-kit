"""One-shot snapshot v1 publication for local filesystems."""

import json
import os
import re
import tempfile
from contextlib import suppress
from datetime import datetime
from pathlib import Path

from madk_core.public_progress import progress


def _instant(value):
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z", value):
        raise ValueError("invalid timestamp")
    return datetime.fromisoformat(value)


def _encode(data):
    # #81 builds the envelope and counts. Check values read back from SQLite.
    if data["status"] != "fresh" or not data["complete"]:
        raise ValueError("fresh snapshot required")
    observed = _instant(data["observed_at"])
    if _instant(data["last_attempt_at"]) > observed:
        raise ValueError("clock moved backwards")
    for kind in ("issues", "pull_requests"):
        for item in data[kind]:
            if (
                not 0 < item["number"] < 2**53
                or not isinstance(item["title"], str)
                or not item["title"].strip()
                or _instant(item["updated_at"]) > observed
                or (kind == "pull_requests" and not re.fullmatch("[0-9a-f]{40}", item["head_sha"]))
            ):
                raise ValueError("invalid cache item")
    return (json.dumps(data, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def export(cache_dir: Path, output: Path, *, live=False, overwrite=False):
    """Publish one fresh result. Never truncate the destination in place."""
    if (
        output.suffix.lower() != ".json"
        or output.is_symlink()
        or output.resolve().is_relative_to(cache_dir.resolve())
        or not output.parent.is_dir()
        or (os.name == "nt" and (output.is_reserved() or ":" in output.name))
    ):
        raise ValueError("invalid output")
    if output.exists() and (not overwrite or not output.is_file()):
        raise FileExistsError
    payload = _encode(progress(cache_dir, live=live))
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".madk-", delete=False) as tmp:
            name = tmp.name
            tmp.write(payload)
            tmp.flush()
            os.fsync(tmp.fileno())
        if overwrite:
            os.replace(name, output)
        elif os.name == "nt":
            os.rename(name, output)  # Windows rename fails if another writer won.
        else:
            os.link(name, output)  # POSIX rename would overwrite.
    finally:
        if name is not None:
            with suppress(OSError):
                os.unlink(name)
