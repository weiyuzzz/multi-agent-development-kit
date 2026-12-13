# Worker 派单待办清单

```sh
python -m madk_core.worker_triage --cache-dir ./triage-cache --account JohnBrown-31243 --worker-id mac --issue 52 --live
python -m madk_core.worker_triage --cache-dir ./triage-cache --account JohnBrown-31243 --worker-id mac --issue 52 --json
```

请选择独立缓存目录。共享账号须指定 mac 与 #52 或 cloud-codex-02 与 #53。
zephyrlin72-source 和 weiyuzzz 使用原三账号入口的公开 Issue 范围，省略 worker-id。

默认离线。显式 --live 仅触发一次完整公开扫描，可能包含多页。扫描成功后从同范围
缓存逐条调用离线预检。无变化时仍列出当前可见候选。扫描失败或快照变化时返回
unknown、空清单和退出码 2，可另行离线查看历史。已读和租约不参与清单计算。

[JSON 清单](../../schemas/worker-triage/result.schema.json)保留评论链接、更新时间、
原派单阶段和核对状态。预留若同时存在历史歧义会标为“预留 · 历史未知”。
首项待核仍需人工核实正式映射和当前状态。旧通知可能已交付，清单无法证明
工作仍待执行。所有结果的 execution_authorized 均为 false。

## 可选回执提示

共享账号可在本次命令设置环境变量，或调用 triage 时传入 include_receipts=True。
默认关闭。提供与 receipt_observer 相同的缓存目录。仅从 Mac #52 或云 Codex 2
#53 对应范围读取本地报告。即使指定 --live，也只有收件箱刷新。

```sh
MADK_TRIAGE_RECEIPTS=1 python -m madk_core.worker_triage --cache-dir ./cache --account JohnBrown-31243 --worker-id mac --issue 52 --json
```

清单保留原条目、评论链接、更新时间、阶段和预检状态。四种 label 示例为

- 缓存交付声明 · 版本及释放待核 · 首项待核
- 缓存阻塞声明 · 版本待核 · 预留
- 回执缺失 · 首项待核
- 回执待核 · 历史未知

原中文入口会固定显示“预留 · 历史未知”，此类条目的回执提示同时列在清单警告中。
基线观察器未记录每条回执的扫描时间和派单版本。数据库时间只能排除明显早于评论的
缓存。已知编辑、返工、冲突或损坏显示待核。缓存声明可能已过期，无法确认执行权或释放。
