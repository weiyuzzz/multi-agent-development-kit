"""One bounded pass over the tool repository's open pull requests."""

import sqlite3
from contextlib import closing
from pathlib import Path

from .. import review_inbox, review_watch


def check(*, output: Path, cache_dir: Path | None = None, live: bool = False) -> int:
    if live == (cache_dir is not None):
        raise ValueError("choose cache or explicit live mode")
    lock = output / "watch-lock.db"
    if (
        output.is_symlink()
        or lock.is_symlink()
        or (cache_dir is not None and output.resolve().is_relative_to(cache_dir.resolve()))
    ):
        raise ValueError("use an independent output directory")
    output.mkdir(parents=True, exist_ok=True)
    # Share the publisher's lock protocol, including during the network pass.
    with closing(sqlite3.connect(lock, timeout=0)) as db:
        db.execute("BEGIN IMMEDIATE")
        previous = review_watch._previous(output)
        report = review_inbox.observe(cache_dir, live=live)
        problem = review_watch._problem(report)
        if problem:
            print(f"开放 PR 状态未知（{problem}），未发布本轮结果，未推进游标。", flush=True)
            return 1

        seen = review_inbox.classify(report, previous)
        summary = review_watch._summary(report)
        name = review_watch._publish(output, report, summary, seen)
        print(f"{name}/report.json\n{summary}", end="", flush=True)
        if not report["items"]:
            print("本轮观测完整，开放 PR 为 0。", flush=True)
        return 0
