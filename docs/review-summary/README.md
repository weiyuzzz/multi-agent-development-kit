# 离线核对待审清单与进度缓存

在安装了开发包的环境中，指定 #112 导出目录（含 CURRENT）和 #81 进度目录（含 progress.db）。命令不初始化缓存，不写游标，不访问 GitHub，也没有联网参数。

```sh
python -m madk_core.review_summary --review-dir ../batch-live --cache-dir ../madk-progress
```

将 JSON 保存到新文件，在终端查看总数和五种状态的计数：

```sh
python -m madk_core.review_summary --review-dir ../batch-live --cache-dir ../madk-progress > summary.json
```

命令行分别判断两个输出流。重定向到文件或管道时，标准输出的 JSON 和标准错误的中文摘要均使用 UTF-8，即使设置了 `PYTHONIOENCODING=ascii` 或 `cp1252`。连接交互终端的流沿用终端编码。下游请按 UTF-8 读取，避免由外层工具再次转码。可在 Bash 中分别保存两个流：

```sh
PYTHONIOENCODING=ascii python -m madk_core.review_summary --review-dir ../batch-live --cache-dir ../madk-progress > summary.json 2> summary.txt
```

例如「共 4 项，一致 1，同号 HEAD 变更 1，新增 1，不再可见 1，需重查 0」。每个 PR 只计一次。警告单独列出，即使需重查的行数为 0，仍可能因单项报告覆盖范围不明而返回 1。

标准输出为单个 JSON 对象，符合 schemas/review-summary/summary.json。标准错误为中文摘要。若需保存，重定向标准输出到独立文件即可。输出仅含固定仓库、来源、两个观测时间、编号、完整 HEAD、分类与固定警告码。缺失或无法验证的值为 null。退出 0 表示完成比较，即使存在 HEAD 变化也可能为 0。退出 1 表示证据不足，需要重查。退出 2 表示参数错误。

## 解释分类

| 状态 | 含义 |
| --- | --- |
| same | 两次观测中同一编号 HEAD 一致 |
| changed | 缓存中的同号 HEAD 已变化，旧 CI 不能代表新提交 |
| added | 仅在较新的开放清单中出现 |
| not_visible | 较新的清单中不再可见，原因未知 |
| recheck | 无法可靠比较，需重新获取证据 |

中文摘要只在 `changed` 和 `recheck` 行末附上本仓库的 PR 链接，例如 `https://github.com/weiyuzzz/multi-agent-development-kit/pull/7`。链接由固定仓库名和有效的正整数编号生成，供人工打开核对。命令不读取报告中的链接，不发起网络请求，也不向标准输出的 JSON 添加字段。

只比较两份本地证据。HEAD 一致不能证明 CI 通过、批准、可合并或执行位释放。不根据可见性推断 PR 已关闭。最新仅指本地读取的缓存，不保证 GitHub 此刻未发生变化。

## 证据与并发

- 沿用 #107 只读验证器，每次固定 CURRENT 指向的一个完整版本，核对仓库、观测时间、[检查集合](../CI.zh-CN.md)、游标摘要及中文文件。读取期间切换版本时本轮仍只使用原版本。发布目录需可信、不可变且保留在读版本。
- #81 缓存按工具库固定来源和数据库格式读取，本身没有独立的仓库签名。报告读取前后分别用只读 SQLite 事务观测，若内容或时间变化则提示 cache_changed。两处时效均为 300 秒。缓存早于报告、同一时间内容冲突、过期、缺证或报告不完整时不推断增减。
- #112 与 #104 共用格式，没有发布者或批次完整性的签名。带历史标记的报告只供重查。单项 live 报告无法证明覆盖全部 PR，显示 ambiguous_single 并返回 1。两边都出现的编号仍能比较 HEAD，但不会据此推断其余编号新增或消失。缓存来源的 CI 缺失符合原契约，只能对照 HEAD。在线超过 10 项超出 #112 上限。
- 两份有效空清单会明确显示均为空。观测失败时即使 items 为空，也要优先读取 warnings 和退出码。

## 复验

```sh
python -m pytest -q tests/review_summary tests/batch_review
```

若需另行制备公开证据，在允许联网的环境先用 #112 单轮导出，再运行 #81 更新另一目录。以下两条命令执行匿名联网读取和本地写入，不属于核对 CLI。

```sh
python -m madk_core.batch_review --live --output ../batch-live
python -m madk_core.public_progress --live --cache-dir ../madk-progress
```
