"""Scope the optional report directory to a single foreground launch."""

import stat
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

report_dir: ContextVar[Path | None] = ContextVar("report_dir", default=None)


class ReviewError(ValueError):
    pass


@contextmanager
def review_mode(directory, *, state, dist, browser_session):
    if directory is not None:
        if not browser_session:
            raise ReviewError("--review-dir 需要 --browser-session。")
        try:
            info = directory.lstat()
            if (
                not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            ):
                raise ValueError
            directory = directory.resolve(strict=True)
            for other in (state.resolve(), dist.resolve()):
                if directory.is_relative_to(other) or other.is_relative_to(directory):
                    raise ValueError
        except (OSError, RuntimeError, ValueError):
            raise ReviewError("请指定独立、已存在且非链接的报告目录。") from None
    token = report_dir.set(directory)
    try:
        yield
    finally:
        report_dir.reset(token)
