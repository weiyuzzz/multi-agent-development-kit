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
