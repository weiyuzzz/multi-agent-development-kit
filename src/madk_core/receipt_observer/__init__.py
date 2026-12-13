"""Observe public Worker statements without inferring execution or release."""

import http.client
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from functools import partial

from madk_core.assignment_inbox import (
    CANONICAL,
    ENDPOINT,
    TIMESTAMP,
    InboxError,
    _collect,
    _page,
    _positive,
)
from madk_core.assignment_inbox.identity import CLOUD, MAC, SHARED, scope
from madk_core.assignment_inbox.team import ISSUES, PROJECT

from .team import PROFILES, parse

ACCOUNT_ID = 367607264
STATES = {
    "ACCEPTED": "接单声明",
    "BLOCKED": "阻塞声明",
    "DELIVERED": "交付声明",
    "STOPPED": "停工声明",
}
REASONS = {
    "observed": "已关联公开声明，执行权及释放状态未知。",
    "missing": "缺少派单或后续回执。",
    "identity": "共享账号、设备或会话信息不一致，待核对。",
    "order": "回执重复、编辑或顺序异常，待核对。",
    "rework": "返工任务仅展示相关声明，状态待核对。",
    "incomplete": "交付、停工或版本证据不完整。",
    "failed": "公开扫描失败或分页不完整。",
    "cache": "缓存缺失或不可用。",
}
MAC_LINE = re.compile(
    r"^(ACCEPTED|BLOCKED|DELIVERED|STOPPED) · (MADK-52-R[1-9][0-9]*(?:-F[1-9][0-9]*)?)"
    r" · Mac(?: · | )Darwin · (mac-[A-Za-z0-9_-]+) · JohnBrown-31243(?:。| · |$)"
)
CLOUD_LINE = re.compile(
    r"^cloud-codex-02 · 云 Linux · (cc02-[A-Za-z0-9_-]+) · (MADK-53-R[1-9][0-9]*(?:-F[1-9][0-9]*)?)"
    r" · [A-Za-z0-9._/-]+ · (ACCEPTED|BLOCKED|DELIVERED|STOPPED|已交付并停工)(?:。| · |$|(?<=已交付并停工)，)"
)


def _scan(issue, worker, reader):
    endpoint = ENDPOINT.replace("/52/", f"/{issue}/")
    canonical = CANONICAL.replace("/52/", f"/{issue}/")
    fetch = reader or partial(_page, endpoint=endpoint)
    comments = []

    def capture(page, deadline):
        rows, link = fetch(page, deadline)
        if isinstance(rows, list):
            comments.extend(rows)
        return rows, link

    header = re.compile(
        rf"### Leader 派单 · (MADK-{issue}-R[1-9][0-9]*(?:-F[1-9][0-9]*)?) · (首项执行|Reserved 预留) · [1-9][0-9]* 点"
    )
    prefix = (
        "指定 Mac @JohnBrown-31243，Refs #52。"
        if worker == MAC
        else "指定 云 Codex 2 @JohnBrown-31243，Refs #53。Worker ID cloud-codex-02。"
    )
    if worker in PROFILES:
        prefix = f"指定 {PROFILES[worker][2]} @{worker}，Refs #{issue}。"
    rows = _collect(
        capture,
        endpoint,
        canonical,
        header,
        re.compile(re.escape(prefix) + r"(?!.*Worker ID)"),
        stable=True,
    )
    return comments, {row[0]: row[4] for row in rows if row[4]}


def _parse(worker, line):
    if worker == MAC:
        match = MAC_LINE.match(line)
        return match.groups() if match else None
    match = CLOUD_LINE.match(line)
    if match:
        session, task, kind = match.groups()
        return ("DELIVERED" if kind == "已交付并停工" else kind), task, session
    return None


def _evidence(comment, kind):
    body = comment["body"]
    kinds = [kind]
    if kind in ("BLOCKED", "DELIVERED") and re.search(
        r"本项已停工|已交付并停工|本会话停工", body.splitlines()[0]
    ):
        kinds.append("STOPPED")
    record = {"comment_id": comment["id"], "statements": kinds}
    if kind == "DELIVERED":
        # The delivery header and explicit fields identify the submitted PR.
        # Narrative examples in the report may cite unrelated PRs.
        header, *details = body.splitlines()
        prs = set(re.findall(r"\bPR #([1-9][0-9]{0,9})(?![A-Za-z0-9_])", header))
        for line in details:
            if line.lstrip().startswith(">"):
                continue
            prs.update(
                re.findall(
                    r"(?:本次交付|交付|Draft )\s*(?:Draft )?PR[：: ]+#([1-9][0-9]{0,9})(?![A-Za-z0-9_])",
                    line,
                )
            )
            field = re.match(
                r"^\s*(?:[-*] )?(?:交付|本次交付)?\s*(?:Draft )?PR[：: ]+"
                r"#([1-9][0-9]{0,9})(?![A-Za-z0-9_])",
                line,
            )
            if field:
                prs.update(re.findall(r"#([1-9][0-9]{0,9})(?![A-Za-z0-9_])", line))
        commits = set(re.findall(r"(?:完整提交|HEAD) [`]?([0-9a-f]{40})(?![0-9a-f])", body))
        if len(prs) == len(commits) == 1:
            record.update(pr=int(prs.pop()), sha=commits.pop())
    return record


def _associate(comments, tasks, identifier, worker):
    task = tasks.get(identifier)
    if not task:
        return "missing", []
    events = []
    session = None
    previous = None
    started = False
    seen = set()
    for comment in comments:
        cid = comment["id"]
        if cid in seen:
            return "order", []
        seen.add(cid)
        if cid == identifier:
            started = True
        elif tasks.get(cid) == task:
            return "order", []
        else:
            user = comment.get("user") or {}
            if worker in PROFILES:
                parsed_team = parse(worker, task, comment)
                if not parsed_team:
                    continue
                if user.get("login") != worker or user.get("id") != PROFILES[worker][0]:
                    return "identity", []
                current, event = parsed_team
            else:
                if user.get("login") != SHARED and user.get("id") != ACCOUNT_ID:
                    continue
                line = comment["body"].split("\n", 1)[0].rstrip()
                if not re.search(rf"(?<![\w-]){re.escape(task)}(?![\w-])", line):
                    continue
                parsed = _parse(worker, line)
                if (
                    not parsed
                    or parsed[1] != task
                    or user.get("login") != SHARED
                    or user.get("id") != ACCOUNT_ID
                ):
                    return "identity", []
                kind, _, current = parsed
                event = _evidence(comment, kind)
            if session and session != current:
                return "identity", []
            session = current
            if not started:
                return "order", []
            events.append(event)
        created = comment.get("created_at")
        if (
            not isinstance(created, str)
            or not TIMESTAMP.fullmatch(created)
            or created != comment["updated_at"]
        ):
            return "order", []
        stamp = (datetime.fromisoformat(created), cid)
        if previous and stamp <= previous:
            return "order", []
        previous = stamp
    sequence = [kind for event in events for kind in event["statements"]]
    if not sequence:
        return "missing", []
    if sequence not in (
        ["ACCEPTED"],
        ["BLOCKED"],
        ["BLOCKED", "STOPPED"],
        ["ACCEPTED", "BLOCKED"],
        ["ACCEPTED", "BLOCKED", "STOPPED"],
        ["ACCEPTED", "DELIVERED"],
        ["ACCEPTED", "DELIVERED", "STOPPED"],
    ):
        return "order", []
    if "-F" in task:
        return "rework", events
    if "DELIVERED" in sequence and (
        "STOPPED" not in sequence or not any("sha" in e for e in events)
    ):
        return "incomplete", events
    return "observed", events


def _cached_events(raw):
    events = json.loads(raw)
    if not isinstance(events, list):
        raise TypeError
    for event in events:
        if not isinstance(event, dict) or not _positive(event.get("comment_id")):
            raise ValueError
        kinds = event.get("statements")
        if (
            not isinstance(kinds, list)
            or not kinds
            or not all(isinstance(k, str) and k in STATES for k in kinds)
        ):
            raise ValueError
        if set(event) == {"comment_id", "statements"}:
            continue
        if (
            set(event) != {"comment_id", "statements", "pr", "sha"}
            or not _positive(event["pr"])
            or not isinstance(event["sha"], str)
            or not re.fullmatch("[0-9a-f]{40}", event["sha"])
        ):
            raise ValueError
    return events


def observe(directory, worker, issue, identifier, *, live=False, reader=None, account=None):
    if worker is None and account in PROFILES:
        worker = account
    result = {
        "schema_version": "1.0",
        "worker_id": worker,
        "issue": issue,
        "assignment_comment_id": identifier,
        "source": "live" if live else "cache",
        "execution_authorized": False,
        "release_verified": False,
    }
    reason, events = "cache", []
    try:
        if not _positive(identifier) or type(issue) is not int:
            raise InboxError("invalid_scope")
        if worker in PROFILES and account == worker and issue in PROFILES[worker][1]:
            root = scope(directory, account, issue, None, ISSUES) / PROJECT / account / str(issue)
        elif worker in (MAC, CLOUD) and account in (None, SHARED):
            root = scope(directory, SHARED, issue, worker, ISSUES) / PROJECT / SHARED / str(issue)
        else:
            raise InboxError("invalid_scope")
        path = root / "receipt-observer-v1.sqlite3"
        if path.is_symlink() or any(
            parent.is_symlink() for parent in (root, root.parent, root.parent.parent)
        ):
            raise OSError
        if live:
            root.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    "CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY, reason TEXT, events TEXT)"
                )
                reason = "failed"
                comments, tasks = _scan(issue, worker, reader)
                reason, events = _associate(comments, tasks, identifier, worker)
                db.execute(
                    "INSERT OR REPLACE INTO reports VALUES (?,?,?)",
                    (identifier, reason, json.dumps(events)),
                )
        elif path.is_file():
            with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
                row = db.execute(
                    "SELECT reason,events FROM reports WHERE id=?", (identifier,)
                ).fetchone()
                if row and row[0] in REASONS:
                    reason, events = row[0], _cached_events(row[1])
    except InboxError as exc:
        reason, events = (
            ("identity" if str(exc) in ("identity_needs_review", "invalid_scope") else "failed"),
            [],
        )
    except (
        sqlite3.Error,
        OSError,
        http.client.HTTPException,
        ValueError,
        TypeError,
        RecursionError,
    ):
        reason, events = ("failed" if live else "cache"), []
    result.update(
        status="observed" if reason == "observed" else "unknown",
        reason=REASONS[reason],
        receipts=events,
    )
    return result
