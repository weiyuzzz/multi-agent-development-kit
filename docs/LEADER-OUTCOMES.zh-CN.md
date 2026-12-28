# Leader outcome control · 受监督的成果调度

[示例配置](../examples/leader/project.json) 默认暂停，使用虚构仓库和[固定的七项 GSD 示例](../examples/leader/planning/REQUIREMENTS.md)。示例不授权真实派单。新命令均在项目根目录执行。为现有项目配置前先阅读 [权限和交接协议](LEADER-OPERATING-PROTOCOL.md)。

[受监督自动派单、Codex Goal 与验收返工](GOAL-LIFECYCLE.zh-CN.md) 使用独立的 prepare、cycle、decide 入口。以下原有命令仍只做离线对账与文本生成。

## 最短路径

```sh
madk validate-project examples/leader/project.json
madk leader status --project examples/leader/project.json
madk leader plan --project examples/leader/project.json --registry examples/leader/registry.json --workers examples/leader/workers.json --events examples/leader/events.jsonl
madk leader gsd --project examples/leader/project.json --planning examples/leader/planning
madk leader goal --project examples/leader/project.json --planning examples/leader/planning
madk leader record --project examples/leader/project.json --baseline sample-1 --batch examples/leader/batch.json --output proposed.json
```

以上用于离线复核。最后一条仅新建本地提案，已有同名文件会被拒绝。不得把包含项目策略的提案发到公开业务仓。registry 示例是最小调度视图，仅含 agent_id、account_id、status，不是登录注册表。workers 是本次复核的容量快照，沿用 leader-status 的 worker、registration、counts、quota 字段，文件外层为 workers 数组字段。events 必须是同项目、按序、未裁剪的真实事件 JSONL。离线输入不能证明自己的完整性，线上操作前必须回读。禁止将额度不明当作可用。

## 接入与迁移

### 升级前核对

| 现有配置 | 升级后的行为 |
| --- | --- |
| 缺少 `policies.dispatch` | 保留读取，拒绝新增 Active、Reserved 和启动。已有事件和不可变原包都在时，可用原 ID 和原内容修复缺失的评论。只有事件时先对账，事件没有完整范围、测试与验收标准。 |
| 已有 dispatch 1.0 | 继续使用原计划。带自由文本依赖的任务由人核对，启动前须建立可验证的依赖基线。 |
| 增加 `policies.outcome_control` | 要求同时保留 dispatch。任务集合、验收顺序和标题须一致。启用后新派单事件带 baseline，旧事件不补写。 |

1. 升级前暂停新派和预留，备份私有项目配置、当前提交和事件版本。先核对在途派单、会话和租约，在原基线上完成收尾。缺少计划时先按[暂停模板](OUTCOME-WORKFLOW.md#计划检查)准备配置，保留原有历史和预算。缺少原包时由授权人员找回原始派单并复核计划，不另建 ID。
2. 由所有者确认当前里程碑、优先级、验收、范围、预算和允许的执行者，Leader 审查方案。每项任务对应一个能独立验证的业务成果。多项实现、测试、文档和普通修复留在同一包。仅将同一里程碑的必交成果纳入分母。范围、权重、目标或验收合同变更必须建立新 baseline 并单独审查历史证据适用性，不能通过清零计数解除暂停。
3. 在本地运行 `madk validate-project <配置路径>`。配置了 outcome_control 时再用 `madk leader status --project <配置路径>` 复核。通过受保护流程提交并回读，确认成员、范围和存量记录无冲突后再由所有者决定恢复。若需回退，先停止新派，核实在途执行，恢复已审核的程序和配置，保留全部事件和交接，不重放、不自动释放。
4. 通过现有 github leader-status 加载经验证的管理仓、身份、全部占用和额度，再截断显示。建议从未授予权限。除控制策略外仍须检查设备、当前会话、成员、配额和人工确认。发布经过 Leader 身份、计划、账户、租约、冲突、CAS 复核。自动认领保留依赖和交接人工核验。madk start 在启动前及保存会话前再次核对。旧版自由文本依赖不能直接当成已完成的前置证明。对于独立使用 ProtocolEngine 的集成，注册项目后用 bind_outcomes(config, actor_id=当前Leader) 绑定可信快照；每次操作前同步，未绑定仍为基础参考状态机。
5. 通过原项目审批流程核对 evidence 对应的受保护验收记录、环境、提交和 CI。将经批准的批次追加到管理仓。record 输出前后对比，使用基线号与批次 ID 去重。写回前核对管理仓 HEAD，已变化则重读重算，禁止覆盖并发修改。程序验证结构与一致性，不能凭一个字符串证明实机测试确已发生。Web 仅展示经过裁剪的结果，不传原始证据、账户 ID、允许名单或测试日志。

## 派单、交接和回退

- 当前 Leader 才能创建和预留任务，只有当前 Leader 或原指定 Worker 可以启动。未绑定成果策略的 ProtocolEngine 也检查身份。返工必须经 Leader 授权创建新尝试。
- 启用验收基线后，只要还有带 baseline 的派单未结束，删除 outcome_control 会阻止新派、重试、认领和启动。请恢复原批准基线并核对占用。一直使用 dispatch 1.0 的项目保留原有流程。
- 交接报告仅表示等待核实。原账号和范围继续占用，原任务不可再次认领。在独立核实原会话停止、分支和测试后，当前 Leader 才能[手工确认交接释放](GITHUB-ADAPTER.md#explicit-handoff-release)。缺少清单或证据的历史交接交由人工对账，保留原记录。
- 通用状态机默认允许原会话在评审期间启动已有 Reserved。仍要验证基线、依赖、预算、成员、账号、暂停和租约。严格串行项目按示例设置 `policies.outcome_control.allow_reserved_during_review` 为 `false`。评审期间禁止新派和新预留，自动认领仍只处理 Active。
- 跨仓任务建议在 `tasks` 的任务项声明已登记的 `delivery_repository`。预排按该目标计算，未声明时默认使用 Issue 所在仓。正式派单和回放按 Packet 和事件中的实际交付仓计算，显式声明的计划目标必须匹配。仓库名和路径忽略大小写，路径统一目录分隔符，父子目录互斥。共享资源跨仓互斥。

## 字段和决策

- baseline 与 milestone 是稳定短标识。candidate 是候选完整小写 SHA 或 null。reviewing 为 Leader 串行评审状态，必须随评审事实更新。concurrency 为当前项目 Active 上限，不能突破每 Worker、每项目账号一份 Active 的限制。用户暂停优先，不会释放旧租约。
- tasks 的键与 dispatch.outcomes 完全一致。priority 为已确认的 0 至 3，数字越小越优先。points 为拟派工作的斐波那契点数。workers 是能力及设备核验后的候选允许名单，空列表无候选。depends 只引用同一基线内的成果，须已正式验收且状态为 accepted。resources 显式标出跨文件、跨仓共用的接口、迁移或设备。scope 使用明确相对路径；包必须从批准清单选取，调度额外检查同仓目录交叠。
- 同等优先级先恢复中断主线，再看可解锁任务、合格账号稀缺程度和预计代价。优先返工原作者，再比较可用额度。候选冲突时尝试换人，不能安排则给出原因。不同项目没有新增全局互斥。更高优先级和明确冲突先于吞吐，不保证任意资源约束下全局最优。
- criteria 顺序、标题与原验收标准一致，ID 全局唯一。所有 weight 一起留空则展示通过数量，全部为正整数则按相对权重向下取整。proof 为 product、release、device。后两者必须匹配候选 SHA，device 必须有实机证据。更换候选只使相关证据待复验，不删除历史。100% 不自动批准发布。
- batches 有唯一 id、issue、kind、spent（本批新增投入点数）、remaining（同口径剩余点数或 null）、bug、decisions。delivery、simulation、failure、fixed、replan 分别表示业务交付、仅模拟、失败、验证修复和人工纠偏。失败和修复须使用相同 bug ID。相同报告不得换 ID 重发。等待轮询、工具调用、每次测试或每次聊天都不构成批次。
- 每条决定给出 id、result（accepted、rejected 或 revoked）、evidence 短引用、sha 和 environment（ci、device 或 simulation）。例如单条决定可以写成下方形式。仅经审查的 delivery 或 fixed 可计通过。模拟不能计正式验收。按顺序回放并使用最近裁决。完成验收后还要核对计划状态，reconcile 表示需要对账。
- 连续 2 次无新增验收、3 次仅模拟、2 次可比估算增长、同一问题 3 次失败、投入超过原预算 150% 均可触发复盘。按批次回放，保留原有手工计数作为下限。经授权 replan 批次可重置连续计数，不解除项目暂停、不归零支出、不清理未修复问题。修复后 resume 指向原成果。
- 读取配对 Web 工作台的项目概览可查看验收进度、候选版本缺口、依赖、阻塞和纠偏依据。精确执行者匹配请查看受保护的 Leader CLI，Web 的 ready 仅表示规划侧待核实。

```json
{"id":"MADK-01","result":"accepted","evidence":"review-101","sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","environment":"ci"}
```

## GSD 与 Codex Goals

### 恢复与调度复核

单次失败后，经核实的同一 Bug 修复会恢复原成果的候选资格。修复动作本身不再累计一次停滞，也不自动增加验收进度。同优先级优先恢复原成果。已有停滞预警、超预算、暂停、未释放的派单和未通过的前置条件仍会阻止新派单。已达到复盘阈值时仍需获准的 replan。恢复时重新检查容量和权限，不能自动启动 Worker。

仅当前候选版本的发布和实机证据可解除相应的验收停滞。上游验收撤销后，已经验收的中间节点需要对账，后续节点等待整条依赖链恢复。保留各节点自身已有的有效证据，不因前置撤销而重复扣减。

共享账号中任一身份仍有占用时，其他身份不能作为空闲候选。优先使用空闲账号，仅在需要时重新匹配已选人，保护高优先级任务的首选 Worker。在线监控中缺少有效心跳或额度时须先核验。

### 计划与权威记录

- [docs/exec-plans/](exec-plans/active/) 随业务代码维护实施计划、会话进度、验收说明和已知问题。项目可以独立选择是否使用 GSD。
- `--planning` 指向 Leader 的 GSD 目录，默认路径为 `.planning`。工具只读取阶段和需求映射。示例目录中的阶段记录保留了原开发分支的历史路径，勾选与暂停示例的正式验收有意分开，运行示例会报告差异。
- 业务仓提供 Issue、PR 和 CI 事实。管理仓保存批准的范围、验收批次、派单、租约和事件。CLI 和 Web 按同一基线计算验收进度。Web 只展示快照，规划侧待核实不代表执行者可用。

### 目标生成

Worker 的 acceptance.json 使用派单内的位置编号。生成 Worker Goal 时以原包顺序映射 ac-1 等编号到稳定的基线 ID。Worker 自报通过不能直接修改正式验收。已上报的心跳只有 fresh 且 online 才可推荐；离线假设数据没有心跳时仅供人工核验。启动冒烟、签名审批、工作区清洁和释放前校验均沿用受监督执行流程。

仅 Leader 在规划工作区维护 GSD。用 gsd-plan-phase 生成计划，按批准后的稳定 ID 将 REQUIREMENTS.md 对应到 ROADMAP.md 的 Requirements 列表。STATE.md 的 milestone 应匹配。gsd 命令报告缺失映射、额外条目、标题变化及勾选差异。勾选不替代正式验收，也不会授权新工作。

将 goal 输出的单行内容用于当前 Codex 的 /goal。Worker 加 --packet 指定已存储的派单 JSON，启动前仍由 MADK 核实当前包、会话和确认。更换目标、项目或聊天时重新核对。可用 /goal pause、/goal resume、/goal edit、/goal clear；这些操作不会自行改变 MADK 的派单暂停、租约或合并权限。不得叠加 gsd-autonomous 自动派单。程序不调用付费模型接口。
