# MADK V3 桌面端与智能调度开发计划

2026-12-28 · V3 规划基线 1.0 · 中文优先 · 设计基准为 Windows 多实例、多设备协作

**V3 的目标是让用户在桌面工作台看懂每一次派单建议。** 用户从贴边栏看到周额度紧张，点开能直接知道哪些 Issue 受影响、检查点是否可用、还能由谁接手。在同一窗口，Leader 能核对建议依据，Worker 可以记录进度，负责人可以追溯每个验收成果的实际消耗。

[离线交互原型](MADK-Desktop.html) · [主窗预览](00-desktop.png) · [小窗悬停预览](07-preview.png) · [屏幕侧栏预览](06-edge.png)

> **已纳入 V3，暂缓开发。** 总任务 [#283](https://github.com/weiyuzzz/multi-agent-development-kit/issues/283) 隶属 [#51](https://github.com/weiyuzzz/multi-agent-development-kit/issues/51)，归入 [V3.0 — Intelligent Scheduling](https://github.com/weiyuzzz/multi-agent-development-kit/milestone/3)。本次只登记范围、依赖、原型和验收标准。启动需所有者另行明确授权，未安排执行、预留、优先级或日期。任何示例都不是正式派单。
>
> **本地查看。** 在仓库中用浏览器直接打开 `docs/v3-desktop/MADK-Desktop.html`，也可在 GitHub 文件页选择 Download raw file 后离线打开。无须安装依赖。GitHub 文件页仅展示源码。其他预览包括 [完整总览](01-overview.png)、[桌面小窗](05-mini.png) 和 [用量分析](03-usage.png)。

## 01　先确定交付效果

**评审时先操作这条路径。** 打开总览，点 Claude B 的 8% 周额度，切换 5 小时和每周，核对来源与工作区。进入协作调度，依次试“设备离线”“身份冲突”“模拟暂停项目”。再展开交接草案。按 Esc 回总览，Ctrl + M 进入小窗，悬停一个账号，切到贴边栏查看其他设备。用量分析可切换平台分布、选日期、导出模拟 CSV。

原型是独立的离线交互样例。所有数字、Issue 状态、速率、价格、时间和设备身份均为演示值。图中 Issue 编号借用项目语境，不代表线上进度。小窗、贴边和玻璃是浏览器内的视觉模拟。尚未连接账户、调用模型、执行 GitHub 操作或安装常驻程序。

| 用户当下的问题 | 默认入口 | 完成标志 |
|---|---|---|
| 我在写代码，哪个 Worker 需要我？ | 托盘或贴边栏 | 一眼区分低额度、待输入和设备断线，点击定位到对应任务 |
| 额度够不够撑到下次交接？ | 账号 → 历史 | 看清必要窗口、观测时间、重置时间、变化速度和不足以预测的原因 |
| 一台机器上三个 Codex 实例是否算重？ | 设备 → 实例与身份 | 同账号多实例共用额度，分别记录会话增量，身份不明可见但待核实 |
| 这个 Issue 为什么贵？ | 用量 → Issue → 尝试 | 首轮、返工、评审、交接成本可追溯，未归属数据单列 |
| 下一项谁最合适？ | 协作调度 → 候选比较 | 能解释排序、排除、等待、拆分依据，可重放当时证据 |
| 离线、重启或换机后会不会重派？ | 恢复中心 | 回读原派单和租约，重建本地视图，证据不齐只提供恢复步骤 |

**与当前路线图的关系。** [MADK 原路线图](https://github.com/weiyuzzz/multi-agent-development-kit/blob/87c8c3b32634fef7b2815f875728fba8c22fe40f/docs/ROADMAP.md#v3--intelligent-scheduling) 已列能力与负载匹配、工作量校准、额度耗尽预测和拆分建议。本案把桌面端、计量和调度放入同一条 V3 产品路线。第 07 节逐项对应 GitHub 子任务。本计划不更改 #19 监督版的放行要求，也不将 V2 仍在验收的能力视为已交付。

## 02　从 Token Monitor 迁移什么

参照 [v0.115.0](https://github.com/Javis603/token-monitor/releases/tag/v0.115.0)，固定提交 `1544f4b311ba9b39c7d5f9ad854a8037cfa73289`。以下按实际用途区分协议接入、实现借鉴和 MADK 新增。链接锁定版本，避免主分支更新改变结论。未运行其桌面安装包或对真实 Hub 做互通测试。

| 参考证据 | 已核实的上游做法 | MADK 迁移决定与边界 |
|---|---|---|
| [主窗样式](https://github.com/Javis603/token-monitor/blob/v0.115.0/src/electron/renderer/dashboard/dashboard.css) · [协作图光效](https://github.com/Javis603/token-monitor/blob/v0.115.0/src/electron/renderer/dashboard/topologyBeams.js) | 1380 px 内容上限、14 px 分区圆角及间距、约 1.85∶0.95 两列、SVG 静态轨迹叠加 Canvas 光效 | 重绘为设备、任务与会话。仅实际活跃链路流动，停工、等待和历史用静态状态。列表提供等价操作 |
| [窗口架构](https://github.com/Javis603/token-monitor/blob/v0.115.0/docs/architecture/desktop.md) · [贴边控制器](https://github.com/Javis603/token-monitor/blob/v0.115.0/src/electron/edgeDock/controller.js) · [托盘](https://github.com/Javis603/token-monitor/blob/v0.115.0/src/electron/tray.js) | 主面板、独立大窗、贴边浮层、托盘分别管理，隐藏时减少大快照推送，Windows 材质有平台专属处理 | 原生多窗口共用一次采集。优先做无抢焦点浮层、显示器与缩放恢复，毛玻璃不可用时保持纯色 |
| [采集链](https://github.com/Javis603/token-monitor/blob/v0.115.0/docs/architecture/collection.md) · [设备运行时](https://github.com/Javis603/token-monitor/blob/v0.115.0/src/shared/usage/deviceRuntime.js) | Tokscale 扫描、文件变化监听、补扫与历史归档。用量和额度独立调度 | 已装上游走 Hub。独立安装先做 Codex 原生，评估打包固定版扫描器。活动、用量和额度分开，单机单写入者 |
| [Codex 增量账本](https://github.com/Javis603/token-monitor/blob/v0.115.0/src/shared/providers/codex/localUsageStore.js) · [回归测试](https://github.com/Javis603/token-monitor/blob/v0.115.0/tests/shared/codexLocalUsage.test.js) | 特定补充采集路径按账号、线程记录计数检查点，处理重复通知、原生记录覆盖与重连 | 借用单调计数、基线与重放用例。不能假定所有供应商都有相同事件 ID，无法对齐时只展示主来源 |
| [额度运行时](https://github.com/Javis603/token-monitor/blob/v0.115.0/src/shared/limits/runtime.js) · [自适应刷新](https://github.com/Javis603/token-monitor/blob/v0.115.0/src/shared/limits/burnRate.js) | 有界并发、冷却、最后成功快照与失败状态。自适应策略以 5 分钟为基准、1 分钟为下限，按预计余量可维持时长的四分之一缩短间隔 | 原生适配器可采用同类策略，平台限制优先。上游 Hub 已采集时只订阅。刷新策略不能直接判定任务可完成 |
| [额度历史](https://github.com/Javis603/token-monitor/blob/v0.115.0/docs/limits-history.md) · [本机存储](https://github.com/Javis603/token-monitor/blob/v0.115.0/src/electron/limits/historyStore.js) | 本机 SQLite 独立保存有效读数。固定最近 14 天摘要，详细历史 180 天，日摘要 730 天。悬停不向供应商查询 | MADK 建独立历史，连接后积累。切换周期时打断曲线，保留采样覆盖和缺口。保留期可配置 |
| [Hub API](https://github.com/Javis603/token-monitor/blob/v0.115.0/docs/API.md) · [同步协议](https://github.com/Javis603/token-monitor/blob/v0.115.0/docs/architecture/hub-sync.md) | 设备、项目、会话和额度聚合。SSE v4 传完整基线、连续增量与新鲜度变化。旧服务可只发全量 | 直接对接私有 Hub 的读接口。每连接独立基线，断序重取全量。不上传 MADK 派单和权限状态 |
| [Codex 身份](https://github.com/Javis603/token-monitor/blob/v0.115.0/docs/providers/codex.md#limits-sources) · [额度窗口](https://github.com/Javis603/token-monitor/blob/v0.115.0/docs/API.md#quota-windows) | 复合身份区分同邮箱工作区，按提供方、账号和计量项记录窗口。有些平台是余额或消费额 | 建立人工核验映射和变更记录。不同工作区不混用，不用展示名、邮箱或目录名自动关联。余额保留币种与单位 |
| [会话关联](https://github.com/Javis603/token-monitor/blob/v0.115.0/docs/architecture.md#session-relationships) · [会话字段](https://github.com/Javis603/token-monitor/blob/v0.115.0/docs/API.md#session-fields) | 原生会话 ID、计量会话键、父子关系、模型构成和缓存数据可选 | 视图可折叠，计量按唯一贡献累加。MADK 增加任务尝试绑定、角色、交接和验收结果。未知父子关系不猜 |
| [导出](https://github.com/Javis603/token-monitor/blob/v0.115.0/docs/export.md) · [隐私](https://github.com/Javis603/token-monitor/blob/v0.115.0/docs/privacy.md) | 普通导出无额度账号资料。Hub 可含设备、项目、会话及可选标题等信息 | 离线文件只做趋势，Hub 在本地按白名单裁剪。默认排除原文、标题、路径、邮箱与订阅明细 |
| [后台代理](https://github.com/Javis603/token-monitor/blob/v0.115.0/docs/headless-agent.zh-CN.md) · [平台清单](https://github.com/Javis603/token-monitor/blob/v0.115.0/README.zh-CN.md) | 桌面外也能采集。59+ 指支持范围，额度、Token 及会话能力覆盖不同 | 服务端常驻与 UI 解耦。每平台独立声明已实测能力。首批 Windows Codex、第二批 Claude Code，再按实测开放 Gemini CLI、Cursor、OpenCode |
| [重置提示](https://github.com/Javis603/token-monitor/blob/v0.115.0/src/electron/providers/codex/resetForecast.js) · [最近发布](https://github.com/Javis603/token-monitor/releases/tag/v0.115.0) | 特定 Codex 重置预报使用外部服务，社区排行需对外发布数据 | 不把外部预报当作账号重置事实。保留企业内交付效率分析。排行榜、年度动画、3D 天际线与公开上传不进入首发核心路径 |

**复用策略。** 建议按“协议优先、纯函数选择性移植、窗口和调度独立实现”落地。候选复用对象为增量合并、采样间隔、周期分桶与其测试向量。先用相同脱敏样本比较结果，再决定移植或自行实现。不上游私有数据库直读、不导入其登录状态、不把其桌面应用作为 MADK 必装组件。若复制代码，按 [上游 LICENSE](https://github.com/Javis603/token-monitor/blob/v0.115.0/LICENSE) 保存版权与许可，逐项核对图标、字体、Tokscale、原生二进制和传递依赖，构建时出具依赖清单。原型采用独立绘制的图标和布局。

## 03　桌面设计规格

**视觉取舍。** 参考 [上游总览](https://github.com/Javis603/token-monitor/blob/v0.115.0/.github/assets/showcase/dashboard-overview.gif)、[额度窗口](https://github.com/Javis603/token-monitor/blob/v0.115.0/.github/assets/showcase/limits-view.png)、[贴边栏](https://github.com/Javis603/token-monitor/blob/v0.115.0/.github/assets/showcase/edge-dock.png) 与 [趋势页](https://github.com/Javis603/token-monitor/blob/v0.115.0/.github/assets/showcase/dashboard-trends.png)。主窗保留紧凑的时间切换、靠右的额度和横向任务流，风险信息紧邻对应链路。默认不放常驻宽侧边栏。用户需要更多上下文时，从数字下钻到记录，再回到原位置。

![MADK 桌面总览](00-desktop.png)

| 桌面形态 | 默认行为 | 具体交互与异常 |
|---|---|---|
| 系统托盘 | 图标显示紧急等级，可选显示最低有效窗口或运行数量 | 单击速览，右键暂停提醒、打开工作台、诊断、退出。明确区分关窗、退出监控、停止实际任务 |
| 贴边栏 | 建议 54–64 DIP，左右边可选，最多 4 个常用账号，其他汇总 | 当前原型显示周余。正式版可切最紧窗口并标明周期。悬停预览、点击钉住、移出延迟收起，跨屏拖动可回收 |
| 小窗 | 建议 360–400 DIP 宽，可置顶，今日用量、双窗口、风险、运行数 | 悬停或键盘焦点打开侧浮窗，点击看历史，Esc 返回。停靠方向按剩余空间决定 |
| 主工作台 | 建议 1280×820 DIP 起始，约 2∶1 双列，首屏留出风险提示 | 顶部四入口，单击节点展开详情。大量节点按项目折叠，搜索、只看异常、只看本机、列表视图与图同步 |
| 任务与验收详情 | 主窗右侧抽屉，保留流程位置与选中的时间范围 | 显示原任务、尝试、分支、SHA、测试、PR、未完成项与交接。涉及写入的动作回到主窗核对 |
| 首次运行 | 本机独立、连接现有 Hub、只看远端三种入口 | 检测可用工具 → 展示拟读取字段 → 选择实例与工作区 → 注册设备 → 验证样本与去重 → 选择项目和角色。可跳过，用示例数据浏览 |

**设计变量。** 深色底 #0B111B、文本 #F1F5FF、次级文本 #B3C2D7、Codex 青 #77CBD2、Claude 橙 #F0A582、风险琥珀 #F4C479。账号用固定字母和色标，警告附图形与文字。字体 Segoe UI / 微软雅黑 / 苹方，正文 14，辅助 12，主数 36–42，数字等宽对齐。卡片圆角 14，内距 16–20，分隔线 1 像素。禁用透明、高对比、远程桌面或 GPU 异常时提供纯色；减弱动效时保留连线。目标为正文对比度至少 4.5∶1，缩放 100%、125%、150%、200% 可操作。

**一张视图只有一个明确口径。** 时间筛选只影响标注区间的统计，不改变实时额度与租约。所有相对时间可看绝对时间和时区。图上设备速率为当前输出速度，任务旁 M 是当日累计，账号旁是剩余百分比，不能混用。无数据时指明未启用、未连接、过期、权限不足或格式不支持。连接中断保留带时间戳的历史，实时数字停止跳动。

![账号与独立额度窗口](02-quota.png)

**桌面细节。** 隐藏窗口停止绘制和重排，切回以最新完整快照恢复。贴边栏不抢 IDE 焦点；全屏应用、屏幕共享和勿扰模式可隐藏。通知默认仅含别名与风险，锁屏隐藏项目与任务名。用户拒绝系统通知时保留工作台待办。多屏拔插、主显示器变化和休眠恢复后将窗口夹回有效工作区。macOS 的菜单栏、Linux 的托盘按系统能力分别验收。


## 04　技术架构与迁移边界

**推荐 Electron + React / TypeScript 桌面壳，配独立 MADK 本机服务。** 必要能力是原生多窗口、托盘、快捷键、独立进程、统一浏览器渲染和跨系统交付。Electron 便于观察上游实现并复用现有 Web 组件。原生透明、贴边轮廓和多显示器手感以实测决定，标准窗口无法达到要求时允许写平台专用辅助层。若同版受控实测在低配设备持续超预算，保留本机协议，对比 Tauri / WebView2 和 Windows 原生面板。桌面端与 Web 可以分别重构，组件复用不要求复用旧页面布局。

```text
原生 Codex / 其他采集器 ─┐
可选 Token Monitor Hub ───┼─ 来源核验与数据裁剪 ─ 用量事件、额度快照、活动心跳
手工记录 / 离线导入 ──────┘                         │
                     本机私有数据库、增量检查点、历史汇总
                                                   │
GitHub 项目、派单、租约、验收 ─ 任务证据投影 ─ 资源与任务关联 ─ 风险与候选解释
                                                    │
        桌面主窗 / 小窗 / 贴边 / 托盘 / Web  ←  统一只读视图
                                                    │
              用户操作意图 → 权限复核与变更预览 → Leader → 持久化并回读
```

- **桌面主进程** 只管理窗口、单实例、托盘、系统通知和升级。渲染进程只加载本地受信任界面，启用隔离与沙箱，通过窄接口调用，逐项校验调用方、参数、项目和角色。外部链接走受限系统浏览器。参考 [Electron 安全指南](https://www.electronjs.org/docs/latest/tutorial/security) 和[托盘文档](https://www.electronjs.org/docs/latest/tutorial/tray)。
- **本机服务** 可随系统登录启动或手动启动。Worker 生命周期独立。桌面崩溃、退出或升级不结束 Worker。Windows 优先本用户命名管道，其他系统使用用户隔离的本地套接字。跨机走独立的授权同步层。UI 不直接访问凭据、原始日志或 GitHub 写令牌。
- **持久化分工** 派单、验收和执行权以原项目权威记录为准；用量、额度、采样覆盖、本地映射及归档保存在本机。已清理日志的用量可能无法重建，故增量账本需要备份恢复。仅授权且脱敏的任务摘要进入交付记录。大规模历史和高频心跳不写 GitHub。
- **平台能力登记** 每个来源声明可用字段、账号身份稳定性、是否精确、采样粒度、许可、运行系统和最后联调版本。能力未知时 UI 明示。新增供应商先用录制的脱敏样本回放，再用授权设备对照平台界面；禁止用“支持 59+”替代验收。

### 现有实现逐项处置

调研时以 [8577cad](https://github.com/weiyuzzz/multi-agent-development-kit/tree/8577cad0727f55e7a80c0ccadd32b6b244e9081e) 对照 main `87c8c3b32634fef7b2815f875728fba8c22fe40f`。前者包含 [#279](https://github.com/weiyuzzz/multi-agent-development-kit/issues/279) 评审中的变更。启动时按实际合并版本重核，不把分支能力当作已发布依赖。

| MADK 基础 | 已有证据 | V3 动作 |
|---|---|---|
| [本机观测器](https://github.com/weiyuzzz/multi-agent-development-kit/blob/8577cad0727f55e7a80c0ccadd32b6b244e9081e/src/madk_core/windows_monitor/live.py) · [绑定说明](https://github.com/weiyuzzz/multi-agent-development-kit/blob/8577cad0727f55e7a80c0ccadd32b6b244e9081e/docs/web-access/LOCAL-STATUS.md) | 指定 Codex 环境通过 app-server 获取 300 / 10080 分钟窗口，读取前后核对身份。约 180 秒一轮。当前同邮箱不同工作区无法区分 | 保留 RPC，抽出可独立测试的来源适配器，增加工作区、订阅池与实例核验。无法判定时要求管理员确认，禁止仅凭邮箱合并 |
| [设备接收](https://github.com/weiyuzzz/multi-agent-development-kit/blob/8577cad0727f55e7a80c0ccadd32b6b244e9081e/src/madk_core/windows_monitor/relay.py) · [Web 本机状态](https://github.com/weiyuzzz/multi-agent-development-kit/blob/8577cad0727f55e7a80c0ccadd32b6b244e9081e/src/madk_core/web_login/local_status.py) | 已有签名、心跳、过期处理及管理员隔离。当前在线与额度有效期分开 | 复用设备信任与时间核验。保留设备最近有效读数供历史，增加来源代次，失效时从候选剔除。新采样策略联动更新有效期 |
| [本地估算](https://github.com/weiyuzzz/multi-agent-development-kit/blob/8577cad0727f55e7a80c0ccadd32b6b244e9081e/src/madk_core/local_usage.py) · [Worker 执行](https://github.com/weiyuzzz/multi-agent-development-kit/blob/8577cad0727f55e7a80c0ccadd32b6b244e9081e/src/madk_core/worker_host/runner.py) | 指定会话累计计数与单轮执行回执的语义不同 | 记录累计基线和任务边界。保留原生回执作为可核对来源，Hub 重合部分只用于比对。扩展缓存、模型、阶段和覆盖字段 |
| [额度投影](https://github.com/weiyuzzz/multi-agent-development-kit/blob/8577cad0727f55e7a80c0ccadd32b6b244e9081e/src/madk_core/registry_sync/projection.py#L113) · [同步](https://github.com/weiyuzzz/multi-agent-development-kit/blob/8577cad0727f55e7a80c0ccadd32b6b244e9081e/src/madk_core/quota_sync.py) | 按账号、单位选取最新值。管理仓摘要为单百分比 | 建立多窗口新契约。旧摘要显示为未分窗，不补造窗口；可对照显示，不能证明全部必要窗口可用 |
| [调度](https://github.com/weiyuzzz/multi-agent-development-kit/blob/8577cad0727f55e7a80c0ccadd32b6b244e9081e/src/madk_core/quota_scheduling.py) · [Leader](https://github.com/weiyuzzz/multi-agent-development-kit/blob/8577cad0727f55e7a80c0ccadd32b6b244e9081e/src/madk_core/leader_host.py) | 已有占用、额度、心跳及计划检查。#279 的调用链会消费候选结果 | 新逻辑先旁路只读，禁止结果直接回填旧派发输入。实测后按项目启用，正式执行前重新检查可变条件 |
| [工作台](https://github.com/weiyuzzz/multi-agent-development-kit/blob/8577cad0727f55e7a80c0ccadd32b6b244e9081e/web/Usage.tsx) · [权限视图](https://github.com/weiyuzzz/multi-agent-development-kit/blob/8577cad0727f55e7a80c0ccadd32b6b244e9081e/src/madk_core/web_login/usage.py) | 管理员可看设备和项目内占用；Worker 无此全局入口 | 新建桌面共享组件与按角色的数据投影，后台过滤后再传前端，Worker 只看获准范围，同账号其他项目只展示必要的汇总影响 |

### 两条接入路径

**路径 A，原生独立运行。** 首次安装选择本机实例，只读核查工具版本与可用性。由用户确认工作区和账号。使用设备本地已授权的公开接口与可读用量记录，默认不扫描未选择的目录。后台以文件事件触发增量，定期补扫；日志截断、轮换、跨天、SQLite 忙时保留游标并标明缺口。平台接口不可用时可手工补录，显示报告时间与过期规则。

**路径 B，已有 Token Monitor。** 连接经用户选择的私有 Hub，先验证 `GET /api/health`，通过有身份的 `GET /api/stats` 获取额度与可用会话，按需使用 `/api/devices`、`/api/history`。实时连接 `/api/stats/stream` 请求 v4，使用该连接自己的完整 snapshot 建基线，依次接收 stats、delta、freshness。只接受匹配 baseRevision 且连续的 revision；重复、缺失、非法补丁或重连都重新获取完整快照，保留原快照并标旧。旧服务回退全量。设备续报不得更新供应商观测时间。

Hub 的共享密钥可能具有写能力。MADK 只允许白名单 GET，不给渲染进程密钥；多用户部署优先通过只读网关过滤字段和项目。公开统计缺少身份，不能用于账号绑定。只接收经过许可的摘要，不从上游数据库提取历史。Hub 的用量历史接口不能提供桌面端私有的完整额度曲线。首次接入无历史时从首个有效样本开始。

## 05　数据口径与正确性

| 新设计对象 | 建议核心字段 | 冲突与恢复规则 |
|---|---|---|
| AccountBinding | provider、provider_account_key、workspace_key、entitlement_pool、account_id、device_id、instance_id、valid_from/to、verified_by | 标识只在来源作用域有效。换登录先终止旧绑定；无法确认共享订阅池时不跨工作区合计 |
| QuotaWindow | pool、product、limit_id、window_kind、duration、metric、unit、remaining、observed_at、received_at、reset_at、boundary_kind、fresh_until、source、confidence | 同池同窗口合并，周期边界单独记录。按观测而非到达排序；同刻矛盾需核实；不同窗口互不覆盖 |
| UsageContribution | source_event_id、计数代次、原生线程、turn、模型、输入、缓存读写、输出、推理子集、coverage、时间段 | 每次增量有唯一键。主来源计账，其他来源对账。切换来源重立基线，不重算历史。只存必要的本机匿名键 |
| TaskBinding | project_id、完整 issue_ref、assignment_id、session_id、native_thread、角色、阶段、起止游标、父级证据 | 只有验证过的绑定才归入 Issue。同名目录不作证据。跨任务会话按边界拆分，缺边界归入待核实 |
| CostEstimate | 单价表版本、生效日期、币种、用量分项、已知成本、未定价 Token、估算类型 | 历史保留原价，重估另出版本。免费、缺价、订阅费和等价成本分别显示 |
| Suggestion | 证据版本、必要窗口、候选与排除原因、预测区间、样本量、有效期、计划状态、审批状态 | 建议过期后重新生成。用户暂停或身份变更立即失效。保留“为什么当时提出此建议”的快照 |

**双窗口反例已在本地用模拟数据复现。** 现有 `build_quota_summaries` 加 `suggest_schedule` 输入同账号的周余 8%、5 小时余 80%。两者同时上报且重置时间不同会得到 conflict；短窗口晚一分钟时会得到 80% 并列入候选。现有 Web 观测没有自动这样写入。这个实验验证了直接桥接的风险，没有发生真实派单。

| 输入回放 | V3 必须输出 |
|---|---|
| 5 小时 80%、周 8%，任意先后到达 | 两条窗口独立可见，周余低于 15% 提醒线，正常建议不新增重任务 |
| 5 小时 80%、必要周窗口未知 | 显示 80% 与未知，需核实。供应商明确无周窗口则不虚构一个 |
| 设备在线、供应商读数过期、刚收到 Hub 心跳 | 在线与额度过期同时成立，停止用旧数据排名 |
| A、B 两机同池同时报告周余 60% | 账号只显示 60%。同刻一台报 50% 则标来源冲突，不求平均 |
| 5 小时余 0%，重置时间刚过 | 原周期终止，等待新读数。禁止推断已恢复至 100% |
| 同一线程基线 100、后续 130、重复 130、迟到 120、后续 160 | 同代次有效增量合计 60。计数代次真的改变时重立基线，不产生负数 |
| 同一任务原生 1M、Hub 也报 1M、另有无法确认归属的 0.2M | 同一贡献只记 1M；能够证明独立但绑定不明的 0.2M 放入未归属，重合未决则单列待对账 |

**采样与过期。** 原生 Codex 首版复用现有约 180 秒节奏与 240 秒有效期。自适应采样另设策略，保存实际间隔与下一次有效期限，不能给 5 分钟刷新沿用 4 分钟过期。任务启动前若超出调度所需新鲜度，按平台冷却要求补核或等待。历史曲线按实际观测绘制，设备切换不重复累加。日统计固定项目时区，保留 UTC 时间、跨日口径与日光节约时测试。

**计量原则。** 统一为互斥的非缓存输入、缓存读、缓存写、输出；供应商若已把缓存算入输入，先扣除已含部分。推理属于输出子集时只显示明细。无法确认包含关系时展示供应商总数和缺失分项。缓存读取占比的分母为口径完整的全部输入。总计可核对到已归属贡献和未归属贡献，缺价数量单列。费用按事件发生时的版本化费率分项计价。Token、货币、剩余百分比、任务点数分别保存。

![用量的每日分布与返工归属](03-usage.png)

**效率分析。** 同一验收成果累计所有首轮执行、Leader 规划、独立评审、返工及交接开销，按互斥阶段汇总。未验收任务单列在制消耗。返工占比以已知同口径贡献为分母并显示覆盖率。重复读取只对同一尝试内未变化的文件做匿名内容版本统计，排除权限回读、失败重试和验收复查。没有文件级证据就不推算浪费量。Issue 排序用于发现值得复核的环节，不生成个人绩效排名。


## 06　Leader 怎样给出可信的调度建议

### 先排除不合格候选，再比较完成风险

1. **确认任务。** 完整仓库与 Issue 编号、计划版本、需求范围、依赖、所有者优先级和验收条件必须一致。用户暂停优先于任何资源建议。旧版审批在关键事实变化后失效。
2. **筛选资格。** 核实成员和平台、操作系统、设备、工具版本、模型能力、必要权限、心跳、当前任务、预留、未确认停工和实际账号占用。一个账号的多个别名不能制造新容量。不同项目可共享账号，项目间只暴露获准的资源信号。
3. **评估资源。** 找出本次模型实际消耗的每个必要窗口，区分固定周期、滚动周期、余额和额外额度。缺失、冲突、过期或身份未核实都要求复核。低额度提醒线默认沿用 15%，项目可另定。货币和百分比不合并评分。
4. **比较可选方案。** 优先满足所有者顺序和依赖，再比较到下一可靠检查点的完成余量、同类任务历史耗时、切换和交接成本、已知增量费用。输出最多三个备选和逐项原因；若无人适合，应明确建议等待、补证或缩小目标。
5. **生成解释。** 显示“为什么选它、为什么排除其他账号、哪条事实变化会推翻建议”。保存与本次决策相关的脱敏证据版本和时间。多项目资源压力可提示用户调整计划，项目 Leader 不能替其他项目撤销任务。
6. **执行前复核。** 重新读取暂停状态、计划、任务、租约、运行中会话、账号与窗口。任何漂移均刷新预览。正式写入遵循独立授权、固定尝试 ID 和回读核对。请求超时先查结果，不新建第二个尝试。

### 预测与拆分规则

- 从已核验、同口径、同周期的观测差计算净消耗，每小时单位为百分点。先按 15 分钟、60 分钟两个尺度出具趋势，显示覆盖区间、样本数和最大间断。建议在至少 3 个有效点、覆盖 15 分钟且无重置时开始展示粗估。读数跳变、补充额度、来源改变或长时间断测后重立基线。
- 示例中周余 8%，近一小时下降 4 个百分点。保持同样速度时约 2 小时触底。这里的速度包含同池其他任务。不能把它全部算给 #267。零变化、滚动释放、平台限流与突发消耗需要单独说明；无法稳定估计时只显示剩余量。
- 同时建立任务耗时模型。按任务类型、规模区间、环境和模型分组，先用历史中位数与第 80 百分位区间，区分执行、人工等待、交接、审核和返工。少于 10 个可比完成样本只报样本不足或人工区间。未完成案例单列，避免只看成功案例。
- 若最早的资源风险点早于“下一可恢复检查点的保守耗时 + 推送与交接缓冲”，先建议保存，再评估换机、等待重置或拆分。同一周期没有可信映射时，不把每百万 Token 换算成订阅百分比。预测时距不跨重置点。
- **拆分以独立验收为准。** 例如“把多设备历史迁至新库并让 Leader 排序”可先交付“管理员能核对两机同一账号的真实历史”，再交付“Leader 能在设备离线时解释为何排除候选”。每项包含实现、验证和说明。不能只为填满空闲席位拆测试或文档。
- **模型选择。** 只列授权工具和适用模型。比较同类任务首次验收率、返工消耗、耗时和价格覆盖率，展示样本量与未知项。优先输出人工可理解的对比，任何自动变更执行模型或工作区都需可验证的授权路径。

### 风险到交接

![交接预演](04-handoff.png)

触发时将同一账号、同一窗口、同一周期的提醒合并。建议默认 30 分钟内仅在风险升级时重复通知。区分“仅提醒”“建议准备交接”“观测失效需核实”。关闭提醒只改变通知偏好。重置或恢复后结束提醒，不自动恢复暂停。

交接草案依次列出当前提交、远端验证、已完成与剩余验收项、测试、阻塞、关键上下文、原会话状态、执行权以及候选依据。Worker 推送检查点并持久化交接，Leader 核验停工证据、分支与释放结果。新的 Assignment 关联前次尝试，重新核验原验收清单。手工切换本机账号如需支持，必须独立确认目标工作区、占用情况并重新绑定。首版不在后台替用户换登录。

## 07　四阶段、十二个可验收交付包

交付包与 GitHub 子任务一一对应。下表列直接依赖，与各单的原生 Blocked by 关系一致。D12 通过四个分支覆盖 D01–D11。跨阶段可以先验证设计假设，阶段放行仍须核对本阶段全部标准和前序证据。

| 计划与子任务 | 用户成果 | 直接依赖 |
|---|---|---|
| D01 · [#284](https://github.com/weiyuzzz/multi-agent-development-kit/issues/284) | 从托盘启动桌面工作台并查看本机真实读数 | 无 V3 子任务前置 |
| D02 · [#285](https://github.com/weiyuzzz/multi-agent-development-kit/issues/285) | 核对同机多实例身份与账号的独立额度窗口 | D01 [#284](https://github.com/weiyuzzz/multi-agent-development-kit/issues/284) |
| D03 · [#286](https://github.com/weiyuzzz/multi-agent-development-kit/issues/286) | 在小窗和贴边栏定位额度预警与受影响任务 | D02 [#285](https://github.com/weiyuzzz/multi-agent-development-kit/issues/285) |
| D04 · [#287](https://github.com/weiyuzzz/multi-agent-development-kit/issues/287) | 通过可选 Token Monitor Hub 只读汇总两台设备 | D02 [#285](https://github.com/weiyuzzz/multi-agent-development-kit/issues/285) |
| D05 · [#288](https://github.com/weiyuzzz/multi-agent-development-kit/issues/288) | 从设备和协作流追溯 Issue、执行尝试与会话 | D01 [#284](https://github.com/weiyuzzz/multi-agent-development-kit/issues/284)、D04 [#287](https://github.com/weiyuzzz/multi-agent-development-kit/issues/287) |
| D06 · [#289](https://github.com/weiyuzzz/multi-agent-development-kit/issues/289) | 按任务对账首轮、返工、评审和交接成本 | D05 [#288](https://github.com/weiyuzzz/multi-agent-development-kit/issues/288) |
| D07 · [#290](https://github.com/weiyuzzz/multi-agent-development-kit/issues/290) | 提前识别额度中断风险并说明预测可信度 | D02 [#285](https://github.com/weiyuzzz/multi-agent-development-kit/issues/285)、D06 [#289](https://github.com/weiyuzzz/multi-agent-development-kit/issues/289) |
| D08 · [#291](https://github.com/weiyuzzz/multi-agent-development-kit/issues/291) | 比较 Worker、模型和任务拆分方案并解释排序 | D05 [#288](https://github.com/weiyuzzz/multi-agent-development-kit/issues/288)、D07 [#290](https://github.com/weiyuzzz/multi-agent-development-kit/issues/290) |
| D09 · [#292](https://github.com/weiyuzzz/multi-agent-development-kit/issues/292) | 从风险提示走完经核验的跨设备交接与恢复 | D08 [#291](https://github.com/weiyuzzz/multi-agent-development-kit/issues/291) |
| D10 · [#293](https://github.com/weiyuzzz/multi-agent-development-kit/issues/293) | 验证跨平台桌面与第二家 AI 工具的真实能力 | D04 [#287](https://github.com/weiyuzzz/multi-agent-development-kit/issues/287)、D05 [#288](https://github.com/weiyuzzz/multi-agent-development-kit/issues/288)、D06 [#289](https://github.com/weiyuzzz/multi-agent-development-kit/issues/289) |
| D11 · [#294](https://github.com/weiyuzzz/multi-agent-development-kit/issues/294) | 用已验收成果复盘投入并校准下一轮估算 | D06 [#289](https://github.com/weiyuzzz/multi-agent-development-kit/issues/289)、D08 [#291](https://github.com/weiyuzzz/multi-agent-development-kit/issues/291) |
| D12 · [#295](https://github.com/weiyuzzz/multi-agent-development-kit/issues/295) | 验证安装升级、回滚与长期运行的发布质量 | D03 [#286](https://github.com/weiyuzzz/multi-agent-development-kit/issues/286)、D09 [#292](https://github.com/weiyuzzz/multi-agent-development-kit/issues/292)、D10 [#293](https://github.com/weiyuzzz/multi-agent-development-kit/issues/293)、D11 [#294](https://github.com/weiyuzzz/multi-agent-development-kit/issues/294) |

正式实施时，先回读最新任务、计划、依赖和授权。每项包含实现、测试、迁移和说明，履行分支、检查点、PR 与交接流程。逐项在对应子任务记录证据、环境、时间、完整 SHA、CI、缺口和剩余条件，区分模拟和实机。父任务汇总，不按关闭数推断验收进度。

### V3.0 Alpha　一个人可以放心常驻使用

| 编号与交付成果 | 前置与主要改造 | 验收演示与失败用例 |
|---|---|---|
| D01　安装后从托盘查看本机 | 首个纵向切片。桌面壳、本地服务、实例发现、诊断、纯色与透明主题，连接一条原生观测 | 全新 Windows 11 普通用户安装，选择一个实例，出现带时间的真实读数。关窗仍有托盘，重启 UI 不重复启动采集，退出监控不杀 Worker。无工具可看引导 |
| D02　三实例双窗口核对 | 依赖 D01。新身份映射、工作区核验、多窗口历史、手工备注与旧格式只读兼容 | 同机两账号三实例，同账号只出现一个额度池。重放 80% / 8%、0%、重置、切登录、同邮箱异工作区和时钟异常，结果符合第 05 节 |
| D03　不离开编辑器处理预警 | 依赖 D02。贴边栏、小窗历史、键盘访问、系统通知和提醒去重 | 悬停不新增平台请求。多屏拔插、全屏、缩放、睡眠恢复不丢窗口。点击低额度定位 Issue，暂停通知不改变执行权 |

**阶段门槛。** 用户能连续工作一个完整工作日，在任一桌面形态确认“哪个实例、哪个账号、哪个周期、读数多新”。无身份、无诊断数据时界面不能伪装运行正常。

### V3.0 Beta　多设备与任务成本可核对

| 编号与交付成果 | 前置与主要改造 | 验收演示与失败用例 |
|---|---|---|
| D04　连接既有 Hub 与第二台设备 | 依赖 D02。授权端点、能力协商、只读采集、SSE 恢复、原生与 Hub 主来源选择 | 真实私有 Hub 同时接两机，断线、乱序、旧版全量回退、身份不明、Hub 不可用均可解释；关闭 Hub 后本机仍能独立运行 |
| D05　从设备定位到 Issue 和会话 | 依赖 D01、D04 及可靠的任务绑定。新增会话与尝试关联、活动投影、父子关系、只读任务详情 | 两台设备、两个项目、重名文件夹、一次续接、一个子任务。只用明确关联计量，等输入、掉线和结束分别可见；普通成员看不到其他项目详情 |
| D06　复盘单项任务的完整成本 | 依赖 D05。增量账本、计价版本、首轮与返工阶段、导出、来源差异和未归属列表 | 同一 Issue 首轮、返工、评审和换机后总数守恒，重启重放不翻倍。缺价保留 Token，导出不含原文或隐私字段。对照供应商样本解释差异 |

**阶段门槛。** 两机一账号和同机多账号两套场景通过。每个汇总值能下钻到来源、范围和覆盖程度。所有演示用例区分真实设备、上游样本回放和合成输入。

### V3.0 RC　Leader 可以评估风险和预演交接

| 编号与交付成果 | 前置与主要改造 | 验收演示与失败用例 |
|---|---|---|
| D07　提前识别额度中断风险 | 依赖 D02、D06。固定阈值对照、自适应采样、观察覆盖、风险区间和历史回测 | 低额度闲置、快速消耗、补充额度、跨重置、共享账号并行消耗分别回放。显示样本量，预测能力未达标时退回阈值提示 |
| D08　对比合格 Worker 与模型 | 依赖 D05、D07 和当前 Leader 计划接口。资格筛选、任务耗时校准、候选解释、建议拆分 | 在相同输入重放得到可解释一致结果。暂停、权限失效、同账号别名、已交付未释放、设备离线与无人可派分别拒绝。旁路演算对正式任务零写入 |
| D09　从预警到可验证交接 | 依赖 D08、交接与释放协议。主窗展示交接证据、原尝试、决策有效期、回读与人工确认 | 获授权的隔离环境完成一次交接。中途模拟网络中断、远端 SHA 漂移、窗口失效、用户暂停。不得重复派单、隐式释放或复用失效审批 |

**阶段门槛。** 与现行 15% 阈值和现有候选逻辑并行观测，按同一批样本比较提前量和误报。未满足预测门槛时只开放可解释的规则建议。控制能力与监控能力分别开关、分别验收。

### V3 正式版　可安装、可升级、可恢复

| 编号与交付成果 | 前置与主要改造 | 验收演示与失败用例 |
|---|---|---|
| D10　跨平台与第二供应商可用 | 依赖 D04–D06。Windows 首发质量，macOS 菜单栏、Linux 桌面及无界面代理分级支持；Codex 与 Claude Code 双来源实测 | 在各声明支持的系统完成安装、采集、休眠与重启。每种工具分别验证身份、额度、Token、活动和会话绑定。未实测矩阵显示实验性或未支持 |
| D11　用结果校准下一轮计划 | 依赖 D06、D08。预算与实耗、重复读取证据、模型适配、返工、等待成本、跨项目聚合和历史导出 | 可从已验收功能追到所有尝试，缺字段时不计算虚假命中率。对照一组任务给出下一轮估算区间与样本量，支持关闭分析 |
| D12　升级、迁移和故障恢复 | 依赖所有拟发布成果。安装器签名、差分验证、备份恢复、诊断包、权限隔离、性能压测与降级 | 干净安装、上一版升级、迁移中断、磁盘满、损坏投影和回滚全部走通。72 小时常驻，含至少一次掉线与休眠。发布候选固定版本复验，保留结果清单 |

**首选演示顺序。** 先做 D01–D03 的真实 Windows 场景，再开通 Hub 与第二台机器。采集可信之后才向 Leader 显示决策建议。D10 的平台可行性应在 D01 设计时就试验，D12 的升级与回退则从首次生成安装包起持续验证。这里按用户看到的结果划阶段，不把所有风险留到发布前。

**人员与工期。** 每个成果需要桌面体验、数据协议、Leader 执行与测试设备的对应负责人，兼任可以，评审与自批分开。当前没有确认投入人数、设备可用日或历史桌面交付速度，故不承诺日历日期。D03 完成后用实测的同类成果耗时、外部等待与返工比例给出后续区间，每阶段复核一次。


## 08　数据迁移、灰度和回滚

| 步骤 | 操作 | 通过条件与回退 |
|---|---|---|
| 盘点与快照 | 固定原版本、账号映射、事件头、项目权限、额度摘要、历史范围和迁移工具版本。保留私有备份 | 先演练还原。无法还原则继续旧版只读，不启动迁移 |
| 旁路导入 | 新存储独立命名空间，版本化 schema、来源、时间语义和隐私级别。旧百分比放入 legacy 未分窗，旧累计量作参考基线 | 旧记录不被覆盖；同批重复导入数量不变。缺字段列出差异，不补造历史 |
| 双轨对照 | 旧采集与新投影使用同一份授权输入，按账号、窗口、项目、模型、日界核对 | 不同时开启两份平台轮询。发现差异定位到观测键；不能证明同一来源则隔离，而非相加 |
| 逐级启用 | 本机只读 → 单项目两机 → 多项目只读 → 旁路建议 → 经批准的受监督交接 | 每级都可独立关闭。监控故障回退至人工核实，保持原 Worker 和租约。持续记录未解决的差异 |
| 升级与回滚 | 活跃执行时延后需要重启服务的升级；先验证包签名和存储兼容，再切换版本 | 关闭写入入口，回读远端实际事实，恢复旧程序和兼容视图。新事件只追加，禁止用旧备份覆盖新产生的派单或交接事实 |

新契约建议分别覆盖 `quota-window`、`usage-contribution`、`task-binding`、`device-observation`、`schedule-suggestion`。持久化变更同时交付 JSON Schema、旧版本读取器、示例、变更说明、幂等迁移和回滚测试。数据保留建议从额度明细 180 天、日汇总 730 天起步，用户可缩短；本机敏感明细可关闭。清除本机统计与删除项目审计事件必须有不同的操作路径。

## 09　建议发布门槛与验收证据

下列数字是建议目标，用来做取舍，尚未完成性能实测。初始性能基线建议锁定 Windows 11、4 核、16 GB 内存、SSD、三实例。所有报告注明机型、电源模式、缩放、样本量和版本。多设备规模单独加测。

| 维度 | 验收目标 | 如何取证 |
|---|---|---|
| 操作成本 | 从预警到看到受影响任务和原因不超过两次点击。从贴边栏进入具体任务无需重新搜索 | 录屏及任务走查，至少 5 名试用者，记录误解和失败路径 |
| 冷启动与常驻 | 冷启动至首次可操作 P95 ≤ 3 秒，已有服务时小窗展开 P95 ≤ 250 毫秒。隐藏稳定 10 分钟后全套新增进程平均 CPU ≤ 整机 1%，私有工作集总和 ≤ 350 MB | 至少 30 次启动，同机同版本测量。隐藏、展开、动效、纯色和低功耗分别记录，排除真实模型进程 |
| 数据时效 | 本机收到有效用量事件至主窗更新 P95 ≤ 3 秒，局域网二次分发 P95 ≤ 5 秒。平台额度另显示实际采样年龄 | 对照采集、接收、提交、渲染四个时间戳。轮询等待单列，不能用前端刷新频率代替平台实时性 |
| 计量与同步 | 10 万事件、重复、迟到、截断、切换来源和模拟重启后，固定真值样本重复计量 0，未归属显式可查 | 导出期望与实际的差异表，覆盖 2 项目、2 设备、3 实例、同池并发、版本回退 |
| 权限与恢复 | 跨项目明细误显、未经授权写入、超时自动释放、暂停后新增派单、重复派单均为 0 | 按管理员、Leader、Worker 和撤销成员核对 UI、接口、缓存和导出，网络中断后重演 |
| 预测效果 | 初期仅旁路，至少覆盖 30 次真实低额度或耗尽事件，并保留未耗尽对照时段。建议提前 15 分钟以上命中率 ≥ 80%，提醒误报率 ≤ 20%，同时报告分平台样本量 | 按时间顺序切分回放，未来数据不参与预测。预警按同池周期去重。预先定义 2 小时内触线为命中，因人工干预无法判断者独列；样本不足不宣称有效 |
| 运行稳定性 | 72 小时内无丢任务证据、无持续性内存增长、断线恢复后不重复认领。系统无权限或离线仍能安全退出 | 固定版本日志和资源曲线，演练系统睡眠、Hub 断线、网络抖动、强制结束 UI、存储写失败和设备归属变化 |

### 首个交付包可以直接采用的验收脚本

1. 在没有 Token Monitor 的 Windows 11 测试机安装候选包。允许跳过账号配置，先在示例模式浏览。验证不读取未选择的会话目录。
2. 选择一个获授权的 Codex 实例，预览拟采字段，确认工作区和绑定。核对平台实际回显与窗口展示，记录差异和采样时间。平台没有返回的窗口应保持未知。
3. 点击托盘，打开小窗和主工作台，切换透明或纯色，关闭又重开。检查进程与采集记录，证明不重复启动、不因悬停追加采集。
4. 模拟断线和重新登录。旧读数带时间，身份发生变化时原绑定停止参与判断。升级或结束 UI 不改变原任务。导出脱敏诊断并检查内容。
5. 回读项目事件头，确认只读演示没有新增派单、预留、释放或 GitHub 评论。证据按完整 SHA、安装包校验值、系统版本、测试命令、截图、时间和未验证项整理。

## 10　评审结论与交付范围

**推荐路线。** 桌面端作为主要工作入口，Web 保留远程查看和管理，Headless 覆盖服务器。能单独安装使用，也能读取现有 Token Monitor Hub。优先做到“看得准、找到人、说清依据”，之后才开放受监督的操作。选择平台时以交互手感、数据正确性、运行开销和维护风险的对照测试决定，不因已有框架而锁死设计。

**设计验证。** 原型在 Chromium 走查四个主页面、悬停历史、贴边切换、弹窗、导出、模拟暂停和异常场景，320、390、768、1024、1440 像素视口无整页横向溢出。以上仅为设计原型的交互走查。后续实现需在独立的发布候选上验证。

**仍需真实验证。** Windows 安装包、系统托盘、原生材质、签名升级、跨平台体验、用户真实身份映射、Token Monitor Hub 互通、额度与用量对账、预测命中率以及跨机交接均待后续开发与验收。本次归档没有安装桌面进程、读取真实会话或启动 V3 实施。
