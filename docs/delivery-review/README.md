# 单条交付核对

在已安装项目的环境运行以下命令。默认仅看本地声明缓存。仅追加 --live
才会向固定仓库匿名 GET，写入独立本地缓存。--json 输出 UTF-8 版本 1 报告。

```sh
python -m madk_core.delivery_review --worker-id cloud-codex-02 --issue 53 --comment-id 7674813176 --cache-dir ./delivery-cache --live
```

选择器必须且只能提供一个。评论号是 Leader 的派单评论编号，不是交付回执编号或 PR 编号。

| 设备 | 选择器 | Issue |
| --- | --- | --- |
| Windows | `--account zephyrlin72-source` | #26、#28 |
| 云 Codex 1 | `--account weiyuzzz` | #27、#48 |
| Mac | `--worker-id mac` | #52 |
| 云 Codex 2 | `--worker-id cloud-codex-02` | #53 |

例如，以下命令从派单查找接单、交付和停工回执，再核对声明中的 PR 与提交。

```sh
python -m madk_core.delivery_review --account zephyrlin72-source --issue 26 --comment-id 7674810738 --cache-dir ./delivery-cache --live
python -m madk_core.delivery_review --account weiyuzzz --issue 27 --comment-id 7674809592 --cache-dir ./delivery-cache --live --json
```

账号模式下，JSON 的 `declaration.worker_id` 为所选账号。共享账号仍按设备选择。
在线核对时，身份或 Issue 不匹配、缺少停工或跨仓 PR 均为未知。沿用 #121 和 #134
的分页、身份及顺序核对，使用支持代理的固定评论读取器，不跟随重定向。
仅唯一接单、交付及停工声明触发 #94 单 PR 检查。再回读双方仓库、
编号、状态、目标、草稿与完整 HEAD。只有开放、main、同版本且[应跑检查](../CI.zh-CN.md)全部通过
才提醒人工审查。草稿仍标识草稿。限流或缺证据不自动重试。

实测 #53 R9 对应 #126，声明 HEAD 与回读相符，PR 已关闭。
此次 #94 查询六格缺失，仅列历史。无批准、合并、执行或释放依据。
本地缓存不保存当前 PR，离线需重新在线核对。多次读取并非原子快照。

2026-12-13 只读复验了 #27 派单 7674809592 和 #48 派单 7674804977。
分别关联到 #127 和 #130，声明与 PR 的完整 HEAD 一致。两条 PR 均已关闭，
本次查询六格 CI 均缺失，结果均为「已关闭历史」，`merge_authorized` 为 false。
