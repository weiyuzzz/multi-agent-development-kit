"""Explicit public receipt formats for the two non-shared Worker selectors."""

import re

from madk_core.assignment_inbox import LEADER_ID

WINDOWS = "zephyrlin72-source"
CLOUD_ONE = "weiyuzzz"
PROFILES = {
    WINDOWS: (367609241, (26, 28), "Windows"),
    CLOUD_ONE: (LEADER_ID, (27, 48), "云 Codex"),
}
WIN = r"Windows zephyrlin72-source · (win-[A-Za-z0-9_-]+)"
CLOUD = r"云 Codex Linux @weiyuzzz，(?:同一持续)?会话 (weiyuzzz-[A-Za-z0-9_-]+)"
PR_URL = r"https://github\.com/weiyuzzz/multi-agent-development-kit/pull/([1-9][0-9]{0,9})"


def parse(account, task, comment):
    """Return None for unrelated text. Refuse malformed declarations."""
    lines = comment["body"].splitlines()
    if not lines:
        return None
    line = lines[0]
    event = {"comment_id": comment["id"]}
    if account == WINDOWS:
        if (
            line.startswith("DELIVERED / STOPPED")
            and len(lines) > 1
            and lines[1].startswith(task + " · ")
        ):
            header = re.fullmatch(r"DELIVERED / STOPPED · Draft PR " + PR_URL, line)
            identity = re.fullmatch(
                task + r" · " + WIN + r" · [1-9][0-9]* 点 · Refs #" + task.split("-")[1], lines[1]
            )
            commit = (
                re.fullmatch(r"[A-Za-z0-9._/-]+ · ([a-f0-9]{40}) · main [a-f0-9]{40}", lines[2])
                if len(lines) > 2
                else None
            )
            if not (header and identity and commit):
                raise ValueError
            event.update(statements=["DELIVERED", "STOPPED"], pr=int(header[1]), sha=commit[1])
            return identity[1], event
        if not re.match(r"^(ACCEPTED|BLOCKED|STOPPED) · " + task + r"(?![\w-])", line):
            return None
        match = re.match(
            r"^(ACCEPTED|BLOCKED|STOPPED) · "
            + task
            + r" · (?:Reserved 转执行（[^）]+） · )?"
            + WIN
            + r"(?: · |$)",
            line,
        )
    else:
        if not line.startswith(task + " "):
            return None
        match = re.match(
            task
            + r" (ACCEPTED|BLOCKED|STOPPED|已?交付停工)，(?:预留转执行，)?"
            + CLOUD
            + r"[。，]",
            line,
        )
    if not match:
        raise ValueError
    kind, session = match.groups()
    event["statements"] = [kind]
    if kind.endswith("交付停工"):
        event["statements"] = ["DELIVERED", "STOPPED"]
        prs = set(re.findall(r"Draft PR #([1-9][0-9]{0,9})(?![0-9])", line))
        commits = set(re.findall(r"已推送 ([a-f0-9]{40})(?![a-f0-9])", line))
        if len(prs) == len(commits) == 1:
            event.update(pr=int(prs.pop()), sha=commits.pop())
    return session, event
