# MADK 交付与上下文

接手先读当前项目管理规范。本仓使用[中文管理手册](ISSUE-MANAGEMENT.zh-CN.md)，外部项目使用自己的编号、字段与授权策略。

1. 查重开放与历史任务，确认项目、仓库、父任务、依赖与验收标准。
2. 核对所有者正式优先级与派单授权，未指定时只提建议。独立建分支，完成实现与测试。
3. 推送检查点，用 `Refs #编号` 提 PR，逐项回写证据、阶段与未完成内容，提交交接并等待必要的人类批准。管理字段不能替代派单及释放事件。

## 本仓库的工作顺序

1. 先查 [#19 当前计划](https://github.com/weiyuzzz/multi-agent-development-kit/issues/19)和[路线图](ROADMAP.md)。V1 由 #30 汇总 #265 的受监督证据。原 #246 双机检查转 #288。#51 历史扩展单列。禁止按历史指标恢复已取消的独立 Web。
2. 一个交付包解决一个用户能演示的问题。Worker 自行安排内部步骤。状态计数、格式、链接、同一入口的测试和说明一起交付。没有高价值任务就空闲。用户暂停时，停止新增首项和预留。
3. 只查差异、未决依赖和缺失的证据。记录来源、版本、结论和失效条件。固定版本的同一问题直接引用原结论。遇到授权、所有权、停工、接管、分支变化、写入结果不明或互相矛盾的证据，必须回读。
4. 每批只更新一次原计划。列明新增可用能力、手工步骤、剩余验收、阻塞、估算偏差和下一项用户决策。没有实际耗时和额度时写未知，不用点数冒充实耗。只有已通过的验收项才计入正式清单。

## 计划检查

新建项目默认暂停。旧版项目保留读取与同 ID 对账。缺少计划时禁止新派和启动，只有原事件与不可变派单包同时可核实时才能补发缺失的通知。
见[验收、调度与目标接入](LEADER-OUTCOMES.zh-CN.md)。管理员应在已授权的 Project MADK 配置中加入
`policies.dispatch` 后再恢复派单。先备份配置和事件版本，校验配置，再审核计划差异。
下面是独立示例，不代表本仓库或其他项目已获得派单授权。

```yaml
dispatch:
  version: "1.0"
  paused: true
  outcomes:
    "demo/app#12":
      goal: "操作者可导出待审清单"
      scope: ["src/review.py", "tests/test_review.py", "docs/review.md"]
      acceptance_criteria: ["一次导出包含完整待审记录，失败时不覆盖旧报告"]
      state: ready
      budget: 8
      spent: 0
      stalled: 0
      simulation_rounds: 0
      forecast_rises: 0
      split: null
```

按[项目配置 Schema](../schemas/project.schema.json)填写。原始预算和已消耗工作均用可比点数。
由计划负责人根据每批证据维护计数，缺失数据时保持暂停。不得重置预算或拆出新 Issue 规避限制。
`stalled` 是连续未推进用户能力的批数，`simulation_rounds` 是连续仅模拟批数，
`forecast_rises` 是同口径连续上调预测次数。分别达到 2、3、2 时先复盘。
只有 ready 可选。blocked、deferred、accepted 均禁止派单。
重复交付需记录拆分原因及省略后果，例如
`split: {reason: handoff, impact: "原设备不可继续，已安全交接"}`。
这项说明不会代替所有权核验，也不会允许重复启动同一 Issue。
预计工作取历史派单累计和已消耗点数中的较大值，再加本次点数，超过原预算 150% 需纠偏。
同一派单 ID 的重试只计算一次。已记录的 Issue、类型、分支、点数和 Worker 必须匹配。
核实授权后才可恢复，规划暂停不会释放租约。

```sh
madk validate-project project.yml
madk check-dispatch --project project.yml --packet packet.json --events history.jsonl
```

启用 `policies.outcome_control` 的项目还需给 `check-dispatch` 提供同一版本的 `--registry registry.json`，用于核实成员和账号占用。
人工监督派单也应先用对应的完整事件导出和结构化包执行离线检查。输入必须来自同一可信项目。
本地命令只做计划预检，不能验证导出的新鲜度，不能授予执行权，也无法拦截直接发布的 GitHub 评论。
缺少可靠历史时先对账。正式适配器在发布前和每次追加尝试时检查已配置的计划。
新增评论前会再次检查配置，包括派单期间从旧配置切换到暂停策略的情况。
若事件已写入但通知被阻止，保留原事件，恢复后使用相同任务包及 ID 对账重试。
配置、事件与评论是独立请求，不能保证跨请求原子性。异常写入先查远端现状，保留原 ID，
不可借重试绕过暂停。写入仍执行身份、角色、前序交接与冲突检查。

## 最小上下文

已安装项目且已注册设备时，在受信任的本地环境使用下列命令。只支持私有 Project MADK 默认分支和默认注册表。

```sh
madk github context --project-repository owner/project --device leader
madk github context --project-repository owner/project --device worker --issue owner/app#12 --assignment-id asg_example
```

Leader 获得计划状态、事件总数和最近八条事件引用。较早的未完成任务、交接、配额和所有权须另行确认。
Worker 只获得本人任务，先检查原始派单中的项目与 Worker，匹配后才读取事件和评论核验。两种输出都不授予执行权。
默认上限为 6000 个 UTF-8 字节，超限拒绝输出，不截断权限信息。确需更多时说明原因再调整
`--max-bytes`。这是确定性的大小限制，不是模型的 Token 账单。

Leader 本机在 `~/.madk/context-v1` 下按项目、身份隔离缓存事件分区，按固定提交的 Git blob ID 验证内容。
目录必须私有，不得提交或共享。损坏分区重新下载。未列出的分区回源。每次仍在本地验证完整事件连续性。
旧 JSONL、Worker 及写入操作保留原核验。当前接单试点的匿名单页评论在同进程内按 ETag 回读，
仅 304 复用。多页、撤回或内容变化走原有核对流程。没有 ETag 时照常完整读取。

## 测试证据

日常按 [DEV](CI.zh-CN.md) 跑相关专项。权限、恢复、并发、异常重现及正式验收仍独立验证。报告中区分实际执行和复用，注明版本及来源。

本仓需要本地全量回归时统一使用下方交付入口，遵守同仓互斥。旧版 `madk_core.verify --reuse` 的一小时缓存与交付入口互不通用。任何本地记录都不能证明远程 CI、真实调用或发布验收。

## Protocol migration

This branch proposes core protocol **2.0 draft** for supervised PR delivery.
The product milestone V1 and persisted data schema versions are independent.
Keep existing event IDs and v1 payloads intact. Never synthesize a release from a PR URL.

1. Before upgrading, pause new dispatch and preserve the previous commit, project config
   and event head. Reconcile in-flight v1 work against actual reports, leases and Sessions.
   Unknown stays held. Do not replay the same work under both engines.
2. The reference engine records the assigned Worker's PR and keeps the task Active.
   The trusted host must persist delivery, verify the stopped Session independently
   and call the authenticated Leader release path. Pass its verified result to
   `ProtocolEngine.confirm_delivery` with the same full checkpoint and Session.
   The in-memory engine trusts its caller and cannot authenticate a supplied dictionary.
3. Only then enter review. Previously released v1 work needs no new release. For rollback,
   pause and reconcile pending work first, restore the reviewed code and configuration,
   keep append-only history, and do not resume an older auto-release path with pending PRs.

## 历史能力评分

以下仅用于读取旧报告，禁止作为当前计划或考核。需要对比 #138 以来的历史数据时，沿用同一口径单列产品能力。GitHub 协作、自动领取、真实 Agent 执行、
交付审核、Web 管理、资源调度和安全终验的权重依次为 10%、15%、20%、15%、15%、10%、15%。
完整范围的未启动、设计、离线验证、真实接口、端到端、正式验收依次为 0%、20%、40%、60%、80%、100%。
按权重乘阶段求和。逐项附证据，回归时降级，未知权重单列且不重分配。
模拟、CLI 帮助或无关进程不能证明真实 Agent 执行。这一历史指标不改变 #19 的验收范围。

## 交付核对与 GSD 计时

在本仓按 Issue 记录当前前台工作。使用受信任、已存在的本地 GSD 目录，默认是当前目录下的 `.planning`。外置目录在任务号前加 `--planning PATH`。按实际阶段切换，以下为命令示例。

```sh
python -m madk_core.gsd_time 475 start research
python -m madk_core.gsd_time 475 switch code
python -m madk_core.gsd_time 475 switch test
python -m madk_core.gsd_time 475 switch rework --reason integration
python -m madk_core.gsd_time 475 switch test
python -m madk_core.gsd_time 475 switch approval
python -m madk_core.gsd_time 475 stop
python -m madk_core.gsd_time 475 report
```

- 调研、编码、测试、返工、等待审批分别记录。仅在前台确实等批准时切到 approval。并行 CI 的开始、结束和重跑次数从 Actions 单列，不能把重叠时间相加或当作人时。返工按 defect、integration、test、environment、scope 区分产品缺陷、整合、测试问题、环境与范围变动，修正后切回测试。
- 休息、切任务前 stop，再次开始用 start。每个目录的 madk-timing.sqlite3 同时只允许一个活动区间。中断后先 report，核对 active 后继续。无法确认的当前区间用 discard 作废，时钟回退先校时。相同阶段与原因的重复启动不重计。
- 交接时把[汇总](../schemas/gsd-time.schema.json)写入本地 GSD 验收记录。elapsed_ms 只累计已结束的有效区间，未测为 null。intervals 给出段数，rework_ms 按原因细分，discarded 是废弃段数。禁止按提交间隔补算工时。不要上传原始库或本机路径。

### 工具仓的独立审批

默认由所有者批准具体提交。2027-01-01，所有者明确委托独立子代理审批本次 MADK 工具仓收尾期间的后续 PR。在委托有效范围内，评审通过后即可合入，无需逐次再请所有者批准。其他仓库和未获委托的任务仍按各自授权执行。委托被暂停、撤销或范围不明时，停止使用委托审批。本文、PR 描述、标签或检查结果本身不能授予权限。

[核心协议第 6 节](CORE-PROTOCOL.md)、[安全基线](SECURITY.md#human-confirmation)和 [ADR-0005](decisions/ADR-0005-project-scoped-leadership.md) 默认要求由用户亲自评审 Leader 编写的 PR。仅在上述所有者委托有效期间，开发 MADK 工具仓自身时优先适用本节的独立代理审批，包括 Leader 编写的 PR。委托结束即恢复用户亲审。该例外不修改通用协议、历史决策、其他项目的审批要求或 Leader 兼任 Worker 所需的授权。

1. 为每个 PR 指定未参与该改动编写的独立评审代理。提交者不能自批。评审代理只读核对需求、改动、回归证据、当前门禁及合并预览。返回明确的批准或退回结论，并列出 PR、完整头 SHA、基线和预览树。发现问题先修复，再按新提交复审。
2. 在关联 Issue 记录委托范围、评审结论和依据。代理评审不能冒充 GitHub 用户批准。不得绕过仓库保护、必需的人工评审或失败的 CI。执行合并前重新核实委托和下方检查，用已批准的头 SHA 限定合并。基线变化后重建预览，并让独立评审代理复核受影响的结论。
3. 该委托只涉及工具仓 PR 合并。业务仓操作、真实派单与模型执行、租约释放、账户与设备变更、最终安全签核、候选冻结及发布仍按各自权限处理。

### 从检查点到主线

1. 日常交付由 Worker 运行受影响的专项和 Packet 必需命令。推送后异步收集 PR 检查，Leader 可先看差异，合并前核实当前版本的结果。子任务只汇总一次成果、完整 SHA、已跑与复用的检查、CI 链接和缺口。未结束写待验证，原有结构化报告、停工和释放要求照常执行。无需双方重复全量回归。

   需要本机全量回归时，干净提交上运行 `python scripts/check_delivery.py full`，执行 pytest 和 compileall。只有干净工作树、相同 Git 文件树、解释器、依赖版本、平台和选定环境变量在 24 小时内才复用本机成功记录。中断或失败不发新记录。强制重测会先清除对应记录。忽略文件、外部服务、同版本依赖内容等未被指纹覆盖的输入有变化或来源不可信时加 `--fresh`。不要跨机器复制记录。本机全量命令不触发发布矩阵。
2. 同一个 Git 公共目录下用该入口串行运行 full、desktop 和 scales。后两项先在 desktop 安装锁定依赖，使用副屏。锁忙就延后，勿绕过锁直接并发压测。其他仓、外部负载与直接运行的进程不受锁控制。Windows CI 将桌面启动验证已构建的同一份产物交给打包步骤，单独打包仍用 npm run package:win。
3. [随到随审](batch-review/README.md)，每批 1 到 3 项。先核对依赖，再按上方审批规则取得完整头 SHA 的明确批准。逐项回读最新 main、PR 头、门禁和合并预览双亲，比较 git merge-tree --write-tree 的完整树。基线变化必须重算，文件树变化须重新验证受影响范围，提交变更须重新批准。
4. 合入后等 [Verify main after merge](../.github/workflows/verify-main.yml) 成功再登记完成。该工作流只读，核对 PR 的目标仓库、main、可达性、父提交与当次合入文件树。即使随后 main 前进仍按该次合入点核对，后续撤销另行追踪。合到其他分支、缺少对象、冲突或无法重建的变基均需人工排查。它不能回滚合并或批准 PR。
5. 公开仓使用 pull_request 的 closed 事件和 merged 条件。事件缺失或分支未包含该工作流时，选择 main 并从 Actions 手动运行 Verify main after merge，填已合并的 PR 编号。手动核对不会重跑构建或执行 PR 代码。也可在本地执行 `git fetch origin main`，保存 GitHub REST 返回的该 PR JSON，再运行 `python scripts/verify_main.py PR.json --repository OWNER/REPO --fetch-head`。只在本项目可信副本上执行。失败时保留问题单，不继续下一笔合并。回写核对到的 head、merge 与 tree。
6. 日常合并到此为止。仅当所有者明确进入最终发布准备，才按 [RELEASE](CI.zh-CN.md) 集中冻结一次最新 main，在 #30 与 #265 核对同一提交。若 main 再变更，旧结论失效，不自动重新冻结或重跑。遇到运行器容量不足，待恢复后只重试同一次运行的失败作业。冻结与验收均不授予发布权限。
