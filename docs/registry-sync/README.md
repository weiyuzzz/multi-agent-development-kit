# 本地 Registry 同步试点（MADK-25-R2）

Registry Sync 以离线导出的 Project Ownership Events 为输入，复用 #67 的公开 `UsageIndex` 接口处理租约和连续游标，并从相同事件前缀生成项目成员和额度视图。同步器保存本地副本，项目仓库的记录仍是事实来源。

## 给 #26 的合成样例

从仓库根目录执行以下命令。需要 Python 3.11 或更新版本。

~~~text
python -m pip install -e .
python docs/registry-sync/demo.py
~~~

演示使用 [alpha 事件](fixtures/alpha.jsonl) 和 [beta 事件](fixtures/beta.jsonl)。两个项目共享一个账号，beta 还有一个独立成员。预期可以观察到以下结果。

1. alpha 只展示本项目成员和租约。共享账号的百分比与 token 额度分别比较。观测较早、送达较晚的 83% 保留在事件历史中，当前值仍为 64%。
2. 标记 alpha 离线后保留游标和已持有租约。
3. 有缺口的后续批次进入 SQLite 队列。子进程在 `UsageIndex` 提交后、同步器确认前强制退出。重开目录时先恢复该批次，重放安全且不会重复计入。
4. 在填补第 5 条事件前，游标停在 4。补齐后得到本轮最新的未知额度，值为 `null`，原租约仍存在。
5. 向一个空目录重放完整事件史，固定观测时钟和同步时间后，两项目的报告逐字段一致。

若要逐步确认 CLI 的输入和输出，可用一个新的本地目录运行以下命令。

~~~text
python -m madk_core.registry_sync --state-dir ./registry-demo queue alpha docs/registry-sync/fixtures/alpha.jsonl --head 7 --synced-at 2026-02-01T10:20:00Z
python -m madk_core.registry_sync --state-dir ./registry-demo queue beta docs/registry-sync/fixtures/beta.jsonl --head 7 --synced-at 2026-02-01T10:10:00Z
python -m madk_core.registry_sync --state-dir ./registry-demo recover
python -m madk_core.registry_sync --state-dir ./registry-demo show alpha --generated-at 2026-02-01T10:20:00Z
~~~

`queue` 返回本地批次 ID。现有事件的 `expected_revision + 1` 决定导入位置。没有该字段的连续 JSONL 可用 `--first-revision` 指定首条位置，或从 Python 直接调用 `RegistrySync.enqueue(project, [(revision, event), ...], through_revision=..., synced_at=...)`。`--snapshot` 可把已有项目快照传给 UsageIndex 补充租约身份。用 `unavailable PROJECT` 排队记录离线状态，然后用 `recover` 提交这个状态。

`recover` 按批次排队顺序提交，返回已应用或被拒绝的批次结果。永久性的输入冲突会被拒绝，后续批次仍可继续处理。暂时性的写入失败保留待恢复批次。上次执行异常退出时重跑 `recover`，再调用 `show PROJECT`。有待确认写入时，`show` 会返回错误，避免拼接两份不同进度的数据库。两个 SQLite 文件需要作为同一个本地目录管理。用原始导出文件和对应同步时间可在新目录重建。

## 输入与输出约定

| 字段或事件 | 含义 |
| --- | --- |
| `membership.added` | 使用 `project_agent` 聚合 ID 作为成员身份，`payload.account_id` 指定账号。启用、禁用、待移除和移除均沿用现有 membership 事件。移除后该项目视图隐藏相应成员。 |
| `quota.observed` | 使用账号聚合，payload 沿用既有额度观测的 ID、账号、Session、来源、置信度和时间字段。只采纳在来源项目中有成员事实的账号观测。 |
| `observed_at` | 来源实际读取额度的时间。需要带时区，按 UTC 规范化。它决定哪个观测更新。 |
| `received_at` | 观测的接收时间。使用已有值，若缺省则采用批次首次进入本地队列时记录的同步时间。 |
| `source` / `confidence` | 来源适配器标签及 `measured`、`reported`、`estimated`、`unknown`。 |
| `unit` / `value` | 新样例显式给出单位和值。旧版 `remaining_percent` 映射为 `percent`。每种单位独立保留，不换算、不混用。 |
| `sync.cursor` / `sync.head_revision` / `sync.last_synced_at` | UsageIndex 的连续进度、已观测的头部和同步时间。额度观测时间以 `quotas[].observed_at` 为准。 |

重复投递保留第一次接收的观测。同一最新观测时间出现不一致的值或可信度、同一观测 ID 出现不同内容，或观测时间晚于接收时间时，最新结果可标为 `conflict`，值留空。没有测量或最新观测未知时，报告给出 `unknown` 和 `null`。实测的零为已知值。

共享账号可使用其他项目的较新观测。项目视图仅显示请求项目的成员及其额度，额度行省略来源项目、来源 Session 与观测 ID。租约信息来自 UsageIndex，只显示本项目当前成员的关联记录。范围过滤、离线、缺口及未知额度都无法证明租约已释放。底层 UsageIndex 继续依据项目释放证据保留占用。

完整项目报告使用 [Project View Schema](../../schemas/registry-sync/project-view.schema.json)。离线校验时，将现有 [Account Usage Snapshot Schema](../../schemas/account-usage-snapshot.schema.json) 注册为本地引用。同步器与原有 UsageIndex 命令兼容，公开入口和协议保持原样。

## 范围

当前实现重放本地文件，SQLite 为可重建缓存。正式 Registry/Project 同步和凭据仲裁仍依赖 #24。#26 的常驻进程可继续使用 #67 独立开发，并用这些合成输入验证后续接线。
