"""Shared Worker Host v2 time policy, independent of storage and transport."""

from datetime import UTC, datetime

DEFAULT_STALE_AFTER_SECONDS = 10


def unix_utc(value: object) -> datetime | None:
    """Normalize Unix seconds to the UTC microseconds supported by monitoring v1."""
    if type(value) in (int, float) and 0 <= value < 253402300800:
        try:
            return datetime.fromtimestamp(value, UTC)
        except (OverflowError, OSError, ValueError):
            pass
    return None


def valid_deadline(value: object) -> bool:
    return type(value) in (int, float) and 0 < value < float("inf")


def freshness(
    beat: datetime | None, observed: datetime | None, now: datetime | None, limit: float | None
) -> str:
    """A later observation cannot extend the heartbeat's inclusive deadline."""
    if (
        beat is None
        or observed is None
        or now is None
        or not beat <= observed <= now
        or not valid_deadline(limit)
    ):
        return "unknown"
    return "stale" if (now - beat).total_seconds() > limit else "fresh"


def fresh_at_source(heartbeat_at, observed_at, limit):
    """Use the collection instant as query time for local Host decisions."""
    observed = unix_utc(observed_at)
    return freshness(unix_utc(heartbeat_at), observed, observed, limit) == "fresh"
