# V1 验收证据增补 01

**建议继续暂缓发布。** 本次按 [#19 派单](https://github.com/weiyuzzz/multi-agent-development-kit/issues/19#issuecomment-7681799258)
复核 [#167 清单](https://github.com/weiyuzzz/multi-agent-development-kit/blob/f2034db08239b8f45d5cc24e43b6f493b6beba16/docs/V1-RELEASE-CHECKLIST.md)
与 [#30 放行要求](https://github.com/weiyuzzz/multi-agent-development-kit/issues/30)。
2026-12-13 固定 [main 900bea6](https://github.com/weiyuzzz/multi-agent-development-kit/commit/900bea68e711d039bee93abf9b31a6410febf5bf)。
本批只增补文档和一项离线测试。下表“基线外”按提交是否纳入该 SHA 判断，后续合并不能追溯改变本次结果。

## Evidence

| #19 顺序 | 本次可复核的证据 | 放行缺口与下一步 |
|---|---|---|
| 20 文档 | [MVP 对齐记录](https://github.com/weiyuzzz/multi-agent-development-kit/issues/20#issuecomment-7608457179) | 已满足原任务。最终版本说明仍归 #30。 |
| 21 夹具 | [验收记录](https://github.com/weiyuzzz/multi-agent-development-kit/issues/21#issuecomment-7608457668) · [操作手册](LIVE-GITHUB-ACCEPTANCE.md) | 已满足夹具范围。真实演练单独核对。 |
| 22 协作 | [双设备交接](https://github.com/weiyuzzz/multi-agent-development-kit/issues/22#issuecomment-7657515798) · [独立演练核对](#delivery) | 阻塞。缺同一派单的完整停工与释放回读，不能拼接两轮记录。 |
| 23 权限 | [所有者延期决定](https://github.com/weiyuzzz/multi-agent-development-kit/issues/23#issuecomment-7681549353) · [协作者同仓操作](SUB-ISSUE-LIVE-VALIDATION.md) | 缩减范围达标。真实 App 延后，跨仓写入无实证。#30 仍列 App 实测，需所有者确认如何处理该差异。 |
| 24 Broker | [签发及拒绝测试](../tests/token_broker/test_server.py) · [信任边界](decisions/ADR-0010-token-broker.md) · [未决事项](https://github.com/weiyuzzz/multi-agent-development-kit/issues/24#issuecomment-7681566350) | 本机含签名共 55 项通过。无授权安装，不能确认真实缩权响应。清单可信来源、轮换、跨进程撤销与持久审计待安全评审。 |
| 25 登记同步 | [#164](https://github.com/weiyuzzz/multi-agent-development-kit/pull/164) 已纳入本基线。[本地登记](../tests/test_global_registry.py) · [组合复验](#replay) | 登记、同步、引擎各有证据。仍缺真实多项目源到全局登记的持续同步、超时告警及暂停操作审计。 |
| 26 Windows | [Windows 回执](https://github.com/weiyuzzz/multi-agent-development-kit/issues/26#issuecomment-7680991283) 显示删除第 0 代后重建第 1 代，游标 3，报告一致。[本地进程测试](../tests/sync_host/test_process.py#L119-L163) | [#156](https://github.com/weiyuzzz/multi-agent-development-kit/pull/156) 在基线外。此机为 Linux，缺候选 Windows 宿主断网期间真实增量、重启追赶与去重回读。 |
| 27 Web | [访问隔离与撤权](https://github.com/weiyuzzz/multi-agent-development-kit/blob/a85546d89f4a28a50b978043689295c755f12de1/tests/web_access/test_web_access_policy.py) · [#165 回执](https://github.com/weiyuzzz/multi-agent-development-kit/issues/27#issuecomment-7681763376) | 基线外的 #165 也仅为回环只读。缺独立登录、管理员专属成员和 Leader 变更及可追溯撤权。 |
| 28 总览 | [#166 三档截图与 HTTP 实测](https://github.com/weiyuzzz/multi-agent-development-kit/issues/28#issuecomment-7681747100) · [视图测试](https://github.com/weiyuzzz/multi-agent-development-kit/blob/555f4356a06cfad8c2e899d2496f7e5fbf57625f/tests/overview/test_browser.py) | 基线外。合成快照只证明界面行为，需接入 #27 真实授权并回读管理操作。 |
| 29 Skills | [Mac 与云端记录](SKILL-PLATFORM-VALIDATION.md) · [Leader 裁决](https://github.com/weiyuzzz/multi-agent-development-kit/issues/29#issuecomment-7681518125) | 两种环境均为 Codex。需所有者接受环境口径或第二产品用相同候选版本复测。 |
| 30 放行 | [构建与复验](#checks) · [发布说明草稿](https://github.com/weiyuzzz/multi-agent-development-kit/blob/f2034db08239b8f45d5cc24e43b6f493b6beba16/docs/V1-RELEASE-NOTES.md) | 缺同版端到端与安全签核、最终文档及所有者批准。保留 V2 自动化和 V3 调度边界，不打标签。 |

## Delivery

[公开派单](https://github.com/weiyuzzz/madk-live-business/issues/7#issuecomment-7681237718)
与 [PR #8](https://github.com/weiyuzzz/madk-live-business/pull/8) 的报告对应
`asg_7319e206c3da`、`cloud-codex-01-issue7-01`、`drill/add-farewell`。
PR 的 head 与报告 checkpoint 均为
[`2c544db4e7e9187d68c5b7b2c1db1b5b5b75625e`](https://github.com/weiyuzzz/madk-live-business/commit/2c544db4e7e9187d68c5b7b2c1db1b5b5b75625e)，
合并时间为 2026-12-13 22:07:04 UTC。报告中的 10 项测试为该轮记录。

[#158](https://github.com/weiyuzzz/multi-agent-development-kit/issues/158) 记载先持久化、再核验合并、最后释放失败。
[#159 修复回执](https://github.com/weiyuzzz/multi-agent-development-kit/issues/158#issuecomment-7681433414)
是另一个派单的回归测试，未纳入基线。[旧 Windows 链](https://github.com/weiyuzzz/multi-agent-development-kit/issues/22#issuecomment-7681099725)
止于修订 11，原会话停工未知。需验收 Leader 在授权环境提供脱敏的同一派单交付、确切停工、显式释放事件及租约回读。此次未访问私有验收库或补写历史。

## Replay

[新增测试](../tests/test_v1_evidence.py#L35-L101) 把真实 ProtocolEngine 生成的合成事件送入临时 SQLite UsageIndex。
共用账号在 alpha 和 beta 各持有一把租约。alpha 第二个 Reserved 和第二个 Active 均被拒，额外任务仍为 Ready。
标记索引离线并令 alpha 会话变为 Unknown，重开索引，两把租约都在，预留未启动。
申请暂停并交接 beta 后，旧索引仍显示两把，暂停不能完成。两项目各重放两次后，索引与引擎均仅保留 alpha 原租约。
[另一测试](../tests/test_protocol_engine.py#L282-L333) 验证两边都交接后才完成暂停。此处交接为内存模拟。

- [同步演示](registry-sync/demo.py) 实测游标 4 离线，提交间中断后缺修订 5，补齐后额度未知、租约仍在，重建结果一致。
- [宿主演示](sync-host/registry_demo.py) 实测 alpha 先为 4/4，离线时 applied 和 rejected 均为 0。缺 5 时为 4/7，恢复到 7/7。百分比由 64 变为未知，tokens 仍为 120。重复重放未改变项目视图。

## Protocol

按[协议首节](PROTOCOL-CONFORMANCE.md)的 15 项原序。以下是组件证据。各行最后一列均为待补的发布条件。

| 项 | 证据 | 仍缺 |
|---|---|---|
| 1 | [Leader 0.3.0](../skills/leader/SKILL.md) 与 [Worker 0.2.0](../skills/worker/SKILL.md) 声明同一 2.0-draft，[派单 Schema](../schemas/assignment-packet.schema.json) 为 1.0 | 同版双方实际启动与读版本记录 |
| 2–3 | [本轮公开派单](https://github.com/weiyuzzz/multi-agent-development-kit/issues/19#issuecomment-7681799258) · [演练关联](#delivery) | 同次实测的账号、项目、Agent、Session、派单和租约 ID 全链 |
| 4–6 | [双项目与冲突](../tests/test_v1_evidence.py#L35-L64) · [补录](#replay) | 已部署组件并行执行与断开全局索引后的项目权威回读 |
| 7–8 | [离线和未知状态](../tests/test_v1_evidence.py#L66-L78) | 真实宿主停联时无自动唤醒、无自动释放的事件对照 |
| 9–10 | [推送及双处报告测试](../tests/test_github_adapter.py#L836-L880) · [公开交接](https://github.com/weiyuzzz/multi-agent-development-kit/issues/28#issuecomment-7681767951) | 同一候选环境的项目历史与 Issue 标记脱敏比对 |
| 11 | [停工与明确释放](../tests/test_protocol_engine.py#L160-L178) · [实测缺口](#delivery) | Leader 释放成功及回读 |
| 12 | [返工不抢占](../tests/test_protocol_engine.py#L335-L349) | 服务端返工前后队列、派单和租约不变证据 |
| 13 | [实跑命令和结果](#checks) | 候选版真实演练的测试报告 |
| 14 | [来源和隔离](../tests/registry_sync/test_sync.py#L67-L107) · [零值和未知](../tests/registry_sync/test_sync.py#L134-L151) | 真实观测的来源、单位、置信度、观测及接收时间 |
| 15 | [跨项目拒绝](https://github.com/weiyuzzz/multi-agent-development-kit/blob/a85546d89f4a28a50b978043689295c755f12de1/tests/web_access/test_web_access_policy.py#L74-L130) | 真实双项目越权读写拒绝、日志脱敏和管理员审计 |

## Checks

在 Debian 13、Python 3.12.14 的独立虚拟环境执行，开发依赖外安装 cryptography 51.0.1 和 Playwright。首次运行基线原有非 live 套件 1322 通过。加入上面的组合测试后按下列命令复验。各专项与全量重叠，不能相加。

```sh
python -m pip install -e '.[dev,yaml]' cryptography playwright
python -m compileall -q src tests
python -m pytest -q -rs -m 'not live'
python -m pytest -q -rs
python docs/registry-sync/demo.py
python docs/sync-host/registry_demo.py
```

| 追加到 `python -m pytest -q -rs -m 'not live'` 的路径 | 通过 |
|---|---:|
| `tests/test_v1_evidence.py tests/test_protocol_engine.py tests/usage_index` | 36 |
| `tests/test_global_registry.py tests/registry_sync tests/test_quota.py` | 29 |
| `tests/token_broker` | 55 |
| `tests/sync_host` | 36 |
| `tests/web_access tests/web_read_api` | 132 |
| `tests/test_delivery.py tests/test_github_adapter.py tests/test_outcome_context.py` | 132，另有 6 个子测试 |

编译通过。非 live 套件 1323 通过、26 子测试通过、1 跳过、1 未选中。完整套件 1323 通过、26 子测试通过、2 跳过。Linux 跳过 Windows PowerShell 入口；真实 GitHub 验收未启用。本批未执行 live 测试、生产部署或自动认领。

[旧基线 a962e5b 的 CI](https://github.com/weiyuzzz/multi-agent-development-kit/actions/runs/49172905988) 最终 6/6 成功。
[本次基线 900bea6 的 CI](https://github.com/weiyuzzz/multi-agent-development-kit/actions/runs/49173382151)
同样 6/6 成功。Ubuntu、macOS、Windows 各覆盖 Python 3.11 和 3.12。该矩阵仅证明两个指定提交的自动化结果，不覆盖本增补分支、Windows 服务实地恢复或正式发布候选。
