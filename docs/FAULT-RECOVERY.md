# 故障自动恢复第一期

只检测、只建议，不自动执行。任何重试、释放、分支更新都要 Leader 确认。

## 命令

```sh
madk github fault-report --project-repository weiyuzzz/madk-cloud-leader
```

Leader 身份运行，输出有界 JSON 异常摘要：

- `stale_sessions`：心跳过期（默认 300 秒）、会话无心跳记录（消失）、心跳时间异常
- `assignment_faults`：已派单无交付/交接报告，附重试建议（上限默认 3 次，指数退避 60–900 秒，超限升级 Leader 裁决）
- `branch_advice`：分支落后 main 的更新建议（合并 main 后重跑 CI，不 rebase 共享历史；工作区脏时转人工）

## 边界

- 不自动重试派单、不自动释放租约、不自动改分支
- 会话与分支输入由调用方提供；事件来自管理仓库只读读取
- 后续期：自动重试执行、分支自动更新、异常主动通知
