# 受监督的 Worker 和 Leader 监听（实验性）

[登录后常驻、状态检查及卸载](RESIDENT.md)

适用于已登记设备、可信的小型 Python 仓库和逐单确认的全新派单。需要 Git、已登录的 gh、Python 3.11+ 及 MADK 安装选项 `.[device,dev]`。执行端另需已登录的 Codex CLI，支持 exec、JSON 事件、禁用 hooks 和 workspace-write。沿用[现有设备配置与认领目录](WORKER-HOST-PILOT.md)，不要同时运行旧轮询器。下列示例的 OWNER/PROJECT 是管理仓库，设备名和目录请换成本机值。目录仅允许当前用户访问，放在仓库和同步盘以外。

## 开工与交付检查

管理仓按目标仓设置 [smoke_command](WORKER-QUICKSTART.md#start-on-device-a)。轮询、认领和预览不运行命令。核对预览参数和默认分支代码后才批准 RUN。默认分支临时副本只隔离文件，脚本仍有当前用户权限。冒烟失败或超过 120 秒，向 Leader 报告基线并修复，沿用认领重新执行 execute，禁止跳过冒烟。

执行后根据 checklist_path 核对每项证据，只改 passes。若已进入 DELIVER 提示且仍有未勾选项，先用 Ctrl+C 退出，核验并保存后单独运行 deliver 重新预览和确认。测试失败、清单不完整或确认后清单变化都会阻止交付。Leader 按[四项检查](CORE-PROTOCOL.md#start-and-release-checks)复核后再明确确认释放。

### 检查交付测试环境

派单要求 `pytest -q` 或 `python -m pytest -q` 时，Worker 用运行 MADK 的 Python 检查能否找到 pytest。确认新执行后先检查，再启动工作区和模型。确认交付后再查一次。配对与自动模式沿用同一检查。检查不导入业务代码，不使用工作目录或 PYTHONPATH 里的同名文件，也不安装依赖。它只确认模块存在，交付仍须实际运行测试。

交付时以工作区为 pytest 根目录，限制 conftest 的向上查找，并用 `-c` 明确选择配置。只在项目根目录依次查找 `pytest.toml`、`.pytest.toml`、`pytest.ini`、`.pytest.ini`、含 pytest 配置的 `pyproject.toml`、`tox.ini` 和 `setup.cfg`。pytest 8 跳过仅新版支持的两个独立 TOML 文件和原生 `[tool.pytest]` 配置，仍识别 `[tool.pytest.ini_options]`。没有项目配置时使用系统空设备，Windows 为 `nul`，其他系统为 `/dev/null`。不继承上层目录的筛选条件或夹具。依赖外部配置的项目需将必要设置纳入项目或走手动验收。交付报告记录实际参数和通过数，原命令的历史报告仍可核对。可信项目自身的筛选条件和插件仍然有效。

收到 `Missing pytest` 时，在运行 Worker 的虚拟环境中，从 MADK 仓库根目录运行 `python -m pip install ".[device,dev]"`，再用 `python -m pytest --version` 核对。若提示 `Cannot check pytest`，先检查该解释器能否启动并在 10 秒内响应。沿用原认领重试受阻阶段。已有执行回执时只重试交付，不重发任务或重新运行开发。每次重试仍须通过原有授权检查。

只读预览、仅用 unittest 的派单、既有 Goal 重连和补回执行回执都不启动此检查。重连后需要交付时仍检查。

## Windows Worker（PowerShell）

```powershell
$workerArgs = @('--project-repository','OWNER/PROJECT','--device','WORKER','--state-dir',"$env:LOCALAPPDATA\MADK\worker")
madk worker run @workerArgs --dry-run --rounds 1
madk worker run @workerArgs --interactive --interval 120
```

默认只预览。轮询次数 0 表示前台持续等待，或指定 1 到 30 轮，每次间隔 60 到 3600 秒。只对发布期间的版本变化、派单文件或评论暂缺进行有限重试，连续三次或轮次用尽就退出。默认遇到非 idle 状态结束轮询。使用 --interactive --tasks 2 可以连续处理两单。没有安装后台服务。

- `--claim` 只写本机认领记录。只有 `--interactive` 收到全新的 awaiting_confirmation 回执才继续提示。已有记录返回 already_claimed，不能借此重复启动。
- 操作员先核对项目、目标、分支和文件，再于真实终端手动输入随机 RUN 确认串。每次确认限时 300 秒，超时输入无效。注册 Session 后校验派单分支与默认分支同起点。独立 Codex 在不含 .git 的 work 副本执行一轮。日志留在本机，成功后写入[执行回执](worker-execution.schema.json)。
- 对照同级 repo 审查 work 内的全部修改，确认可以在本机执行其测试、提交并公开到目标仓库后，再输入 DELIVER 确认串。可按 Ctrl+C 留待稍后审核。测试和 Codex 各自默认超时 900 秒，使用 `--timeout` 调整。通过后只提交核准文件，复核提交内容，调用原生 submit 推送、开 PR 并登记交付。确认 delivery_persisted 为 true 且 lease_released 为 false。
- 如果分步处理，使用下列命令。去掉 --confirm 即可预览。ID 必须来自本机认领回执。

```powershell
madk worker execute @workerArgs --assignment-id ID --confirm
madk worker deliver @workerArgs --assignment-id ID --confirm
```

## Mac Leader

```sh
madk leader watch --project-repository OWNER/PROJECT --device LEADER --state-dir "$HOME/.madk/leader" --interval 120
madk leader review --project-repository OWNER/PROJECT --device LEADER --state-dir "$HOME/.madk/leader"
```

watch 在前台输出带 UTC 时间的 JSON 通知。首次包含历史交付和交接，重启沿用 notifications 游标。超过 50 条的批次停止，需人工核对历史。review 单独使用 reviews 游标生成评审摘要。请检查截断标记，逐项独立核实报告、PR HEAD、测试及停工情况。两个命令均不释放执行权或合并 PR。

## 支持范围和恢复

- 只接受单一活跃任务，无前序交接及依赖。scope 使用精确相对文件名，支持新增或修改。路径分段限 ASCII 字母、数字、下划线开头，可含短横线和点。拒绝链接、模型配置目录、删除和范围外文件。整个副本逐文件校验，包括测试产生的文件。
- 支持 `python -m unittest`、`python -m unittest -v`、`python -B -m unittest -v`、`pytest -q` 和 `python -m pytest -q`。允许附加 `git diff --check origin/<默认分支>...HEAD`。宿主以固定参数运行测试，禁写字节码和 pytest 缓存，要求有通过用例，unittest 需无跳过。始终针对实际起点检查 Git 差异。其他项目使用手动流程。
- 只使用可信设备、工具配置、仓库与依赖。Codex 禁用 hooks，Windows 使用只读沙箱和宿主写入，其他平台沿用 workspace-write。测试由宿主执行，有当前用户权限，环境变量过滤不能隔离本机文件或网络。不要批准未知测试。不要上传 ~/.madk/runs 下的原始日志、凭据或 SQLite。
- 中断、校验失败或远端响应丢失时保留状态并停工。核对 Session、context.json、execution.json、Git HEAD、远程分支、PR 和管理仓库交付记录。未运行交付时可从已审核的执行回执继续。已有测试日志、提交或部分发布时，人工与 Leader 对账后走原生恢复流程。不要删除认领、重复启动模型、强推或直接重发。运行期间不得有其他进程修改工作目录。

## 已认领，但尚未看到 RUN

当终端已显示 awaiting_confirmation，随后在 RUN 提示之前因 GitHub 读取错误退出，保留同一设备、管理仓库和本机状态目录。先核对活动账号、任务分支和派单摘要，确认没有注册 Session、没有本地运行目录、没有其他执行进程。若发现任何执行痕迹，停止并与 Leader 对账。

使用原认领中的 ID，先运行 `madk worker execute @workerArgs --assignment-id ID`。预览成功后核对文件范围、分支、设备和 packet_sha256。只有与原派单完全一致，才可在交互终端追加 --confirm。开发完成并审核后另行执行 worker deliver。再次运行 worker run 只会得到 already_claimed。

执行和交付的初始只读预检各自检查派单及加锁后的绑定。每次检查遇到 GET 无 HTTP 响应、408、500、502、503 或 504 时，最多重试该读取两次。401、403、429 等直接停止。检查 gh 登录状态、仓库权限及 API 配额后再决定下一步。诊断只输出操作类别和状态，不输出实际路径、响应正文或凭据。确认后的只读请求也可重试。注册、模型调用和发布不会自动重放。

## 模型完成后缺失 execution.json

仅适用于原进程已停止、模型事件完整、尚未开始测试或发布的可信本机工作区。先独立核对原始文件和事前保存的 SHA-256。若没有独立摘要、执行结果不明或已有交付痕迹，保留现场交由 Leader 核查。不要手写回执、清空认领或重新运行模型。

在原 Worker、原状态目录下使用相同的管理仓库和派单 ID。以下示例沿用上文 PowerShell 变量。每个变更文件分别提供一次 --expect，摘要来自独立审计记录。

```powershell
madk worker recover @workerArgs --assignment-id ID
madk worker recover @workerArgs --assignment-id ID --expect src/file.py $savedHash --confirm
madk worker deliver @workerArgs --assignment-id ID
```

先核对预览中的 Session、派单摘要、起点、文件和摘要，再由本人输入 RECOVER 确认串。工具核对远端 Session 归属、派单、分支、工作区、模型事件顺序和 PR 历史，拒绝额外文件、重复恢复及变更漂移。只新建本机 execution.json，不改权限、不运行模型和测试、不发布。版本 1.1 标记 recovery 为 operator_verified 并绑定本地事件文件摘要。原日志不能独立证明退出码，也不能替代操作员对文件来源的核查。

交付预览会复核恢复标记、事件摘要和文件。审核通过后单独使用 worker deliver --confirm，按终端提示输入 DELIVER。版本 1.0 的正常执行回执仍可使用。原始模型日志和本机权限审计材料留在本机。


## Windows 文件权限与连续任务

使用支持 `--output-schema`、`--json`、`--disable hooks` 和只读沙箱的 Codex CLI。Windows 上，模型只读取隔离副本并返回结构化的完整文本文件。宿主在核对工作副本未变、路径和文件范围后以普通用户写入，再逐一回读，成功时输出 `host_files_verified`。不需要以管理员身份运行，也不改变原有 ACL、文件所有者或链接限制。仅支持非空 UTF-8 文本，单文件上限 512 KiB，最终消息上限 200 万字符。响应无效时停工，不回退到可写沙箱。

```powershell
madk worker run @workerArgs --interactive --tasks 2 --interval 60
```

--tasks 默认为 1，最多 10。每一单分别需要 RUN 和 DELIVER。首单交付完成后，看到 `waiting_for_next_assignment` 表示本次开发已结束，前台进程继续轮询。此时核实模型及测试子进程均退出，向 Leader 报告交付和停工，保持终端打开。Leader 仍须按流程核验并释放。没有释放不能覆盖原认领。下一单使用独立 Session 和工作目录。--rounds 约束整个进程的轮询总数，未完成指定多单就停止时返回非零状态。人工拒绝、已认领、暂停、执行或发布异常均不会跳过当前任务继续下一单。

监督命令遇到临时 GitHub GET 故障会在 1 秒和 2 秒后分别重读。设备启动、空闲监听和认领轮询耗尽读取重试后，如还有轮次则等到下一轮，离线期间不会推进通知游标。Git ls-remote 仅对超时及可识别的网络中断重试两次。不会自动重试 clone、push、提交或 GitHub 写请求。执行与发布过程中长期断网仍需停工对账。

验收时先用 `python -m pytest -q tests/test_worker_stability.py` 做受控故障注入。实机核对同一进程的两次独立交付、每单的文件所有者、可读性、链接数、测试和远端记录。模拟故障不代表已完成物理断网、重启或长期运行验收。
