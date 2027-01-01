# MADK v1.0.0-rc.1 发布说明草稿

**未发布，暂缓放行。** Python 包和 CLI 版本为 `1.0.0rc1`，桌面端为 `1.0.0-rc.1`。
核心协议保持 `2.0-draft`。[#30 冻结记录](https://github.com/weiyuzzz/multi-agent-development-kit/issues/30#issuecomment-8262112383)列出本轮验收提交。发布日期未定。
请查看[验收清单](V1-RELEASE-CHECKLIST.md)及[发版准备清单与已知限制](RELEASE-PREP.md)。

新项目可在 `madk init` 时通过 `--default-branch` 和 `--smoke-command` 指定业务仓默认分支和可信启动检查。
已有项目请保留原配置，按[安装指南](INSTALL-GUIDE.md)补齐仓库条目并运行 `madk validate-project PATH --require-smoke`。
该命令只核对本地配置。Worker 仍须在真实默认分支的干净副本上通过冒烟检查。

## 适用场景

团队可以在有人监督的 GitHub 工作流中分配任务、登记会话、交接已推送的代码并核验交付。
业务仓库保存 Issue、提交、PR 与 CI。项目管理仓库保存成员、派单、租约和历史事件。
全局使用索引可从项目记录重建，不能据此释放项目租约。

## 当前可用能力

- **受监督交接**　按[操作手册](WORKER-QUICKSTART.md)核对身份、派单、分支及完整提交。交接前推送检查点，确认 Issue 和项目记录一致后再接续。V1 不声明双机验收通过。
- **交付复核**：Leader 可验证持久化报告和对应 PR。推荐先验证、确认原会话停工、显式释放并回读，再按审批合并。PR 创建或会话失联均不能代替释放。
- **权限与同步试点**：[服务端 Broker](token-broker/README.md)已有离线测试，[本地同步](registry-sync/README.md)可重放导出事件。两者均未在本轮作为托管服务验收。
- **原生子议题**：适配器可读取关系。[写入演示](SUB-ISSUE-LIVE-VALIDATION.md)由协作者直接调用 GraphQL，在同一个可丢弃仓库中完成。
- **操作入口**　使用 [CLI](INSTALL-GUIDE.md) 核对授权项目。独立 Web 已停止交付，升级前请阅读[迁移说明](decisions/ADR-0011-desktop-cli.md)。[桌面端](v3-desktop/D01.zh-CN.md)和[两机验收](V1-DEVICE-ACCEPTANCE.md)另行验证。
- **额度**　V1 派单依赖手动登记的剩余额度。[V3 桌面端](v3-desktop/D02.zh-CN.md)可只读核对选定实例的可见窗口，缺测保持未知。本地估算仅供参考。有效读数 ≤15% 时 `leader-status` 建议暂停。缺少重置时间、到达重置时间、观测时间冲突或读数未知时需人工核实，不自动暂停、恢复或改派。
- **Windows 宿主**　[后台启动与重建](sync-host/README.md)已用合成数据验证。常驻 Worker 在实际断网后恢复轮询，现场覆盖范围见下文。

## 可选扩展与验收范围

受监督的 [Goal 执行](GOAL-LIFECYCLE.zh-CN.md)保留 RUN 和 DELIVER 确认。#51 的[同机自动交付](AUTO-DELIVERY.zh-CN.md)要求单独授权、本机清单、`auto_delivery` 和显式启动。Leader 可依 GSD 派单，Worker 执行 Goal、测试和交付，独立验收发现缺陷后可创建返工单。合并前逐个确认完整 SHA 和停工会话，回读合并、释放及 CI 后再写入验收结果。

[#265 同机记录](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8197769253)覆盖 Windows 私有双仓、交接与推送前恢复。[受监督演练](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8262895377)已验证原线程执行中断和恢复。两机与候选版全套验收仍需独立记录。

## 升级与恢复注意事项

后续主线新增[历史交接取消回执](HISTORICAL-CANCELLATION.zh-CN.md)。管理仓出现 `owner_cancelled` 后，无法识别该原因的旧客户端须停止写入。升级前后保留完整事件历史。原冻结版本的实测不覆盖此变更。

1. 按 [README](../README.md) 准备 Python 3.11 或 3.12 环境。先在独立测试项目复核[协议迁移步骤](OUTCOME-WORKFLOW.md#protocol-migration)，保留旧事件 ID 和顺序。新项目默认暂停派单。按[安装指南](INSTALL-GUIDE.md)为设备登记选择 JSON。已有项目保留原配置与唯一登记表，禁止重新初始化。
2. 核实当前身份、项目范围及未释放的租约。遇到未知会话、分支漂移或交付证据缺失时停止接续，保留原始记录，交由 Leader 核对。
3. [合并后释放修复](https://github.com/weiyuzzz/multi-agent-development-kit/pull/159)已合入，[独立演练](https://github.com/weiyuzzz/multi-agent-development-kit/issues/22#issuecomment-7682003963)由 Leader 确认已释放。保留源分支和已审 SHA。遇到失败先核实远端记录，不补写历史，不凭合并状态释放。
4. 升级前保存原版本、配置和事件版本。需要回退时先暂停新增派单，核对在途会话和未释放租约。仅在旧版兼容当前事件格式时恢复旧应用与配置，从权威事件重建缓存并比对最后事件及租约；不兼容时保持暂停并交由维护者处理。不得回滚或删除已发布的事件。
5. 手动 CLI 使用用户绑定的权限。遵守[安全基线](SECURITY.md)，不要把凭证写入仓库、日志或交接报告。并发发布后应对账，重复评论不能视作新的派单。

## 已知限制与尚未承诺的能力

**Windows 10 断网与恢复**　[整机断网测试](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8275522234)期间远端没有新增事件。[有新增事件的对照](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8275041027)只隔离了监听进程。依据[本轮范围决定](https://github.com/weiyuzzz/multi-agent-development-kit/issues/30#issuecomment-8285142313)，整机离线期间新增真实事件的补读与去重已裁减，未验证，不计通过。[Windows 10 整机重启登录](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8290666735)同样已裁减，未验证，不计通过。重连后应核对事件区间、游标和重复通知。

本轮 Windows 现场仅覆盖 Windows 10。Windows 11 及专属透明材质未验证。Windows 桌面主进程曾出现退出等待超过 15 秒的情况，详见 [#471](https://github.com/weiyuzzz/multi-agent-development-kit/issues/471)。
安装升级、长时间运行与双机稳定性仍待桌面专项验收。

所有者将 [App 安装令牌验证与迁移](https://github.com/weiyuzzz/multi-agent-development-kit/issues/19#issuecomment-7682315924)及[第二产品 Skills 验证](https://github.com/weiyuzzz/multi-agent-development-kit/issues/19#issuecomment-7682254524)移至 V2。当前 PAT 与协作者方案限所有者试用。跨仓子议题写入和在线全局暂停仍需证据或范围裁决。全局管理操作归 V2。第二种 Agent 产品待选定。

V1 不承诺通用远程唤醒。V2 的授权[单次拉取](registry-sync/README.md)仍需独立验证持续同步和告警。V3 桌面端的额度观测不授权派单或自动恢复。最终发布前应按候选提交更新这些限制、测试结果和审批记录。
