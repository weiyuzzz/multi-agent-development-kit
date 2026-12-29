# Leader 待审清单

在已安装 madk-core 的环境中，使用自己控制的本地目录，每个游标限一个写进程。缓存和在线模式建议使用独立游标。以下命令各运行一次，输出单个 JSON 对象。

```sh
python -m madk_core.review_inbox --cache-dir ../madk-progress --cursor ../cache-seen.json
python -m madk_core.review_inbox --live --cursor ../live-seen.json
python -m madk_core.review_inbox --live --pr 89 --cursor ../live-seen.json
```

## 人工审核

默认只读 #81 的 progress.db，不初始化、不刷新。缓存只有开放 PR 编号与 HEAD 可用于清单，草稿与目标为 null，六格 missing，原因 cache_without_ci。沿用缓存 5 分钟时效，过期、缺失和刷新失败均不判绿。

显式 --live 只匿名 HTTPS GET 本工具库公开数据，拒绝重定向，不读取仓库代码。开放 PR 最多两页，每页 5 项，超限返回 page_limit，可用 --pr 单查。每个 HEAD 对应的 pull_request runs 与最新尝试 jobs 分别限一页 100 条，有后页或计数不符则拒绝判绿。每次网络操作超时 8 秒，响应上限 4 MB。全量最多 32 次请求，注意 GitHub 匿名限额。--pr 可查历史，已关闭项不能判绿。

先读 PR，选取关联 PR 编号、HEAD 和 ci.yml 匹配的最大 run ID，按[本轮检查范围](../CI.zh-CN.md)核对作业集合、尝试、run ID、HEAD 和结果，最后重读 PR。运行更新时间距观测须小于 24 小时，未来时间、取消、缺格、重复、漂移和传输失败均不能判绿。只保留 main 或 other，省略标题、正文、作者、分支原文和网络错误原文。

green 仅表示本次开放 main PR 的 CI 核验通过。草稿仍列出 draft，需 Leader 独立核对交付回执、停工、最新 HEAD、变更范围和审核意见。工具不推断执行位状态，不评论、批准或合并。观测并非 GitHub 事务，审核前请复核。

## 恢复与退出码

report.json 和 cursor.json 位于 schemas/review-inbox/。每次输出全部观测行。new 表示首次出现，updated 表示同一编号 HEAD 改变，status_changed 表示同 HEAD 的检查集合或其他审核信息改变，duplicate 表示与上次一致。未出现的编号保留上次记录。轮询无法恢复两次观测之间已经消失的状态。

先刷新标准输出，再将编号、HEAD 与脱敏状态摘要写入同目录临时文件，fsync 后原子替换。中断可能重复报告，重启时仍能看到未提交的变化。不要并发共用游标。退出 0 表示已输出清单，仍须检查各行 reasons。退出 1 表示观测失败或不可信，不推进游标。退出 2 表示参数或本地读写错误，保留旧游标并检查路径。已有损坏游标不会被自动覆盖。

离线回归使用 `python -m pytest -q tests/review_inbox`。
