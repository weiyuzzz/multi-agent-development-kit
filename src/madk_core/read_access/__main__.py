"""Two synthetic projects, no listener, login provider or network."""

import json
from datetime import UTC, datetime, timedelta

from . import Authority, Grant, ReadAPI


def demo():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    authority = Authority(leaders={"alpha": "alice", "beta": "bob"}, clock=lambda: now)
    authority.provision("alice", Grant("leader", frozenset({"alpha"})))
    authority.provision("operator", Grant("admin", frozenset({"alpha", "beta"})))
    snapshot = {"projects": [{"project_id": p} for p in ("alpha", "beta")]}
    api = ReadAPI(authority, snapshot)
    leader = authority.issue("alice", ttl=timedelta(minutes=5))
    admin = authority.issue("operator", ttl=timedelta(minutes=5))
    request = {"method": "GET", "resource": "summary", "project_id": "alpha"}
    other = {**request, "project_id": "beta"}
    yield api.read(request, session=leader)
    yield api.read(other, session=leader)
    yield api.read(other, session=admin)
    yield api.read({**request, "method": "PUT"}, session=admin)
    authority.logout(admin)
    yield api.read(other, session=admin)
    now += timedelta(minutes=5)
    yield api.read(request, session=leader)


if __name__ == "__main__":
    print(json.dumps(list(demo()), indent=2))
