# 从 GSD 到受监督交付

[#279](https://github.com/weiyuzzz/multi-agent-development-kit/issues/279) 属于 #51 扩展。适用于已登记设备、私有项目管理仓及受信任的小型 Python 业务仓。使用已安装的 MADK 开发版。仅本节第一步可以完全离线操作。

## 1. 先生成一份不带执行权限的提案

在独立的 Leader 规划目录维护 GSD 的 STATE.md、ROADMAP.md 和 REQUIREMENTS.md。用 gsd-plan-phase 整理阶段，保持里程碑、阶段号、需求 ID 和标题稳定。不要再启动另一个自动派单器。参考 [项目模板](../examples/leader/project.json) 和 [绑定示例](../examples/leader/lifecycle.json)。

```sh
madk leader prepare --project examples/leader/project.json --bindings examples/leader/lifecycle.json --planning examples/leader/planning --output proposal.json
madk validate-project proposal.json
madk leader gsd --project proposal.json --planning examples/leader/planning
```

固定示例使用 `examples/leader/planning`。实际项目可指定经核对的 GSD 目录，默认仍是 `.planning`。禁止把固定示例当作真实计划。

每个绑定任务可以指定已登记的 `delivery_repository` 和正整数 `context_budget`（token 数）。未指定交付仓时沿用 Issue 所在仓。Issue 和评论仍在原仓，分支、必读文件、冒烟、检查点和 PR 使用交付仓。首次派单、同 ID 修复与返工沿用相同目标，返工不得跨仓。配置中交付仓保存在 `outcome_control.tasks`，预算保存在 `lifecycle.tasks`。上下文预算不代表实际用量。

`prepare` 保留模板中明确配置的 `allow_reserved_during_review`。严格串行项目设为 `false`，禁止评审期续接预留。旧模板未设置时沿用核心协议的默认规则。评审期一律禁止新派和新预留。

示例只演示文件转换。使用未投入运行的暂停模板。命令不会覆盖已有输出，也不会导入 GSD 勾选、清零历史或自行选择账号。Leader 把同一可演示成果的实现、测试和说明放进同一业务 Issue，在 [bindings](../schemas/lifecycle-plan.schema.json) 指明每个成果的精确相对文件、受支持测试、必读文件、候选 Worker、前置 Issue、共享资源、优先级和预算。criteria 的键按原验收顺序排列，值为 product、release 或 device。每项需求恰好映射到一个阶段和一个成果。新提案默认 paused 和 manual。

项目所有者审核范围、预算、身份和运行方式后，通过原有受保护流程配置私有管理仓。支持 JSON 和 YAML 项目配置，优先使用 .madk/project.json。先备份原配置，检查更高优先级的 project.yml 或 project.yaml，避免存在多个权威文件。YAML 仅替换变更字段，回写前核实解析结果，遇到歧义键、待改值内的注释或别名冲突时先人工核对。对已有项目保留历史批次、计数、原事件和审批记录，只添加同基线 lifecycle。业务仓必须配置 [smoke_command](WORKER-QUICKSTART.md) 和实际默认分支。

| policies.lifecycle.mode | 行为 |
| --- | --- |
| manual | 只给派单建议。使用 --apply 可以依据正式证据重建本地规划摘要。 |
| supervised | 预览后由 Leader 用本次完整 approval 指纹确认单笔发布。 |
| auto_dispatch | 仅在明确预授权的项目和任务中，Leader 可以连续发布。 |
| auto_delivery | 配合[本机授权清单](AUTO-DELIVERY.zh-CN.md)运行自动执行、测试、交付和返工，最终合并逐个确认完整 SHA。 |

仅 lifecycle.tasks 列出的同基线任务参与。用户暂停始终阻止新增派单。模式与 dispatch.paused 分别管理。正式项目管理员需独立核实账号可用性、人员授权、实际设备、外部额度来源、测试环境及仓库保护。下文的受监督命令仍保留原有确认。仅显式启动 automate 才会自动执行与交付。

## 2. Leader 预览和循环

以下为 PowerShell 示例。替换项目、设备和目录。规划目录须由当前 Leader 独占，状态目录放在仓库及云同步目录外。不要把设备注册表、原始模型输出或管理配置放入业务仓。

```powershell
$leader = @('--project-repository','OWNER/PROJECT','--device','leader-a','--baseline','b1','--state-dir','D:/private/leader','--planning','D:/private/plan/.planning')
$sources = @('--heartbeat-dir','D:/private/heartbeats','--quota-snapshot','D:/private/quota')
madk leader cycle @leader @sources
```

默认单次预览，未指定 --apply 不发布、不更新 GSD、不调用模型。先核对返回的 packet、worker、issue、approval、基线和指派范围。缺当前心跳、额度或可用账号时不使用离线假设。输入目录格式与 github leader-status 相同。Leader 在固定管理仓提交读取全部占用，不用工作台的截断列表。只会在 GSD 覆盖完整、权限及依赖有效、计划未暂停、无串行评审、未超预算且分支可复核时发布。

```powershell
# supervised 模式，单次授权
madk leader cycle @leader @sources --apply --approve-assignment APPROVAL
# auto_dispatch 模式，显式启用每笔派单和待审交付的只读 Codex Goal
madk leader cycle @leader @sources --apply --codex-goal --rounds 0 --interval 120
```

每轮最多一笔。--rounds 0 前台持续轮询，1 至 30 为有限轮次。每轮回放最新事件，重新匹配，轮次间释放本地锁，允许在同一设备上执行 decide。出现未评审交付先输出 awaiting_review。交接后返回 `awaiting_stop_confirmation`，原任务和账号仍占用。当前 Leader 独立核实停工并[手工确认释放](GITHUB-ADAPTER.md#explicit-handoff-release)后，独立任务可继续匹配。没有其他可派任务时返回 `awaiting_transfer`，原任务等人工授权接班。释放不计入验收，不自动创建接班或返工派单。PR 交付在释放后仍需独立裁决。网络读重试耗尽后下一轮重读，写入结果不明时先核对，再用原参数重跑。Ctrl+C 退出不会释放执行权。暂停项目使用正式配置，停止命令本身不会修改配置。

--apply 可以在业务仓从默认分支新建 madk/asg_… 分支，并通过已有适配器写管理仓事件、不可变派单及业务 Issue 评论。仅使用受信任且允许公开派单内容的仓库。确定性 ID 取项目、基线、Issue 和前次尝试。若分支已存在，必须仍与默认分支同起点。首次派单和返工都会在创建分支、追加事件、写入派单包及发布评论前重新核对本机 GSD 映射、所选 Worker 的心跳和额度，派单包发生冲突后每次写入前也会复核。失去资格时停止后续写入。恢复后先核对远端已有记录，再按原计划和授权重试。最后一次读取后状态仍可能变化，已发出的请求需要回读。分支、事件、包、评论之间没有跨服务事务。发布失败可能留下空分支或部分记录。使用相同 ID 修复，遇到分支变化、重复评论或权限改变时先对账，不能强推或重新编号绕开。

## 3. Worker 执行

```powershell
$worker = @('--project-repository','OWNER/PROJECT','--device','worker-a','--state-dir','D:/private/worker')
madk worker run @worker --dry-run --rounds 1
madk worker run @worker --claim --rounds 1
madk worker execute @worker --assignment-id ASSIGNMENT --codex-goal --confirm
# 检查工作副本和验收证据，仅按实际结果修改 acceptance.json 的 passes
madk worker deliver @worker --assignment-id ASSIGNMENT --confirm
```

也可用 worker run --interactive --codex-goal。保留 RUN 和 DELIVER 两次确认。仅当 outcome_control 的依赖图通过完整核验且 lifecycle 允许时自动认领依赖任务。历史自由文本依赖、交接仍需人工检查。未传 --codex-goal 继续原有单轮执行。

同一进程内，`leader cycle`、`leader transfer` 和 `leader decide` 复用管理仓固定提交的目录树和已核对内容的文件。树被截断时回退到逐文件读取。每次复核仍重新获取当前版本，账号、Issue、评论和分支状态不使用该缓存。进程退出后缓存消失。交接确认期限保持不变。

显式指定 --codex-goal 会使用本机已登录的 [Codex App Server](https://developers.openai.com/codex/app-server/) 和模型额度。Leader 宿主以持久化基线持续推进，每个有实质变化的派单或评审快照各绑定一个只读 Goal，不让空闲轮询反复请求模型。前者只可否决候选，后者只返回需要复核的验收 ID。Worker 在受监督的私有副本中使用独立 Goal。输入包含任务数据、验收 ID 和必要的返工意见。不要提供任何秘密。目标上限 4000 个字符，过长时缩小范围后重新审核。无脚本会替代人工确认。禁止把 Goal 状态视为停工、验收或释放证据。

Worker 的模型只能提出完整文本文件，宿主校验范围、路径和大小后落盘。测试仍在 DELIVER 确认后运行。主机上只执行可信测试。私有 [目标回执](../schemas/goal-receipt.schema.json) 记录线程绑定、轮次、用量和响应摘要。[执行回执 1.2](worker-execution.schema.json) 绑定目标证据摘要，保留旧 1.0、1.1 读取。遇中断，先检查原线程和现场。在已保存绑定、尚无执行回执且工作副本未变化时使用以下命令。

```powershell
madk worker execute @worker --assignment-id ASSIGNMENT --resume-goal --confirm
```

只重新连接原线程，不重发首次执行，不自动重置预算或恢复已暂停的 Goal。修改、清除目标，线程失联，已有部分文件写入，目标阻塞、预算或额度受限时停止并保留租约。已完成但回执不明时先对账。没有可验证的线程绑定或持续无法取得最终结构化响应时使用人工恢复流程。

Worker 通过人工确认的 `--resume-goal` 重连时，若原线程未加载、目标仍 active 且总用量为整数 0，历史全部是具有完整视图、空内容、无错误的中断轮次，可等待 App Server 自行继续原目标。重连前后核对这段历史，保留所有轮次 ID，在目标结果的 `empty_interrupted` 中单列中断前缀。只有后续轮次完成并返回可核对的结构化结果才可交付。首次读到空中断会短暂等待并复查一次，持续中断、用量未知、已有内容或混合历史须停下核对。Leader 不自动跳过中断。

## 4. 逐项验收或退回

交付后 Leader 使用 [受监督审核](WORKER-QUICKSTART.md#leader-verification-and-release) 核实独立停工、完整 SHA、原始验收标准、逐项证据及测试。若使用 [合并确认命令](LEADER-AUTO-REVIEW.md)，必须在手工释放前选择这条路径。退回不合并，先由 Leader 独立确认停工并按原协议 release-delivery。通过时须对具体 SHA 获得合并批准，保留源分支直到 decide 成功。

```powershell
$review = @('--assignment-id','ASSIGNMENT','--checkpoint','FULL_SHA','--spent','3')
# 下列为单验收项的两个互斥示例。先不带 --apply 预览
madk leader decide @leader @review --decision AUTH-01 rejected ci review-101 --feedback '补充重复注册验证' --apply
madk leader decide @leader @review --decision AUTH-01 accepted ci check-102 --apply
```

每项按原顺序传一次 --decision，依次给出稳定 ID、accepted 或 rejected、ci 或 device、受保护的证据记录 ID。--spent 表示本批新增投入点数。模拟无法作为通过证据。只要有一项通过，即使同批其他项退回，也需核实已合并及 checkpoint 的 CI。未合并的退回批次不能给任何条目记通过。若实机或发布验收针对合并结果，另传 --candidate FULL_MERGE_SHA，并要求与当前批准候选、合并 SHA 和 CI 一致。实机证据须由有权验收人核对，程序不能验证一段证据编号所代表的实验。

管理仓写前复核提交和身份，按配置 blob SHA 更新一个 review-ASSIGNMENT 批次并回读。原 ID 重试不会重复计费。同一 ID 的异议需另行对账。只在正式通过后解锁下游。退回需要具体反馈，保留旧任务、交付、PR 和反馈。原 Worker 空闲时优先选用，仍需校验容量。返工创建新分支、新 Active 和全新验收清单，用 rework_of 指向前次尝试。旧提交为当前默认分支的直接子提交时，自动复用其范围内的文本修改，限少于 30 个文件。基线已前移时不覆盖新代码，输出原 SHA 和 restored_files=0，按反馈在新基线上修正。重复失败、超预算或停滞转人工复盘。

GSD 仅修改 REQUIREMENTS.md 勾选和 ROADMAP.md、STATE.md 的 MADK 标记摘要。原生计划正文保留。若本地同步中断，下一次 cycle --apply 根据已回读的正式证据重建。三个文件逐一替换，不能保证跨文件原子提交。标题、里程碑或映射冲突先修正。恢复旧版本前停止新派、对账存量工作并保留新记录，不能用旧版重放返工历史。
