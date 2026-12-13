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

## 三账号通知（R7）

`--account` 与 `--issue` 成对指定。支持 Mac `JohnBrown-31243`、
Windows `zephyrlin72-source` 和云 Codex `weiyuzzz`，仅检查本仓库
#26、#27、#28、#48、#52。匹配固定 Leader 的数值身份和登录名、
未引用的派单首行以及次行指定的平台、账号及 Issue。支持 `-F1` 等返工后缀。

```sh
python -m madk_core.assignment_inbox --cache-dir ./inbox-cache --account JohnBrown-31243 --issue 52
python -m madk_core.assignment_inbox --cache-dir ./inbox-cache --account zephyrlin72-source --issue 26 --live
```

显式范围采用 [2.0 输出](../../schemas/assignment-inbox/team-result.schema.json)。
每个项目、账号、Issue 独立保存 SQLite 缓存。旧命令与原缓存继续使用 1.0；
首次显式扫描会独立发现已有匹配项，无需搬迁或清除旧缓存。

- `new`：首次观察到候选，或候选重新可见。
- `edited`：候选的评论版本更新。
- `withdrawn`：完整扫描中原候选已不匹配或不再可见，输出仅含候选标识。
- `cached`：本地观察到的上次候选。

同一版本不重复返回；超时、分页异常和限流让本次结果为 `unknown`，
保留上次成功提交的记录。GitHub 分页没有事务快照，跨页重复会被视为扫描不稳定；
`withdrawn` 仅描述匿名扫描结果，不能证明删除原因或执行权变化。

## 共用登录名

显式选择本地通知范围，输出使用 [3.0 格式](../../schemas/assignment-inbox/worker-result.schema.json)。

```sh
python -m madk_core.assignment_inbox --cache-dir ./cache --worker-id mac --account JohnBrown-31243 --issue 52 --live
python -m madk_core.assignment_inbox --cache-dir ./cache --worker-id cloud-codex-02 --account JohnBrown-31243 --issue 53 --live
```

mac 是本地过滤名称。云端次行必须以“指定 云 Codex 2 @JohnBrown-31243，Refs #53。Worker ID cloud-codex-02。”开头。
身份歧义返回 identity_needs_review，交由人工核实。省略 Worker 时沿用旧范围及缓存。
显式模式在 worker-inbox-v1 下按 Worker 分区，首次扫描独立发现候选。通知无授权效力。
