# 公开回执观察

```sh
python -m madk_core.receipt_observer --worker-id mac --issue 52 --comment-id 7673923653 --cache-dir ./cache --live
python -m madk_core.receipt_observer --worker-id cloud-codex-02 --issue 53 --comment-id 7673925560 --cache-dir ./cache --live --json
```

省略 --live 时只读本地上次完整扫描的脱敏记录。显式在线使用固定仓库公开
评论的匿名 GET 与已有分页检查。SQLite 文件 receipt-observer-v1.sqlite3 按
Worker、项目、账号、Issue 和派单编号隔离。失败保留旧记录，缓存可能过期。

仅关联同一任务、共享账号数值身份及登录名、设备和一致会话标识的规定格式。
Mac 识别 Mac Darwin 与 mac- 前缀，云端识别云 Linux 与 cc02- 前缀。
会话标识及正文不进入报告。PR 和完整 SHA 只记录交付评论中的唯一明确声明，
未向 PR 或 Git 对象核验。observed（退出 0）仅表示观察到关联声明。
缺信息、顺序冲突、编辑、重复、返工和扫描异常返回 unknown（退出 2）。
[JSON 输出](../../schemas/receipt-observer/result.schema.json)始终将执行授权和释放核实设为 false。

实读示例中 Mac 的接单 7673958883 与交付停工 7673995307 指向 PR #114。
云端 7673953952 与 7674040999 指向 PR #110，因返工保留未知状态。

云端“已交付并停工，”支持全角逗号。交付首行和明确的 PR 字段用于核对
交付编号。正文中的普通 PR 示例与 Markdown 引用不作为交付字段。明确字段
之间的编号或完整提交冲突时返回未知。回放 #53 R7、R8 分别关联 #119、
#124，#52 R16 关联原 #121。观察结果只描述公开声明。

## Windows 和云 Codex 1

```sh
python -m madk_core.receipt_observer --cache-dir ./receipts --account zephyrlin72-source --issue 26 --comment-id 7674810738 --live
python -m madk_core.receipt_observer --cache-dir ./receipts --account weiyuzzz --issue 27 --comment-id 7674809592 --live --json
```

Windows 仅选 #26、#28，云 Codex 1 仅选 #27、#48。两者的 worker_id 使用指定账号。
共享账号继续使用 --worker-id mac 或 cloud-codex-02。云端与 Leader 使用相同
GitHub 身份时，派单须符合 Leader 标题及次行格式，回执须以任务编号和状态
开头并明确云 Linux 身份与同一会话。Windows 交付核对三行中的固定仓库 PR、
任务、设备、会话、Issue 和提交。仅支持已知格式，声明无法证明实际租约状态。

脱敏回放见 tests/receipt_observer/test_team_r18.py。公开匿名实读结果如下。

| Issue | 派单 | 接单 | 交付停工 | PR |
| --- | --- | --- | --- | --- |
| 26 | 7674810738 | 7674844632 | 7674934423 | 129 |
| 28 | 7674806204 | 7674940380 | 7675021546 | 132 |
| 27 | 7674809592 | 7674857430 | 7674961175 | 127 |
| 48 | 7674804977 | 7674964104 | 7675056487 | 130 |

本轮另一次只读扫描中，#26 派单 7675191433 与 #27 派单 7675190397
分别找到接单声明 7675225007 和 7675231860。#28 的 7675186494 与
#48 的 7675185657 当时未找到关联回执，保持未知。
