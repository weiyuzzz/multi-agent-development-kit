# 手动同步进程 · MADK-26-R1

[宿主选择 ADR](ADR-001-local-process.md) · [账号使用索引](../usage-index/README.md)

本轮只验证本机进程与离线投递。真实项目及 Global Registry 的同步仍依赖 #25。
仅用本仓库的合成事件，不需要账号、凭据、网络、系统服务、计划任务或管理员权限。
请在本地磁盘使用当前用户专用的新目录，不要放入仓库或共享盘。

## Windows 复现

两个 PowerShell 窗口均从仓库根目录运行，使用同一个 Python 3.11+ 环境。
设置仅对当前终端生效。使用不同的临时目录名可以从空状态重复演示。

~~~powershell
$env:PYTHONPATH = (Resolve-Path src).Path
$state = Join-Path $env:TEMP 'madk-26-demo-01'
~~~

窗口 A 先暂停投递并启动前台进程。

~~~powershell
python -m madk_core.sync_host --state-dir $state offline
python -m madk_core.sync_host --state-dir $state run
~~~

窗口 B 先执行上述两行环境设置，再执行以下命令。重复 seed 仍只有一个待确认批次。
第二次 run 应返回 already_running，退出码为 2，原进程继续运行。

~~~powershell
python docs/sync-host/demo.py seed $state
python docs/sync-host/demo.py seed $state
python -m madk_core.sync_host --state-dir $state status
python -m madk_core.sync_host --state-dir $state run
python -m madk_core.sync_host --state-dir $state online
~~~

等窗口 A 输出 acknowledged，再执行下列命令。stop 只发出协作停止请求。
等窗口 A 输出 stopped 且退出，再检查或重建。

~~~powershell
python -m madk_core.sync_host --state-dir $state status
python -m madk_core.sync_host --state-dir $state stop
# 等待进程退出
python -m madk_core.sync_host --state-dir $state status
python docs/sync-host/demo.py report $state
python -m madk_core.sync_host --state-dir $state rebuild
python docs/sync-host/demo.py report $state
~~~

两次 report 均应返回 revision 3、active 1。演示复用 #67 的
[事件工厂](../usage-index/demo.py) 和 alpha 的前三条合成事件，包含会话注册、启动和预留。
执行占用、连续游标、冲突判定均由 UsageIndex 的公开接口处理。

## 状态和恢复

- `source.db` 是独立的合成来源及收据库（应用 ID 0x4D534831，版本 1）。
  source 表按 seq 排序，batch 为唯一的[规范化 JSON](../../schemas/sync-host/batch.schema.json)，
  observed 为最近观测时间，synced 为空表示尚未确认。相同批次只更新观测时间。
  control 单行保存离线开关、停止请求、阶段、心跳和缓存代号。
  enqueue 只接受受信任演示程序提供的合成批次，事件原文会落盘，不能接收真实或含敏感信息的输入。
- `owner.db` 使用本地 SQLite 回滚日志模式的独占锁。run 和 rebuild 互斥。
  进程退出时操作系统回收锁。健康查询通过短时读取探测实际持锁情况。
  不支持网络文件系统或多个设备共享目录。请勿替换运行中的文件。
- `offline` 持久暂停下一批投递，允许继续排队；已取出的批次可完成。
  `online` 恢复投递。两者均不操作网络，也不改变 Worker、项目租约或权威状态。
  单个消费者按顺序调用 UsageIndex.ingest，返回后才提交收据。中间崩溃时，
  重新执行 run 会重投同一批，由项目内修订、事件 ID 和幂等键去重。
- `usage-N.sqlite3` 是可重建缓存。停止后执行 rebuild，按原同步时间回放全部已确认批次，
  验证 report 后再切换 generation。未确认批次保留，下一次 run 继续消费。
  重建失败保留旧代，旧文件不会自动清理。仅有缓存无法还原来源或未投递数据。
- [健康输出](../../schemas/sync-host/health.schema.json) 的 pending 为待确认批次数。
  last_observed_at 是已接收来源的最大观测时间；last_successful_sync_at 是最近已确认
  本地导入的同步时间，均使用 UTC，无记录时为 null。确认不保证上游最新或游标无缺口。
  heartbeat_at 记录宿主活动，默认每 0.2 秒轮询。持锁且超过 10 秒没有心跳为 stale，
  长批次或长时间重建也可能触发。运行标记残留且锁已释放为 interrupted。两者均不触发接管。
- [标准输出日志](../../schemas/sync-host/log.schema.json) 仅含版本、时间和固定代码。
  遇到 source_conflict 时保留队首并退出，核对来源再恢复，禁止跳过冲突。
  check_source_or_rebuild 时核查来源和缓存，缓存缺失可重建。storage_error 或
  check_state_directory 时检查磁盘、权限和库版本。退出码 1 表示失败，2 表示争用或参数错误。
  本轮不提供后台重启、日志轮转或远程管理。

升级前停止所有消费者和演示写入，确认进程已退出，整体复制目录做离线备份。
在备份副本上验证目标版本的 status、rebuild 和 report 再切换。版本不兼容时保留原件，
用旧程序和对应完整备份恢复。本轮无跨版本迁移或生产备份承诺。

## 实测范围

Windows 10 x64（10.0.19045）、Python 3.11.9。运行
`python -m pytest -q tests/sync_host`。测试以临时目录创建独立子进程，
在索引提交后、收据写入前设置测试屏障，由父进程强制结束该子进程，随后重启并比较重建报告。
还覆盖双实例、停止、离线重启、冲突、日志及健康 Schema、失败重建和来源丢失。
未测试物理断电、系统服务、注销后运行、真实网络或生产数据。

## 第五轮 · RegistrySync 本地导入与公开元数据（MADK-26-R2）

### 离线演示

从仓库根目录运行，使用 Python 3.11+。演示只读 [#70 的 alpha、beta 样本](../registry-sync/fixtures)，在临时目录处理，不访问网络。

~~~powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python docs/sync-host/registry_demo.py
python -m pytest -q tests/sync_host
~~~

| 阶段 | alpha 应显示的结果 |
| --- | --- |
| 首批 | 成员 alpha-worker，额度 64% 和 120 tokens，持有 alpha-lease。beta 有两个成员，beta-private 的 25% 不出现在 alpha |
| 来源失联 | 项目标为 offline，游标 4，租约保留 |
| 本地暂停、排队 6–7 | 暂不投递。存在待确认批次时，RegistrySync 拒绝返回混合进度的视图 |
| 恢复投递 | 缺少第 5 条，状态 gap，已见头部 7，连续游标仍为 4 |
| 补齐并重复投递 | 游标 7，百分比 unknown（null），tokens 仍为 120，活跃租约仍只有一条 |

演示用固定时钟。最终百分比观测时间 observed_at 为 10:03 UTC，接收时间 received_at 为 10:04，批次声明的 sync.last_synced_at 为 10:20。三者均为 2026-02-01。同步时间来自导出批次，缺口存在时也可能更新，需结合 status 和 cursor 判断进度。

### 在独立目录逐步复现 Windows 进程重启

使用新的状态目录，两个终端均先设置上述 PYTHONPATH 及相同的 $state。先在窗口 A 运行以下命令。示例中的 registry 是宿主目录下专供 RegistrySync 使用的子目录。

~~~powershell
$state = Join-Path $env:TEMP 'madk-26-r2-demo'
python -m madk_core.sync_host --state-dir $state offline
python -m madk_core.registry_sync --state-dir "$state/registry" queue alpha docs/registry-sync/fixtures/alpha.jsonl --head 7 --synced-at 2026-02-01T10:20:00Z
python -m madk_core.registry_sync --state-dir "$state/registry" queue beta docs/registry-sync/fixtures/beta.jsonl --head 7 --synced-at 2026-02-01T10:10:00Z
python -m madk_core.sync_host --state-dir $state run
~~~

窗口 B 执行 stop，确认 A 退出后在 A 重新执行 run，再从 B 恢复。等待 A 输出 registry_applied 后查看。

~~~powershell
$state = Join-Path $env:TEMP 'madk-26-r2-demo'
python -m madk_core.sync_host --state-dir $state stop
# 在 A 重新启动 run 后继续
python -m madk_core.sync_host --state-dir $state online
# 等待 registry_applied
python -m madk_core.registry_sync --state-dir "$state/registry" show alpha
python -m madk_core.registry_sync --state-dir "$state/registry" show beta
python -m madk_core.sync_host --state-dir $state stop
~~~

- 脚本通过 queue_export 选择有 expected_revision 的受信任本地事件，向 RegistrySync.enqueue 投递。项目离线用 enqueue_unavailable，恢复用 recover，查看用 report。成员、额度、游标和租约均由 #70 公开接口计算。
- 若不使用前台进程，可在停止时调用 python -m madk_core.sync_host --state-dir $state registry-recover。与 run、rebuild 共用单实例锁。仅返回[批次计数](../../schemas/sync-host/registry-recovery.schema.json)，有拒绝时退出码为 1。重复事件可以被接收，批次数不代表新增事件数。轮询进程仅记录 registry_applied 或 registry_rejected 固定代码。暂停和停止在两次 recover 之间生效，进行中的一轮可完成。
- R1 的 status.pending、同步时间及 rebuild 只覆盖原有 source.db 队列。RegistrySync 的队列和两份 SQLite 缓存单独保存在 registry 下，需按 [#70 说明](../registry-sync/README.md) 一起管理并用原导出重建。不要在宿主运行时另开 #70 消费者。没有任何机制自动获取真实项目事件。

### 单独检查本仓库公开元数据

~~~powershell
python -m madk_core.sync_host --state-dir $state github-check
python -m madk_core.sync_host --state-dir $state github-status
~~~

只有显式 github-check 在本地开关允许时发出一次匿名 HTTPS GET，目标固定为 https://api.github.com/repos/weiyuzzz/multi-agent-development-kit 。无凭据、代理配置读取、重定向或重试。超时、非 200、仓库身份不符或无效响应均显示 unavailable；本地暂停显示 offline。这两种状态返回退出码 1，并保留最近成功记录。github-status 仅读取本地结果，初始为 unchecked。

[输出](../../schemas/sync-host/public-metadata.schema.json) 中 last_checked_at 表示最近一次检查，repository_updated_at 是公开仓库返回的更新时间，last_successful_sync_at 是本机最近成功接收该元数据的 UTC 时间。仅将状态和三个时间写入 public-metadata/metadata.db，不存原始响应。仓库可达性不能证明项目同步成功。检查不会生成 Ownership Events、修改项目游标或更改租约。

Windows 10 19045 / Python 3.11.9 实测匿名 GET 成功，模拟离线保留旧记录，重新启用后刷新成功。断网通过本地暂停和模拟请求超时验证，未断开系统网络。自动化测试不依赖真实 GitHub。未安装服务、开启端口或验证生产接入。

## MADK-26-R3 · 匿名只读检查诊断

github-check 保留原有 status 和退出码，新增 [error_code](../../schemas/sync-host/public-metadata.schema.json)。github-status 读取本地最近一次结果，不发起网络请求。首次打开 R2 缓存时自动添加可空列，原记录及时间戳保留。未检查、主动离线、检查成功和缺少历史诊断的 R2 记录均返回 null。一次新的失败会替换上次诊断，成功后清除错误码。使用旧版严格 Schema 的读取端需同时更新。

| error_code | 触发条件 | 核对建议 |
| --- | --- | --- |
| dns_error | 地址解析失败，包括临时 DNS 错误 | 核对同一运行环境的域名解析状态 |
| timeout | 连接或读取超时 | 核对当时网络可用性，稍后再手动检查 |
| tls_error | TLS 握手或证书校验失败 | 核对系统时钟和受信任证书配置，保持验证开启 |
| rate_limited | HTTP 429，或 403 同时带有 X-RateLimit-Remaining 为 0 或非空 Retry-After | 暂停请求，待限流解除 |
| http_error | 其他非 200 状态，含普通 403 和重定向 | 核对仓库公开状态和服务公告 |
| invalid_response | HTTP 协议、响应大小、JSON、仓库身份或时间校验失败 | 核对接口契约，保留上次有效结果 |
| network_error | 其他连接错误，例如连接重置 | 联系网络管理员核对当前环境的访问策略 |

失败时 status 为 unavailable，last_checked_at 更新，last_successful_sync_at 和 repository_updated_at 保留。错误码只说明当前 Python 进程的检查结果。其他客户端成功无法说明本进程已经同步，也不能据此判定网络故障的根因。没有明确限流信号的 403 统一归入 http_error。

检查仍只访问固定仓库，不读取凭据，不跟随跳转，不回退到 curl，不更换 DNS、代理或 TLS 策略。只保存固定错误码，不输出原始异常、响应头或响应体。HTTP 非 200 时不读取响应体。

从仓库根目录运行以下命令即可离线复验。测试模拟临时 DNS 失败、连接超时、证书异常、HTTP 错误、格式错误、失败后的缓存重读及恢复。测试不需要访问 GitHub 或修改操作系统网络。

~~~powershell
python -m pytest -q tests/sync_host/test_metadata.py
python -m pytest -q tests/sync_host
~~~

## Windows 后台启动（#26）

在 Windows 普通用户会话中，使用上述环境和独立的本地状态目录。以下命令在同一窗口运行，
无需另开前台窗口。仅使用可信 Python 环境和当前用户独占的目录。

~~~powershell
python -m madk_core.sync_host --state-dir $state start
Start-Sleep -Seconds 1
python -m madk_core.sync_host --state-dir $state status
python -m madk_core.sync_host --state-dir $state stop
python -m madk_core.sync_host --state-dir $state status
~~~

启动器等待本次子进程取得独占锁并输出 started，再检查 running 和进程存活。
成功返回健康 JSON。重复启动返回 already_running（退出码 2），不会停止现有宿主。
非 Windows 请使用 run。启动失败或超时请先查 status 和本次 host-*.jsonl，
确认没有运行中的进程后再重试。每次启动单独写一份结构化日志，停机后可归档或清理。
心跳只代表本地宿主活跃，项目同步是否成功另看 last_successful_sync_at 和 pending。

等 status 显示 stopped 后才可升级或重建。备份整个已停止的状态目录，保留 source.db。
当前 usage-<generation>.sqlite3 丢失时运行 rebuild，再检查 generation 和 demo.py report，
最后重新 start。重建只重放已确认批次，未确认批次留给下次上线处理。
若源也丢失，先恢复完整备份。保留旧环境和备份直至验证通过。

### Windows 实机记录

2026-12-13，Windows 10 build 19045，Python 3.11.9，本机临时目录、合成 seed。
start 返回后两次 running 心跳依次为 21:38:44.381531Z 和 21:38:45.620226Z。
停止并删除第 0 代读模型，重建为第 1 代，固定 generated_at 后完整报告相等，游标为 3。
自动复验还覆盖离线排队、重复启动、缺失缓存时拒绝启动、重建保留同步时间和日志结构。

~~~powershell
python -m pytest -q tests/sync_host/test_process.py -k background
~~~
