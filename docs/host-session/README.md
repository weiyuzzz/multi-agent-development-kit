# MADK-53-R2 离线联调

仅使用合成数据。安装本分支开发依赖后，在仓库根目录用同一个 Python 环境依次执行四条命令。第一条要求目录不存在，父目录须存在。重做实验时请使用新目录，避免将状态文件提交到 Git。

```sh
python -m madk_core.host_session ../madk-demo-r2 start
python -m madk_core.host_session ../madk-demo-r2 retry
python -m madk_core.host_session ../madk-demo-r2 verify
python -m madk_core.host_session ../madk-demo-r2 resume
```

每条命令是独立进程，输出一行 JSON。核对四行 run_id 相同、lease 均为 held，前三行 issued_at 相同。

| 阶段 | 动作 | Leader | 会话 | Host 模拟步数 |
| --- | --- | --- | --- | --- |
| start | 创建活跃和预留任务，停接单时推进一步，再恢复接单。直达暂停，模拟回执丢失 | failed | unknown | 1 |
| retry | 重投同一指令，再单独重试同步 | synced | unknown | 1 |
| verify | 显式查询原始模拟证据 | synced | paused | 1 |
| resume | Leader 转达新的恢复指令，显式推进一步 | known | running | 2 |

演示每阶段最后都尝试一次 step 以检验能否推进。重放整条演示命令会再次尝试这一步。指令去重仅针对相同 command_id，不能把整条演示命令当作幂等 API。自动化复核用 `python -m pytest -q tests/host_session`。

## 接口与持久化

- 引导阶段由 WorkerHost 领取合成 active 任务。适配器只接管已有 current，持有 WorkerHost.session 的项目与 Worker 进程锁。重启打开时不轮询。每次控制操作通过 HostControl、LocalSource 和 MockExecutor 核对当前身份、有效授权、分支、run、在线状态及运行回执。预留任务没有执行权。
- Binding 固定 project_id、agent_id（Worker）、task_id、run_id、assignment_id 和 session_id。run_id 必须匹配 Host 的 identity_key(project_id, task_id)。Host 缺少 assignment 与 session 字段，首次由可信合成调用方显式提供；后续必须一致。
- 适配层仅在 Host 根目录的 host-session/<run_id>/ 下增加 [binding.json](../../schemas/host-session/binding.schema.json) 和由 LocalSession 管理的 [session.db](../session-control/recovery.md)。独占创建目录，禁止重绑。清单 v1 用原子替换记录首条指令作为快照查询键。LocalSession.snapshot 返回当前会话观测，因此重复投递旧指令不会倒退状态。首条指令落盘前若中断，缺少回执会阻止推进，应核对后重投原指令。
- send 只接受已绑定的 pause 和 resume。retry_sync 不触发执行，verify 只核验已有证据。HostControl.request 控制接单。只有显式 step 且会话处于 running 时才允许 Host 轮询，轮询时禁止新增领取。心跳过期、来源不可用、授权冲突或撤销都会阻止推进。没有证据时 unknown 保留，不自动重放或转派。
- 进程退出由 Host 保存检查点。演示中的 held 来自本地模型。模拟回执和步数均不能证明任何真实进程已停。

## 不支持的能力

未接入真实 Agent、远程唤醒、真实审批、GitHub 事件存储、设备控制、正式租约或跨设备恢复。未实现后台心跳，长时间停留会导致 Host 心跳过期，需要重新打开核对。不支持跨库原子提交、篡改恢复、复制目录并行运行或绕过适配器直接驱动 Host。普通 Worker Host 不读取本清单，演示目录须专用。仅在 Linux Python 3.12 上完成本地验证。
