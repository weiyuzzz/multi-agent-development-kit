"""Replay local membership events and resolve account-level quota observations."""

from collections import defaultdict
from math import isfinite

from ..enums import EventType, MembershipStatus
from ..quota import VALID_CONFIDENCE, UnsupportedQuotaTime, quota_time
from ..usage_index import utc_time

MEMBERSHIP_STATUS = {
    EventType.MEMBERSHIP_ENABLED: MembershipStatus.ENABLED,
    EventType.MEMBERSHIP_DISABLED: MembershipStatus.DISABLED,
    EventType.MEMBERSHIP_RETIRING: MembershipStatus.RETIRING,
    EventType.MEMBERSHIP_REMOVED: MembershipStatus.REMOVED,
}


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def quota_observation(event, accepted_at, *, replay=False):
    data = event["payload"]
    project = event["project_id"]
    if data.get("project_id", project) != project or data.get("schema_version", "1.0") != "1.0":
        raise ValueError("Quota observation project or version does not match its envelope")
    if event.get("aggregate_type") != "account" or event.get("aggregate_id") != data.get(
        "account_id"
    ):
        raise ValueError("Quota event must be aggregated under its account")
    names = ("observation_id", "account_id", "session_id", "source", "confidence")
    if not all(nonempty(data.get(name)) for name in names):
        raise ValueError("Quota observation must identify its account, session and source")
    observation = {name: data[name] for name in names}
    confidence = observation["confidence"]
    unit = data.get("unit", "percent")
    value = data.get("value", data.get("remaining_percent"))
    if confidence not in VALID_CONFIDENCE or not nonempty(unit):
        raise ValueError("Invalid quota confidence or unit")
    if "remaining_percent" in data and (unit != "percent" or data["remaining_percent"] != value):
        raise ValueError("Legacy remaining_percent conflicts with the quota value or unit")
    if value is not None:
        try:
            valid = type(value) in (float, int) and value >= 0 and isfinite(value)
        except OverflowError:
            # JSON integers can exceed the range understood by math.isfinite.
            valid = False
        if not valid:
            raise ValueError("Quota value must be a finite non-negative number")
        if confidence == "unknown" or (unit == "percent" and value > 100):
            raise ValueError("Quota value conflicts with its confidence or unit")
    observation_time = data.get("observed_at")
    receipt_time = data.get("received_at", accepted_at)
    try:
        observed = quota_time(observation_time)
        received = quota_time(receipt_time)
    except UnsupportedQuotaTime:
        if not replay:
            raise
        # Older inboxes retained the original payload. Use the old sort bucket
        # only to locate the affected reading, never as publishable evidence.
        observed = utc_time(observation_time)
        received = utc_time(receipt_time)
        observation["invalid_time"] = True
    if "reset_at" in data:
        stamp = data["reset_at"]
        try:
            reset = quota_time(stamp)
            if reset <= observed:
                raise ValueError
            observation["reset_at"] = reset
        except ValueError:
            if not replay:
                raise UnsupportedQuotaTime(
                    "Invalid reset_at or reset does not follow observation"
                ) from None
            # Older inboxes accepted this field unchecked. Keep the lease and
            # flag the affected reading instead of falling back to an older one.
            observation["invalid_reset"] = True
    return dict(
        observation,
        project_id=project,
        unit=unit,
        value=value,
        observed_at=observed,
        received_at=received,
    )


def replay_project(events):
    members = {}
    ambiguous = set()
    observations = []
    for event, accepted_at in events:
        kind = event["event_type"]
        key = event["aggregate_id"]
        if event["aggregate_type"] == "project_agent":
            if kind == EventType.MEMBERSHIP_ADDED:
                account = event["payload"]["account_id"]
                prior = members.setdefault(key, (account, MembershipStatus.ENABLED))
                if prior[0] != account:
                    ambiguous.add(key)
            elif kind in MEMBERSHIP_STATUS and key in members:
                account, previous = members[key]
                if previous is not MembershipStatus.REMOVED:
                    members[key] = (account, MEMBERSHIP_STATUS[kind])
        elif kind == EventType.QUOTA_OBSERVED:
            observation = quota_observation(event, accepted_at, replay=True)
            if any(
                account == observation["account_id"]
                and status is not MembershipStatus.REMOVED
                and agent not in ambiguous
                for agent, (account, status) in members.items()
            ):
                observations.append(observation)
    return {
        agent: (account, status)
        for agent, (account, status) in members.items()
        if agent not in ambiguous and status is not MembershipStatus.REMOVED
    }, observations


def _quota_row(account, unit, *, state, observed_at=None, evidence=None):
    return {
        "account_id": account,
        "unit": unit,
        "state": state,
        "observed_at": observed_at,
        "received_at": evidence["received_at"] if evidence else None,
        "source": evidence["source"] if evidence else None,
        "confidence": evidence["confidence"] if evidence else None,
        "value": evidence["value"] if evidence else None,
        **({"reset_at": evidence["reset_at"]} if evidence and "reset_at" in evidence else {}),
    }


def quota_view(observations, accounts):
    by_id = defaultdict(list)
    for observation in observations:
        by_id[observation["observation_id"]].append(observation)
    readings = defaultdict(list)
    for duplicates in by_id.values():
        # Same report repeated across revisions retains its first receipt, with valid provenance.
        unique = {}
        for row in sorted(duplicates, key=lambda item: item["received_at"]):
            key = tuple(
                (name, value) for name, value in sorted(row.items()) if name != "received_at"
            )
            unique.setdefault(key, row)
        conflict = len(unique) > 1
        for row in unique.values():
            bucket = (row["account_id"], row["unit"])
            future_reading = row["observed_at"] > row["received_at"]
            invalid = conflict or future_reading or row.get("invalid_reset", False)
            readings[bucket].append((row, invalid))

    result = []
    observed_accounts = set()
    for (account, unit), candidates in sorted(readings.items()):
        if account not in accounts:
            continue
        observed_accounts.add(account)
        newest = max(row["observed_at"] for row, _ in candidates)
        latest = [(row, conflict) for row, conflict in candidates if row["observed_at"] == newest]
        compatible = {
            (row["value"], row["confidence"], row.get("reset_at")) for row, _ in latest
        }
        if any(row.get("invalid_time") for row, _ in latest):
            result.append(_quota_row(account, unit, state="conflict"))
        elif len(compatible) > 1 or any(conflict for _, conflict in latest):
            result.append(_quota_row(account, unit, state="conflict", observed_at=newest))
        else:
            selected = max(
                (row for row, _ in latest),
                key=lambda row: (row["received_at"], row["observation_id"]),
            )
            state = "unknown" if selected["value"] is None else "known"
            result.append(
                _quota_row(account, unit, state=state, observed_at=newest, evidence=selected)
            )
    for account in sorted(accounts - observed_accounts):
        result.append(_quota_row(account, None, state="unknown"))
    return sorted(result, key=lambda row: (row["account_id"], row["unit"] or ""))
