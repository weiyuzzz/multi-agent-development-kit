# 减仓评估与合并阶段对账

| 评估口径 | 结论 |
| --- | --- |
| 范围 | [#51 登记的第 4 步][plan] · [#280][task]。仅评估 live 验收仓对与全局注册仓。2026-12-28 14:21 UTC 只读快照，工具包基线 [87c8c3b][base]。 |
| 建议 | 保留验收仓对，暂缓裁定全局注册仓的实体去留。当前没有证据充分的可减仓项。本次归档、合仓、迁移均为 0。 |
| 证据限度 | GitHub 元数据反映查询时的状态。历史验收证明曾使用，开放项和提交日期不能证明持续运行。私有仓只记角色与结构，不披露访问配置、人员或记录内容。 |

## 逐仓评估

| 对象与用途 | 使用证据 | 未知项 | 建议与复查条件 | 待所有者裁决 |
| --- | --- | --- | --- | --- |
| live 私有项目仓。保存验收的派单、会话、交接与事件历史。 | [双机验收记录][partial]确认曾用独立身份和双仓夹具，结果为部分通过。快照中仓库未归档，默认分支最近提交日期为 12 月 13 日，项目配置及事件、派单、会话、交接目录可见。 | 当前轮询或写入频率、旧会话是否全部停工及租约是否逐项释放未知。不能从默认分支日期推断停用。 | 与业务仓配对保留。先按[历史缺口][gaps]逐项核对停工、释放和审计保留要求，再评估能否退役。 | 后续实机与完整闭环是否继续使用此项目仓，谁负责核对旧事件和确定留存期限？ |
| live 公开业务仓。承载合成 Issue、分支、检查点和 PR，验证跨仓定位及协作者权限。 | [子任务写入回读][sub]、[已合并 PR #8][pr8] 证明历史使用。默认分支最近提交日期为 12 月 26 日，夹具标记仍在。查询时有 3 个开放 Issue 和 3 个开放 PR，分别为 [#3][i3] / [#4][p4]、[#20][i20] / [#21][p21]、[#22][i22] / [#23][p23]。 | 三组各自的验收与保留结论、后两组关联的项目仓及下一轮复用安排未知。不能据此推定私有仓也有同期写入。 | 保留。逐组核对检查点和处置决定，确认没有脚本依赖原路径，再与项目仓一起复评。[手册][live]要求两个独立目标，合并会失去跨仓权限测试条件。 | 哪些开放项仍用于复验？是否保留公开夹具作为后续明确授权的目标？本表不代替逐项审批。 |
| 全局注册仓。私有账号与设备登记、账号生命周期、额度观测历史及跨项目占用索引。项目租约仍以项目事件为准。 | [架构权威表][arch]与[仓库布局][layout]定义职责。[本地登记][registry]、[离线同步][sync]与[#25 交接][report]证明实现和演示。按布局示例名在当前所有者命名空间查询返回 404。 | 示例名无法定位实际实例。其他名称、组织或私有本地检出均未排除。真实部署、活跃消费者、最近同步与恢复演练未知。 | 保留独立权威边界，暂缓实体处置。先取得脱敏实例标识、最近同步和消费者清单。若确认从未部署，记录为未部署，无实体可归档。若已部署，复核依赖和恢复证据后另议。 | 是否已有指定权威实例？由谁确认跨项目读写、审计与恢复责任？不得以示例或本地演示代替确认。 |

## 五单对账

| 步骤 | 子单与交付 | 只读核对结果 |
| --- | --- | --- |
| 1 · 工具包地基 | [#271][a] · [#272][pa] | 已合并 e3de716。模板、只读检查与知识归属。 |
| 2 · 清单与接班字段 | [#273][b] · [#274][pb] | 已合并 4ab43a3。清单绑定原派单，接班字段向后兼容。 |
| 2 · 开工与释放 | [#275][c] · [#276][pc] | 已合并 12c4807。项目冒烟与释放前四项检查，保留人工确认。 |
| 3 · 单仓联合试点 | [#277][d] · [#278][pd] | 已合并 87c8c3b。[全新 Worker 记录][pilot]显示根检查零问题、启动 2 项通过、隔离协议 15 + 3 项通过。该轮全量 1891 项通过、6 项跳过。 |
| 4 · 本表 | [#280][task] | 快照时已建单，尚未提 PR。最终提交、测试、CI 与交付状态以子单回写为准。 |

| 汇报项 | 截至快照的本阶段结果 |
| --- | --- |
| 结论 | 收敛。五单对应四步。工具包全仓当时开放 24 个 Issue、0 个 PR，以下仅统计本阶段五单。 |
| 已合并 | 4 个 PR。对应 4 个 Issue 均为开放待验收，合并不等同于关闭。 |
| 已交付待审 | 快照时 0 个 PR，第五单在编。 |
| 等 CI | 快照时 0 个开放 PR。未提交的检查不计为通过。 |
| 等所有者 | 三行处置问题待裁决。实机、真实派单与完整闭环仍延期，隔离证据不抵扣。实际 token 和人工耗时未知。 |
| 下一步 | 评审本表，按子单核对验收证据。未获另行批准不执行仓库变更，不启动阶段四。 |

[plan]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/51#issuecomment-8129412875
[task]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/280
[base]: https://github.com/weiyuzzz/multi-agent-development-kit/commit/87c8c3b32634fef7b2815f875728fba8c22fe40f
[partial]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/22#issuecomment-7657515798
[gaps]: V1-EVIDENCE-01.md
[sub]: SUB-ISSUE-LIVE-VALIDATION.md
[live]: LIVE-GITHUB-ACCEPTANCE.md
[arch]: ARCHITECTURE.md#2-authority-map
[layout]: GITHUB-REPOSITORY-LAYOUT.md
[registry]: GLOBAL-REGISTRY.md
[sync]: registry-sync/README.md
[report]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/25#issuecomment-7681676641
[pilot]: exec-plans/completed/277-pilot.md
[pr8]: https://github.com/weiyuzzz/madk-live-business/pull/8
[i3]: https://github.com/weiyuzzz/madk-live-business/issues/3
[p4]: https://github.com/weiyuzzz/madk-live-business/pull/4
[i20]: https://github.com/weiyuzzz/madk-live-business/issues/20
[p21]: https://github.com/weiyuzzz/madk-live-business/pull/21
[i22]: https://github.com/weiyuzzz/madk-live-business/issues/22
[p23]: https://github.com/weiyuzzz/madk-live-business/pull/23
[a]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/271
[pa]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/272
[b]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/273
[pb]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/274
[c]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/275
[pc]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/276
[d]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/277
[pd]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/278
