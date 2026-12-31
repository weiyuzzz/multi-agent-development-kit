# 开放 PR 单次批查

从安装了开发包的环境运行。默认读取指定的 #81 进度缓存。只有明确使用 --live 才会访问 GitHub。为离线、在线和原单项检查分别使用独立的可信本地输出目录。

```sh
python -m madk_core.batch_review --cache-dir ../madk-progress --output ../batch-offline
python -m madk_core.batch_review --live --output ../batch-live
```

## 范围与判读

- 离线不初始化、不刷新缓存。沿用 5 分钟时效。新鲜缓存能说明开放编号及 HEAD，CI、草稿与目标未知。
- 在线复用 #94 的固定工具库匿名 HTTPS GET，仅一轮，不跟随重定向。开放列表每页 5 项，最多两页。每个 PR 按 HEAD 查一页运行记录及一页最新尝试的作业，各最多 100 项，再回读 PR 身份。最多 32 次请求，每次网络操作超时 8 秒，响应上限 4 MB。不要用循环绕过匿名限额。
- 检查同一 HEAD 的[应跑检查](../CI.zh-CN.md)、作业尝试、24 小时时效和目标分支。完整的 pending、失败或取消状态会展示，均不判绿。草稿保留人工核查提示，非 main 不判绿。结果只代表该次观测，列表分页期间 GitHub 仍可能变化。
- 完整空集合会发布 items 为空数组的报告，终端提示开放 PR 为 0。无法获取、限流、分页溢出、重复编号、HEAD 漂移、缺作业或过期时显示状态未知，不替换上次完整版本。限流即停，无自动重试。

## 文件与恢复

读取输出目录中的 CURRENT 一次，进入该名称对应的目录。report.json 为完整 UTF-8 观测，符合 schemas/review-inbox/report.json。summary.txt 是独立中文摘要，列出本轮新增、HEAD 或状态变化。重复项仍在 JSON 中。cursor.json 是本输出目录的独立游标，不会推进其他目录的提醒。

沿用 #104 的 SQLite 独占锁和发布流程。先写报告与摘要，再写游标，最后原子替换 CURRENT。中断后按 CURRENT 恢复，未提交的变化会在下次检查中重新识别。不要按时间猜测最新目录，不要删除活动锁。历史文件和残留暂存目录需在无读写者时手动清理。

退出码 0 表示完整发布，1 表示观测未知，2 表示参数、目录锁或本地读写错误，130 表示人工中断。工具仅本地导出，不评论、不批准、不合并，也不推断停工。

离线回归可运行 `python -m pytest -q tests/batch_review tests/review_inbox tests/review_watch`。

## 及时送审

`python -m madk_core.batch_review --live --next` 只读列出最早创建、目标为 main、非草稿且 CI 通过的候选及完整提交。默认最多 3 项，可以指定 `--next 1` 或 `--next 2`。准备好一项就送审，不等凑齐。前一批未处理完不继续攒独立 PR，先排查阻塞、重复修复和依赖。

每次最多取一页 10 项。skipped 列出缺少有效 CI 或结果过期的编号，partial 提醒未覆盖全部。前页持续阻塞时可指定 `--page 2` 查看下一页，列表变动后从第一页重新核对。遇到身份变化或接口异常时不输出可用批次。该入口不发布报告、不移动游标，也不检查依赖或授予合并权限。逐项执行[交付核对](../OUTCOME-WORKFLOW.md)。
