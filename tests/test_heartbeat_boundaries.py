import pytest

from madk_core.heartbeat import fresh_at_source, freshness, unix_utc


def test_collection_cannot_extend_inclusive_deadline():
    beat, observation = unix_utc(0), unix_utc(9)
    assert freshness(beat, observation, unix_utc(10), 10) == "fresh"
    assert freshness(beat, observation, unix_utc(10.000001), 10) == "stale"
    assert freshness(beat, observation, unix_utc(8), 10) == "unknown"
    assert freshness(observation, beat, unix_utc(10), 10) == "unknown"


@pytest.mark.parametrize("bad", [True, -1, float("nan"), float("inf"), "1", None])
def test_invalid_source_or_deadline_cannot_authorize_freshness(bad):
    assert unix_utc(bad) is None
    assert not fresh_at_source(0, 1, bad)
    assert not fresh_at_source(bad, 1, 10)
