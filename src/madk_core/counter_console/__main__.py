"""Foreground console with a closed command grammar."""

import argparse
import re
import sys
from uuid import uuid4

from madk_core.counter_session import supervised
from madk_core.session_control import Command, Target


def target(label):
    return Target("demo", "cloud-codex-02", label, uuid4().hex)


def interact(source, sessions, *, fail_first=False):
    history = {}
    print("A/B direct/leader progress/pause/resume/stop/retry 1-9999 | exit", flush=True)
    for line in source:
        if line.strip() == "exit":
            return
        match = re.fullmatch(
            r"(A|B) (direct|leader) (progress|pause|resume|stop|retry) ([1-9][0-9]{0,3})",
            line.strip(),
        )
        if not match:
            print("输入无效", flush=True)
            continue
        label, channel, action, number = match.groups()
        session = sessions[label]
        key = (label, number)
        previous = history.get(key)
        print("请求", label, channel, action, number, flush=True)
        try:
            if action == "retry":
                if not previous or channel != previous.channel or channel != "direct":
                    raise ValueError
                obs = session.retry_sync(previous)
                kind = "仅同步"
            else:
                cmd = Command(session.counter.target, number, channel, action)
                if not previous and channel == "direct" and fail_first:
                    session.leader.leader_online = False
                try:
                    obs = session.issue(cmd)
                finally:
                    session.leader.leader_online = True
                if channel == "direct":
                    fail_first = False
                history[key] = cmd
                kind = "历史回执" if previous else "进程回执"
        except ValueError:
            print("拒绝：编号、渠道或状态无效", flush=True)
            continue
        r = obs.receipt
        print(label, kind, r.worker, obs.state, "计数", obs.count if obs.count is not None else "?",
              "同步", r.leader, r.attempts, flush=True)
    print("EOF", flush=True)


def run(source, *, fail_first=False):
    try:
        with supervised(target("A")) as a, supervised(target("B")) as b:
            interact(source, {"A": a, "B": b}, fail_first=fail_first)
    except KeyboardInterrupt:
        print("中断，未确认的指令状态未知", flush=True)
        return 130
    except (OSError, RuntimeError):
        print("会话异常，状态未知", flush=True)
        return 1
    print("已回收演示进程", flush=True)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["demo"])
    parser.add_argument("--fail-first-sync", action="store_true")
    args = parser.parse_args()
    raise SystemExit(run(sys.stdin, fail_first=args.fail_first_sync))
