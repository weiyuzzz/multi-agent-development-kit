"""Public notification selectors, independent of login and authorization."""

from pathlib import Path

from . import InboxError

SHARED = "JohnBrown-31243"
MAC = "mac"
CLOUD = "cloud-codex-02"
WORKERS = (MAC, CLOUD)


def scope(directory, account, issue, worker_id, legacy_issues):
    if worker_id is None:
        if issue not in legacy_issues:
            raise InboxError("invalid_scope")
        return Path(directory)
    if account != SHARED or (worker_id, issue) not in ((MAC, 52), (CLOUD, 53)):
        raise InboxError("identity_needs_review")
    root = Path(directory) / "worker-inbox-v1"
    if root.is_symlink() or (root / worker_id).is_symlink():
        raise InboxError("cache_error")
    return root / worker_id
