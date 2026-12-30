# 离线账号使用索引（MADK-25-R1）

这个索引把已导出的 Project Ownership Events 转成账号使用视图。SQLite 只保存本地收件记录、连续游标和同步状态，项目仓库仍是执行租约事实的权威来源。全局视图供管理员使用。同一账号可在不同项目并行，同项目出现多条活跃租约时会报告冲突并保留全部记录。

## 重现验收演示

在仓库根目录使用 Python 3.11+ 执行以下命令。

~~~text
python -m pip install -e .
python docs/usage-index/demo.py
~~~

脚本在临时目录中创建两个合成项目。它展示跨项目并行、预留不会产生占用、乱序导入后缺口会延迟生效、失联期间保留占用、重开 SQLite 后补齐缺口，以及同项目冲突提示。最后使用完整事件史重建一份新视图，并与断点恢复后的视图逐字段比较。

## 导入离线文件

~~~text
python -m madk_core.usage_index --db usage.sqlite3 ingest alpha alpha-events.jsonl --head 12
python -m madk_core.usage_index --db usage.sqlite3 unavailable alpha
python -m madk_core.usage_index --db usage.sqlite3 show --project alpha
~~~

- `--head` 是本次观察到的项目事件最大修订号。`--first-revision` 指定一段连续 JSONL 的首条位置，默认从 1 开始。带 `expected_revision` 的事件使用该字段加一作为位置，因此可按任意顺序投递这些事件。Python API `UsageIndex.ingest` 可显式提供 `(revision, event)` 对。
- 可选的 `--snapshot` 接收 Project `snapshots/current.json` 格式（含 `schema_version`、`project_id`、`revision`，可含 `leases`），或现有的不可变 Ownership Event Snapshot（含 `state` 和 `last_event_id`）。只有连续游标达到该修订、事件锚点匹配后，才使用快照中的身份事实。旧版 current 快照只有修订号可用于对齐。由仓库初始化生成的旧式空快照可省略项目 ID。快照缺少顶层项目 ID 时，每条租约须显式标记同一项目。快照中的租约行需提供 `lease_id`、`assignment_id`、`session_id`、`account_id` 和 `agent_id`。
- 每次批量导入在一个 SQLite 事务中完成。项目内的修订号、事件 ID 和幂等键用于识别重复或冲突。完全相同的事件可重投，位置或内容冲突会拒绝该批导入。断点保存在 SQLite 中，可用后续批次继续填补缺口。
- `unavailable` 标记项目离线并保留事件和占用。导入旧前缀可以补齐缺口，但无法把离线项目标成在线。重新看到已知的项目最新修订后，状态可恢复为 `gap` 或 `current`。同步时间对应最高已知修订号。高版本晚送达时采用它自己的观察时间，即使早于旧版本。相同版本多次观测取最新时刻。补录低版本只补事件，不能刷新最高版本的时间。游标和状态仍须单独核对。
- `show --project` 只返回该项目的占用、游标和发现。省略项目会输出管理员级别的全局视图。空结果、离线和缺口都无法证明某项租约已经释放。

## 字段与事件映射

| 输出 | 来源或计算 |
| --- | --- |
| `project_id`、`assignment_id` | `assignment.started` 的项目和 assignment 聚合 ID |
| `lease_id`、`session_id` | `assignment.started` 的 payload |
| `account_id`、`agent_id` | 匹配 Session 的 `session.registered`，或同一租约、分配及 Session 的项目快照身份字段 |
| `acquired_at` | 启动事件的 `occurred_at`，规范化为 UTC |
| `project_revision`、`last_project_event_id` | 已导入且连续的项目游标及对应事件 ID |
| `last_synced_at` | 项目最高已知修订最近一次被观察的 UTC 时间，占用明细沿用同一时刻。导入默认使用本机当前时间，重放导出文件应传原观察时间 `--synced-at` |
| `usage.revision`、`usage.generated_at` | 所选范围内各项目连续游标之和，以及报告生成时间。比较重建结果时可固定 `--generated-at` |
| `projects[].status` | `current` 表示到达已观测的头部，`gap` 表示尚有缺口，`offline` 表示来源被标记为不可用 |

`usage` 可独立通过现有 [Account Usage Snapshot Schema](../../schemas/account-usage-snapshot.schema.json)。完整报告使用 [Offline Usage Report Schema](../../schemas/usage-index/report.schema.json)，离线验证器需将前一份 Schema 注册为本地引用。

只有来自同一项目连续事件前缀的 `lease.released` 能结束占用。释放必须匹配执行租约 ID 和分配 ID，包含原因，并在提供 Session 证据时与启动 Session 一致。预留、PR 创建、心跳丢失、未知额度、释放请求，以及快照中的状态或缺失租约行，都不会结束占用。遇到互相矛盾的身份归属时报告发现，并保留各可能账号的占用直至有匹配的释放证据。没有身份绑定的启动会在 `findings` 中显式标出。

## 范围和限制

本轮只读取本地导出的事件和快照。快照用来补充已有启动事件的身份；仅有快照、无启动事件时，保留待核对的源历史是重建的前提。受管派单使用独立的交付或交接释放事件。主线适配器的 `assignment.created` 含指定 Worker 或发布幂等键。这些派单本身不能填入显式租约表。

- 单项目连续事件中，索引核对唯一的派单、会话登记、交付或交接及对应 Leader 的停工释放。Worker、会话、Issue、分支、检查点、释放原因和幂等键需互相吻合。报告文件本身仍由项目复核。
- 未完成核对的受管派单产生 `assignment_review`。仅交付、仅交接、未核实的预留、未知归属或证据冲突都不会使该项消失。受管释放与显式启动租约混用时，不能用前者消除后者的占用。无法匹配的释放继续报告 `unmatched_release`。
- 这些变化仅影响查询时的发现，不改 SQLite 结构、快照格式或原始事件。使用最新报告 Schema，重新查询已有连续历史即可。

投影在查询时重放 SQLite 中的连续前缀，面向这轮离线试点和合成项目。仓库、租约、额度和暂停状态由权威系统管理。真实 Registry/Project 同步、账号暂停编排和生产信任链留待后续工作，服务认证继续依赖 #24。
