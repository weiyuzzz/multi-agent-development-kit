# Worker 领取前检查与本地工作区（MADK-52-R3）

试点将现有 Assignment Packet 校验、Worker Host 公开状态和模拟分配源连起来。在确认接单条件后，从明确指定的临时本地 Git 仓库准备一个独立 checkout。输出只记录准备或复核结果，正式领取、租约和任务执行仍由各自的权威流程管理。

## 复现

在 macOS、Linux 或 Windows 上，从仓库根目录使用 Python 3.11+ 和本地 Git 运行以下命令。

~~~text
python -m pip install -e .
python docs/intake-preflight/demo.py
~~~

演示在临时目录创建合成 Git 仓库和 Worker Host 状态。Host 用公开的源适配器观察心跳与分配，演示期间关闭派发。脚本打开独立的领取前检查进程，依次验证以下行为。

1. 按固定提交准备 checkout。相同通知返回 `duplicate`，不会复制第二份。
2. 模拟源断开时返回 `source_unavailable`，既有目录保留。
3. 在 Git 克隆后、准备回执提交前硬退出子进程。重开 Host 后重新投递只返回 `reconciliation_required`，显式复核通过后恢复原 checkout。
4. 已修改的 checkout 和未绑定的目录都被拒绝。原文件保留，Host 当前任务始终为空。

## 接口与判定

已有本地模拟 Host、合成 Packet 与可信本地 Git 绑定时，可以使用以下入口。示例中的 `TIP_SHA` 由合成授权提供，应替换为完整提交 SHA。

~~~text
python -m madk_core.intake_preflight prepare --host-state-dir ./host-state --state-dir ./intake-state --project demo-project --worker demo-worker --packet ./packet.json --repository demo/project --source ./source --expected-commit TIP_SHA
~~~

复核时用 `reconcile` 替换 `prepare`，其余参数保持一致。Python 接口对应 `IntakePreflight.prepare(packet, binding)` 和 `reconcile(packet, binding)`。两条命令均返回 [结果 Schema](../../schemas/intake-preflight/result.schema.json) 定义的 JSON。

| outcome | 含义 |
| --- | --- |
| `prepared` | 模拟分配及 Git 复核通过，新的独立 checkout 已准备。 |
| `duplicate` | 该交付已经有准备记录，未再创建目录。返回原 `run_id`。 |
| `reconciled` | 原准备记录与现有目录、文件及当前模拟授权一致。 |
| `blocked` | 当前无法准备或复核。用 `reason` 区分身份错误、断线、分支漂移、目录冲突等情况。 |

Packet 必须属于当前项目、指向配置的仓库并指定当前 Worker。只接受 Active Packet，且合成 Offer 必须仍为该 Worker 的有效 Active 授权。Host 需要在线、接单开启、无当前占用，并处于可接单的空闲状态。以前处理过的任务、同一任务的预留槽、未知心跳和不可用源都会阻止新准备。任何一个分配 ID 的 Packet、来源路径或固定提交发生变化都会被识别为冲突。

`--repository` 是操作者提供的合成仓库映射。它与 Packet 中的仓库名核对，`--source` 必须是进行离线校验的本地 Git 仓库根目录。准备前和返回结果前都重新核对分支头与授权。Git 只启用本地文件传输，禁用 hooks、模板和子模块递归。 在 Windows 上，预检通过 Git 命令行选项启用长路径支持，配置仅对该调用生效。 对象先复制到同一状态目录内的较浅临时目录，再将 Git 元数据移入工作区并检出。复核对照原始来源、分支、SHA 与工作树状态，检查未跟踪文件和被忽略的文件。已有 checkout 中检测到可能引入外部过滤器的 Git 配置时直接阻止复核。

`run_id` 沿用 Host 的项目及分配标识哈希。独立状态目录保存版本 1 的 SQLite 准备记录，工作区的专属标记用于证明目录来自该记录。显式复核可恢复已经克隆且证据齐备的 checkout。标记不存在、克隆不完整或目录已变化时，需要操作者核对。本试点会保留现场，供后续检查。工作区路径只用于本地诊断，避免写入公开报告。

本轮使用已知本地合成仓库，工作区目录由本地操作者管理。这个独立适配器保留现有 Worker Host 入口，正式派发接线、真实授权与依赖的权威验证由后续评审决定。

## 受监督的真实派单准备

先以诊断模式运行，以下命令只核对公开派单。默认离线，显式 --live 才匿名读取。

```sh
python -m madk_core.intake_preflight.assigned --account JohnBrown-31243 --worker-id mac --worker mac --issue 52 --comment-id 7675615830 --baseline c83432747efd8a1f50893fddb905245dd16993ce --branch feature/52-prepare-assigned-workspace --source ./trusted-source --destination ./fresh --cache-dir ./notice-cache --live
```

此条实际公开评论的原阶段为预留，Mac 实读输出“仅诊断 · 仍为预留”。
对新的首项，在上述参数中选定其实际编号、身份、分支与完整基线。--worker 是正式项目
Agent ID，--worker-id 为共享账号的公开选择器。额外提供以下已有证据。

- --mapping 指向操作者确认的 candidate_check 映射。共享账号使用 2.0。
- --project 指向已获准读取的 Project MADK 本地 Git 检出，--revision 指定其完整 HEAD。
- --source 指向可信工具库根目录，其 origin 须匹配固定工具库，main 必须位于指定提交。
- --destination 指向已有父目录下尚不存在的新目录。缓存使用独立、持续复用的路径。

仅在操作者已实时确认权限、执行位、会话和无冲突后，增加 --confirm-verified 确认本次本地准备。
公开通知按 worker_brief 的时效与回执规则复查。只处理唯一明确的首项、无依赖的 Active
Packet 和全新的 feature 分支。基线、分支必须匹配固定格式的派单字段。Git 参数由本地
输入提供。复用 check_source、clone、verify_checkout，创建目标下的 repo，origin 指向
可信本地源。准备前后复核证据，执行期间可能多次读取公开评论。

退出 0 表示本地 checkout 准备完成，1 表示阻止或需复核，130 表示中断。缓存中的
prepared- 标记按项目和分配 ID 防止同缓存重复准备。中断、复查失败和未交付文件均保留
现场，须由操作者检查原目录与标记。不同机器或不同缓存间仍需人工核对。
此命令不注册会话、推送或发放租约。madk start 负责正式设备认证、权威项目核验、
远端分支和会话登记，仍须遵循其原有工作流程。

## 单命令引导准备

在可信终端中使用独立持久缓存。将下列本地变量替换为操作者已经核实的证据。
评论 ID 由前台扫描确定。省略 --live 只做诊断。

```sh
python -m madk_core.intake_preflight.guided --live --account JohnBrown-31243 --worker-id mac --issue 52 --cache-dir ./guided-cache --worker "$AGENT_ID" --mapping ./mapping.json --project ./project --revision "$PROJECT_SHA" --source ./trusted-source --branch "$ASSIGNED_BRANCH" --baseline "$BASE_SHA" --destination ./fresh
```

唯一新首项须通过前台发现、正式映射、固定项目分配及本地 main 核验。
来源、分支及基线均由操作者提供并核对，不从评论生成 Git 参数。核对终端显示的
来源、版本和目录，确认授权及执行位后按提示输入包含任务和评论编号的确认短语。
每次独立确认，重新扫描排除改派、撤回及新增冲突，再按 assigned 原有条件准备。
成功输出目标下的 repo。命令不注册会话或发放执行权。

仅观察可运行以下命令。观察也会推进专用缓存游标，已提示、拒绝或中断的版本
不会自动重试，请保留现场，通过清单和 assigned 指定评论复核。

```sh
python -m madk_core.intake_preflight.guided --cache-dir ./observe-cache --account JohnBrown-31243 --worker-id mac --issue 52 --live
```

Mac 实读发现 R22 已有回执，R23 仍预留，未创建目录。正常创建仅使用临时合成 Git 库演练。
