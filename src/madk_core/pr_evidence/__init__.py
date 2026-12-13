"""Verify fixed, public GitHub PR evidence without modifying remote state."""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from ..models import utc_now
from .transport import (
    API_ORIGIN,
    COMMITS_PATH,
    MAX_COMMITS,
    NUMBER,
    PAGE_SIZE,
    REPOSITORY,
    AnonymousGitHub,
    Unavailable,
)

BASE_BRANCH = "main"
HEAD_BRANCH = "madk-live/issue-3-normalize-fa3c596"
HEAD_SHA = "c240faa6f7546ba8f8e78920c94da83cfb80cbae"
CHECKPOINT_SHA = "7fc8cb37fc75f8f9f8c8d404159bed51090b4300"
_SHA = re.compile(r"[0-9a-f]{40}")
_LINK = re.compile(r'\s*<([^<>]+)>\s*;\s*rel="(next|prev|first|last)"\s*')


@dataclass(frozen=True)
class Pull:
    number: int
    state: str
    base_branch: str
    base_repo: str
    base_sha: str
    head_branch: str
    head_repo: str
    head_sha: str
    count: int
    repo_id: int | None

    def mismatch(self) -> str | None:
        if self.number != NUMBER:
            return "pr_number_changed"
        if (self.base_repo, self.head_repo) != (REPOSITORY, REPOSITORY):
            return "repository_changed"
        if (self.base_branch, self.head_branch) != (BASE_BRANCH, HEAD_BRANCH):
            return "branch_changed"
        if self.head_sha != HEAD_SHA:
            return "head_changed"
        if self.state != "open":
            return "pr_state_changed"
        return None


def _string(value):
    if not isinstance(value, str) or not value:
        raise Unavailable("malformed_pr")
    return value


def _sha(value):
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def _pull(response) -> Pull:
    body = response.body
    if not isinstance(body, dict):
        raise Unavailable("malformed_pr")
    state, merged = body.get("state"), body.get("merged")
    number, count = body.get("number"), body.get("commits")
    if (
        state not in ("open", "closed")
        or type(merged) is not bool
        or merged
        and state != "closed"
        or type(number) is not int
        or number < 1
        or type(count) is not int
        or count < 0
    ):
        raise Unavailable("malformed_pr")

    refs = []
    repo_ids = []
    for item in (body.get("base"), body.get("head")):
        if not isinstance(item, dict) or not _sha(item.get("sha")):
            raise Unavailable("malformed_pr")
        repo = item.get("repo")
        if repo is None:
            raise Unavailable("repository_missing")
        if not isinstance(repo, dict):
            raise Unavailable("malformed_pr")
        refs.extend((_string(item.get("ref")), _string(repo.get("full_name")), item["sha"]))
        repo_id = repo.get("id")
        if repo_id is not None and (type(repo_id) is not int or repo_id < 1):
            raise Unavailable("malformed_pr")
        repo_ids.append(repo_id)
    base_id, head_id = repo_ids
    if refs[1] == refs[4] and base_id is not None and head_id is not None and base_id != head_id:
        raise Unavailable("repository_identity_conflict")
    return Pull(number, "merged" if merged else state, *refs, count, base_id)


def _pagination(link: str | None, page: int, page_count: int, repo_id: int | None) -> None:
    """Validate Link metadata without requesting any URL taken from the response."""
    links = {}
    if link:
        for value in link.split(","):
            match = _LINK.fullmatch(value)
            if not match or match[2] in links:
                raise Unavailable("pagination_invalid")
            url, relation = match[1], match[2]
            try:
                target = urlsplit(url)
                query = parse_qs(target.query, strict_parsing=True)
            except ValueError:
                raise Unavailable("pagination_invalid") from None
            paths = {COMMITS_PATH}
            if repo_id is not None:
                paths.add(f"/repositories/{repo_id}/pulls/{NUMBER}/commits")
            destinations = {"next": page + 1, "prev": page - 1, "first": 1, "last": page_count}
            destination = destinations[relation]
            if (
                f"{target.scheme}://{target.netloc}" != API_ORIGIN
                or target.path not in paths
                or target.fragment
                or query != {"per_page": [str(PAGE_SIZE)], "page": [str(destination)]}
                or not 1 <= destination <= page_count
            ):
                raise Unavailable("pagination_invalid")
            links[relation] = destination
    if page < page_count and "next" not in links:
        raise Unavailable("pagination_incomplete")


def _commits(client, pull: Pull) -> dict[str, list[str]]:
    count = pull.count
    if not 0 < count <= MAX_COMMITS:
        raise Unavailable("pagination_incomplete")
    page_count = (count + PAGE_SIZE - 1) // PAGE_SIZE
    commits = {}
    for page in range(1, page_count + 1):
        response = client.commits(page)
        if not isinstance(response.body, list):
            raise Unavailable("malformed_commits")
        size = min(PAGE_SIZE, count - (page - 1) * PAGE_SIZE)
        if len(response.body) != size:
            raise Unavailable("pagination_incomplete")
        _pagination(response.link, page, page_count, pull.repo_id)
        for item in response.body:
            if not isinstance(item, dict) or not _sha(item.get("sha")):
                raise Unavailable("malformed_commits")
            sha, parents = item["sha"], item.get("parents")
            if not isinstance(parents, list) or any(
                not isinstance(parent, dict) or not _sha(parent.get("sha")) for parent in parents
            ):
                raise Unavailable("malformed_commits")
            parent_shas = [parent["sha"] for parent in parents]
            if sha in commits or sha in parent_shas or len(set(parent_shas)) != len(parent_shas):
                raise Unavailable("malformed_commits")
            commits[sha] = parent_shas
    positions = {sha: position for position, sha in enumerate(commits)}
    if any(
        positions.get(parent, -1) >= positions[sha]
        for sha, parents in commits.items()
        for parent in parents
    ):
        raise Unavailable("malformed_commits")
    return commits


def _contains_checkpoint(commits: dict[str, list[str]]) -> bool:
    pending = [HEAD_SHA]
    visited = set()
    while pending:
        current = pending.pop()
        if current == CHECKPOINT_SHA:
            return True
        if current not in visited:
            visited.add(current)
            pending.extend(commits.get(current, []))
    return False


def _summary(status: str, reason: str, pull: Pull | None = None, checkpoint: str | None = None):
    return {
        "checked_at": utc_now(),
        "pr_state": pull.state if pull else None,
        "head_sha": pull.head_sha if pull else None,
        "checkpoint_sha": checkpoint,
        "status": status,
        "reason": reason,
    }


def check(*, live: bool = False) -> dict:
    """Require explicit opt-in for all network access."""
    if not live:
        return _summary("unknown", "live_flag_required")
    return verify(AnonymousGitHub())


def verify(client) -> dict:
    pull = None
    checkpoint = None
    try:
        pull = _pull(client.pull())
        if reason := pull.mismatch():
            return _summary("mismatch", reason, pull)
        commits = _commits(client, pull)
        confirmed = _pull(client.pull())
        if confirmed != pull:
            return _summary("mismatch", "pr_changed_during_read", confirmed)
        if CHECKPOINT_SHA not in commits:
            raise Unavailable("checkpoint_missing")
        checkpoint = CHECKPOINT_SHA
        if HEAD_SHA not in commits:
            raise Unavailable("head_commit_missing")
        if next(reversed(commits)) != HEAD_SHA:
            return _summary("mismatch", "commit_list_head_changed", pull, checkpoint)
        if not _contains_checkpoint(commits):
            return _summary("mismatch", "checkpoint_not_ancestor", pull, checkpoint)
    except Unavailable as exc:
        return _summary("unknown", str(exc), pull, checkpoint)
    return _summary("match", "checkpoint_chain_verified", pull, checkpoint)
