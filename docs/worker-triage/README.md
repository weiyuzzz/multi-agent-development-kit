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
