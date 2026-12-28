"""Bounded role projections. Only the read-only client can see cached event blobs."""

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

from .errors import PolicyViolation
from .github_adapter import _EVENT_PARTITIONS_DIR, GitHubProjectAdapter
from .github_client import GitHubFile


def blob_id(raw):
    return hashlib.sha1(b"blob %d\0" % len(raw) + raw, usedforsecurity=False).hexdigest()


class ContextReader:
    """Resolve partition IDs at a fixed commit, then reuse verified Git objects."""

    def __init__(self, client, repo, revision, cache):
        self.client, self.repo, self.revision = client, repo, revision
        self.cache = Path(cache) if cache else None
        self.index = None
        self.hits = self.downloads = 0

    def get_json(self, path, **kwargs):
        return self.client.get_json(path, **kwargs)

    def get_contents(self, repository, path, *, ref=None):
        if repository != self.repo or ref != self.revision:
            raise PolicyViolation("Context snapshot changed")
        if not self.cache or not path.startswith(_EVENT_PARTITIONS_DIR + "/"):
            return self.client.get_contents(repository, path, ref=ref)
        if self.index is None:
            rows = self.get_json(
                f"/repos/{repository}/contents/{_EVENT_PARTITIONS_DIR}", params={"ref": ref}
            )
            if not isinstance(rows, list):
                raise PolicyViolation("Missing partition listing")
            self.index = {r["path"]: r["sha"] for r in rows if r.get("type") == "file"}
        sha = self.index.get(path)
        # GitHub may truncate directory listings. Read unlisted files directly.
        if not isinstance(sha, str) or not re.fullmatch("[a-f0-9]{40}", sha):
            self.downloads += 1
            return self.client.get_contents(repository, path, ref=ref)
        target = self.cache / sha
        if target.is_file() and not target.is_symlink() and target.stat().st_size <= 512000:
            raw = target.read_bytes()
            if blob_id(raw) == sha:
                self.hits += 1
                return GitHubFile(raw.decode(), sha)
        fresh = self.client.get_contents(repository, path, ref=ref)
        raw = fresh.content.encode()
        if blob_id(raw) != sha or fresh.sha != sha or len(raw) > 512000:
            raise PolicyViolation("Partition content does not match snapshot")
        self.downloads += 1
        self.cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.cache, delete=False) as tmp:
            tmp.write(raw)
        os.replace(tmp.name, target)
        return fresh


def worker_task(packet):
    """Allowlist the fields of a single verified assignment."""
    task = {
        k: packet[k]
        for k in (
            "assignment_id",
            "issue_ref",
            "assignment_type",
            "goal",
            "branch",
            "scope",
            "out_of_scope",
            "acceptance_criteria",
            "dependencies",
            "tests",
            "delivery",
            "reserved_continuation_authorized",
            "points",
        )
    }
    for key in ("read_first", "context_budget"):
        if key in packet:
            task[key] = packet[key]
    return task


def context(adapter, credential, cache, *, issue=None, assignment_id=None, budget=6000):
    """No inferred authorization, even on a cache hit or a clean review."""
    if adapter.project_branch or adapter.agents_path or adapter.config_path:
        raise PolicyViolation("Use the default project branch and registry")
    repo = adapter.project_repository
    identity = adapter.check_identity(credential)
    worker = bool(issue and assignment_id)
    if bool(issue) != bool(assignment_id) or not (worker or identity["is_leader"]):
        raise PolicyViolation("Worker context requires one Issue and assignment")
    rev = adapter.client.get_json(f"/repos/{repo}/commits/HEAD")["sha"]
    if not re.fullmatch("[a-f0-9]{40}", rev):
        raise PolicyViolation("Expected a complete commit ID")
    key = hashlib.sha256(
        json.dumps([repo, identity["project_id"], identity["agent_id"]]).encode()
    ).hexdigest()
    reader = ContextReader(adapter.client, repo, rev, None if worker else Path(cache) / key)
    snapshot = GitHubProjectAdapter(reader, repo, project_branch=rev)
    if snapshot.check_identity(credential) != identity:
        raise PolicyViolation("Project identity changed")
    result = {"project": identity["project_id"], "revision": rev, "execution_authorized": False}
    if worker:
        packet = snapshot.get_assignment_packet(
            issue,
            assignment_id,
            expected_worker=identity["agent_id"],
            expected_project=identity["project_id"],
        )
        result["task"] = worker_task(packet)
        if "delivery_repository" in packet:
            result["task"]["delivery_repository"] = snapshot.delivery_repository(packet)
    else:
        policies = snapshot.load_project_config()["policies"]
        plan = policies.get("dispatch")
        if "outcome_control" in policies:
            from .control import project_state
            result["decision"] = project_state(policies)
        result["paused"] = plan["paused"] if plan else None
        result["outcomes"] = {k: v["state"] for k, v in plan["outcomes"].items()} if plan else {}
        events = snapshot.read_events()
        if any(e.get("project_id") != identity["project_id"] for e in events):
            raise PolicyViolation("Unexpected event project")
        result["event_count"] = len(events)
        result["recent"] = [
            {k: e[k] for k in ("event_type", "aggregate_id", "event_id")} for e in events[-8:]
        ]
        result["older_events"] = max(0, len(events) - 8)
        result["partition_hits"] = reader.hits
        result["partition_downloads"] = reader.downloads
    if len(json.dumps(result, ensure_ascii=False).encode()) > budget:
        raise PolicyViolation("Context byte budget exceeded. Narrow scope or increase explicitly.")
    return result
