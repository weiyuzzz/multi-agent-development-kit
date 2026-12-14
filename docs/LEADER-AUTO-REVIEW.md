# Leader 自动评审合并通道（第一期）

`madk github auto-review` 轮询新交付/交接事件（复用 dispatch-watch 游标，
重复运行零新增），逐个生成评审摘要与合并建议。**不自动合并**：合并始终
需要人工确认。

```sh
madk github auto-review \
  --project-repository weiyuzzz/madk-cloud-leader \
  --cache-dir ~/.madk/auto-review \
  --limit 10
```

每条摘要包含：派单、Issue、Worker、checkpoint、PR、head、CI 状态
（在 head 处折叠 check-runs 与 commit statuses）、改动文件数、超出派单
scope 的文件清单，以及建议：

- `merge`：PR 开放、head 与交付 checkpoint 一致、CI success、改动都在
  scope 内。仍需人工确认后由 Leader 合并。
- `hold`：附原因码（`ci_failure` / `ci_pending` / `ci_unknown` /
  `head_differs_from_checkpoint` / `files_outside_scope` / `no_pr_url` /
  `pr_<state>`）。

边界：只读，无任何写操作；输出有界（每轮最多 50 条、文件清单截断）；
远程数据异常时降级为 hold 摘要，不回显原始载荷或凭证。

## Leader 人工确认合并与释放（#204）

`auto-review` 保持只读。收到建议后，当前 Leader 可以用 `merge-gate`
重新读取私有项目的正式 delivery、事件、派单和 GitHub PR。只有 handoff
的任务需要先补齐 delivery。要求使用 github.com 和项目默认配置路径。
执行前请确认仓库允许默认合并方式，并保留源分支直到释放校验完成。

```sh
# 将 ASSIGNMENT_ID 设为要评审的派单 ID。默认只读预览。
madk github merge-gate --project-repository weiyuzzz/madk-cloud-leader \
  --assignment-id "$ASSIGNMENT_ID"

# 人工评审代码并核实 Worker 已停工后，在交互终端执行。
madk github merge-gate --project-repository weiyuzzz/madk-cloud-leader \
  --assignment-id "$ASSIGNMENT_ID" --confirm
```

命令复用自动评审建议规则。PR 必须开放、非草稿，head 匹配完整 checkpoint，
CI 成功，文件清单完整且最多 100 个，重命名前后的路径都在 scope 内。
`hold` 或验证错误均阻止执行。仅传 `--confirm` 不会授权合并。
核对屏幕上的 PR、目标分支、版本和 Session，按提示输入
`MERGE <完整 checkpoint> STOPPED <Session ID>`。空输入、管道或不匹配的
文本均不能通过。此交互是 Leader 对人工审批与停工事实的声明，无法独立
验证操作者本人。请勿将终端交给无人值守的自动化程序。

确认后命令重新校验评审快照，在项目仓库
`.madk/merge-gates/<assignment_id>/<base_sha>/` 写入不可变的
`confirmed.json`，记录 Leader、建议、PR、版本、Session 和停工声明。
随后复核 PR 并用 GitHub 合并接口的 `sha` 参数锁定 head。GitHub 只原子
校验 head，目标分支和 CI 仍应由仓库保护规则约束。合并响应及回读的
合并提交必须一致，才写入 `merged.json` 并调用已有的交付释放流程。
项目提交历史提供时间，`lease.released` 事件记录释放结果。以输出
`lease_released=true` 为完成依据。

GitHub 合并和项目写入分属不同请求。若执行中断，先核对 PR、审计文件
和 `verify-delivery` 结果。确认记录本身不能证明合并成功。PR 仍开放时
需重新评审和确认。已合并时不要重复合并，核对合并提交、补记异常并
确认停工后，按[交付释放协议](GITHUB-ADAPTER.md)处理未释放的租约。
若源分支已删除或证据不一致，先由 Leader 恢复核验条件。
