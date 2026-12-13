# 预检与模拟领取 · MADK-52-R4

仅用于一次本地合成领取。复用 [#73 预检](../intake-preflight/README.md)、
WorkerHost、LocalSource、HostControl 和 MockExecutor 的公开接口。只启动 SQLite
模拟计数器，不执行 checkout 内的文件、Packet 命令、模型或真实 Agent，不写正式租约。

## 在 Windows 复验

从仓库根目录运行，使用 Git、Python 3.11+ 和仓库开发依赖。以下操作使用本地临时目录，
无需远端凭据，不更改全局配置。PowerShell 中的 PYTHONPATH 仅用于当前进程及其子进程。

~~~powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m pytest -q tests/intake_preflight
python docs/intake-preflight/demo.py
python -m pytest -q tests/intake_bridge
python docs/intake-bridge/demo.py
~~~

Windows 10 x64（10.0.19045），Git 2.56.0.windows.2，Python 3.11.9 实测：

- #73 的 21 项测试通过，包括超过 260 字符的检出文件和对象包路径。原演示在克隆后、
  回执前硬退出，重启先阻止领取，再显式复核原目录。已修改文件和未绑定目录均保留。
- 桥接测试覆盖长路径领取、目标筛选、项目和身份不符、换包、分支及提交变化、暂停和
  停止、心跳过期、失联、授权撤销、预留、脏目录、目录替换、既有文件、重复投递、
  并发和重启。Host 公开入口不支持将 Active 降为 Reserved，故该变化在测试中模拟
  LocalSource.observe 的返回值。撤销和断线使用 StateStore 的实际模拟控制接口。
- 桥接演示依次返回 prepared、blocked（source_unavailable）、started、duplicate、
  duplicate。最后一次发生在 Host 重开后。五条 [结果](../../schemas/intake-bridge/result.schema.json)
  共享同一个 run_id。输出不包含路径或 Packet 内容。离开上下文会停止宿主。

## 调用与绑定

参见 [demo.py](demo.py)。为合成源仓库、预检状态、Host 状态各提供一个独立本地目录。
将 HostControl、完整 Packet、LocalBinding 交给 IntakeBridge。在其 session 上下文中
先调用 prepare()，再显式调用 claim()。重开须提供原始目录与完全相同的输入。
本适配器只处理指定分配，禁止与普通 Host 轮询器共用同一状态目录。

1. WorkerHost.session 持有项目和 Worker 的进程锁，首次 poll 只观察，不接受任何任务。
   当前或预留槽已有任务时，拒绝推进、取消或另领。一个实例的调用串行化。
2. prepare 复用 IntakePreflight.prepare 的授权、分支头、固定提交与目录验证。
   Host 根目录下的 `<run_id>.ready` 独占创建，保存 64 位十六进制指纹。指纹输入包括版本、
   项目、Worker、Host 根目录、完整 Packet（含分配与分支）、仓库、源路径、固定提交、
   checkout 绝对路径、卷与文件标识。原预检单独生成的记录没有此证据时不能直接领取。
3. claim 仅向 WorkerHost.poll 提供匹配的 Active Offer。Host 在写事务内复核模拟授权，
   执行适配器在启动前调用 IntakePreflight.reconcile，再核实心跳、run_id、目录及指纹。
   Host 的原始 status.current.workspace 由模块按固定规则拼出，是逻辑槽路径；
   两个模块根目录必须分离。适配器拒绝已有或重定向的逻辑槽，不在那里创建第二份目录。
   传给 MockExecutor.start 的实际路径与预检结果和本地 Result.workspace 完全相同。
   未修改原 Host 的路径生成逻辑。请勿用其原始状态路径访问 checkout 或另行续跑。
4. 调用计数器前，在预检根目录独占创建 `<run_id>.intent`，保存同一指纹并刷盘。
   Host 任务和模拟回执由现有写事务一起提交。重投时只有指纹、当前任务和运行回执
   均匹配才返回 duplicate，不推进计数器。duplicate 仅表示已有记录，不授予新执行权。

## 失败边界

- 子进程测试分别在计数器调用后但事务提交前、提交后但正常关闭前硬退出。
  前者留下意图且 SQLite 回滚，重启返回 reconciliation_required。后者重启识别
  duplicate，steps_done 为 0。两种状态都不再次调用启动。缺失或损坏证据应保留现场，
  交 Leader 核对；不要删除标记后重试。
- Host 与 Git 文件系统没有跨资源事务。模拟授权变化由 Host 写锁串行化，Git 复核只代表
  检查时点。仅适用于同一台机器、独占管理且没有外部并发写入的合成工作区。无法保证
  外部工具在最后检查后不改文件、断电后恢复、手工清除状态或跨设备去重。
- 本轮只覆盖准备和启动，不推进既有任务、恢复真实执行、发布交付或回收租约。
  返回 blocked 时只表明本次未确认安全领取，不代表先前任务已终止。
