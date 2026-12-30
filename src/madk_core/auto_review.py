"""Leader evidence checks. A passed check is never merge consent."""

import hashlib
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

from . import leader_host, merge_gate, worker
from .github_adapter import GitHubProjectAdapter
from .lifecycle import digest, revision_source
from .merge_preview import candidate
from .planning import require
from .worker_host import supervised
from .worker_host.runner import _process, profile, verify
from .worker_host.store import StateStore
from .workspace import _git


def evaluate(args, folder, review, evidence):
    source = args.manifest.parent / "accept.py"
    program = source.read_bytes()
    require(
        hashlib.sha256(program).hexdigest() == args.spec["review_sha256"],
        "Local acceptance program changed",
    )
    checkout = folder / "repo"
    require(
        _git(checkout, "rev-parse", "HEAD") == review["checkpoint"]
        and not _git(checkout, "status", "--porcelain", "--ignored"),
        "Dirty or changed acceptance checkout",
    )
    files = supervised._tree(checkout, checkout=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "accept.py").write_bytes(program)
        sample = root / "sample"
        shutil.copytree(checkout, sample, ignore=shutil.ignore_patterns(".git"), symlinks=True)
        require(files == supervised._tree(sample), "Acceptance copy changed")
        (root / "input.json").write_text(json.dumps(evidence), encoding="utf-8")
        output = root / "verdict.json"
        _process(
            [sys.executable, "-I", "-B", str(root / "accept.py"), str(root / "input.json")],
            sample,
            output,
            args.timeout,
        )
        decision = supervised._read(output)
        require(
            isinstance(decision, dict)
            and set(decision) == {"passed", "feedback"}
            and type(decision["passed"]) is bool
            and isinstance(decision["feedback"], str)
            and len(decision["feedback"]) <= 1000
            and (decision["feedback"] == "" if decision["passed"] else decision["feedback"].strip())
            and files == supervised._tree(sample),
            "Invalid independent acceptance result",
        )
    return decision


def decide(adapter, secret, args, config, record):
    issue = record["issue_ref"]
    task = config["policies"]["outcome_control"]["tasks"][issue]
    result = "accepted" if record["passed"] else "rejected"
    params = dict(
        vars(args),
        assignment_id=record["assignment_id"],
        checkpoint=record["checkpoint"],
        spent=task["points"],
        decision=[[c["id"], result, "device", "audit-" + digest(record)] for c in task["criteria"]],
        feedback=record["feedback"],
    )
    status = leader_host.decide(adapter, secret, SimpleNamespace(**params))
    print(json.dumps(status), flush=True)
    require(not status["disagreement"], "GSD changed after review")


def _prior_feedback(config, packet, path):
    prior = revision_source(config, packet)
    if not prior:
        return None
    record = supervised._read(path.with_name(prior + ".json"))
    require(
        record["assignment_id"] == prior
        and record["issue_ref"] == packet["issue_ref"]
        and record["passed"] is False
        and record["feedback"] == config["policies"]["lifecycle"]["feedback"][prior],
        "Rework feedback changed",
    )
    return record["feedback"]


def examine(adapter, secret, args, config, event, revision, released):
    key, data = event["aggregate_id"], event["payload"]
    name = event["actor_id"]
    identity = config["project_id"], name
    session, folder = supervised.location(args.project_repository, identity, key)
    path = args.state_dir / "reviews" / (key + ".json")
    with StateStore(args.manifest.parent / name, read_only=True).host_lock(*identity):
        require(
            session == data["from_session_id"]
            and supervised._read(folder / "tested.json")["checkpoint"] == data["checkpoint_commit"],
            "No matching stopped local Worker",
        )
        if released:
            record = supervised._read(path)
            require(
                record["checkpoint"] == data["checkpoint_commit"]
                and record["assignment_id"] == key
                and record["issue_ref"] == data["issue_ref"],
                "Release receipt changed",
            )
            decide(adapter, secret, args, config, record)
            return None
        for _ in range(6):
            gate, _, repo, report = merge_gate._review(adapter, secret, key)
            if gate["ci"] not in ("pending", "unknown"):
                break
            time.sleep(15)
        require(
            gate["recommendation"] == "merge" or gate["reasons"] == ["ci_failure"],
            "Unverified PR, scope or CI. Retain the lease",
        )
        advisory = leader_host._review(adapter, secret, args, config, event, revision)
        require(
            advisory["checkpoint"] == gate["checkpoint"] and advisory["ci"] == gate["ci"],
            "Review state changed",
        )
        # The immutable Worker receipt describes its own checkout. The target
        # can advance between two approved merges, even across a restart.
        delivery = {
            k: v
            for k, v in gate.items()
            if k not in ("base_sha", "pr_base_sha", "merge_tree_sha", "preview_source")
        }
        delivery["base_sha"] = supervised._read(folder / "execution.json")["checkpoint"]
        evidence = {"review": delivery, "inspect": advisory["inspect"]}
        checks = adapter.client.get_json(
            f"/repos/{repo}/commits/{gate['checkpoint']}/check-runs",
            params={"filter": "latest", "per_page": 100},
        )
        require(
            len(checks["check_runs"]) == checks["total_count"]
            and all(c["head_sha"] == gate["checkpoint"] for c in checks["check_runs"]),
            "Incomplete CI evidence",
        )
        evidence["checks"] = [
            {k: c[k] for k in ("id", "status", "conclusion")} for c in checks["check_runs"]
        ]
        prior = _prior_feedback(config, supervised._read(folder / "packet.json"), path)
        if prior:
            evidence["prior"] = prior
        verdict = (
            evaluate(args, folder, gate, evidence)
            if gate["ci"] == "success"
            else {"passed": False, "feedback": "CI failed at " + gate["pr"] + ". Fix the suite."}
        )
        record = dict(
            verdict,
            assignment_id=key,
            issue_ref=data["issue_ref"],
            checkpoint=gate["checkpoint"],
            pr=gate["pr"],
            evidence=digest(evidence),
            program=args.spec["review_sha256"],
        )
        require(gate == merge_gate.merge_gate(adapter, secret, key), "Delivery changed")
        worker._save_once(path, record)
        if verdict["passed"]:
            return record
        args.authorize(adapter.load_project_config(), adapter.load_agents_registry())
        release = adapter.release_delivery(
            key,
            actor_credential=secret,
            stopped_session=session,
            checkpoint=report["checkpoint_commit"],
        )
        require(release["lease_released"], "Verify rejection release")
        decide(adapter, secret, args, config, record)
        return None


def _test_candidate(review, repo, packet, timeout):
    """Test the exact integration tree before the interactive decision."""
    tests = profile(packet, review["base"])
    with candidate(repo, review["base_sha"], review["checkpoint"]) as (git, tree):
        require(tree == review["merge_tree_sha"], "Integration tree changed")
        entries = _git(git, "ls-tree", "-r", "-z", tree).rstrip("\0").split("\0")
        require(
            all(row.startswith(("100644 blob ", "100755 blob ")) for row in entries),
            "Use regular files in automatic integration tests",
        )
        sample = git.parent / "sample"
        sample.mkdir()
        _git(git, "--work-tree=" + str(sample), "read-tree", "--reset", "-u", tree)
        before = supervised._tree(sample)
        results = verify(sample, tests, timeout)
        require(before == supervised._tree(sample), "Integration suite modified its inputs")
        return [{"command": command, "result": result} for command, result in results]


def finish(adapter, secret, args, key, record):
    config, agents, _, revision = leader_host._snapshot(adapter, secret, args)
    args.authorize(config, agents)
    require(record["passed"] and record["assignment_id"] == key, "Acceptance missing")
    pinned = GitHubProjectAdapter(
        adapter.client, adapter.project_repository, project_branch=revision
    )
    packet = pinned.get_assignment_packet(record["issue_ref"], key)

    def test_candidate(review, repo):
        require(
            repo == args.spec["business"] and review["pr"] == record["pr"],
            "Acceptance target changed",
        )
        return _test_candidate(review, repo, packet, args.timeout)

    gate = merge_gate.merge_gate(
        adapter,
        secret,
        key,
        confirm=True,
        expected=record["checkpoint"],
        expected_packet=packet,
        authorize=args.authorize,
        test_candidate=test_candidate,
    )
    require(gate["lease_released"], "Release missing")
    decide(adapter, secret, args, config, record)
