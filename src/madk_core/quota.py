"""Quota observation validation and project-scoped snapshot helpers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from .errors import PolicyViolation
from .models import QuotaObservation

VALID_CONFIDENCE = {"measured", "reported", "estimated", "unknown"}


def _parse_time(value: str) -> datetime:
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        raise ValueError("Quota timestamps must include a timezone")
    return parsed


def validate_quota_observation(observation: QuotaObservation) -> None:
    if observation.confidence not in VALID_CONFIDENCE:
        raise PolicyViolation(f"Unsupported quota confidence: {observation.confidence}")
    _parse_time(observation.observed_at)
    _parse_time(observation.received_at)
    value = observation.remaining_percent
    if value is not None and not 0 <= value <= 100:
        raise PolicyViolation("remaining_percent must be between 0 and 100")
    if observation.confidence == "unknown" and value is not None:
        raise PolicyViolation("Unknown quota observations must not claim a numeric percentage")


@dataclass(slots=True)
class QuotaResolution:
    latest: QuotaObservation | None
    conflicting_same_time_values: bool
    considered: int


def resolve_latest_quota(observations: Iterable[QuotaObservation]) -> QuotaResolution:
    """Choose by actual observed_at, never by ingestion/arrival time.

    If multiple observations have the same newest observation timestamp but
    disagree on value, return the tie as a conflict instead of guessing.
    """
    items = list(observations)
    if not items:
        return QuotaResolution(latest=None, conflicting_same_time_values=False, considered=0)
    for item in items:
        validate_quota_observation(item)
    newest_time = max(_parse_time(item.observed_at) for item in items)
    newest = [item for item in items if _parse_time(item.observed_at) == newest_time]
    values = {(item.remaining_percent, item.confidence) for item in newest}
    if len(values) > 1:
        return QuotaResolution(latest=None, conflicting_same_time_values=True, considered=len(items))
    # Stable deterministic tie-break; received_at is only a tie-break for identical observations.
    latest = max(newest, key=lambda item: _parse_time(item.received_at))
    return QuotaResolution(latest=latest, conflicting_same_time_values=False, considered=len(items))


def project_scoped_quota_snapshot(
    observations: Iterable[QuotaObservation], *, project_id: str, member_account_ids: set[str]
) -> list[QuotaObservation]:
    """Return only this project's member-account observations, without other project details."""
    return [
        item
        for item in observations
        if item.account_id in member_account_ids and item.project_id == project_id
    ]
