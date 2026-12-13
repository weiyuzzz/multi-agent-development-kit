# MADK-52-R5 公开派单候选收件箱

~~~sh
python -m madk_core.assignment_inbox --cache-dir ./inbox
python -m madk_core.assignment_inbox --cache-dir ./inbox --live
python -m madk_core.assignment_inbox --cache-dir ./inbox --live
python -m pytest -q tests/assignment_inbox
~~~

默认读取缓存且不联网。显式 live 匿名 HTTPS GET 固定工具库 Issue #52 评论。最多五页，每页最多 100 项、1 MiB，带请求超时和批次读取期限。重定向、限流、断页或冲突返回 unknown，游标只在整批通过时提交。

仅匹配已固定的 Leader 数值账号及账号名、第一行正式派单标题、第二行精确的指定 Worker 声明。支持本轮首项及预留标题。带引号、代码围栏、引述开场或错人的文本不会被识别。未标记引用且逐字仿照格式的同一 Leader 文本依然只能形成候选。现行 Assignment Packet 和机器标记由原有协议处理。

按评论 ID、作者与更新时间记录独立 SQLite 游标。不同版本可重新发现，同版本重复不发出。编辑移除格式后撤下缓存候选。离线显示已存候选，便于在提交后输出前中断时读取；它反映上次缓存观察，评论从分页中消失不代表授权事实。输出见 [Schema](../../schemas/assignment-inbox/result.schema.json)，不存储评论原文。

Mac 匿名实读首次发现 R5 候选及 R6 预留，稳定评论 ID 分别为 7667631995 和 7667630097。第二次返回空候选列表。这些观测仅供操作者查看，执行权仍须按 MADK 协议核验。
