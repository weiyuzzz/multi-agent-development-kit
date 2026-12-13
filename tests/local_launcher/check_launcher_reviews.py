"""Linux PTY and Chromium test with locally exported batch reports."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from check_launcher_pairing import run

from madk_core.batch_review import check
from madk_core.public_progress import progress


def main():
    with TemporaryDirectory() as folder:
        root = Path(folder)
        cache = root / "cache"
        cache.mkdir()
        reports = root / "reviews"

        def change(action):
            if action == b"damage":
                current = (reports / "CURRENT").read_text().strip()
                (reports / current / "report.json").write_bytes(b"{")
                return
            now = datetime.now(UTC)
            if action == b"stale":
                now -= timedelta(minutes=6)
            pr = {
                "number": 7,
                "title": "synthetic",
                "head_sha": "a" * 40,
                "updated_at": "2026-01-01T00:00:00Z",
            }
            with (
                patch("madk_core.public_progress._utc", return_value=now),
                patch("madk_core.public_progress.fetch", return_value=([], [pr])),
            ):
                progress(cache, live=True)
                if check(output=reports, cache_dir=cache):
                    raise RuntimeError("batch publication failed")

        change(b"publish")
        run(cache, reports=reports, change=change)
        print("Review page: PR #7, full HEAD verified, refresh 200, revoked 403, history retained")
        print("Chromium + PTY review isolation, replacement, invalidation and shutdown passed")


if __name__ == "__main__":
    main()
