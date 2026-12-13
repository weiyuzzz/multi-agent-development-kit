import pytest

from madk_core.assignment_inbox import LEADER_ID
from madk_core.receipt_observer import observe
from madk_core.receipt_observer.team import CLOUD_ONE, PROFILES, WINDOWS

CASES = [(26, 11, 129), (28, 10, 132), (27, 10, 127), (48, 8, 130)]


def sample(issue, round_id, pr, suffix=""):
    account = WINDOWS if issue in (26, 28) else CLOUD_ONE
    task = f"MADK-{issue}-R{round_id}{suffix}"
    reserved = issue in (28, 48)
    stage = "Reserved 预留" if reserved else "首项执行"
    author, _, device = PROFILES[account]
    bodies = [
        f"### Leader 派单 · {task} · {stage} · 2 点\n指定 {device} @{account}，Refs #{issue}。"
    ]
    if account == WINDOWS:
        transfer = "Reserved 转执行（#129 已回读） · " if reserved else ""
        bodies.extend(
            [
                f"ACCEPTED · {task} · {transfer}Windows {account} · win-test · feature/demo",
                f"DELIVERED / STOPPED · Draft PR https://github.com/weiyuzzz/multi-agent-development-kit/pull/{pr}\n{task} · Windows {account} · win-test · 2 点 · Refs #{issue}\nfeature/demo · {'a' * 40} · main {'b' * 40}",
            ]
        )
    else:
        transfer = "预留转执行，" if reserved else ""
        bodies.extend(
            [
                f"{task} ACCEPTED，{transfer}云 Codex Linux @weiyuzzz，会话 weiyuzzz-test。",
                f"{task} 交付停工，云 Codex Linux @weiyuzzz，会话 weiyuzzz-test。Draft PR #{pr}，已推送 {'a' * 40}。",
            ]
        )
    rows = []
    for i, body in enumerate(bodies):
        stamp = f"2026-12-13T00:00:0{i}Z"
        rows.append(
            {
                "id": i + 1,
                "body": body,
                "created_at": stamp,
                "updated_at": stamp,
                "user": {"id": author if i else LEADER_ID, "login": account if i else CLOUD_ONE},
            }
        )
    return account, rows


@pytest.mark.parametrize("issue,round_id,pr", CASES)
def test_public_shapes(tmp_path, issue, round_id, pr):
    account, rows = sample(issue, round_id, pr)
    data = observe(
        tmp_path, None, issue, 1, account=account, live=True, reader=lambda *_: (rows, None)
    )
    assert data["status"] == "observed"
    assert data["receipts"][-1]["pr"] == pr
    assert observe(tmp_path, None, issue, 1, account=account)["receipts"] == data["receipts"]
    assert not data["execution_authorized"] and not data["release_verified"]
    other = WINDOWS if account == CLOUD_ONE else CLOUD_ONE
    assert observe(tmp_path, None, issue, 1, account=other)["status"] == "unknown"


@pytest.mark.parametrize("fault", ["author", "session", "duplicate", "quote", "rework", "edited"])
@pytest.mark.parametrize("case", [CASES[0], CASES[2]])
def test_no_inference(tmp_path, case, fault):
    account, rows = sample(*case, suffix="-F1" if fault == "rework" else "")
    if fault == "author":
        rows[1]["user"]["id"] = 1
    elif fault == "session":
        rows[1]["body"] = rows[1]["body"].replace("-test", "-other")
    elif fault == "duplicate":
        rows.append(rows[-1])
    elif fault == "quote":
        rows[1]["body"] = "> " + rows[1]["body"]
    elif fault == "edited":
        rows[1]["updated_at"] = rows[2]["updated_at"]
    data = observe(
        tmp_path, None, case[0], 1, account=account, live=True, reader=lambda *_: (rows, None)
    )
    assert data["status"] == "unknown"
    assert not data["execution_authorized"] and not data["release_verified"]
