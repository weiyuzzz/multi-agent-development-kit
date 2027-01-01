# MADK V1 发版验收清单

**暂缓发布。** 当前放行条件见[发版准备清单](RELEASE-PREP.md)。双机另见[验收记录表](V1-DEVICE-ACCEPTANCE.md)。历史结论见 [#175 合并后回读](V1-EVIDENCE-02.md)，涵盖 #22 释放回执、六项 CI、Windows 与 Web 证据，以及所有者的 V2 裁定。完整版功能清单、已知限制与发版前检查见[发版准备清单](RELEASE-PREP.md)。

## 当前复核范围

2026-12-31，[#30 冻结记录](https://github.com/weiyuzzz/multi-agent-development-kit/issues/30#issuecomment-8262112383)指定 `v1.0.0-rc.1` 的验收提交为 `60c7f7b6a7e6c4d511e0f8d279d2072f65572c9a`。以下按该提交汇总。若要纳入后续更改，须重新确定候选并按[完整 CI 规则](CI.zh-CN.md)复验。

| 核验项 | 已有证据 | 放行前仍须核对 |
| --- | --- | --- |
| 构建与安装 | [相同文件树的安装记录](https://github.com/weiyuzzz/multi-agent-development-kit/issues/30#issuecomment-8262057746)涵盖分发包、版本、暂停初始化与冒烟预检。[完整 CI](https://github.com/weiyuzzz/multi-agent-development-kit/actions/runs/53016115560)的六项 Python、Windows 桌面、范围和汇总作业均通过。[新环境复验](https://github.com/weiyuzzz/multi-agent-development-kit/issues/30#issuecomment-8275357833)覆盖暂停初始化、原生设备登记、权限回读和隔离认领预演。 | 同一 Windows 登录及私有双仓，未重装系统或更换物理设备。 |
| 同机双仓 | [派单与认领](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8262408443)、[原线程中断恢复](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8262895377)、[交付与通知去重](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8263273010)、[独立检出评审与停工确认](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8263512869)、[释放回读和合并验收](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8275041027)已完成。 | 此次单项验收通过，计划累计 2/2。保留所有者安全签核和其余协议项。 |
| Windows | [隔离重连](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8263738170)先验证已有交付的补读。[再次断网](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8275041027)期间管理仓新增一条真实释放事件，恢复和重启后均追平，未重复通知。 | [后台轮询](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8275419852)和[整机断网恢复](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8275522234)已实测。依据[本轮范围决定](https://github.com/weiyuzzz/multi-agent-development-kit/issues/30#issuecomment-8285142313)，整机离线期间新增真实事件的补读与去重已裁减，未验证，不计通过。[Windows 10 整机重启登录](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8290666735)同样已裁减，未验证，不计通过。双机转 #288。 |

[协议逐条复核](#协议逐条复核)保留 15 项证据要求。[多代理独立安全审查](V1-SECURITY-REVIEW.md)针对后续主线，须与原冻结版本区分。所有者安全签核、其余限制裁决及最终发布批准仍待完成。

## 原始核验快照

2026-12-13 对照 [#19 的交付顺序][19] 核对 [main 快照 a962e5b][base]。
以下为历史 11 项对照。当前放行以 #30 及发版准备清单为准。撤销和迁移均不计为完成。
本次 [#30 派单][packet] 只准备文档和[发布说明草稿](V1-RELEASE-NOTES.md)。
后续 PR 的结果须在新的候选提交上复核。下表中的开放 PR 不计入此快照。

## #19 的 11 项验收

| 顺序与任务 | 裁定 | 已核证据与下一步 |
| --- | --- | --- |
| 1 · [#20 文档对齐][20] | 完成 | [合并记录][docs] 确认 MVP 基线文档已对齐。V1 最终版本仍须按第 11 项更新。 |
| 2 · [#21 可丢弃夹具][21] | 完成 | [验收记录][fixture] 与[运行手册](LIVE-GITHUB-ACCEPTANCE.md)提供双仓夹具和清理步骤。执行结果见下一项。 |
| 3 · [#22 真实协作][22] | 阻塞 | [两端交接和 PR][live] 有实证。[旧链复核][recovery] 缺原会话停工回执及交付、释放事件。[另轮演练][158] 暴露先合并后释放失败，[修复 PR][159] 未纳入基线。须在获批演练中关联同一派单、Session、完整 SHA、持久化交付与 Leader 释放回读，不补写旧历史。 |
| 4 · [#23 权限与子议题][23] | 限定范围达标 | 按[所有者决定][decision]和[实测记录](SUB-ISSUE-LIVE-VALIDATION.md)，协作者完成同仓添加、改挂、移除。真实 App 安装验证延后，跨仓写入无证明。请所有者在 #30 确认豁免适用范围。 |
| 5 · [#24 Token Broker][24] | 部分完成 | [已合并实现][162]、[边界说明](token-broker/README.md)及[未决事项][broker]。需审查可信安装清单、权限分离、轮换、进程间撤销及持久审计。离线签名成功不能证明生产授权。 |
| 6 · [#25 全局登记与同步][25] | 部分完成 | [离线投影](registry-sync/README.md)已支持导出事件，[登记 PR][164] 另待评审。需验证跨项目重放、离线补录、过期索引告警和全项目租约释放后才完成暂停。 |
| 7 · [#26 Windows 宿主][26] | 部分完成 | 基线为[本地进程](sync-host/README.md)。[Windows 报告][win]在 [PR #156][156] 上以合成数据重建 SQLite。候选版仍需真实离线、重启和断点追赶，核对游标、重复数和恢复前后内容。 |
| 8 · [#27 浏览器身份][27] | 取消 | 核心角色隔离与撤权转 #25。 |
| 9 · [#28 管理面板][28] | 取消 | 独立界面退出。原 #246 双机验收转 #288。 |
| 10 · [#29 两平台 Skills][29] | 延期 | 等所有者选定第二产品后按[实地报告](SKILL-PLATFORM-VALIDATION.md)复查。 |
| 11 · [#30 整体验收][30] | 阻塞 | 下表仍有缺口。须由负责人汇总同一候选 SHA 的端到端演练、安全评审、CI 和最终文档，取得所有者明确批准。 |

## 协议逐条复核

编号按[协议清单](PROTOCOL-CONFORMANCE.md)首节原序。以下每组均为**发布阻塞项**，
直到候选环境有对应证据或所有者明确裁减范围。组件测试仅用于定位复验入口。

| 条目 | 现有依据 | 候选环境应留存的脱敏证据 |
| --- | --- | --- |
| 1 版本、2 稳定 ID、3 仓库限定派单 | [上下文测试](../tests/test_outcome_context.py)、[平台记录](SKILL-PLATFORM-VALIDATION.md) | 同版本角色启动记录及从项目、账号、Agent 到 Session、派单、租约的 ID 对照和原始 Issue 链接。 |
| 4 单 Active/Reserved、5 跨项目并发、6 使用索引 | [引擎测试](../tests/test_protocol_engine.py)、[索引说明](usage-index/README.md) | 同账号跨项目并行成功，同项目第二 Active 和第二 Reserved 被拒。断开索引后租约仍由各项目持有。 |
| 7 Reserved、8 Unknown、12 返工队列 | [核心协议](CORE-PROTOCOL.md) | 预留未自动唤醒，未知会话未释放，返工未抢占现有任务的事件前后对照。 |
| 9 推送检查点、10 双处交接、11 显式释放、13 测试回报 | [真实协作][live]、[交付测试](../tests/test_delivery.py) | 对照远端 SHA、Issue 报告和项目事件，保留实际测试结果。建 PR 后仍持有租约，确认准确会话停工后由 Leader 释放并回读。 |
| 14 额度来源与未知值 | [额度测试](../tests/test_quota.py) | 核对来源、单位、置信度、观测与接收时间。缺测显示未知，不凭空估算。 |
| 15 项目隔离 | [本地访问模型](monitoring/CONTRACT-ALIGNMENT.md)、[安全基线](SECURITY.md) | 以两个项目实证越界读写均被拒，日志不含凭证，管理员操作可追溯。 |

## #30 放行前复查（原始快照）

- **安全评审**：按[权限矩阵](GITHUB-APP-PERMISSIONS.md)核对 Broker、项目隔离、角色与撤权与审计边界。#30 原文仍要求真实 App 证据。#23 的延期决定需在最终验收中注明，不能把协作者权限外推到安装令牌。
- **恢复与并发**：记录 Windows 离线期间产生的事件范围、恢复游标及重复导入结果。并发评论无法保证恰好一次，先对账再重试。按第 6–9 项演示账号暂停、交接与管理员权限。
- **构建与测试**：在候选 SHA 上复核[工作流](../.github/workflows/ci.yml)的 Ubuntu、Windows、macOS × Python 3.11、3.12 六项结果。[基线 CI][ci] 仅适用于 a962e5b。取证时 Ubuntu 与 macOS 共 4 项成功，Windows 两项尚在运行，以链接中的最终结果为准。Linux 本地 Python 3.12 执行 `python -m compileall -q src tests` 通过，`python -m pytest -q -m 'not live'` 为 1307 通过、25 子测试通过、2 跳过、1 未选中。跳过项为 Windows 入口与缺少可选 cryptography 的签名测试。临时安装该依赖后单跑 `python -m pytest -q -rs tests/token_broker`，55 通过。未运行写入型 live 测试。
- **最终确认**：核对 [README](../README.md)、[路线图](ROADMAP.md)、[变更记录](../CHANGELOG.md)、协议清单、安全文档与运行手册。记录候选 SHA、各项证据、剩余例外和所有者批准链接。缺任一项则保持暂缓。V2/V3 边界见发布说明。本清单不授权打标签或发布。

[19]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/19
[20]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/20
[21]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/21
[22]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/22
[23]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/23
[24]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/24
[25]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/25
[26]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/26
[27]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/27
[28]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/28
[29]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/29
[30]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/30
[158]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/158
[156]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/156
[159]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/159
[162]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/162
[164]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/164
[base]: https://github.com/weiyuzzz/multi-agent-development-kit/commit/a962e5b9fc446ee0493bf2e4f6af8e458766fb53
[ci]: https://github.com/weiyuzzz/multi-agent-development-kit/actions/runs/49172905988
[packet]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/30#issuecomment-7681704064
[docs]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/20#issuecomment-7608457179
[fixture]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/21#issuecomment-7608457668
[live]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/22#issuecomment-7657515798
[recovery]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/22#issuecomment-7681099725
[decision]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/23#issuecomment-7681549353
[broker]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/24#issuecomment-7681566350
[win]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/26#issuecomment-7680991283
[api]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/27#issuecomment-7681628704
[ui]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/28#issuecomment-7681645862
[skills]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/29#issuecomment-7681518125
[165]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/165
