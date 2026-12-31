# #279 · 受监督的自动派单与验收

父项 #51，基于 08f2429718fc9bcc8989feeb0b3797ad2f0ec2a9，独立于 V1 发布。
目标是从已批准的规划开始，完成派单、目标执行、拒绝返工、正式验收、下游解锁。

- [x] 只读预览与受控发布共用权限、容量、分支与基线核验。中断后复用派单 ID。
- [x] 绑定 Codex 线程。完整的多轮证据与旧单轮流程隔离。保留 RUN、DELIVER。
- [x] 审核和释放由人确认。拒绝保留旧版本，返工重新核验。GSD 根据正式结果恢复。
- [ ] 记录本地测试、远端 CI、未覆盖的实机验收。

## 进展与决定

- 2026-12-28 · 核对 #51、#265、#273、#275 与已批准的开发范围。
  原推荐器只出建议，原认领器对所有依赖要求人工处理，原执行器只接受一轮。
  只给明确启用的项目自动化。旧配置保留原行为。不得用离线回执代替实机证据。

- 2026-12-28 · [操作指南](../../GOAL-LIFECYCLE.zh-CN.md)。使用 prepare 从 GSD 生成默认暂停的本地提案。
  常驻 Leader 按事件快照重新规划，按单笔派单和评审绑定只读 Goal。Worker 只连接原线程。
  保留独立审核与人工释放。确认合并和 CI 后逐项记录，拒绝走新的 Active，禁止重新使用旧租约。
- 2026-12-28 · 测试入口为 python -m pytest -q tests/test_goal_lifecycle.py。
  模拟 GitHub、模拟 App Server 和临时 Git 仓验证退回、返工、解锁、断点恢复和重复写入。
  本机 Codex 0.177.4 在空的隔离目录验证线程启动、读取、空 Goal 查询，未发送模型轮次。
  完整 SHA、CI 和剩余验收以 [#279](https://github.com/weiyuzzz/multi-agent-development-kit/issues/279) 的交接为准。
  保留真实设备、跨机中断、长时服务、真实 Goal 和测试项目写入验收，不自动合并或推广。

## 整合 #298 后的复验

主线 `7f70d1b` 的七项检查全部通过后，在 #282 原分支整合。继续使用 #279 记录交接。

- R1 保留原派单检查，返工还须匹配前次交付、手工释放、退回记录、基线和目标仓。
- R2 区分待核实停工、已释放待人工接班和待审核交付，不能重复派发原任务。
- R3 跨仓任务的分支、必读文件、冒烟和返工指向同一交付仓，保留可选上下文预算。
- R4 生成暂停提案时保留明确的审核期预留策略。
- R5 固定样例在 `examples/leader/planning`，项目的默认规划目录仍为 `.planning`。

离线入口为 `python -m pytest -q tests/test_goal_lifecycle.py tests/test_outcome_authority.py tests/test_delivery.py tests/test_auto_claim.py tests/test_transport_boundaries.py`。
验证正常交付与依赖解锁、退回返工、原线程恢复、重复发布和权限阻断。模拟的 GitHub、Goal、停工和合并仅用于离线验证。实机与完整真实闭环延期未验收。
