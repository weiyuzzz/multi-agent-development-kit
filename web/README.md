# MADK 中文监控原型（#49）

仅在内存中模拟，刷新浏览器重置。无认证、外部请求或真实控制。项目筛选不提供权限隔离。趋势线、时间与额度均为虚构样例。日志每五秒模拟一次心跳，暂停接收不影响任务。

## 本地运行

在 web 目录使用 Node.js 22.12+（验证版本 24）运行：

```sh
npm ci
npm run dev
```

打开 Vite 输出的本地地址。执行 npm run build 做类型检查和生产构建。运行 npm test 验证 Chromium 交互，默认使用 /usr/bin/chromium，可用 CHROMIUM_PATH 指定本地浏览器。CAPTURE=1 npm test 会更新截图。

[桌面](screenshots/1440.png) · [平板](screenshots/820.png) · [手机](screenshots/390.png)

选择项目 → 查看项目任务 → 任务详情 → 会话详情。暂停请求需手动模拟停止回执。心跳异常不会释放租约。暂停项目限制新调度，解除后逐个继续。更换执行者时确认模拟检查点，生成新分配编号。审批只记录决定，不自动合并或唤醒会话。

## 后续接口建议（#27 / #28，路径待定）

data.ts 中 Provider.load 返回初始模型。真实接入需将静态目录、测试证据与模拟时间也改为服务端数据，并用服务端命令和回执替换 main.tsx 中的本地变更。

| 接口 | 需要的数据或行为 |
| --- | --- |
| GET /me、/projects | 角色与范围、项目配置、业务仓库、同步版本 |
| GET /agents、/devices、/sessions | 成员、设备、会话、最后心跳与新鲜度 |
| GET /assignments、/leases | 仓库与 Issue、执行与预留分配、租约和冲突 |
| GET /accounts、/quotas | 生命周期、跨项目占用、来源、置信度、观测及同步时间，缺失显示未知 |
| GET /handoffs、/pulls、/checks | 交接链、检查点验证、交付报告和测试证据 |
| GET /events | 带游标的日志流、停止回执和审计事件 |
| POST /commands | 项目暂停、任务控制、指令、优先级、交接与账号状态 |
| POST /approvals/{id}/decisions | 批准、拒绝、要求修改及原因 |

服务端须校验权限、幂等键和预期版本，冲突时重新读取 GitHub 事实。真实身份管理、注册、设备控制和首次接管流程留给后续集成。

## 第二轮监控台

[设计规范](DESIGN.md) · [改版前](screenshots/before.png) · [前后对照](screenshots/comparison.png) · [深色总览](screenshots/dark.png) · [执行者](screenshots/workers.png) · [看板](screenshots/board.png) · [会话](screenshots/session.png) · [审批](screenshots/approval.png) · [回执](screenshots/receipt.png)

执行活动图是截至 14:32 的固定模拟快照，可按项目、15 或 60 分钟查看。白色柱为选中分钟，橙色柱为峰值。指向、拖动或按方向键读取。实时日志独立模拟，刷新读取本地快照，不会拉取远端数据。

在执行队列点开首条任务，选择“直达 Worker”，输入普通指令并确认。在线执行者回执显示已确认，Leader 的首次同步故意模拟失败。选择“仅重试同步”并确认，原编号保留，同步变为成功。也可选择“Leader 转达”。勾选范围或权限变更或命中示例关键词时保持待确认，原型不会执行指令或扩权。关键词仅作演示，实际权限需由后端判定。

后续将事件分钟桶、执行记录和变更文件由模拟数据替换为接口返回。指令接口需提供唯一指令 ID、通道、目标分配、确认状态、Leader 同步结果。单独的同步重试接口只接收原指令 ID 和幂等键，禁止再次下发执行请求。
