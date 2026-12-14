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
