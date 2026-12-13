import subprocess
import sys
from datetime import UTC, datetime

import pytest

from madk_core.assignment_inbox import LEADER_ID, InboxError
from madk_core.assignment_inbox.identity import CLOUD, MAC, SHARED
from madk_core.assignment_inbox.team import ACCOUNTS
from madk_core.inbox_watch import intake
from madk_core.worker_brief import REQUIREMENT


def row(account=SHARED, issue=52, n=1, stage="首项执行"):
    platform = ACCOUNTS[account] if issue != 53 else "云 Codex 2"
    marker = "Worker ID cloud-codex-02。" if issue == 53 else ""
    return {
        "id": n,
        "user": {"login": "weiyuzzz", "id": LEADER_ID},
        "updated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "body": f"### Leader 派单 · MADK-{issue}-R{n} · {stage} · 5 点\n指定 {platform} @{account}，Refs #{issue}。{marker}",
    }


def args(root, account=SHARED, issue=52, worker=MAC):
    flags = ["--worker-id", worker] if worker else []
    return ["--cache-dir", str(root), "--account", account, "--issue", str(issue), *flags, "--live"]


@pytest.mark.parametrize(
    "identity",
    [
        (SHARED, 52, MAC),
        (SHARED, 53, CLOUD),
        ("weiyuzzz", 27, None),
        ("zephyrlin72-source", 26, None),
    ],
)
def test_one_scan(tmp_path, monkeypatch, capsys, identity):
    calls = []

    def fetch(*_):
        calls.append(1)
        return [row(*identity[:2])], None

    monkeypatch.setattr(intake, "_page", fetch)
    assert intake.main(args(tmp_path, *identity)) == 0
    assert REQUIREMENT in capsys.readouterr().out
    assert calls == [1]


def test_restart(tmp_path):
    script = f"""from madk_core.inbox_watch import intake
import sys
intake._page=lambda *_: ([{row()!r}],None)
sys.exit(intake.main())
"""
    cmd = [sys.executable, "-X", "utf8", "-c", script, *args(tmp_path)]
    outputs = [subprocess.check_output(cmd).decode("utf-8") for _ in range(2)]
    assert [REQUIREMENT in out for out in outputs] == [True, False]


def test_recovery_and_interrupt(tmp_path, monkeypatch, capsys):
    calls = []

    def fetch(*_):
        calls.append(1)
        if len(calls) == 1:
            raise OSError
        return [row()], None

    monkeypatch.setattr(intake, "_page", fetch)
    waits = []
    monkeypatch.setattr(intake.time, "sleep", waits.append)
    assert intake.main(args(tmp_path) + ["--rounds", "2"]) == 0
    assert waits == [120] and REQUIREMENT in capsys.readouterr().out

    def interrupt(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr(intake, "_page", interrupt)
    assert intake.main(args(tmp_path)) == 130

    def limited(*_):
        raise InboxError("rate_limited")

    monkeypatch.setattr(intake, "_page", limited)
    assert intake.main(args(tmp_path) + ["--rounds", "3"]) == 1
    assert waits == [120]


@pytest.mark.parametrize("case", ["wrong", "delivered", "ambiguous", "reserved", "withdrawn"])
def test_block(tmp_path, monkeypatch, capsys, case):
    rows = [row()]
    monkeypatch.setattr(intake, "_page", lambda *_: (rows, None))
    if case == "wrong":
        rows[0]["body"] = rows[0]["body"].replace("Mac", "云 Codex 2")
    elif case == "delivered":
        rows.append(dict(row(n=2), body="DELIVERED · MADK-52-R1"))
    elif case == "ambiguous":
        rows.append(row(n=2))
    elif case == "reserved":
        rows[0] = row(stage="Reserved 预留")
    else:
        intake.main(args(tmp_path))
        capsys.readouterr()
        rows.clear()
    intake.main(args(tmp_path))
    assert REQUIREMENT not in capsys.readouterr().out


def test_offline_and_bounds(tmp_path):
    assert intake.main(args(tmp_path)[:-1]) == 1
    for flags in (["--rounds", "4"], ["--interval", "119"], ["--worker-id", CLOUD]):
        with pytest.raises(SystemExit):
            intake.main(args(tmp_path) + flags)
    assert not list(tmp_path.iterdir())
