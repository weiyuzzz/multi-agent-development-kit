# 在 MADK 提交和验收任务

[总览](https://github.com/weiyuzzz/multi-agent-development-kit/issues?q=is%3Aissue%20is%3Aopen) · [V1 发布](https://github.com/weiyuzzz/multi-agent-development-kit/issues?q=is%3Aissue%20is%3Aopen%20milestone%3A%22V1.0%20%E2%80%94%20Supervised%20Release%22) · [桌面工作台](https://github.com/weiyuzzz/multi-agent-development-kit/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22area%3Adesktop%22) · [Worker 运维](https://github.com/weiyuzzz/multi-agent-development-kit/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22type%3Aops%22) · [等待处理](https://github.com/weiyuzzz/multi-agent-development-kit/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22needs%3Adevice%22%2C%22needs%3Aowner%22%2C%22needs%3Acredentials%22%2C%22needs%3Areview%22%2C%22stage%3Ablocked%22)

本仓只维护桌面端、CLI 和共享能力。独立 Web 已退出，未经所有者明确重新批准不得恢复。目标约十条开放产品单，同时推进不超过三项。先复用现有单，旧执行待对账单单列，不为凑数关单。见[路线图](ROADMAP.md)。

## 第一次参与

1. 搜索开放和已关闭任务。相同问题在原单补充版本、复现步骤和脱敏结果。新需求从 [New issue](https://github.com/weiyuzzz/multi-agent-development-kit/issues/new/choose) 填表。无法加标签时在正文写出建议分类即可。
2. 一单写一个可独立演示的结果，列明已有能力、变更范围、排除项、父任务、依赖、验收标准和剩余问题。例见 [#288 跨设备与交接](https://github.com/weiyuzzz/multi-agent-development-kit/issues/288)。未知写未知，禁止上传秘密、私有快照和原始会话数据。
3. 维护者核对查重结果，在父任务的 **Sub-issues → Add existing issue** 关联已有子任务。每项只设一个直接父任务，跨模块依赖另写链接。父任务维护进度摘要，在子任务讨论实施。实现、测试和说明随同一成果交付。
4. 参与者确认授权和分工后从最新 main 建立独立分支，例如 `test/288-device-sync`。每个代码任务一个 PR，用 `Refs #288` 关联，跨仓写完整仓库名。先推送检查点，再交接。未授权不得操作真实设备、派单或账户。
5. 评审人在子任务列出每条标准的结论、PR、完整 SHA、CI、环境、观测时间和缺口。实机与模拟分开记录。纯运维任务可直接附脱敏回执。验收通过且执行状态已对账后关闭为 Completed。未通过写明原因和下一步。

## 维护者分流

| 字段 | 选择规则 |
| --- | --- |
| Milestone | 有人监督版及放行证据用 V1.0，共享授权和同步验证用 V2.0，智能调度用 V3.0，设备启用用 Operations。跨版本路线图可留空。按子任务实际交付版本归类。 |
| type | 选一个 `type:epic`、`type:feature`、`type:bug`、`type:test`、`type:ops` 或 `type:docs`。 |
| area | 按需选 `area:desktop`、`area:worker`、`area:leader`、`area:registry`、`area:security`、`area:protocol`。 |
| priority | 只有所有者确认后才设 `priority:P0` 至 `priority:P3`。保留已有明确值。建议及 Fibonacci 点数另写正文。 |
| 等待条件 | 可多选 `needs:device`、`needs:owner`、`needs:credentials`、`needs:review`。授权环境仅记录需求，切勿提供秘密。解除后移除对应标签。 |
| 特例 | `release-blocker` 标发版阻塞，`deferred` 注明延期原因，`superseded` 链接替代方案并停止重复规划。 |

## 状态和权限

维护者只保留一个阶段标签。网页表单默认 `stage:triage`。命令行、API 和旧任务由维护者补齐字段。每次评审检查[未分类任务](https://github.com/weiyuzzz/multi-agent-development-kit/issues?q=is%3Aopen%20is%3Aissue%20no%3Alabel)及总览，核对里程碑和阶段。

| 阶段 | 进入依据与必备证据 | 责任人 | 退出条件与允许去向 | 异常恢复 |
| --- | --- | --- | --- | --- |
| stage:triage 待整理 | 新单、重开或范围变化，附来源 | 维护者 | 查重、父子关系、依赖、边界与标准明确后 ready，缺条件转 blocked | 重复项链接原单，对账后按下文归档 |
| stage:ready 待开发 | 范围可独立验收，依赖有结论，记录所有者优先级决定或待定 | Leader | 回读正式派单后 assigned，需求变化回 triage，权限不足转 blocked | 暂停时禁止新增派单和预留 |
| stage:assigned 已派单 | 原项目、仓库、编号、成员和派单记录吻合 | Leader | Active 与启动回执齐全转 doing，冲突转 blocked | 预留不代表启动，取消并完成对账才回 ready |
| stage:doing 开发中 | Worker 给出会话、分支和进展证据 | Worker 报告，Leader 核实 | 已推送检查点、PR 或运维交付和测试齐全转 review，失联转 blocked | 断网保留租约，恢复先核对事件版本、派单和会话 |
| stage:review 待评审 | 可复核的 SHA、CI 和交接 | Reviewer | 通过且获批合并或运维复核后转 acceptance，需修复回 ready，缺条件转 blocked | CI 失败附日志与复测 SHA，修复前重核执行授权 |
| stage:acceptance 待验收 | 合并版本或运维回执及逐项结论 | Reviewer 与验收人 | 证据完整且对账后关闭并转 done，缺实机转 blocked，退回修复转 ready | 已合并仍缺结论时保留开放 |
| stage:blocked 阻塞中 | needs 标签、原阶段、原因、解除人和条件 | Leader | 回读解除证据后回 triage、ready、assigned、doing、review 或 acceptance | 停工未释放时等原会话停工和 Leader 释放事件，禁止重派 |
| stage:done 已完成 | 已验收并按 Completed 关闭，附证据和对账结论 | 授权维护者 | 误关后重开回 triage，有冲突转 blocked | 记录原因并重查授权，不恢复旧租约 |

- 替代或重复时保留 superseded 或 duplicate 及原单、替代方案和停工依据。对账充分后移除阶段，按 Not planned 关闭，不计验收完成。延期加 deferred、原因和复查时间，暂停规划，有阻塞补 needs。父项逐批汇总，部分完成继续开放。
- 项目 ID、owner/repo#编号、派单和会话共同定位证据。跨项目同名不能复用授权。外部改标、并发编辑时先比较最新正文、时间线与 Ownership Events，保留手工字段，只更新本次差异并回读。冲突先暂停，记录差异请所有者裁决。
- 标签、Assignee、看板移动、PR 和关闭均不授权执行、唤醒、释放或合并。唯一执行依据见[交付流程](OUTCOME-WORKFLOW.md)。不要删除历史派单或交接评论。

## 权限与估算

| 角色 | 可做的管理动作与边界 |
| --- | --- |
| 所有者 | 决定正式优先级、成员与重大权限变更、范围、关闭裁决，批准特定版本合并或明确委托独立评审，单独决定发布。 |
| Leader | 查重、建单、整理分类和依赖、在授权范围派单、评审他人交付，核实停工并按协议记录和回读释放。具备维护权限才可按证据关单，不自批。 |
| Worker | 建议分类和点数，仅执行正式授权任务，交付、停工并报告，不自行重派、确认释放或批准合并。 |
| Reviewer | 查验他人 PR、CI 和验收证据，记录通过或退回。只有在所有者的[工具仓独立审批委托](OUTCOME-WORKFLOW.md#工具仓的独立审批)有效时，独立子代理才能批准指定头提交。 |
| 普通贡献者 | 搜索、建单、补证据、提 PR 或评审意见。分类与关闭由获授权维护者操作。 |
| 授权管理员 | 在所有者明确授权和实际权限内执行成员调整并留审计记录，不能凭后台身份改变派单、租约或批准合并。 |

P0 紧急、P1 高、P2 中、P3 低。缺值时在正文写建议、影响与理由，保留所有者的正式标签。按范围、依赖、不确定性、验证成本与同类交付比较，1 为局部文字，2 为单处规则，3 为单模块行为及回归，5 为跨模块接口，8 为多环境联调，13 为多系统或高不确定性验证，21 为多个独立成果。13 起评估拆分，21 优先拆分后复估。点数不折算时间、额度或完成率。

## 本仓库的 MADK Development

外部项目按自己的规范、角色和授权建立映射，不直接运行本仓专用脚本。上方五个链接在没有 Projects 权限时仍可使用。

| 事实 | 来源与同步方向 |
| --- | --- |
| Status | stage 标签为准。只在新建空项目且识别标准默认选项时配置八阶段，按上表顺序排列，阻塞单列。脚本仅补空值，人工值或原生流程产生的冲突由维护者核对后调整看板。 |
| Priority、Type、Area、Blocked reason | 原生 Labels 直接显示 priority、type、area、needs，详细原因在正文。不要用看板反写标签。 |
| Milestone、Assignees、Parent issue、Sub-issue progress | GitHub Issue 原生字段直接展示。Assignee 不代表 Worker，子项数字不代表工程进度。 |
| Linked PR | 使用 GitHub Development 关联并回读，Refs 只保证引用，不能为了显示关联而误关任务。 |
| Estimate | 项目数字字段，已有兼容点数字段优先复用。由维护者确认估算后填入，建议留正文。暂不启用 Iteration。 |

| 视图 | 布局及筛选 | 核对重点 |
| --- | --- | --- |
| 总览 | Board，全部开放 | Status 列、标签、里程碑、负责人 |
| V1 发布 | Table，V1 里程碑 | 发布阻塞、子项、证据 |
| 桌面工作台 | Board，area:desktop | 本机观测与跨设备验收 |
| Worker 运维 | Table，type:ops | 区分设备启用与被替代项 |
| 等待处理 | Table，任一 needs 或 blocked | 解除条件与责任人 |
| 当前开发 | Board，assigned 或 doing | 按派单和启动回执复核 |
| 待评审与验收 | Table，review 或 acceptance | PR、候选版本及验收缺口 |
| V2 规划 | Table，V2 里程碑 | 父任务、依赖及点数 |
| Roadmap | Roadmap，开放 epic | 无排期时不编造日期，按里程碑核实 |
| 已完成与历史归档 | Table，项目内已关闭 Issue | 区分 Completed 与 Not planned。物理归档后查 Archived items |

所有视图限定本仓 Issue。前九个只看开放项。工具不批量导入已关单。视图创建时指定显示字段与布局，保留已有视图和排序。维护者在界面确认 Board 列为 Status、Table 按需按 Milestone 分组及 Updated 倒序，核对可见列和卡片数。GraphQL 回读配置，报告按已读卡片本地计算筛选数，不能代替界面实测。

## 执行与恢复

在仓库根目录使用 Python 3.11+ 与支持 gh api 的 GitHub CLI。仅公开审计可加 --public，无需认证。读取私有个人项目须由所有者在 GitHub CLI 授权 read:project，写入需 project。已登录的本人 OAuth 会话可用 gh auth refresh -h github.com -s project。若使用 GitHub App，在 GitHub Settings → Applications 核对集成支持的用户 Projects 权限，仓库写权限不保证可访问个人项目。无需上传凭据。

```sh
python scripts/issue_project.py report --public
python scripts/issue_project.py dry-run
python scripts/issue_project.py init --apply
python scripts/issue_project.py sync --apply
python scripts/issue_project.py verify
```

默认 audit 仅查分类，report 增加列表。dry-run 读可见项目并列出差异，init 补项目、关联、估算字段和视图再同步，sync 仅补卡与空状态。两者省略 --apply 时只读。verify 回读，0 表示检查通过，1 表示分类、配置、卡片或个别写入仍有问题，2 表示调用或权限异常。脚本不检查真实租约。

单人串行执行。重名、公开、关闭、模板或不完整响应时停止核对。新项目依赖 GitHub 默认私有并立即回读，已有归档卡不自动恢复。限流等额度恢复，网络中断先 verify 再重跑，禁止盲目重试创建。若视图创建后筛选写入中断，按报告人工补筛选，避免覆盖同名自定义配置。原生选项与预期不同则在项目设置核对。历史补录脚本 `scripts/issue_reconcile.py` 仅适用于原始规划快照，当前已归档的范围不得重放。正文写前复读、写后比对，API 无原子锁，避免同时编辑。

### Roadmap 验收

GitHub 的 Roadmap 布局不支持设置可见字段。创建时省略可见字段配置，验收时仍检查布局和本仓开放 Epic 筛选。表格与看板仍须显示 Labels，看板按 Status 分列。没有排期依据时保留空日期。

## 自动化边界

1. 表单设类型与 triage。主分支的 Issue classification 每周一 UTC 03:24 或手动只读检查，无 PR 门禁。CLI 新单由维护者分流。
2. 所有者可在项目 Workflows 启用 Auto-add，选择本仓并过滤 is:issue is:open。已有任务用 sync。标签、里程碑等原生字段随 Issue 更新。关闭与合并自动移到 Done 的规则应先人工核对并停用，工具不修改既有工作流。
3. PR 创建后 Reviewer 核查关联、CI 与证据，再转 review。合并后核对候选版本转 acceptance。逐项验收并对账后才标 done。误关重开先恢复卡片，重查 triage。每月人工检查已关闭且对账满 30 天的卡片再归档。禁止仅凭关闭触发自动归档或释放。

### 网页已建项目

从个人项目地址 `/users/weiyuzzz/projects/4/views/2` 取项目编号 4，末尾 2 是视图编号。已有项目请始终带上编号，避免改名后另建项目。先核对预览输出的地址、标题及现有配置，再执行写入。若显示 403 或无法核实项目，请停止并检查个人 Projects 授权。

```sh
python scripts/issue_project.py dry-run --project-number 4
python scripts/issue_project.py init --project-number 4 --apply
python scripts/issue_project.py verify --project-number 4
```

指定编号只访问该所有者的现有项目，不按名称回退或创建。已有 Team planning 模板的 Status 和视图保留，八阶段选项缺失时按上表在界面中核对后补齐。日后补卡用 `sync --project-number 4 --apply`。
