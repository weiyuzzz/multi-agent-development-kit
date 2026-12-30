# 同机自动交付与返工

适用范围为受信任的私有 GitHub 管理仓、单个私有 Python 业务仓，以及同一台机器上已登录的多个 Codex 配置。各自使用独立 CODEX_HOME，通过 Codex App Server 执行原生 Goal。没有操作桌面窗口。使用同一 GitHub 用户的各设备仍需分别登记。只在允许本地运行项目代码的专用账户或隔离环境中启用。测试和 smoke 会运行真实代码，临时目录和环境变量过滤无法提供系统级隔离。

## 新派单前的 Worker 额度核对

每轮有新任务可选时，Worker 在同一 App Server 连接里先后两次只读核对 ChatGPT 登录，在中间读取额度。用户、邮箱、工作区名、工作区路由账号和套餐必须前后一致。有对应字段时，额度的账号 ID 与工作区路由账号比对，套餐与当前登录比对。比较仅在内存完成，不写身份原文。前后相同只能证明本次读数未发现归属变化。仍需管理员独立确认各 CODEX_HOME 与登记账号的对应关系，换登录后先暂停并重新核实。

- 优先取非空额度映射中的 codex 项。该项缺失或为空时不借用其他池。没有多池信息时，兼容未标明池或标明 codex 的旧单池响应。只返回周窗也可用，不补造五小时窗口。单窗可以没有周期长度，双窗必须有两个不同的有效周期。单百分比摘要采用最小余量，最早重置即失效，0% 不丢弃。不把点数或支出上限折算成额度。
- 平台明确不允许普通使用、主池达到限制或支出上限时，本轮停止。没有相应字段不代表平台已解除限制。这里的可见读数不能证明恢复、解除暂停或授予执行权。
- 身份不明、响应矛盾、窗口非法或平台明确限制时不更新这台 Worker 的额度文件和心跳，Leader 在发布前停止本轮。目录里可能仍有上次文件，不得据此绕过失败的探测。该检查不释放现有租约，不替代在途任务的恢复与独立停工确认。

## 准备

使用 pytest 的任务需要在每个 Worker 的 MADK 解释器中安装 dev 依赖。自动模式在新 Goal 开始前和交付前执行[宿主检查](SUPERVISED-WORKER.md#检查交付测试环境)。缺包时保留原认领与已有回执，修复环境后由原流程重新核验。不会自动安装或释放租约。

1. 沿用 [GSD 提案与登记](GOAL-LIFECYCLE.zh-CN.md) 的流程，确认每个任务的验收标准、精确路径、依赖、Worker、预算、smoke 和测试。仅使用可由本地程序验证的 product 条件。确认身份已启用，项目未暂停，审核完成后设置 lifecycle.mode 为 auto_delivery。不要同时启用其他派单器或同设备监听器。
2. 单独建立权限受限的本地目录。把经核对的 STATE.md、REQUIREMENTS.md、ROADMAP.md 放到 plan/，把审核过的管理仓 .madk/project.json 和 .madk/agents.json 副本放到该目录。不要把本机清单、设备资料、Goal 回执或运行目录提交到仓库。确认本地 gh、Git 和 Python 环境可用。
3. 在目录中编写独立验收程序 accept.py。它必须来自受信任的项目所有者，不能让 Worker 修改。程序以已核验的交付副本为当前目录，使用 Python -I -B 启动，唯一参数是输入 JSON 文件路径。输入包含 review（issue_ref、pr、checkpoint、ci 等）、inspect（Leader Goal 提议复核的条件 ID）、checks（本次 head 的检查 ID、状态、结论），返工还包含 prior（上次反馈）。核对所有标准。通过时向标准输出打印 {"passed":true,"feedback":""}。发现业务缺陷时返回 {"passed":false,"feedback":"可复验的修复要求"}。两种结果均应正常退出。不要打印凭据、外部原文或日志。程序异常、输出错误及证据不全会保留租约。
4. 在该目录用同一 Python 环境生成[本机清单](../schemas/automation.schema.json)。下面的程序从命令行读取已核对的管理仓名与各实例路径，顺序为 Leader、worker-a、worker-b。设备名按实际登记调整。

```python
import hashlib
import json
import sys
from pathlib import Path
from madk_core.automation import contract

project, leader_home, a_home, b_home = sys.argv[1:]
cfg, agents = [json.loads(Path(f"{name}.json").read_text(encoding="utf-8"))
               for name in ("project", "agents")]
leader = cfg["leader"]["agent_id"]
spec = {
    "version": 1, "project": project, "business": cfg["repositories"][0]["full_name"],
    "leader": leader, "baseline": cfg["policies"]["lifecycle"]["baseline"],
    "homes": {leader: leader_home, "worker-a": a_home, "worker-b": b_home},
    "contract": contract(cfg, agents),
    "review_sha256": hashlib.sha256(Path("accept.py").read_bytes()).hexdigest()
}
with Path("auto.json").open("x", encoding="utf-8") as out:
    json.dump(spec, out)
```

该指纹固定配置和登记表，排除验收批次、反馈、成果状态和拆分说明。它用于变化检测。谁能修改本机受信目录，谁就能改变授权。项目权限仍通过 GitHub 和设备凭据现场检查。

## 运行和恢复

每次最终确认前，Leader 从真实目标分支与本次 head 独立重建合并树，在临时目录重新运行任务指定的 Python 测试。仅允许普通文件。测试失败、输入被修改或树与预览不一致时保留租约。连续合并时逐笔重新计算，避免复用第一笔合并前的主线。交付回执固定 Worker 的执行基线，合并审计另存实际目标、文件树与联合测试结果。参见[合并门禁](LEADER-AUTO-REVIEW.md)。

自动交付中，Leader 在最终确认前后各做一次独立核验。每轮开始时读取管理仓最新提交，以该版本核对配置、登记、所有权事件、任务包和交付报告。每轮结束时再次检查管理仓 HEAD。文件内容可按不可变 Git 对象复用，用户身份、Issue 和评论、PR、分支与 CI 状态仍实时读取。联合测试使用的任务包必须与两轮核验一致。若核验期间管理仓前移或任务包发生变化，本次确认停止。先核对远端状态，再重新发起确认。审计、合并和释放仍分别写入并回读。

在已设置 Leader 的 CODEX_HOME 的终端运行 `madk automate --manifest auto.json`。程序按可用额度与心跳派单，每次等待一个 Worker 退出。并发上限计入等待合并的租约。验收未通过时记录真实反馈，再以新的派单 ID 和分支返工。旧 PR 保留为证据。Worker 测试清单是自检，独立验收和正式记分由 Leader 完成。GSD 在本机 plan/ 目录回写。

默认在待合并状态退出。需要当场合并时运行 `madk automate --manifest auto.json --confirm-merge`。该参数仅开启交互，在每笔 PR 前重新读取证据，显示完整 SHA 和停工会话，由人输入终端要求的原文。批准只对显示的 PR 版本有效。程序不代填，拒绝或版本变化时不合并。合并回读、租约释放和精确版本 CI 均通过后才登记接受。若任务有依赖，后续任务在前一项验收后才能开始。

- 暂停项目时设置 dispatch.paused。停止调度不会撤销已发出的网络操作。恢复前需明确解除暂停。额度恢复不会解除暂停。
- Worker 子进程异常退出时，Leader 重新读取项目与租约，每轮同一任务最多尝试三次。已有 goal.json 时只重连原线程，execution.json 对应已核对的执行结果，tested.json 固定测试及本地提交，delivery.json 固定发布意图。恢复时逐项核实，已交付则转入验收。生产环境应由系统进程管理器守护 Leader。若整个宿主已关闭，使用原目录重新启动同一命令。
- 测试失败、线程出现有内容的中断、未完成的本地提交、远端分支变化或合并状态不明时保留现场。不要删除回执来强制重跑。未判明的写入先对账，不推断合并授权。无可用 Worker 时退出码为 3。
- GitHub 优化只缓存固定 SHA 的完整 Git 树及普通文件 blob。树被截断时回退到 Contents API。权限、HEAD、PR、CI 和非固定引用每次重新读取。控制台输出每个进程的 API 请求计数和累计耗时，未计入 Git 传输或模型时间。

## 接手已发布的交接单

先按 [交接流程](v3-desktop/D09.zh-CN.md) 核实停工、独立释放、目标 Worker 和接手派单。停工前不能签发许可。发布完成后先停止旧的本机调度进程，由负责人复核原报告、范围、完整检查点和目标分支。普通认领仍返回 manual_review。仅对使用 auto_delivery 的当前项目，在私有 auto.json 增加本次接手许可。

以下变量取自已核对的交接报告 report、新任务包 packet 和当时业务仓默认分支的完整提交 base_sha。这里的 assignment_id 使用新任务包的编号。把生成的 takeovers 保存在原清单里，保留已有项目、身份和验收程序指纹。不得将清单、会话或完整报告提交到代码仓。

```python
from madk_core.lifecycle import digest

key = packet["assignment_id"]
spec.setdefault("takeovers", {})[key] = {
    "assignment_id": key,
    "worker": packet["preferred_worker_agent_id"],
    "handoff_id": report["handoff_id"],
    "checkpoint": report["checkpoint_commit"],
    "base_sha": base_sha,
    "report_sha256": digest(report),
}
```

重新启动同一条 automate 命令。原会话的释放记录必须早于接手派单。接手 Worker 使用全新会话和未勾选的验收项。交接分支必须仍在核准的检查点，包含默认分支基线，并且从基线起只有范围内的新增和修改。接手 Goal 会收到报告中的剩余工作、阻塞和下一步。正常交付还需要接手方产生范围内的新改动。

已测试但推送响应不明时，从同一目录重启，保留所有回执。不要通过替换基线或改写报告消除冲突。目标分支前移、交接报告改变或接手分支出现未知提交时，停止并核对实际进度。单次接手许可不会自动批准下次换人、清除现有租约或合并 PR。
