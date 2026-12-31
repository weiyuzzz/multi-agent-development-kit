# V1 合并后证据回读 · #175

**暂缓发布，供所有者试用。** 2026-12-13，核验 [main e7028c1][base]。
[原清单][check]和[增补 01][prior]保留各自的历史基线。下文只更新证据，
不把合并、CI 成功或试用许可折算成发版批准。

## #19 逐项回读

| 项目 | 本次核验 | 仍缺或已裁定的边界 |
| --- | --- | --- |
| #20 文档 | [#31 回执][20]，原 MVP 对齐完成 | 最终版本文档归 #30 |
| #21 夹具 | [#32 回执][21]、[双仓手册](LIVE-GITHUB-ACCEPTANCE.md)，夹具完成 | 夹具本身不证明真实执行 |
| #22 协作 | [Leader 已确认独立演练闭环][22]，见下文 | 旧链取消，不补写。释放依据为公开回执，未独立读取另一项目的私有事件 |
| #23 权限 | [同仓协作者写入](SUB-ISSUE-LIVE-VALIDATION.md)达到裁减范围 | [所有者指定 App 安装验证及迁移归 V2][app]。未证明跨仓、跨组织写入 |
| #24 Broker | [#162][162] 基础实现和[签名、拒绝、撤销测试](../tests/token_broker/test_server.py)在本版可用 | 试用保留 PAT 与协作者方式。不能据此宣称真实安装或生产 Broker 验收通过 |
| #25 登记 | [#164][164] 已合并。[双项目重放](../tests/test_v1_evidence.py)与[暂停测试](../tests/test_protocol_engine.py#L282-L333)可复验 | 真实多项目连续同步、过期告警、全项目暂停审计仍缺 |
| #26 Windows | [#156][156] 已合并，后台心跳、断点与 SQLite 重建有测试和[实机回执][win] | 缺真实远端断网增量追赶，详见下文 |
| #27 API | [#165][165] 已合并，[五个 GET 接口](https://github.com/weiyuzzz/multi-agent-development-kit/blob/a85546d89f4a28a50b978043689295c755f12de1/docs/web-read-api/status.md)支持宿主授权及撤权 | 无独立生产登录、管理员专属写入和撤权审计 |
| #28 总览 | [#166][166] 已合并，[原浏览器证据][ui]及[HTTP 与总览对照](../tests/test_v1_readback.py) | 合成快照可复核，页面未直接消费 HTTP 接口，真实管理操作闭环仍缺 |
| #29 Skills | [Mac 与云端两个 Codex 环境](SKILL-PLATFORM-VALIDATION.md)有任务记录 | [所有者将第二产品验证移至 V2][owner]，不能宣称已验证两种产品 |
| #30 放行 | [#167][167]、[#169][169] 已合并。下文逐项核对 | [所有者明确暂不发布][owner]，试用反馈和修复后重新核验 |

## 真实释放

[演练派单][packet]、[业务 PR #8][pr8] 的 JSON 报告及 HEAD 对应
`asg_7319e206c3da`、`cloud-codex-01-issue7-01`、`drill/add-farewell` 和
`2c544db4e7e9187d68c5b7b2c1db1b5b5b75625e`。PR 于 22:07:04 UTC 合并。
[#158][158] 记录先持久化、核验，再合并导致关闭 Issue 后无法释放。
[#159][159] 已合入 ccc4b91，[回归测试](../tests/test_delivery.py#L206-L248)
检查合并后释放和证据不匹配拒绝。[Leader 回读][22]确认随后通过
`release-delivery` 释放。此次以该回执更新 #22 结论。没有直接核验原始
`lease.released` 事件或独立停工证明。旧 Windows 演练和本次演练不拼接。
[#168][168] 的跨仓交接修复也不能代替释放证据。

## 恢复与 Web 读取

- [Windows 10 回执][win]记录模拟数据删除第 0 代、重建第 1 代、游标 3、
  报告一致。合并后[后台用例](../tests/sync_host/test_process.py#L332-L363)
  覆盖离线排队、启动器退出后心跳、拒绝重复启动、追赶和丢库恢复。
  [崩溃与重放](../tests/sync_host/test_process.py#L119-L215)覆盖导入后未确认即退出。
  [Windows 3.11][w11] 和 [3.12][w12] 的整套日志各为 1388 通过、3 跳过、
  32 子测试通过。日志未逐例列名。真实远端恢复仍需对照断网期间事件区间、
  重启前后游标、重复数和最终报告。
- [同一快照对照测试](../tests/test_v1_readback.py)在两个合成项目放置相同派单 ID，
  用一个 Leader 的授权分别读取回环 HTTP 和进程内 ReadAPI 渲染的 HTML。
  从 active 改为 blocked 后，汇总、详情和重生成页面一致。跨项目与撤权后
  HTTP 均为 403，未触发数据加载，HTML 拒绝渲染。页面仍是[独立快照](https://github.com/weiyuzzz/multi-agent-development-kit/blob/a85546d89f4a28a50b978043689295c755f12de1/docs/overview/README.md)，
  无自动刷新。此项不能代替独立登录、真实双项目授权和管理员操作后回读。

## 安全复核笔记

| 边界 | 已查的控制 | 仍需安全负责人签核 |
| --- | --- | --- |
| 凭据与 Broker | [安全基线](SECURITY.md)、[ADR-0010](decisions/ADR-0010-token-broker.md)及测试核对路由分权、拒绝未授权操作、签名、撤销和脱敏 | PAT 权限可能跨项目，客户端角色检查不能限制直接仓库写入。试用限受信协作者，需核实最小权限、轮换与泄漏响应 |
| 隔离与登录 | [授权测试](https://github.com/weiyuzzz/multi-agent-development-kit/blob/a85546d89f4a28a50b978043689295c755f12de1/tests/web_access/test_web_access_policy.py#L74-L203)及[HTTP 测试](https://github.com/weiyuzzz/multi-agent-development-kit/blob/a85546d89f4a28a50b978043689295c755f12de1/tests/web_read_api/test_project_status_http.py)覆盖作用域、过期、伪造输入和失败隐藏 | 宿主提供身份。缺登录提供方决策、会话保护、滥用防护、恢复与管理员独占成员及 Leader 变更 |
| 审计与恢复 | [交付测试](../tests/test_delivery.py)和[事件日志约束](GITHUB-ADAPTER.md)可关联操作者与派单 | 缺独立持久审计、跨进程撤销及端到端拒绝记录。正式复验须记录角色、时间、操作、结果和关联 ID，排除凭据及响应正文 |

## 协议 15 项

沿用[协议清单](PROTOCOL-CONFORMANCE.md)原序与[逐项测试索引](V1-EVIDENCE-01.md#protocol)。
下表标明实证层次。未满足的候选环境要求仍视为发布阻塞，除非所有者另行裁减。

| 项 | 已核证据 | 待补 |
| --- | --- | --- |
| 1 版本 | 两份 Skill 同为 2.0-draft 协议 | 同版双方启动记录 |
| 2 稳定 ID | #22 派单、Session、SHA 可关联 | 同轮账号与租约 ID 原始对照 |
| 3 限定派单 | [#175 原包][175]及本轮 mac context 通过 | 最终候选版双角色复核 |
| 4 容量 | [合成拒绝重复 Active、Reserved][multi] | 真实并发记录 |
| 5 跨项目 | [共享账号双项目并行][multi] | 服务端同项目冲突对照 |
| 6 使用索引 | [离线保留、重复重放][multi] | 真实失联时项目权威回读 |
| 7 预留 | [离线不启动][multi] | 真实会话恢复授权 |
| 8 Unknown | [超期不释放][multi] | 实机停联与租约前后比对 |
| 9 推送 | [业务 PR HEAD][pr8] 匹配报告 | 最终版本复查 |
| 10 双处交接 | 本次将 [#52 交接][handoff] JSON 与本项目管理库报告比对相等，事件 checkpoint 一致 | 仅作机制旁证，不将 #52 计入 V1 |
| 11 显式释放 | [#22 独立演练][22] 由 Leader 确认 | 如需独立审计，补同链脱敏事件及停工凭据 |
| 12 返工 | [不抢占测试](../tests/test_protocol_engine.py#L335-L349) | 服务端队列和租约对照 |
| 13 测试回报 | [演练报告][pr8]和下列本地记录 | 最终候选版复测 |
| 14 额度 | [未知、零值与来源](../tests/registry_sync/test_sync.py) | 实际来源、单位、置信度和时间戳 |
| 15 隔离 | 本次双项目只读拒绝 | 真实越权写拒绝及审计 |

## #30 八项放行条件

1. **协议覆盖，部分。** 15 项均有证据或明确缺口，未完成同版真实服务验收。
2. **真实协作与 App，范围已调整。** #22 有 Leader 回执。[App 归 V2][app]，保留原要求偏差。
3. **安全，阻塞。** 上述复核为技术笔记，缺正式安全评审结论。
4. **Windows，部分。** 本机合成恢复已有证据，真实远端离线追赶未验。
5. **CI，本快照通过。** [push 运行 49178573651][ci] 对应 e7028c1，Ubuntu、Windows、macOS 各 Python 3.11 与 3.12 六项均成功。变更 SHA 后须重查。
6. **文档，阻塞。** [README](../README.md) 和 [CHANGELOG](../CHANGELOG.md) 仍以 V0.2 为基线。[发布说明](V1-RELEASE-NOTES.md)为草稿。[路线图](ROADMAP.md)仍需对齐 #22 和所有者裁定。
7. **范围，已区分。** [收敛决定][scope]保留 V1 边界。第二产品和 App 迁移归 V2。已有扩展演练不替代 V1，智能调度留待 V3。
8. **批准，阻塞。** 所有者先试用，修复后再决定。未发布或打标签。

## 本轮复验

Mac Darwin、Python 3.11，e7028c1 加本 PR 的对照测试。使用隔离依赖
cryptography 和 Playwright。以下命令覆盖重叠，不累加。

~~~sh
python -m compileall -q src tests
python -m pytest -q -rs tests/test_v1_readback.py tests/test_v1_evidence.py tests/test_delivery.py tests/token_broker tests/web_access tests/web_read_api/test_project_status_http.py tests/overview tests/sync_host tests/test_protocol_engine.py tests/registry_sync
python -m pytest -q -m 'not live' -rs
~~~

编译通过。专项 212 通过、2 跳过。离线全量 1388 通过、3 跳过、1 未选择、
32 子测试通过。跳过 Windows PowerShell、Windows 后台入口与可选系统 Chromium。
另指定已有 Chromium 159 尝试浏览器用例时，macOS 沙箱拒绝 Mach 服务注册
（bootstrap_check_in，1100），启动失败。本轮只确认 HTTP 与 HTML 对照，
未重现浏览器交互。没有运行写入型 live 演练。

### 后续提交

取证期间 main 又合入 [#157 旧链记录][157] 和 [#177 状态查询][177]。
[旧链说明][old]保留原会话未知及缺失事件的结论，并不推翻独立演练结果。
[eb76c9d 构建][ci157]六项均通过。[fb346b9 构建][ci177]取证时尚未完成，不能继承前序结果。

[156]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/156
[157]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/157
[158]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/158
[159]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/159
[162]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/162
[164]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/164
[165]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/165
[166]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/166
[167]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/167
[168]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/168
[169]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/169
[175]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/175#issuecomment-7682619045
[177]: https://github.com/weiyuzzz/multi-agent-development-kit/pull/177
[20]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/20#issuecomment-7608457179
[21]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/21#issuecomment-7608457668
[22]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/22#issuecomment-7682003963
[app]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/19#issuecomment-7682315924
[base]: https://github.com/weiyuzzz/multi-agent-development-kit/commit/e7028c158ecac93d7a2d6f126e881e5d01564f01
[check]: V1-RELEASE-CHECKLIST.md
[ci]: https://github.com/weiyuzzz/multi-agent-development-kit/actions/runs/49178573651
[ci157]: https://github.com/weiyuzzz/multi-agent-development-kit/actions/runs/49179722674
[ci177]: https://github.com/weiyuzzz/multi-agent-development-kit/actions/runs/49180179004
[handoff]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/52#issuecomment-7682149407
[multi]: ../tests/test_v1_evidence.py
[old]: https://github.com/weiyuzzz/multi-agent-development-kit/blob/eb76c9d1dbcd79808851f875489af49fb9caf9d8/docs/live-recovery/README.md
[owner]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/19#issuecomment-7682254524
[packet]: https://github.com/weiyuzzz/madk-live-business/issues/7#issuecomment-7681237718
[pr8]: https://github.com/weiyuzzz/madk-live-business/pull/8
[prior]: V1-EVIDENCE-01.md
[scope]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/19#issuecomment-7682102030
[ui]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/28#issuecomment-7681747100
[w11]: https://github.com/weiyuzzz/multi-agent-development-kit/actions/runs/49178573651/job/151285750512
[w12]: https://github.com/weiyuzzz/multi-agent-development-kit/actions/runs/49178573651/job/151285750415
[win]: https://github.com/weiyuzzz/multi-agent-development-kit/issues/26#issuecomment-7680991283
