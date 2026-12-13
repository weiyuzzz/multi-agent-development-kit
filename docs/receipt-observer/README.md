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
