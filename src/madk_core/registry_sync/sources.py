"""Pin each administrator-verified GitHub source in the inbox transaction."""

import re


def bind_source(db, project, repository_id):
    # Recheck inside BEGIN IMMEDIATE. Even an already-open instance can see another
    # process upgrade the inbox between fetch and enqueue.
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == 2:
        row = db.execute(
            "SELECT repository_id FROM github_sources WHERE project_id = ?", (project,)
        ).fetchone()
        if row:
            if row[0] != repository_id:
                raise ValueError("Project source mismatch")
            return
    elif version != 1:
        raise ValueError("Unsupported Registry Sync database version")

    if repository_id is None:
        return
    if (
        not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", project)
        or not isinstance(repository_id, str)
        or not re.fullmatch("[1-9][0-9]*", repository_id)
    ):
        raise ValueError("Invalid repository source")
    # A v1 pull and a local export are indistinguishable. Neither can establish
    # provenance for a new pull. Include pending jobs, even before first recovery.
    if db.execute(
        "SELECT 1 FROM jobs WHERE project_id = ? AND action = 'ingest' LIMIT 1", (project,)
    ).fetchone():
        raise ValueError("Unknown prior source. Rebuild from verified history")
    if version == 1:
        db.execute("""
            CREATE TABLE github_sources (
                project_id TEXT PRIMARY KEY NOT NULL,
                repository_id TEXT NOT NULL UNIQUE
            )
        """)
        db.execute("PRAGMA user_version = 2")
    if db.execute(
        "SELECT 1 FROM github_sources WHERE repository_id = ?", (repository_id,)
    ).fetchone():
        raise ValueError("Repository source already bound")
    db.execute("INSERT INTO github_sources VALUES (?, ?)", (project, repository_id))
