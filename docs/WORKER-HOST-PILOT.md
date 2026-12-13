# Worker 常驻服务试点（#52）

Worker Host 是通用的前台常驻 Python 进程，可由操作者留在终端或交给本地进程管理器。一个实例使用指定项目和 Worker 身份，仅观察本机 SQLite 中的模拟分配。模拟执行器每次轮询推进一个计数，并为任务创建独立目录。空闲期间只更新心跳。本试点沿用 MADK 的项目及身份边界、活跃和预留容量、Unknown 状态约定，未来的真实执行和远程交互单独评审。

## 单任务常驻模式

在现有 `run` 后追加 `--single-task TASK_ID BRANCH`，把本次进程限定在一个任务 ID
和一条预期分支。用于复验一个指定任务，避免前面的其他可执行通知被先领取，
或当前任务结束后继续执行队列。项目和 Worker 仍由原参数指定。只使用本地
模拟源和计数器，不接入真实 GitHub 派单、模型或业务命令。

### 用两个终端复验

在两个终端使用同一 Python 3.11+ 环境和工作目录，先安装本分支。
下列命令适用于 macOS、Linux 和 Windows PowerShell。首次运行时指定全新的
本机私有状态目录。终端 A 启动常驻进程：

~~~text
python -m madk_core.worker_host --state-dir ../pilot-52 --project pilot --worker mac run --single-task selected feature/one --interval 0.5 --stale-after 5 --capability simulation
~~~

在终端 B 先投递另一个有效任务，再投递两次目标任务，查看状态：

~~~text
python -m madk_core.worker_host --state-dir ../pilot-52 --project pilot --worker mac offer other --branch feature/two
python -m madk_core.worker_host --state-dir ../pilot-52 --project pilot --worker mac offer selected --branch feature/one --steps 20
python -m madk_core.worker_host --state-dir ../pilot-52 --project pilot --worker mac offer selected --branch feature/one --steps 20
python -m madk_core.worker_host --state-dir ../pilot-52 --project pilot --worker mac status
~~~

第二次相同投递返回 `duplicate`。重复查询状态，观察 `heartbeat_at` 前进。
约 10 秒后 `history` 只含已完成的 selected，`current` 为空，进程保持在线。
此时在终端 B 运行终端 A 的启动命令，即使改选 other，也应以退出码 1 拒绝。
最后在终端 B 正常停止：

~~~text
python -m madk_core.worker_host --state-dir ../pilot-52 --project pilot --worker mac stop
~~~

### 判定与恢复

- 本次选择仅在进程中生效。重启务必重复原参数及状态目录。
  省略 `--single-task` 会启动原有通用队列模式，可能接收其他有效任务。
- 空闲时只按指定 ID 查询。核对项目、Worker、所有者、任务 ID、预期与
  观测分支及模拟授权。预留提示为 `awaiting_active`，必须显式模拟激活。
  冲突显示 `assignment_conflict`。不会为其他任务创建工作区或预留记录。
- 已有不同 ID 或分支的运行记录时显示 `other_task_held`，保持原任务、
  步数和工作目录。先核对原任务，再用原参数恢复。过期心跳只表示未知。
  完成或撤销后重复投递、重启均不会重新启动同一任务。
- 同一状态目录、项目与 Worker 共用原有进程锁。领取、模拟回执和任务状态
  在同一 SQLite 写事务内处理。跨机器或不同状态目录没有此互斥保证。
  这是受监督的本机模拟，不能据此推断正式执行位或项目租约状态。

运行 `python -m pytest -q -s tests/test_single_task_resident.py tests/test_worker_host.py`
可查看脱敏心跳样本、竞争进程退出码和完成数。真实子进程测试还会强制结束
持锁进程，等待心跳过期，再按相同选择重启，核对运行 ID 与原始启动时间。
测试仅使用临时目录，不安装自启动项。

## 运行演示

在 macOS、Linux 或 Windows 上，使用 Python 3.11+。在源码根目录执行以下命令。`python` 应指向所用虚拟环境的解释器。

~~~text
python -m pip install -e .
python examples/worker-host/demo.py
~~~

演示脚本用临时状态目录启动真实 Worker Host 子进程，通过 CLI 注入任务和重复通知。它确认停接单后已有任务继续推进，强制结束进程并等到心跳过期，再重启并核对同一执行 ID 与原始启动时间。恢复接单后，新任务在另一个目录执行。脚本最后通过 CLI 请求正常退出并清理临时目录。

为 #61 生成固定时钟下的脱敏 JSON 样本：

~~~text
python examples/worker-host/demo.py --heartbeat-samples
~~~

样本由 Host 的状态接口生成，任务工作区字段统一填 `null`。输出包含在线、暂停接单、心跳年龄为 10 秒、11 秒、明确停止和重新上线六个快照。可缓存第一个快照，分别把消费者时钟设为第 10 秒和第 11 秒，验证即使停止采集也会过期。

## 手动操作

打开两个终端。在第一个终端启动常驻进程。

~~~text
python -m madk_core.worker_host --state-dir ../madk-host-state --project pilot --worker worker-a run --interval 0.5 --stale-after 5 --capability simulation
~~~

在第二个终端执行以下操作。身份、项目和状态目录需要与第一个终端一致。

~~~text
python -m madk_core.worker_host --state-dir ../madk-host-state --project pilot --worker worker-a status
python -m madk_core.worker_host --state-dir ../madk-host-state --project pilot --worker worker-a offer task-1 --branch feature/pilot-1 --steps 60
python -m madk_core.worker_host --state-dir ../madk-host-state --project pilot --worker worker-a offer task-1 --branch feature/pilot-1 --steps 60
python -m madk_core.worker_host --state-dir ../madk-host-state --project pilot --worker worker-a offer task-2 --branch feature/pilot-2 --reserved
python -m madk_core.worker_host --state-dir ../madk-host-state --project pilot --worker worker-a pause
python -m madk_core.worker_host --state-dir ../madk-host-state --project pilot --worker worker-a status
python -m madk_core.worker_host --state-dir ../madk-host-state --project pilot --worker worker-a stop
~~~

用原先的 `run` 命令重启，再执行 `status` 可看到恢复后的状态。接单开关会跨重启保存。用 `resume` 重新接单。

| 子命令 | 行为 |
| --- | --- |
| `run` / `status` | 轮询并更新心跳，或读取本地 JSON 状态。可以重复传入 `--capability` 声明能力。 |
| `pause` / `resume` | 控制新领取和预留转活跃。已有工作在授权有效、来源可用时继续。 |
| `stop` | 当前轮询到达安全检查点后退出并保留未完成任务。同一终端也支持 Ctrl+C。 |
| `offer ID --branch BRANCH` | 模拟分配。用 `--owner`、`--observed-branch` 或 `--unauthorized` 注入错误的验证事实。相同通知返回 `duplicate`。同一 ID 的矛盾通知返回 `conflict`。 |
| `activate ID` | 对预留任务显式授予 Active 模拟授权。Worker 在活跃位空闲、接单打开且授权复核通过后才执行。 |
| `revoke ID` | 模拟显式撤销。正在执行的任务收到停止回执后才腾出活跃位。 |
| `source offline\|online` | 模拟整个状态目录的任务源失联和恢复。Worker 心跳继续，并在失联期间保留活跃位及预留位。 |

如需登录启动，可手动把上面的 `run` 命令和固定的工作目录配置到当前用户的 macOS 登录项、Windows 任务计划程序（登录时触发）或 Linux 桌面自启动设置。撤销时先用 `stop` 正常退出，再移除或禁用自己添加的条目。试点默认从终端按需启动。

## 状态、冲突与恢复

- [状态 JSON Schema](../schemas/worker-host-status.schema.json) 同时验证旧版和新版。Host 现在输出版本 2，新增必填的 `observed_at` 和 `stale_after_seconds`。前者是生成快照时的 UTC Unix 秒，后者是正数期限，默认 10 秒。`heartbeat_at` 仍是最后一次心跳的 UTC Unix 秒，未产生心跳时为 `null`。可以继续读取已有 SQLite 状态目录，数据库版本仍为 1。
- Host、接单桥和[只读监控](monitoring/README.md#local-worker-host-snapshots-61)使用[同一时间规则](../src/madk_core/heartbeat.py)。先将 Unix 秒转换到 UTC 微秒精度，再比较时长。例如从 1700000000.1 到 1700000000.2 恰好 0.1 秒。若观测时间早于心跳，运行中的 Host 返回 `unknown`，接单桥拒绝执行。
- 旧版快照使用 `schema_version: 1`，缺少观测时间和期限。消费者应识别两个版本。缺少来源期限时按未知新鲜度处理。读取缓存的版本 2 快照时，用当前时间减去 `heartbeat_at`，严格超过 `stale_after_seconds` 才过期。来源标记为 `unknown` 或 `stopped` 时继续保留该状态。停接单通过 `accepting=false` 单独表达。心跳过期不会释放执行位。
- `project` 是项目命名空间，`worker` 是该项目内的 Worker 身份。用 `(project, worker)` 标识状态来源。`task_id` 是项目内的模拟分配 ID，用 `(project, task_id)` 标识任务。`run_id` 是 Host 从该对标识生成的执行关联键，跨同一任务重启保持稳定。预留任务也可有 `run_id`，它只用于关联记录，执行授权和释放需依据各自的来源记录。
- 采用本项目的单活跃位和单预留位约定。分配按项目和任务 ID 去重。每个任务目录使用由这两个 ID 派生的路径。领取和继续前核对分配身份、所有权、预期分支、当前分支及模拟授权。预留期间只有记录，目录和执行回执在实际开始后才出现。
- 同一状态目录里的同项目、同 Worker 实例受 SQLite 进程锁保护。模拟分配、领取结果和执行回执在同一 SQLite 写事务中检查和更新。多个项目可共享同一目录，任务状态按项目隔离。协调范围限于使用该共享目录的本机进程。状态目录需位于本地文件系统。
- 重启先使用同一个执行 ID 核对模拟授权、执行回执和工作目录，再从已提交的进度继续。授权冲突或缺失执行证据时，状态显示 `blocked`，活跃位继续保留。模拟断线时状态显示 `retrying`，第三次连续可恢复错误写入标准错误，重试及计数继续，成功轮询后清零。过期、崩溃或失联都不会触发任务释放。
- `worker-host.sqlite3` 使用 SQLite `user_version=1`。状态查询从模拟分配过程的记录、回执和运行状态即时生成，无需维护独立快照。SQLite 也承载本次模拟的数据源及启动证据。要延续一次演示，应保留整个状态目录。用新目录可通过重新投递启动全新的模拟。目录应由本地操作者独占管理，命令参数仅填写模拟标签。

## 后续集成边界

`AssignmentSource` 和 `Executor` 是轮询服务的适配器边界。Codex App Server 接入需要为稳定执行 ID 提供可核对的启动、查询、继续和停止能力，并处理外部调用结果不明的情况。本地事务覆盖模拟源和执行器。真实分配需由远程权威来源处理授权、并发和恢复。

`HostControl` 提供可供 Web API 包装的状态和控制操作。接入 API 时需单独处理身份验证、项目权限及本机路径的披露。真实 GitHub 领取、租约、交付及发布由相应协议和后续工作负责。

## 验证命令

~~~text
python -m pip install -e ".[dev,yaml]"
python -m pytest -q
python -m compileall -q src tests
python examples/worker-host/demo.py
~~~

自动化测试覆盖双进程争抢、重复通知、身份和项目错误、所有权和分支不匹配、无授权、单活跃和单预留、心跳过期、断线恢复、三次错误上报、撤销与冲突、执行事务回滚、进程崩溃恢复、缺失执行证据、独立目录和优雅退出。

## 本地验收记录

- 平台为 macOS 27.2.1（arm64）。Python 3.11.15 和 3.12.13 分别运行了全套测试，各有 203 项通过、23 个子测试通过，并按默认方式跳过 1 项需要真实 GitHub 写入的测试。两版 Python 均通过 `compileall`。
- 两版 Python 均运行了真实常驻进程演示并以退出码 0 结束。观察到在线空闲、重复投递只生成一次执行、暂停接单期间当前任务继续推进、强制结束后心跳过期变为 Unknown、重启后从同一执行 ID 和原启动时间继续、恢复接单后第二个任务在独立目录完成、正常停止后状态仍可查询。
- 本轮尚未在 Windows 或 Linux 实机验证。登录启动为手动配置选项，本轮未启用。
