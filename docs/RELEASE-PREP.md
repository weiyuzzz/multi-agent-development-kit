# MADK 发版准备清单与已知限制

**未发布，不打标签。** 正在准备 `v1.0.0-rc.1`。起点为 [#480 合并后的主线](https://github.com/weiyuzzz/multi-agent-development-kit/commit/185929c596b3f86bf5b25e831199c70bb4704441)。
历史验收中，[#30 冻结记录](https://github.com/weiyuzzz/multi-agent-development-kit/issues/30#issuecomment-8262112383)将 [`60c7f7b6a7e6c4d511e0f8d279d2072f65572c9a`](https://github.com/weiyuzzz/multi-agent-development-kit/commit/60c7f7b6a7e6c4d511e0f8d279d2072f65572c9a) 指定为 #265 与 #30 的共同验收基线。
[完整 CI](https://github.com/weiyuzzz/multi-agent-development-kit/actions/runs/53016115560) 与[现场证据](V1-RELEASE-CHECKLIST.md#当前复核范围)只适用于该提交。后续合并即使只改文档，也不能沿用原 SHA 的放行结论。
本文不构成发版批准。正式发布仍须所有者对候选提交明确确认。历史证据基线见
[V1 合并后证据回读](V1-EVIDENCE-02.md)，原始验收口径见
[V1 发版验收清单](V1-RELEASE-CHECKLIST.md)，对外措辞草稿见
[V1 发布说明草稿](V1-RELEASE-NOTES.md)。

下表只计已合并进 main 的实现。开放 PR、本地分支和计划中的扩展一律不计入「已完成」。
日常合并只核对主线。仅在所有者明确进入最终发布准备后，才集中冻结一次最新 main，按同一 SHA 核验本表。
冻结后 main 变更会使原放行结论失效。保留历史证据，等待所有者再次确认准备发布，不自动重新冻结或重跑。

## 完整版功能清单（已合并）

### 协议与派单

- Leader/Worker 协议、稳定 ID、单 Active + 单 Reserved、返工不抢占、
  Unknown 会话不自动释放（[核心协议](CORE-PROTOCOL.md)、
  [协议清单](PROTOCOL-CONFORMANCE.md)）。
- GitHub 中心事实存储：管理仓库保存成员、派单、租约与事件；业务仓库
  保存 Issue、提交、PR 与 CI。派单守卫校验目标、范围、验收、预算与
  暂停状态，packet 与 outcome 配置不一致时拦截。
- 交付持久化与回读核验、跨仓库交付声明、合并后释放修复（#48、#158、
  #159、#163、#175）。
- Leader 一键状态查询 `leader-status`（#174），交付/handoff 事件轮询
  通知带 PR 与 checkpoint 摘要及条数上限（#51 后续，PR #189）。

### Worker 管理与自动执行（有人监督）

- 设备登记：原生凭证库与 headless 环境凭证两条路径，pending-only、
  fail-closed 校验，注册表只存 SHA-256 摘要（PR #154）。
- 常驻 Worker 试点：心跳、单任务领取互斥、去重、崩溃重启恢复（#52）；
  心跳期限在宿主、接单桥与 本地监控间对齐（#61）。
- 自动认领启用：轮询真实派单、单任务认领互斥、执行前人工确认门、
  dry-run 默认（#190，PR #191）。
- 认领后会话自动拉起：确认门后启动独立 Codex 线程、注入有界上下文、
  心跳监控与停工报告，dry-run 默认（#194，PR #197）。
- 独立会话双通道绑定（#53，PR #181）；Windows 同步宿主后台心跳、
  断点追赶与 SQLite 重建（#26，PR #156）。

### #51 可选扩展

[受监督流程](GOAL-LIFECYCLE.zh-CN.md)保留 RUN 和 DELIVER 确认。
[同机自动交付](AUTO-DELIVERY.zh-CN.md)要求受信私有双仓、单独授权的本机清单、
`auto_delivery` 和显式启动 `madk automate`。Leader 按 GSD 自动派单，
Worker 执行 Codex Goal、测试和交付。独立验收发现可复验缺陷后可派新单返工。
最终逐单确认完整 SHA 与停工会话，回读合并、释放和 CI 后才写入验收。

[#265 Windows 记录](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8197769253)
来自 #334 合并版 `f1761f2e1a8e565f2f4a2d25dc20e5e08e277bef`。
同一台机器的 C、A、B 完成私有双仓派单、交接、测试后推送前中断恢复与交付验收。
该轮未覆盖两台物理机、Goal 执行中断或缺陷返工，也不能抵扣候选版受监督演练。

### 额度

- 手动登记账号剩余额度、重置时间与来源；剩余额度 ≤15% 时
  `leader-status` 显示暂停建议；过期、缺失或冲突时提示人工核实；
  不自动暂停或恢复（#185，PR #187）。
- 额度汇总同步到管理仓库 `.madk/quota/`：只读汇总、冲突检测、
  过期重标注，全局视图过期不授权派单（PR #192）。

### 安全与登记

- Token Broker 一期：离线签名、路由分权、撤销（#24，PR #162）。
- Global Registry 一期：离线投影、导出事件、双项目重放（#25，
  PR #164）。
- V2 [项目补录](registry-sync/README.md)补充核对（2026-12-31，#402、#406、#414）。管理员可授权单次拉取或前台 `watch` 多轮核对。每轮都复查身份、仓库和版本。同一进程内，仅在完整提交与上一轮成功核对的版本一致且缓存可用时复用事件。补录旧版不会延长最高已观测版本的有效期。托管同步仍待验收。
- 安全评审（#183，PR #186）：无 Critical；2 项 High（凭证传输、
  派单授权复核）与 2 项 Medium（错误信息脱敏、注册表校验）已修复，
  见 [V1 安全评审](V1-SECURITY-REVIEW.md)。
- 原生 Sub-issue 读取；同仓协作者写入实测达到所有者裁减范围（#23）。

### 测试与 CI

- 历史 #247 快照通过 [Python 矩阵](https://github.com/weiyuzzz/multi-agent-development-kit/actions/runs/49599634544)和 [React 浏览器测试](https://github.com/weiyuzzz/multi-agent-development-kit/actions/runs/49599634472)。仅保留当时结论。
- [当前 CI](CI.zh-CN.md) 按 PR 范围选测，按需补平台验证。发布矩阵仅接受最新 main 上的最终候选。
  手动选择 `full`，明确设置 `final_candidate=true` 并提供完整 40 位小写十六进制 SHA，macOS 使用 macos-latest ARM。
  历史 macos-26-intel 和日常结果不能抵扣候选检查。同一候选已有有效完整证据时直接引用。
  运行器容量不足时，等容量恢复后仅补跑同一次运行的失败作业。
- Windows 时钟的历史修复和审计见 #182、PR #184。#485 调整回执复用测试的时间基准，未确认 CI 环境存在时钟偏差。

## 已知限制

以下限制在发版说明中必须明示，不得用「已合并」掩盖：

1. **V1 派单使用手动登记的额度。** 本地估算只供参考。
   [V3 桌面端](v3-desktop/D02.zh-CN.md)可经授权只读查看选定实例的可见窗口。
   缺测保持未知，观测不授权派单、恢复或改派。
2. **GitHub App 安装令牌未验证。** 所有者已裁定 App 安装令牌验证与
   迁移归 V2；当前 PAT + 协作者方案限受信协作者试用，PAT 权限可能
   跨项目，客户端角色检查不能限制直接仓库写入。
3. **第二产品 Skill 未验证。** 所有者已裁定归 V2；现有证据为 Mac 与
   云端两个 Codex 环境，不能宣称已验证两种产品。
4. **默认受监督执行。** 自动认领与会话拉起默认 dry-run。
   仅上述单独授权的 #51 模式允许自动执行和交付。通用远程唤醒仍未验证。
5. **无自动合并。** 交付评审与合并保留人工确认；PR 创建、会话失联、
   CI 通过均不能代替 Leader 显式释放与合并批准。
6. **独立 Web 已退出交付范围。** 保留授权校验、跨项目隔离和撤权审计。心跳过期不能证明停工。
7. **Broker 与 Registry 未作托管服务验收。** 离线签名与重放测试通过
   不等于生产授权；真实多项目连续同步、过期告警、全项目暂停审计
   仍缺证据。
8. **Windows 真实远端恢复未验证的两种场景。** [进程级断网复验](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8275041027)期间远端新增一条释放事件。重连后游标从 11 前进到 12，重启后仍为 12，事件摘要与正常监听一致。
   [Windows 常驻任务](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8275522234)在 Wi-Fi 断开时保留上次成功时间，恢复后同一进程自动读回原版本。该次断网期间无新事件。依据[本轮范围决定](https://github.com/weiyuzzz/multi-agent-development-kit/issues/30#issuecomment-8285142313)，整机离线期间新增真实事件的补读与去重已裁减，未验证，不计通过。[Windows 10 整机重启登录](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8290666735)同样已裁减，未验证，不计通过。
9. **跨仓/跨组织 Sub-issue 写入无证明。** 仅同仓协作者写入实测。
10. **并发恰好一次不保证。** GitHub 写入跨资源非原子；并发评论与
    部分写入后须先对账再重试，不补写历史、不凭合并状态释放租约。
11. **Worker 实时内部状态不可见。** Leader 只能看心跳与事件流，
    看不到会话内部进度。V1 派单额度来源见第 1 条。
12. **桌面主进程高负载退出延迟仍待复验。** [#471 的 Windows 记录](https://github.com/weiyuzzz/multi-agent-development-kit/issues/471#issuecomment-8256911325)
    中，30 次退出有 3 次主进程等待超过 15 秒。桌面稳定性和长测保留在 #295。

## 候选版本对照

| 核对对象 | 预期值 |
| --- | --- |
| 产品、[变更记录](../CHANGELOG.md)与发布说明草稿 | `v1.0.0-rc.1` |
| Python 包、wheel 元数据与 `madk --version` 的版本字段 | `1.0.0rc1`（PEP 440） |
| Electron 清单和锁文件中的应用版本 | `1.0.0-rc.1`（SemVer） |
| 核心协议 | `2.0-draft`，沿用各 Schema 与 Skill 的独立版本 |

版本字符串不能唯一定位测试结果。以 #30 冻结的提交为准，#265 使用同一提交。
任何后续正式版本、标签和发布均须另行批准。

## 发版前检查项

逐项留证据链接，缺任一阻塞项则保持暂缓：

| # | 检查项 | 通过标准 | 阻塞 |
| --- | --- | --- | --- |
| 1 | 候选 SHA 冻结 | 记录所有者的最终准备决定与最新 main 的完整 SHA。后续合并使该结论失效，不自动重新冻结或重跑 | 是 |
| 2 | 完整 CI | 同一候选 SHA 上 Ubuntu/Windows/macOS × Python 3.11/3.12、Windows 桌面共 7 项，另核对 `scope` 与 `required (release)`，附运行链接 | 是 |
| 3 | 离线全量测试 | `python -m pytest -q -m 'not live'` 与 `python -m compileall -q src tests` 在候选 SHA 通过；已知基线失败逐项说明或修复 | 是 |
| 4 | 端到端演练 | 同一候选版完成派单→认领→确认→拉起→交付→通知→评审→释放全链，关联同一派单、Session、完整 SHA 与释放回读 | 是 |
| 4a | [#288 两机验收（原 #246）](V1-DEVICE-ACCEPTANCE.md) | 同一 SHA 下实测延迟、断网追赶、时钟与心跳、项目隔离、撤权及租约保持，逐项附证据 | 移至桌面验收，V1 不声明双机能力 |
| 5 | 安全签核 | 多代理独立核对 [V1 安全评审](V1-SECURITY-REVIEW.md)，由所有者核实 PAT 最小权限、轮换与泄漏响应并最终签核 | 是 |
| 6 | 已知限制裁决 | 上节 12 条逐条由所有者确认：接受、裁减范围或推迟到 V2，并写入发布说明 | 是 |
| 7 | 文档对齐 | README、CHANGELOG、[路线图](ROADMAP.md)、发布说明与候选版功能一致，分发包及桌面清单符合版本对照表 | 是 |
| 8 | 安装与启用验证 | 新环境按[安装指南](INSTALL-GUIDE.md)从零跑通 Leader 初始化、Worker 登记、自动认领 dry-run、CLI 自检及授权状态回读 | 是 |
| 9 | Windows 恢复证据 | 保留整机断网恢复和进程级增量的分项记录。整机离线期间新增真实事件的组合场景及整机重启登录均已裁减 | 否* |
| 10 | 额度口径 | 发布说明区分 V1 手动登记和 V3 授权观测，暂停建议阈值与过期口径与实现一致 | 是 |
| 11 | 回滚与恢复说明 | 旧事件 ID 与顺序保留、暂停派单默认值、未知会话停工对账步骤写入升级说明 | 是 |
| 12 | 所有者批准 | 所有者对候选 SHA、版本号与发布说明明确批准，附链接 | 是 |

\* 第 9 项的两项裁减见已知限制第 8 条，见[发布说明](V1-RELEASE-NOTES.md#已知限制与尚未承诺的能力)。第 4a 项仍归桌面验收。

### 核对 Python 分发包

第 8 项还需检查实际分发文件。使用同一提交的干净检出和隔离的 Python 3.11+ 环境。
在仓库根目录执行以下命令，输出目录应为空。构建工具先生成源码包，再使用该包构建 wheel。

```sh
python -m pip install "build>=1.2.2,<2"
python -m build --outdir dist
python scripts/check_python_dist.py dist
```

[核对脚本](../scripts/check_python_dist.py)只读本地文件。目录中应只有一份源码包和一个 wheel。
两者都须声明当前版本的 madk-core、`License-Expression: MIT` 和 `License-File: LICENSE`。
脚本分别核对源码包顶层和 wheel 的 `.dist-info/licenses/` 中的许可原文，允许 LF 与 CRLF 换行差异。
遇到旧声明、重复字段、缺件或文本不一致时停止，核对源码与构建日志，在新目录重新构建。

在另一个空虚拟环境中，用 `python -m pip install --no-index --no-deps` 加上刚核对过的 wheel 路径，
切换到仓库外运行 `madk --version` 和 `madk self-check`。仅装基础包时允许报告缺少可选 YAML 和系统凭据库支持。
再按安装指南创建暂停项目，运行 `madk validate-project .madk/project.json --require-smoke`。
核对实际业务仓默认分支及受信任的冒烟命令。离线预检不执行该命令，不能替代 #265 的真实启动。
现有 Ubuntu Python 3.12 作业检查分发包和基础安装自检。版本回读、初始化、设备依赖和实际启用流程按[安装指南](INSTALL-GUIDE.md)另行核对。

## 与 V2/V3 的边界

- V2：GitHub App 安装令牌验证与迁移、第二产品 Skill 验证、
  Webhook 可靠同步、Broker/Registry
  托管验收。
- [V3 桌面工作台 #283](https://github.com/weiyuzzz/multi-agent-development-kit/issues/283)按 D01–D12 分项验收。
  额度观测、离线回测和只读建议不等于已启用预测或自动调度。
- 非目标：MADK 内运行 AI 模型、无可靠接口时的额度抓取、
  自动破坏性关闭重复 Issue。
