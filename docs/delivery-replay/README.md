# MADK-48-R2 交付恢复回归

在仓库根目录运行 `python -m pytest -q tests/delivery_replay`。测试复用现有 Fake GitHub API，复制已持久化的模拟服务端状态，并为每次恢复创建新客户端和生产 GitHubProjectAdapter。客户端调用真实 delivery 代码。演练不访问验收仓库。

覆盖已有 PR 但没有交付文件、交付文件写入后响应丢失、交付事件或释放事件写入后响应丢失、停工证据缺失和 PR HEAD 漂移。读取不增加写入。重试保留同一 PR 和评论，最终恰好一个交付事件和一个经过有效确认的释放事件。证据缺失或 HEAD 漂移时保留占用。

专项六项通过。此验证观察 Fake API 中的持久化结果，正式验收仍需独立的真实证据。
