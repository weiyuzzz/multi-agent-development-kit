# MADK V1 发布说明草稿

**未发布，暂缓放行。** 本草稿描述 [主线核查基线 ac782db](https://github.com/weiyuzzz/multi-agent-development-kit/commit/ac782db8a38bf61e687045f2b053018697ce2715)，尚未冻结候选提交。
版本号、发布日期和最终提交待所有者确认。请先查看[合并后回读](V1-EVIDENCE-02.md)、[原始验收清单](V1-RELEASE-CHECKLIST.md)及[发版准备清单与已知限制](RELEASE-PREP.md)。

## 适用场景

团队可以在有人监督的 GitHub 工作流中分配任务、登记会话、交接已推送的代码并核验交付。
业务仓库保存 Issue、提交、PR 与 CI。项目管理仓库保存成员、派单、租约和历史事件。
全局使用索引可从项目记录重建，不能据此释放项目租约。

## 当前可用能力

- **跨设备交接**：按[双设备操作手册](WORKER-QUICKSTART.md)核对身份、派单、分支及完整提交。交接前推送检查点，确认 Issue 和项目记录一致后再接续。
- **交付复核**：Leader 可验证持久化报告和对应 PR。推荐先验证、确认原会话停工、显式释放并回读，再按审批合并。PR 创建或会话失联均不能代替释放。
- **权限与同步试点**：[服务端 Broker](token-broker/README.md)已有离线测试，[本地同步](registry-sync/README.md)可重放导出事件。两者均未在本轮作为托管服务验收。
- **原生子议题**：适配器可读取关系。[写入演示](SUB-ISSUE-LIVE-VALIDATION.md)由协作者直接调用 GraphQL，在同一个可丢弃仓库中完成。
- **React 工作台**　[构建并在本机配对](overview/README.md)后，正式界面通过同源 `GET /v1/workbench` 读取项目数据，可核对派单、心跳、交接与释放证据。未连接时不展示样例。页面轮询间隔为 30 秒，真实跨设备延迟仍待[两机验收](V1-DEVICE-ACCEPTANCE.md)。
- **额度**　真实剩余额度依靠手动登记，无自动采集。本地估算仅供参考。有效读数 ≤15% 时 `leader-status` 建议暂停。缺少重置时间、到达重置时间、观测时间冲突或读数未知时需人工核实，不自动暂停、恢复或改派。
- **Windows 宿主**：[后台启动与重建](sync-host/README.md)已有合成数据验证，仍需真实远端断网恢复。

## 升级与恢复注意事项

1. 按 [README](../README.md) 准备 Python 3.11 或 3.12 环境。先在独立测试项目复核[协议迁移步骤](OUTCOME-WORKFLOW.md#protocol-migration)，保留旧事件 ID 和顺序。新项目默认暂停派单。
2. 核实当前身份、项目范围及未释放的租约。遇到未知会话、分支漂移或交付证据缺失时停止接续，保留原始记录，交由 Leader 核对。
3. [合并后释放修复](https://github.com/weiyuzzz/multi-agent-development-kit/pull/159)已合入，[独立演练](https://github.com/weiyuzzz/multi-agent-development-kit/issues/22#issuecomment-7682003963)由 Leader 确认已释放。保留源分支和已审 SHA。遇到失败先核实远端记录，不补写历史，不凭合并状态释放。
4. 升级前保存原版本、配置和事件版本。需要回退时先暂停新增派单，核对在途会话和未释放租约。仅在旧版兼容当前事件格式时恢复旧应用与配置，从权威事件重建缓存并比对最后事件及租约；不兼容时保持暂停并交由维护者处理。不得回滚或删除已发布的事件。
5. 手动 CLI 使用用户绑定的权限。遵守[安全基线](SECURITY.md)，不要把凭证写入仓库、日志或交接报告。并发发布后应对账，重复评论不能视作新的派单。

## 尚未承诺的能力

所有者将 [App 安装令牌验证与迁移](https://github.com/weiyuzzz/multi-agent-development-kit/issues/19#issuecomment-7682315924)及[第二产品 Skills 验证](https://github.com/weiyuzzz/multi-agent-development-kit/issues/19#issuecomment-7682254524)移至 V2。当前 PAT 与协作者方案限所有者试用。跨仓子议题写入、在线全局暂停、Windows 真实远端恢复和 Web 管理权限闭环仍需证据或范围裁决。正式工作台默认只读。独立登录、全局管理操作和第二种 Agent 产品验证归 V2。

V1 不承诺通用远程唤醒。自动 Webhook 同步、额度采集和提醒留待 V2，智能调度留待 V3。最终发布前应按候选提交更新这些限制、测试结果和审批记录。
