# MADK-53-R12 · cloud-codex-02 · cc02-53-b824fa

只供人工核对。为本命令指定独立缓存，评论 ID 选中一条派单。默认离线只给原因。

```sh
python -m madk_core.worker_brief --account JohnBrown-31243 --worker-id cloud-codex-02 --issue 53 --comment-id 7675193417 --cache-dir ./brief-cache --live --json
```

去掉 --json 获取可复制的中文短句。JohnBrown-31243 需指定 mac 对应 #52
或 cloud-codex-02 对应 #53。zephyrlin72-source 和 weiyuzzz 不传 worker-id，
沿用 #128 的 Issue 范围。仅 --live 匿名读取固定公开评论并刷新本地缓存。
按 #128 的离线清单核对本次完整扫描，检查指定评论版本和再次读取的清单。

本工具采用保守的 24 小时评论更新时间窗口，不改变派单期限。未来时间、过期、
预留、替代旧项、范围不符、版本变化或同任务关联评论均只给原因。
其他 Leader 派单正文的分组引用不算回执。自由格式或被删除的回执可能无法识别，
回读和执行权仍由人工核对。不会复制正文、接单、唤醒或调用 Agent。
退出码 0 表示生成核对句，1 表示仅有原因，2 为参数错误。JSON 始终无执行权。

#53 实测 R11 已有关联回执，R12 为预留且历史不明，均未输出指令。
运行 python -m pytest -q tests/worker_brief tests/execution_readiness。
#131 仅改等价字典字面量，默认离线 JSON 前后字节一致。
