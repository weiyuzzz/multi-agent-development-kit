# MADK React 工作台

正式入口默认使用只读项目数据，支持成员、派单、会话、交接和本机 Host 观测。另有独立的离线导入、GitHub 进度与待审报告。详见[构建、启动与终端配对](../docs/overview/README.md)。

## 离线交付与许可

在 web 目录运行 `npm ci` 和 `npm run build`。构建成功后，工作台 `dist/` 和独立登录页 `dist/login/` 各有一份 `LICENSES.madk.txt`，包含项目原文和该入口实际打包的依赖版本、许可标识及完整声明。`licenses.json` 是对应的 Vite 依赖清单。单独交付登录页时保留该目录的两份文件。维护者直接从交付目录读取，两个 Python 服务的可访问路径不变。

从同一份源码和依赖运行 `node --test tools/check-notices.mjs` 可复核。缺项、重复、版本或原文不符时停止交付。核对锁文件、`node_modules` 和实际打包模块后干净重建，不要沿用失败时残留的目录。依赖变更时同步复核两个入口各自的预期清单。当前按顶层单版本及 `LICENSE` 文件核对，变更布局须先调整工具。构建工具依赖和人工许可审核另行核对。

## 私网登录试点

[独立登录服务](../docs/web-access/LOGIN.md)使用单独的 /login 入口。默认仅验证组织身份。配置授权文件和隔离账号目录后，管理员可管理账号、项目、成员与导入清单，核对占用及审计。Leader 只读授权项目，Worker 仅查看所属项目摘要。该服务不启动或接管本机工作台。

使用键盘登记账号、查看设备与额度或编辑项目时，按 Esc 或选择「取消」可放弃本次编辑。焦点回到打开对话框的按钮。多个账号都有「设备与额度」时，按 Enter 可重新打开刚才的账号。

## 开发演示

仅开发服务器的 `/?demo=1` 使用 Demo.tsx 和 data.ts。下列演示交互和截图仅适用于这个地址。生产构建不提供演示入口，未连接时不回退到样例。

在 web 目录使用 Node.js 22.12+（验证版本 24）运行：

```sh
npm ci
npm run dev
```

打开 Vite 输出的本地地址。执行 npm run build 做类型检查和生产构建。运行 npm test 验证 Chromium 交互，可用 CHROMIUM_PATH 指定本地浏览器。未指定时优先使用 /usr/bin/chromium，否则使用 Playwright 管理的 Chromium（首次运行前执行 `npx playwright install chromium`）。CAPTURE=1 npm test 会更新截图。

[桌面](screenshots/1440.png) · [平板](screenshots/820.png) · [手机](screenshots/390.png)

选择项目 → 查看项目任务 → 任务详情 → 会话详情。暂停请求需手动模拟停止回执。心跳异常不会释放租约。暂停项目限制新调度，解除后逐个继续。更换执行者时确认模拟检查点，生成新分配编号。审批只记录决定，不自动合并或唤醒会话。

## 后续接口建议（#27 / #28，路径待定）

data.ts 中 Provider.load 返回初始模型。真实接入需将静态目录、测试证据与模拟时间也改为服务端数据，并用服务端命令和回执替换 Demo.tsx 中的本地变更。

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

## 第二轮监控台演示

[设计规范](DESIGN.md) · [改版前](screenshots/before.png) · [前后对照](screenshots/comparison.png) · [深色总览](screenshots/dark.png) · [执行者](screenshots/workers.png) · [看板](screenshots/board.png) · [会话](screenshots/session.png) · [审批](screenshots/approval.png) · [回执](screenshots/receipt.png)

执行活动图是截至 14:32 的固定模拟快照，可按项目、15 或 60 分钟查看。白色柱为选中分钟，橙色柱为峰值。指向、拖动或按方向键读取。实时日志独立模拟，刷新读取本地快照，不会拉取远端数据。

在执行队列点开首条任务，选择“直达 Worker”，输入普通指令并确认。在线执行者回执显示已确认，Leader 的首次同步故意模拟失败。选择“仅重试同步”并确认，原编号保留，同步变为成功。也可选择“Leader 转达”。勾选范围或权限变更或命中示例关键词时保持待确认，原型不会执行指令或扩权。关键词仅作演示，实际权限需由后端判定。

后续将事件分钟桶、执行记录和变更文件由模拟数据替换为接口返回。指令接口需提供唯一指令 ID、通道、目标分配、确认状态、Leader 同步结果。单独的同步重试接口只接收原指令 ID 和幂等键，禁止再次下发执行请求。

## 本地只读快照（#28 第一轮）

在侧栏选择「导入快照」（手机先打开菜单），填写预期项目 ID `demo`，从 [samples](samples) 选择一个 JSON 文件。可在 [桌面](screenshots/import-1440.png) 和 [手机](screenshots/import-390.png) 截图中查看第 11 秒的结果。

- 只接受单个 UTF-8 JSON 文件，最多 1 MiB。使用仓库 [响应 Schema](../schemas/monitoring/response.schema.json) 校验 v1 `workers` 成功响应。项目 ID 必须与输入和每一行一致，执行者编号不得重复。原始 Host 数据、其他资源、响应数组及错误响应均不接受。
- 表单用于核对下一份文件。导入失败会提示原因并保留上一份有效快照。项目名和 UTC 时间以记录上方的快照信息为准。文件仅在浏览器内存中处理，离开导入页即清除。模拟工作台的日志计时器在此期间暂停，无任务或账号写入入口。
- 快照时间 `as_of` 是历史观测时点。对比 `cached-10.json` 和 `cached-11.json`，同一心跳在第 10 秒仍有效，第 11 秒已过期。上次任务和执行状态不证明目前仍在运行。没有可信期限的 Host、未知来源和已经过期的记录不能显示在线。明确停止保留停止状态。无 Host 时使用 #56 的 300 秒边界。
- 另外提供 online、paused、stopped、reconnected 和 empty 样本。暂停接单与停止执行独立。任何状态均不授予或释放执行权。项目 ID 校验不能验证来源或身份，正式鉴权和管理 API 仍依赖 #27。仅使用脱敏演示数据。

在仓库根目录安装 Python 开发依赖后运行以下命令。脚本调用 #63 的固定时钟演示 `examples/worker-host/demo.py --heartbeat-samples`，按 #64 的 [复验方式](../docs/monitoring/check_host_demo.py) 查询并校验监控响应。仅写入七个样本文件。

~~~sh
python -m pip install -e ".[dev,yaml]"
python web/generate_snapshots.py
cd web
npm ci
npm run build
npm test -- snapshot.spec.ts
~~~

如需重新拍摄导入页截图，在最后一步设置环境变量 `CAPTURE=1`。Windows 可通过 `CHROMIUM_PATH` 指定本地 Chromium 可执行文件。
