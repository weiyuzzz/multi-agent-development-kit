# MADK-53-R7 · cloud-codex-02 · cc02-53-b824fa

在仓库根目录运行 `PYTHONPATH=src python -m madk_core.counter_session demo`。
固定剧本仅启动包内两个隔离计数器。使用 supervised(Target) 和 issue(Command)
接收 direct 或 leader 的 pause、progress、resume、stop。禁止消息正文。
CLI 输出 JSON 行，A/B 为演示代号，不输出 Target、路径或原始命令 ID。

requested 仅表示请求。confirmed 来自管道应答，exited 还要求 wait 返回 0。
失联或超时进入 unknown，不继续下发。Leader 为本地 Simulator，known 表示
Leader 发起，直达通知失败时仅 retry_sync 补同步。相同 ID 返回历史结果，
不表示当前进程仍然存活。仅在单个上下文内去重，无持久化、真实 Agent 或授权。

本次实测 A 暂停 6，补同步 failed → synced，重放后复读仍为 6。
B 同期 5 → 12。Leader 恢复 A 后增至 14，两者正常退出。计数随调度变化。
运行 python -m pytest -q tests/counter_session 复查并发重放、超时和错误目标。
