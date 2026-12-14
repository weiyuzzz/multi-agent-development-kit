# #53 独立 Codex 会话与两条人工干预路径

在 Mac Darwin arm64、Python 3.11 和 Codex CLI 0.177.4 上，两个本机
App Server 进程分别创建了一个线程。用户直达 A 和 Leader 转达 B 都能向
指定线程追加一条固定的合成用户消息。没有启动模型轮次、调用业务工具、
注册生产服务或更改任何正式租约。

## 复验

在已安装开发依赖的源码根目录运行。真实演示要求 PATH 指向已审阅的
Codex CLI。不要把工作仓库、凭据或个人 Codex 配置移入演示目录。

~~~sh
python -m pytest -q -m 'not live' tests/test_independent_codex_session.py tests/session_control
PYTHONPATH=src python -m madk_core.codex_session demo
MADK_LOCAL_CODEX_PILOT=1 python -m pytest -q tests/test_independent_codex_session.py tests/session_control
~~~

首条命令使用协议替身。第二条启动真实本机进程，打印七行脱敏结果并清理
临时目录。第三条显式启用同一演示的集成测试。其他系统可在虚拟环境安装
本分支后运行 `python -m madk_core.codex_session demo`，尚未实测。

## 绑定与隔离

1. 受信调用方先核对派单和执行权，再为每个任务提供独立的
   `Target(project_id, agent_id, assignment_id, session_id)`。演示固定使用合成
   Target。调用方负责鉴别用户和 Leader，通道名本身不是身份证明。
2. `session(parent, target)` 在专用私有目录按项目与派单 ID 的摘要独占建目录。
   每个任务使用独立 workspace、HOME、CODEX_HOME、stdio 管道和进程。
   只传递启动需要的路径环境，显式关闭 hooks，要求只读沙箱。使用 SQLite
   写锁防止同一目录并发重开。隔离限于受信本机，不能覆盖不同状态目录、
   同一系统用户的恶意进程或跨机互斥。
3. 初始化后调用 thread/start，检查返回的 UUID、目录、权限和空闲状态。
   使用线程 UUID 作为原有 [LocalSession](recovery.md) 数据库的文件名，
   保留原数据格式和四字段绑定。先写入固定试点标记，确保无模型轮次时也有
   可恢复记录。工作目录只用于合成试点，不检出真实代码。
4. 仅显式 `session(parent, target, reopen=True)` 可重新连接。先验证唯一数据库
   和 Target，再调用 thread/resume 校验同一线程和标记。丢失或冲突时停止，
   不自动替换。关闭时终止本次服务进程。演示在同一临时目录内重开一次后删除。
   如果作为库调用，需由操作者保护并保留完整父目录。

## 操作与回执

| 动作 | 可复核行为 |
| --- | --- |
| direct | issue 记录时间、指令及 Leader 同步结果。模拟离线时 Worker 仍可接收。retry_sync 仅更新 Leader 同步，leader_summary 在同步前返回空 |
| leader | Leader 转达后同步状态为 known，仍需 Worker 单独回执。相同 command_id 在另一任务独立计数，在同一任务换通道或换内容则拒绝 |
| append | 只接受 tests 或 docs 标签。固定文本以 user 角色经 thread/inject_items 追加。要求 RPC 成功且该线程本地记录中的对应条数恰好增加 1 |
| pause、resume | 控制宿主是否接受新的追加。先标记 pause_requested，核对空闲线程并落地回执才转 paused。恢复后允许新的追加 |
| expand_scope、change_permissions、high_risk | 等待审批，试点只提供否决，不能借审批执行真实高风险操作。未知动作 unsupported |

复用原有指令去重和回执事务。执行前先将状态持久化为 unknown，只有首次投递者
调用操作。若本地执行证据已经落盘但调用方丢失应答，重新连接后 reconcile
只读取证据。若 RPC 失败或执行后证据未落盘，继续保持 unknown，人工核对前
不能重投或转派。同步失败与执行失败分开处理。摘要仅返回 Worker、Leader、
同步次数及宿主状态，不输出正文、路径、线程 ID 或凭据。

## 实测与未支持项

- A 直达追加，Worker confirmed，Leader 第一次 failed，第二次 synced。
  重复投递不重复追加。A 请求暂停后模拟丢回执，状态为 unknown。
- B 在此期间仍可接收 Leader 追加。按行 A、B 和列 tests、docs 统计，
  结果为 `[[1, 0], [0, 1]]`。重新打开 A 后回读为 paused，Leader 恢复后
  running，再投递旧追加仍只有一份。
- 预检中临时线程查询完整历史返回 -32600，持久线程的 thread/read 也未在
  空轮次返回已追加正文。因此 thread/read 仅核对身份与空闲状态，追加证据依赖
  当前 CLI 本地记录格式。格式变化需重新验证。RPC 应答本身不证明模型读过消息。
- 两条路径共用本机控制层，Leader 同步使用原有模拟收件箱及持久回执，
  没有远程通知或真实审批。未调用 turn/start 或 turn/interrupt。
  paused 不证明模型停工，running 不表示模型正在执行。重开线程不代表
  远程唤醒、接管许可或租约释放。没有自动重试未知执行结果。
