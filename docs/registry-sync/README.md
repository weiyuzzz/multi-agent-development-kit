# 本地 Registry 同步试点（MADK-25-R2）

Registry Sync 接收离线导出或管理员从指定私有项目仓拉取的 Project Ownership Events，复用 #67 的公开 `UsageIndex` 接口处理租约和连续游标，并从相同事件前缀生成项目成员和额度视图。同步器保存本地副本，项目仓库的记录仍是事实来源。

## 管理员单次拉取

仅在已授权的管理员环境运行。准备独立的私有同步目录，限制为当前管理员可读写，不要与其他同步宿主同时使用。按可信登记清单填入本轮 GitHub 用户数字 ID、各项目 ID、管理仓全名和仓库数字 ID。每个项目重复一次 --source。私有目录保存完整事件，不能作为共享工作台目录或提交到 Git。

~~~powershell
python -m madk_core.registry_sync --state-dir $state pull --github-user-id $userId --source $projectA $repoA $idA --source $projectB $repoB $idB
~~~

此命令使用本机 gh 的既有身份，只向 GitHub.com 发出读取请求。管理员负责核准来源和授权范围。单次拉取不会定时运行。两个入口都不托管服务身份，不回写远端。每个项目分别核对当前用户、仓库编号与私有状态，固定完整提交读取项目配置和所有事件，结束时复核仓库、身份与提交。不可将目录内同一项目 ID 改绑到另一个仓库。迁移时另建目录并重建。

- [结果格式](../../schemas/registry-pull.schema.json)只列项目代号、提交、事件数量和状态。imported 表示本地游标与本次源头一致。无论状态如何都不能据此放行派单、暂停账号或释放租约。
- 含 assignment.created 的项目额外标为 review_assignments。索引采用明确的租约事件，不能仅凭本地索引判断受管派单的执行权。回到项目核对交接、停工和独立释放。
- 未登录、身份或版本变化、空历史、历史缩短、事件冲突均标为 unavailable。保留既有占用，其他项目可继续。任何来源需要复查时返回非零。收到本地写入错误时先恢复待处理批次，随后用相同来源重跑。首次拉取或提交变化时读取完整历史，通过原游标与幂等键补录，不按事件分段增量下载。未指定的项目不会自动刷新。

### 管理员前台连续核对（Refs #405）

需要连续补录时，在已获授权的终端用 `watch` 替换 `pull`。例如，以下命令在前台核对两个项目，共三轮。每轮结束后等待五分钟，最后一轮立即退出。

~~~powershell
python -m madk_core.registry_sync --state-dir $state watch --github-user-id $userId --source $projectA $repoA $idA --source $projectB $repoB $idB --interval-seconds 300 --rounds 3
~~~

- 省略 --rounds 时持续运行，按 Ctrl+C 停止。轮数必须为正整数。间隔默认为 300 秒，支持 60 至 86400 秒。首轮立即执行，错过的时间不会触发密集追赶。每轮重新检查登录和私有源，核对提交并拉取完整历史。项目多、历史长或间隔大时，单轮用时加等待可能超过暂停审核的 15 分钟时效。应核对实际同步时间、调用预算和逐项状态。
- 同一次 watch 的来源清单固定。每个项目每轮都在读取前后分别核对用户、仓库名称、编号、私有状态和 HEAD。仅在完整提交与上一轮核对成功的版本相同时，复用该项目在进程内的事件，仍重新运行本地补录与审核并更新同步时间。两个项目各有一份 JSON 配置与一份旧版事件文件时，首轮合计 22 次 GitHub GET，同版后续轮次 12 次。
- 每个项目只保留上一轮通过的版本。事件缓存总预算为 8 MiB，按项目均分。超过份额的项目仍每轮完整读取。失败后丢弃该项目的快照，恢复或重启后重新下载。单次 pull 不读写此缓存。缓存不落盘，本地同步目录中的事件和游标仍按原规则持久化。
- 每轮立即向标准输出写一行与单次拉取相同的 JSON。某个项目不可用时保留既有占用，其他项目继续核对。下一轮按原清单重试，身份不匹配时不以新身份查询该仓。任一轮出现 unavailable 或 review_assignments，限轮运行最终返回 1，即使随后恢复。全部 imported 返回 0。中断返回 130，本地存储失败时停止，先恢复本地副本再按原清单启动。
- 一个私有目录同时只能运行一个新版 pull 或 watch。等待时允许 show 和 audit-suspension 读取已对账的本地视图。新目录或原目录中的 owner.db 只是本机 SQLite 互斥锁，不保存任务、凭据或新业务字段。进程退出后锁自动释放，无需删文件。不要混用其他写入工具或旧版进程。中断后重跑会先恢复收件箱，仍需核实源头。未安装服务或配置开机自启。
- 只在获准时持续运行。结束授权前停止进程，不要在拉取过程中切换登录。此命令不能代替 #24 服务身份、真实项目同步验收或人工暂停批准。

### 升级、来源核对与恢复

1. 先停止所有使用此目录的旧进程，确认没有写入，再将整个目录备份到管理员专用位置。不要混用新旧版本。新版本读取原有 v1 目录时不迁移。v1 未保存仓库编号，历史项目无法从事件内容区分拉取与本地导出。即使事件相同也不允许用一次拉取认领该历史。
2. 旧项目改用远端补录时，请新建私有目录。按可信清单逐项核实 GitHub 用户、项目、仓库全名与数字编号，重新拉取所有相关项目的完整历史。比对原目录的游标、事件、缺口和仍持有的租约，核对最新远端记录后才切换。缺项时保留原目录，不能把空结果当作已释放。旧版回退也使用独立备份，重新核实备份之后的远端变化，不降级覆盖新目录。
3. 首次把核实过的远端批次写入收件箱时，`sync.sqlite3` 在同一事务内升级至 v2。[github_sources](../../schemas/registry-sync/github-source.schema.json) 在本地保存项目 ID 与仓库数字 ID 的一一对应关系。中断后先恢复已有批次，拒绝的批次也保留绑定。连接或身份核对失败不会新增绑定。未绑定的其他项目仍可用本地导出。报告不返回绑定表。
4. 名称更改后仍需核对当前仓库全名和编号。换仓、同名仓重建、编号被其他项目占用或已有无来源历史时，拉取结果为 `unavailable`，本地项目为 `offline`，保留连续游标和占用。确认登记后用原仓重试，确需迁仓时走上一步的独立重建流程。已绑定项目也拒绝本地 `queue`，不能用导出文件续写远端流。绑定只校验本地来源的一致性，管理员每次仍须核实读取权限和正式登记。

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
| `reset_at` | 可选的额度窗口重置时刻，须晚于观测时间。带时区，最多 6 位小数。报告按 UTC 显示。缺省不推算重置时间。 |
| `source` / `confidence` | 来源适配器标签及 `measured`、`reported`、`estimated`、`unknown`。 |
| `unit` / `value` | 新样例显式给出单位和值。旧版 `remaining_percent` 映射为 `percent`。每种单位独立保留，不换算、不混用。 |
| `sync.cursor` / `sync.head_revision` / `sync.last_synced_at` | UsageIndex 的连续进度、已观测的头部和同步时间。额度观测时间以 `quotas[].observed_at` 为准。 |

重复投递保留第一次接收的观测。同一最新观测时间出现不一致的值、可信度或重置时间（含一条缺失、一条提供）、同一观测 ID 出现不同内容，或观测时间晚于接收时间时，最新结果可标为 `conflict`，值留空。没有测量或最新观测未知时，报告给出 `unknown` 和 `null`。实测的零为已知值。

重置后，报告保留最近一次观测用于追溯。`known` 表示当时有数值。判断当前是否可用还要核对重置时间与观测时间。新批次在排队前拒绝无效的重置时间。旧库按原事件回放，若最新记录中该字段无效，相应额度标为冲突，租约仍然可查。无需改写事件或升级数据库。旧版严格校验器不接受带 `reset_at` 的报告，请与读取程序一起更新视图 Schema。回退前保留两个数据库和原始导出，旧版忽略窗口时间，不能用来判断当前额度。

共享账号可使用其他项目的较新观测。项目视图仅显示请求项目的成员及其额度，额度行省略来源项目、来源 Session 与观测 ID。租约信息来自 UsageIndex，只显示本项目当前成员的关联记录。范围过滤、离线、缺口及未知额度都无法证明租约已释放。底层 UsageIndex 继续依据项目释放证据保留占用。

完整项目报告使用 [Project View Schema](../../schemas/registry-sync/project-view.schema.json)。离线校验时，将现有 [Account Usage Snapshot Schema](../../schemas/account-usage-snapshot.schema.json) 注册为本地引用。同步器与原有 UsageIndex 命令兼容，公开入口和协议保持原样。

### 补录与版本时效（Refs #401）

`last_synced_at` 对应 `head_revision` 的最近一次观察。以 10:00 观察到第 8 版为例，10:20 补录第 7 版仍能填补事件缺口，但第 8 版仍按 10:00 计算时效。即使第 8 版比第 7 版晚送达也一样。只有重新观察到第 8 版或更高版本，才能以相应的观察时间重新核对。Web 项目、占用明细和暂停审核共用该时间。额度仍按其独立观测和重置时刻核对。

- `--head` 填本批实际观察到的最高版本。重放导出记录时用 `--synced-at` 保留当时的观察时间。同一版本多次观察取最晚时刻。不要用文件重放时间代替原观察时间。
- 旧缓存只保留一个时间，无法还原是否曾被低版本更新。升级前停止写入并备份目录。若曾乱序补录或来源不明，按上面的恢复步骤从核实过的项目历史在新目录重建，对照占用、游标和时间后再切换。不要仅靠原缓存或重试旧批次判断暂停条件。

## 管理员核对暂停前的占用（Refs #304，父项 #25）

在受信任的管理员私有同步目录使用。先从正式登记清单枚举所有相关项目，独立读取各项目最新的连续事件序号和末条事件 ID。不要用本地游标代替权威位置。该命令只读本地投影，不联系 GitHub，不更改账号，不停止 Worker，也不会生成 Web 暂停所需的 clearance。不要把目录或输出交给项目级用户。

沿用上面的离线夹具。以下清单仅用于练习。

~~~text
python -m madk_core.registry_sync --state-dir ./registry-demo audit-suspension shared-account --expect alpha 7 alpha-evt-7 --expect beta 7 beta-evt-7
~~~

每个项目重复一次 `--expect PROJECT REVISION EVENT_ID`。位置必须是正整数，空历史无法证明没有未释放的租约，应由管理员单独核实。示例中两个项目各有一笔占用，且历史同步时间已经过期。此时返回 `blocked` 和退出码 1。管理员能看到项目名、同步时间、游标、已知持有数和阻塞原因。没有任务、会话、成员详情或其他账号信息。即便某成员已移除，本项目尚未释放的占用仍计入。

| 原因 | 核对方法 |
| --- | --- |
| `unseen`、`unlisted` | 对照正式项目清单和同步目录，补全遗漏。工具无法发现既未列出又未导入的项目。 |
| `offline`、`gap`、`missing_time` | 恢复连接，按完整位置补录缺失事件，执行 recover。 |
| `future`、`stale` | 核对时钟和同步来源。与 Web 一致，同步时间比本机晚或超过 900 秒均需重新核对。 |
| `revision_mismatch`、`anchor_mismatch` | 重新读取权威项目事件序号和末条 ID，检查是否有并发推进或分叉。 |
| `index_finding`、`rejected_input` | 逐项目核实无法归属、索引冲突及被拒的批次。有拒绝记录时保留原目录，在新目录用核实后的完整历史重建。 |
| `assignment_review` | 项目内有受管派单缺少一致的停工释放证据。核对派单、会话、交付或交接与独立释放后补录。受管派单未必有明示的启动租约，不能用 `known_held` 为零推断停工。仅凭本地历史无法确认账号归属时，在该项目内保留阻塞，报告不列出 Worker 或派单编号。 |
| `lease_held` | 由对应项目 Leader 核实停工和正常释放，再同步并复查。 |

有未恢复批次或输入不合法时，命令不返回报告。缺少必需参数时退出 2。正常报告符合 [Schema](../../schemas/registry-sync/suspension-audit.schema.json)。没有本地阻塞时的 `review_required` 和退出码 0 仅表示可以交给管理员复核。管理员仍须查验所有权威项目、账号状态和证据时效。输出不能用于自动暂停、清退或释放。该报告不写回同步数据库，无需迁移。受管派单核对按项目进行，任何未核实的受管派单都会使涉及该项目的暂停复核保持阻塞。拉取结果中的 `review_assignments` 仍表示必须回查权威项目，不能用本地核对替代管理员确认。

## 范围

当前实现重放本地文件，SQLite 为可重建缓存。正式 Registry/Project 同步和凭据仲裁仍依赖 #24。#26 的常驻进程可继续使用 #67 独立开发，并用这些合成输入验证后续接线。
