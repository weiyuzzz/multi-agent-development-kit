"""Interactive Leader gate for persisted MADK deliveries."""

import json
import re
import sys

from .delivery import require_clean
from .errors import PolicyViolation
from .github_adapter import GitHubProjectAdapter
from .leader_auto_review import _in_scope, recommend
from .leader_status import _ci
from .merge_preview import preview, target, verify_merge


def _require(condition, message):
    if not condition:
        raise PolicyViolation(message)


def _pull(client, path, report, repo):
    pr = client.get_json(path)
    _require(
        pr.get("html_url") == report["pr_url"]
        and pr["head"]["sha"] == report["checkpoint_commit"]
        and pr["head"]["ref"] == report["branch"]
        and pr["head"]["repo"]["full_name"] == repo
        and pr["base"]["repo"]["full_name"] == repo
        and pr["base"]["ref"] == report["base"],
        "PR identity or reviewed target changed",
    )
    return pr


def _review(adapter, credential, key, expected_packet=None):
    # Pin only one read pass. Never reuse this adapter for writes or across the prompt.
    revision = adapter._read_ref()
    if revision == adapter.project_branch:
        return _inspect(adapter, credential, key, expected_packet)
    pinned = GitHubProjectAdapter(
        adapter.client, adapter.project_repository, project_branch=revision
    )
    result = _inspect(pinned, credential, key, expected_packet)
    _require(adapter._read_ref() == revision, "Project changed during merge review")
    return result


def _inspect(adapter, credential, key, expected_packet):
    delivery = adapter.verify_delivery(key, actor_credential=credential)
    _require(not delivery["lease_released"], "Delivery already released")
    report = delivery["report"]
    packet = adapter.get_assignment_packet(report["issue_ref"], key)
    _require(expected_packet is None or packet == expected_packet, "Integration packet changed")
    require_clean(report, packet)
    repo = adapter.delivery_repository(packet)
    match = re.fullmatch(
        rf"https://github\.com/{re.escape(repo)}/pull/([1-9][0-9]*)", report["pr_url"]
    )
    _require(match, "Unexpected PR URL")
    path = f"/repos/{repo}/pulls/{match[1]}"
    client = adapter.client
    pr = _pull(client, path, report, repo)
    files = client.get_json(path + "/files", params={"per_page": 100})
    _require(
        isinstance(files, list)
        and 0 < len(files) <= 100
        and type(pr.get("changed_files")) is int
        and len(files) == pr["changed_files"]
        and len({f["filename"] for f in files}) == len(files),
        "Incomplete PR file list",
    )
    paths = [f["filename"] for f in files]
    paths.extend(f["previous_filename"] for f in files if f.get("status") == "renamed")
    head = report["checkpoint_commit"]
    _require(
        all(re.fullmatch("[a-f0-9]{40}", sha) for sha in (head, pr["base"]["sha"])),
        "Full commit IDs required",
    )
    ci = _ci(client, repo, head)
    review = recommend(
        ci=ci,
        head_matches=True,
        pr_state=pr.get("state"),
        out_of_scope=any(not _in_scope(p, packet["scope"]) for p in paths),
    )
    if pr.get("draft") is not False or pr.get("merged") is not False:
        review["recommendation"] = "hold"
        review["reasons"].append("draft_or_unverified")
    if review["recommendation"] == "merge":
        base_sha, tree, source = preview(client, repo, pr)
        review.update(merge_tree_sha=tree, preview_source=source)
    else:
        base_sha = target(client, repo, report["base"])
    return (
        {
            **review,
            "assignment_id": key,
            "leader": packet["created_by_leader"],
            "project_id": report["project_id"],
            "issue_ref": report["issue_ref"],
            "pr": report["pr_url"],
            "base": report["base"],
            "base_sha": base_sha,
            "pr_base_sha": pr["base"]["sha"],
            "session": report["from_session_id"],
            "checkpoint": head,
            "ci": ci,
        },
        path,
        repo,
        report,
    )


def _confirm(review):
    _require(sys.stdin.isatty() and sys.stderr.isatty(), "Interactive terminal required")
    print(json.dumps(review), file=sys.stderr)
    phrase = f"MERGE {review['checkpoint']} STOPPED {review['session']}"
    print(f"Confirm merge and attest Worker stopped. Type {phrase}", file=sys.stderr, flush=True)
    _require(sys.stdin.readline().rstrip("\n") == phrase, "Confirmation refused")


def merge_gate(
    adapter,
    credential,
    key,
    confirm=False,
    *,
    expected=None,
    expected_packet=None,
    authorize=None,
    test_candidate=None,
):
    _require(
        credential and not (adapter.project_branch or adapter.agents_path or adapter.config_path),
        "Use an Agent credential and default project paths",
    )
    try:
        snapshot = _review(adapter, credential, key, expected_packet)
        review, path, repo, report = snapshot
        if not confirm:
            return review
        _require(review["recommendation"] == "merge", "Review held. No merge attempted")
        _require(expected is None or expected == review["checkpoint"], "Reviewed SHA changed")
        tests = test_candidate(review.copy(), repo) if test_candidate else None
        _confirm(dict(review, integration_tests=tests) if tests else review)
        _require(
            snapshot == _review(adapter, credential, key, expected_packet),
            "Review changed. Confirm again",
        )
        if authorize:
            authorize(adapter.load_project_config(), adapter.load_agents_registry())
        audit = f".madk/merge-gates/{key}/{review['base_sha']}"
        record = dict(review, human_confirmed=True, stopped_session=review["session"])
        if tests:
            record["integration_tests"] = tests
        adapter._write_immutable_json(audit + "/confirmed.json", record, f"Confirm merge {key}")
        current = _pull(adapter.client, path, report, repo)
        _require(
            current.get("state") == "open"
            and current.get("draft") is False
            and current.get("merged") is False
            and target(adapter.client, repo, review["base"]) == review["base_sha"],
            "PR changed before merge",
        )
        result = adapter.client.put_json(
            path + "/merge", {"sha": review["checkpoint"], "merge_method": "merge"}
        )
        _require(
            result.get("merged") is True and re.fullmatch("[a-f0-9]{40}", result.get("sha") or ""),
            "Merge unconfirmed. Check GitHub before retrying",
        )
        pr = _pull(adapter.client, path, report, repo)
        _require(
            pr.get("merged") is True
            and pr.get("state") == "closed"
            and pr.get("merge_commit_sha") == result["sha"],
            "Merge readback failed. Lease retained",
        )
        verify_merge(adapter.client, repo, review, result["sha"])
        record = dict(record, merge_commit=result["sha"])
        adapter._write_immutable_json(audit + "/merged.json", record, f"Verify merge {key}")
        released = adapter.release_delivery(
            key,
            actor_credential=credential,
            stopped_session=review["session"],
            checkpoint=review["checkpoint"],
        )
        _require(released["lease_released"] is True, "Release unconfirmed")
        return dict(record, lease_released=True, audit=audit)
    except (KeyError, TypeError, AttributeError):
        raise PolicyViolation("Incomplete merge evidence. Check PR and lease state") from None
