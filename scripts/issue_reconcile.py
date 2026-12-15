"""本仓历史整理。只追加明确依赖及两段说明，不写标签、关闭状态或评论。"""

import argparse
import json
import sys

if __package__:
    from .issue_project import REPO, Error, gh
else:
    from issue_project import REPO, Error, gh

ROOT = f"repos/{REPO}/issues"
BLOCKERS = {
    236: 235,
    237: 236,
    238: 236,
    239: 238,
    240: 236,
    241: 237,
    242: 238,
    243: 239,
    244: 236,
    245: 238,
}
NOTES = {
    19: (
        "## 当前进展",
        """**有人监督版 V1 验收入口**　#30 汇总同一候选 SHA 的 CI、安装、端到端、恢复和所有者签核。#246 记录两机证据，缺少授权设备或验收结果时保持待核。React 工作台与 Worker 核查见 #231、#234。原 V1 完整管理范围在 #27、#28 下按 #235～#245 交付，#51 独立跟踪。请按证据判断进度，不按子任务数量推算。""",
    ),
    246: (
        "## 验收标准",
        """在同一候选 SHA 的两台授权实机逐项附脱敏观测时间、事件版本与结果，模拟验证单列。未完成两机验证不得关闭。
- [ ] 测量跨设备同步延迟，记录样本和判定依据。
- [ ] 断网恢复后核对增量追赶，无遗漏或重复应用。
- [ ] 记录时钟偏差与心跳过期时的显示及恢复。
- [ ] 以同名跨项目任务验证隔离。
- [ ] 授权撤销后旧详情不可见。
- [ ] 断网、心跳过期与撤权均不自动释放租约，回读事件核实。""",
    ),
}


def read(n):
    return json.loads(gh("api", f"{ROOT}/{n}"))


def update_body(n, body):
    anchor, note = NOTES[n]
    marker = f"<!-- madk-governance-v2-{n} -->"
    if marker in body:
        return body
    if body.splitlines().count(anchor) != 1:
        raise Error(f"#{n} 正文结构已变化")
    lines = body.splitlines(keepends=True)
    index = next(i for i, line in enumerate(lines) if line.rstrip() == anchor)
    lines.insert(index + 1, f"\n{marker}\n{note}\n\n")
    return "".join(lines)


def reconcile(n, apply):
    issue = read(n)
    if issue["state"] != "open" or "pull_request" in issue:
        raise Error(f"#{n} 状态已变化")
    body = issue["body"]
    if n in NOTES:
        after = update_body(n, body)
        if body == after:
            return
        print(f"#{n} 补充", NOTES[n][1])
        if apply:
            if read(n) != issue:
                raise Error("并发变化，跳过")
            gh(
                "api",
                "-X",
                "PATCH",
                f"{ROOT}/{n}",
                "--input",
                "-",
                payload=json.dumps({"body": after}),
            )
            if read(n)["body"] != after:
                raise Error("正文回读不匹配")
        return
    other = BLOCKERS[n]
    if body.split("## 依赖")[-1].split("## 验收标准")[0].strip() != f"#{other}":
        raise Error(f"#{n} 依赖声明已变化")
    target = read(other)
    path = f"{ROOT}/{n}/dependencies/blocked_by"

    def ids():
        return {int(line) for line in gh("api", "--paginate", path, "--jq", ".[].id").splitlines()}

    if target["id"] in ids():
        return
    print(f"#{n} 等待 #{other}")
    if apply:
        if read(n) != issue or target["state"] != "open" or "pull_request" in target:
            raise Error("依赖状态变化")
        gh(
            "api",
            "-X",
            "POST",
            path,
            "--input",
            "-",
            payload=json.dumps({"issue_id": target["id"]}),
        )
        if target["id"] not in ids():
            raise Error("依赖回读不匹配")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        for number in [*NOTES, *BLOCKERS]:
            reconcile(number, args.apply)
    except (Error, ValueError, KeyError, TypeError) as exc:
        sys.exit(str(exc) if isinstance(exc, Error) else "响应异常，请回读")
