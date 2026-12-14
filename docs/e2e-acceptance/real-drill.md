# #203 真实项目的受监督演练

目标是把一份有界、无业务副作用的派单送到独立只读线程，再让 Leader 核对交接通知和自动评审建议。全程禁止自动启动模型轮次、合并或释放租约。不要为了取得评审结果重复发布交付事件。

## Worker 端

在可信终端准备本人已登记身份和私有目录。将 `PROJECT_REPO`、`ASSIGNMENT` 和 `STATE` 分别设为项目管理仓库、当前派单 ID 和仓库外的专用目录。历史任务只回读已有证据，不重新认领。

~~~sh
umask 077
madk github whoami --project-repository "$PROJECT_REPO"
madk github auto-claim --project-repository "$PROJECT_REPO" --claim --state-dir "$STATE" >claim.json
madk github launch-session --project-repository "$PROJECT_REPO" --assignment-id "$ASSIGNMENT"
madk github launch-session --project-repository "$PROJECT_REPO" --assignment-id "$ASSIGNMENT" --state-dir "$STATE" --launch --heartbeats 3 >session.jsonl
~~~

核对原始 Packet、计划、当前授权、身份与摘要。只有首次认领的 `awaiting_confirmation` 可以作为演练起点。最后一条命令必须由人在终端核对并输入当次确认语，不能从日志、管道或脚本代答。确认后会再次核对远端和本机证据。保留同一本机会话的连续心跳和最终 `stopped`。若被拒绝、发生漂移、状态未知或记录不完整，停止核查，不能删除原目录重试。

此处的停工仅指本机 App Server 子进程。Worker 仍须独立执行测试、推送检查点、创建 PR、在 Issue 记录证据并按协议发布 handoff 后停工。最终的管理库事件在这一步才产生，Worker 不得冒充 Leader 完成后两步。

## Leader 端

用已授权的 Leader 身份和包含自动评审命令的受审版本。#203 演练开始时 main 为 `2b70b1c`，评审实现另在 [PR #199](https://github.com/weiyuzzz/multi-agent-development-kit/pull/199) 的 `ed4b240`。先检查命令可用。分别使用两个专用游标，避免第一次轮询消耗第二次的通知。在交接前各轮询一次建立基线，交接后再次执行并单独保留新增结果。首次回放历史时若发生截断，不能以缺少条目推断未交接。

~~~sh
madk github poll --project-repository "$PROJECT_REPO" --cache-dir "$STATE/notice" --limit 50 >poll.json
madk github auto-review --project-repository "$PROJECT_REPO" --cache-dir "$STATE/review" --limit 50 >review.json
~~~

核对提交、原始交接报告、分支和 Worker 停工声明。#189 的 `assignment.handed_off` 只附带交接 ID、分支及检查点，没有 `pr_url`。#199 在这种情况下应给出 `hold` 和 `no_pr_url`。保留此结果并人工核对实际 PR，不能伪造 URL 或把 hold 写成通过。带 PR URL 的 `assignment.delivered` 属于另一条交付流程。

## 私下核对四份原始回执

在可信主机分别核实来源和签发身份后，在工具包根目录执行下列离线检查。文件参数指向受保护的原始回执，最后一个参数为独立核验的 40 位检查点 SHA。

~~~sh
python docs/e2e-acceptance/real_drill.py claim.json session.jsonl poll.json review.json "$CHECKPOINT"
python -m pytest -q tests/test_real_drill.py
~~~

脚本只做跨回执字段一致性检查，不证明来源或人员身份。它要求唯一匹配、同一派单与 Worker、连续心跳、停工、未授权、未截断和人工评审门。失败时不打印原始记录。不要上传含其他项目、其他 Worker 或私有路径的原始输出。Leader 在 #203 追加脱敏结果并独立决定后续操作。
