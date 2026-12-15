# 在 MADK 提交和验收任务

[总览](https://github.com/weiyuzzz/multi-agent-development-kit/issues?q=is%3Aissue%20is%3Aopen) · [V1 发布](https://github.com/weiyuzzz/multi-agent-development-kit/issues?q=is%3Aissue%20is%3Aopen%20milestone%3A%22V1.0%20%E2%80%94%20Supervised%20Release%22) · [Web 工作台](https://github.com/weiyuzzz/multi-agent-development-kit/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22area%3Aweb%22) · [Worker 运维](https://github.com/weiyuzzz/multi-agent-development-kit/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22type%3Aops%22) · [等待处理](https://github.com/weiyuzzz/multi-agent-development-kit/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22needs%3Adevice%22%2C%22needs%3Aowner%22%2C%22needs%3Acredentials%22%2C%22needs%3Areview%22%2C%22stage%3Ablocked%22)

## 第一次参与

1. 搜索开放和已关闭任务。相同问题在原单补充版本、复现步骤和脱敏结果。新需求从 [New issue](https://github.com/weiyuzzz/multi-agent-development-kit/issues/new/choose) 填表。无法加标签时在正文写出建议分类即可。
2. 一单写一个可独立演示的结果，列明已有能力、变更范围、排除项、父任务、依赖、验收标准和剩余问题。例见 [#246 两机验收](https://github.com/weiyuzzz/multi-agent-development-kit/issues/246)。未知写未知，禁止上传秘密、私有快照和原始会话数据。
3. 维护者核对查重结果，在父任务的 **Sub-issues → Add existing issue** 关联已有子任务。每项只设一个直接父任务，跨模块依赖另写链接。父任务维护进度摘要，在子任务讨论实施。实现、测试和说明随同一成果交付。
4. 参与者确认授权和分工后从最新 main 建立独立分支，例如 `test/246-device-sync`。每个代码任务一个 PR，用 `Refs #246` 关联，跨仓写完整仓库名。先推送检查点，再交接。未授权不得操作真实设备、派单或账户。
5. 评审人在子任务列出每条标准的结论、PR、完整 SHA、CI、环境、观测时间和缺口。实机与模拟分开记录。纯运维任务可直接附脱敏回执。验收通过且执行状态已对账后关闭为 Completed。未通过写明原因和下一步。

## 维护者分流

| 字段 | 选择规则 |
| --- | --- |
| Milestone | 有人监督版及放行证据用 V1.0，完整管理及第二产品验证用 V2.0，智能调度用 V3.0，设备启用用 Operations。跨版本路线图可留空。按子任务实际交付版本归类。 |
| type | 选一个 `type:epic`、`type:feature`、`type:bug`、`type:test`、`type:ops` 或 `type:docs`。 |
| area | 按需选 `area:web`、`area:worker`、`area:leader`、`area:registry`、`area:security`、`area:protocol`。 |
| priority | 只有所有者确认后才设 `priority:P0` 至 `priority:P3`。保留已有明确值。建议及 Fibonacci 点数另写正文。 |
| 等待条件 | 可多选 `needs:device`、`needs:owner`、`needs:credentials`、`needs:review`。授权环境仅记录需求，切勿提供秘密。解除后移除对应标签。 |
| 特例 | `release-blocker` 标发版阻塞，`deferred` 注明延期原因，`superseded` 链接替代方案并停止重复规划。 |

## 状态和权限

维护者只保留一个阶段标签。网页表单默认 `stage:triage`。命令行、API 和旧任务由维护者补齐字段。每次评审检查[未分类任务](https://github.com/weiyuzzz/multi-agent-development-kit/issues?q=is%3Aopen%20is%3Aissue%20no%3Alabel)及总览，核对里程碑和阶段。

| 标签 | 切换依据 |
| --- | --- |
| stage:triage | 待查重或明确需求 |
| stage:ready | 边界、依赖及验收已明确 |
| stage:assigned | 已回读正式派单 |
| stage:doing | 确认开始执行 |
| stage:review | 有可评审交付和证据 |
| stage:acceptance | 待核对最终验收或实机结果 |
| stage:blocked | 记录原因、需要谁做什么及恢复条件，解除后回到有证据的阶段 |
| stage:done | 通过验收并关闭。被替代的任务移除阶段标签，保留 superseded，按 Not planned 关闭。 |

标签、Assignee、看板、PR 和关闭操作均不改变派单、会话或租约。Worker 遵守正式派单和用户暂停指令。Leader 核对原项目、带仓库的 Issue、成员、会话、停工及释放回执。有冲突或缺失先阻塞并保留历史，不自动释放。审批与合并遵循 [交付流程](OUTCOME-WORKFLOW.md)。父任务在每批结束更新一次摘要，所有子项有证据或明确范围裁决才可关闭。

## 看板

上方五个入口直接读取 GitHub Issues。每条任务以仓库标签为准。个人 Projects 有独立授权，具备写权限的维护者可从仓库根目录执行 `python scripts/issue_project.py --apply`，创建或复用 MADK Development 并导入开放任务。再次运行可补录新增任务。使用项目内的标签筛选阶段，拖动卡片不改变 MADK 执行状态。

## 每批结束时检查

在有 GitHub CLI 仓库读取权限的环境运行 `python scripts/issue_project.py`。默认只读，逐页检查开放 Issue，跳过 PR。退出码 1 表示存在分类问题或读取失败，请看输出。检查包括类型、模块、阶段、里程碑、阻塞类别和优先级冲突。#51 是跨版本路线图，允许无里程碑。脚本不检查实际派单或验收证据，维护者仍须回读原记录。仅在需要写入个人看板且有授权时添加 `--apply`。
