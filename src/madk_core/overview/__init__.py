"""Authorized, atomic data projection for the React workbench."""


def project_data(api, session, projects):
    """Only pass host-selected projects. Never serialize a partial or denied response."""
    panels = {}
    for project in projects:
        data = {}
        for resource in ("summary", "assignments", "workers", "sessions"):
            result = api.read(
                {"method": "GET", "project_id": project, "resource": resource}, session=session
            )
            if result.get("project_id") != project or result.get("resource") != resource:
                raise PermissionError("overview unavailable")
            data[resource] = result["data"]
        summary = data.pop("summary")
        if summary != {key: len(rows) for key, rows in data.items()}:
            raise ValueError("inconsistent snapshot")
        panels[project] = dict(data, as_of=result["as_of"], project_id=project)
    if not panels:
        raise PermissionError("overview unavailable")
    return panels
