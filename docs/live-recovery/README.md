# Issue #3 双机交付恢复核对表

基线 f1b77109e61e3478b35343bbd73d6b83c32c2c8b。Leader 已核实旧演练的两次分配、Mac 交接与公开 PR #4。Windows 交付文件和释放事件缺失。保持原 Issue、原 PR 和原事件史供核对。本轮执行离线文档验证。

| 顺序 | 责任人 | 前置与只读核对 | 停止条件及预期结果 |
| --- | --- | --- | --- |
| 1 识别登记 | 原 Windows Worker、Leader | 在已授权的证据中比对项目、Issue、两次分配和 Session 的 Worker 绑定。核对接续分支及公开 HEAD。 | 仅有 Session 登记或 PR 时，标为交付证据缺失。登记无法证明任务实际运行或停止。身份、分支或 HEAD 不符即停止。 |
| 2 取得本人停工证据 | 原 Windows Worker | 本人记录原 Session ID、最后完整提交 SHA、进程及待写入情况，并交给 Leader。Leader 核对来源和记录时间。 | 原 Worker 无法确认、会话状态未知或仍可能写入时，停止旧链释放。其他 Worker 不代为确认。 |
| 3 核对可验证交付 | Leader | 先用只读核对命令确认 Issue 标记与项目范围。只有现存交付文件、交付事件、PR 和 HEAD 可配对时，才运行交付验证。 | 文件缺失、部分写入、哈希不符、重复标记或 HEAD 漂移时保留现场。验证成功也只说明交付存在，释放仍需有效的停工确认和对应的释放记录。 |
| 4 转新演练 | Leader、另获授权的 Worker | 旧链无法安全恢复时记录缺项与阻塞，单独审批新合成或可丢弃演练。使用新 Issue、分配 ID、Session ID、分支及独立目录。 | 未确认旧会话停工和占用边界时，原分支保持封存。新演练按新证据链独立核验。 |

以下为经另行授权时的**只读模板**。括号式占位参数采用普通示例值，运行前替换为获准目标。当前缺交付文件时，第二个命令预期无法通过。

~~~text
madk github reconcile-comments --project-repository owner/project --project-branch evidence --issue owner/business#3
madk github verify-delivery --project-repository owner/project --project-branch evidence --device leader-device --assignment-id windows-assignment
~~~

以下仅用于比对基线接口。全部属于**登记或写入路径**，本轮只校验参数，不运行。登记会话不构成交付。Worker 的 submit 预览没有 publish 参数，发布要求完整 SHA。Leader 的 release-delivery 同时需要本人停工证据和已经审阅的交付提交。历史演练缺失的记录不得据此补写。

~~~text
madk github register-session --project-repository owner/project --device worker-device --session-id new-session
madk submit new-session --completed fixture --test pytest passed
madk github release-delivery --project-repository owner/project --device leader-device --assignment-id new-assignment --stopped-session new-session --checkpoint 0123456789abcdef0123456789abcdef01234567
~~~

离线复验使用 `python -m pytest -q tests/live_recovery`。
