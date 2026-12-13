"""Project-scoped, read-only projection of a trusted monitoring v1 snapshot."""

from collections import Counter

from madk_core import monitoring

_FIELDS = {
    "workers": ("agent_id", "membership", "availability", "freshness", "assignment_id"),
    "assignments": ("assignment_id", "agent_id", "status", "lease_status"),
}


def read_status(authority, load_snapshot, session, request):
    """Called only by the GET handler. None means deny without disclosing why."""
    project = request["project_id"]
    resource = request["resource"]
    detail = request.get("detail_id")
    if resource not in _FIELDS and (resource != "status" or detail is not None):
        return None
    if authority.authorize(session, project) is None:
        return None

    snapshot = load_snapshot(project)
    # Loading may block while a grant expires or is revoked.
    as_of = authority.authorize(session, project)
    if as_of is None:
        return None

    def rows(table):
        # Monitoring treats absent tables as empty. Require explicit coverage here.
        if type(snapshot) is not dict or type(snapshot.get(table)) is not list:
            raise ValueError
        result = monitoring.query(
            snapshot, project, table, as_of=as_of, authorized_projects={project}
        )
        return result["data"]

    if resource == "status":
        workers = rows("workers")
        assignments = rows("assignments")
        data = {
            "workers": len(workers),
            "assignments": len(assignments),
            "by_availability": dict(Counter(row["availability"] for row in workers)),
            "by_status": dict(Counter(row["status"] for row in assignments)),
        }
    else:
        fields = _FIELDS[resource]
        records = rows(resource)
        if detail is None:
            data = [{key: row[key] for key in fields} for row in records]
        else:
            record = next((row for row in records if row[fields[0]] == detail), None)
            if record is None:
                return None
            data = {key: record[key] for key in fields}
    return {
        "schema_version": "1.0",
        "project_id": project,
        "resource": resource,
        "as_of": as_of,
        "data": data,
    }
