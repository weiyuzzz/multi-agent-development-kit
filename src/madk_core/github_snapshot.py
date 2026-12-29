"""Small, private control repositories. Cache only immutable Git objects."""

import re
import time
from collections import Counter
from functools import lru_cache

from .device import GhClient
from .errors import NotFoundError, PolicyViolation


class SnapshotClient(GhClient):
    def __init__(self, project):
        super().__init__(background=True)
        self.project = project
        self.metrics = Counter()
        self.index = lru_cache(4)(self._index)
        self.blobs = {}

    def _request(self, method, path, **kwargs):
        start = time.monotonic()
        self.metrics[method] += 1
        try:
            return super()._request(method, path, **kwargs)
        finally:
            self.metrics["github_ms"] += round((time.monotonic() - start) * 1000)

    def project_revision(self, repository):
        if repository != self.project:
            raise PolicyViolation("Unexpected control repository")
        sha = self.get_json(f"/repos/{repository}/commits/HEAD")["sha"]
        if not re.fullmatch("[a-f0-9]{40}", sha):
            raise PolicyViolation("Invalid control commit")
        return sha

    def _index(self, sha):
        result = self.get_json(f"/repos/{self.project}/git/trees/{sha}", params={"recursive": "1"})
        if result.get("truncated") is not False:
            return None
        return {row["path"]: row for row in result["tree"]}

    def get_contents(self, repository, path, *, ref=None):
        if repository != self.project or not re.fullmatch("[a-f0-9]{40}", ref or ""):
            return super().get_contents(repository, path, ref=ref)
        tree = self.index(ref)
        if tree is None:
            return super().get_contents(repository, path, ref=ref)
        if path not in tree:
            self.metrics["absent"] += 1
            raise NotFoundError("Path absent at pinned commit")
        row = tree[path]
        if row["type"] != "blob" or row["mode"] not in ("100644", "100755"):
            raise PolicyViolation("Expected regular project file")
        sha = row["sha"]
        if sha in self.blobs:
            self.metrics["hits"] += 1
            return self.blobs[sha]
        blob = super().get_contents(repository, path, ref=ref)
        if blob.sha != sha:
            raise PolicyViolation("Contents and tree disagree")
        if len(self.blobs) >= 128:
            self.blobs.clear()
        self.blobs[sha] = blob
        return blob
