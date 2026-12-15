# MADK 架构图解

以 [PR #231](https://github.com/weiyuzzz/multi-agent-development-kit/pull/231) 合并后的 `fc9f67a` 为基线。下面区分当前工作台的实现、[协作协议](CORE-PROTOCOL.md)规定的流程和[长期部署设计](ARCHITECTURE.md)。启动参数见[工作台操作指南](overview/README.md)。

## 1. 工作台上的信息从哪里来？

![三类记录与设备心跳由本机 Python 服务汇总后交给 React](overview/architecture.zh-CN.png)

箭头表示读取结果的流向。一个启动器绑定一个项目，可额外读取一个登记过的业务仓库。项目本身可以管理多个业务仓库。

| 想知道什么 | 去哪里核对 | 不能据此推断什么 |
| --- | --- | --- |
| 谁负责、派给了谁、租约是否释放 | 私有项目管理仓库的配置、成员登记、派单包和事件 | 代码已经合并 |
| 做了什么、测试是否通过 | 业务仓库的 Issue、分支、提交、PR 和 CI | 执行会话已经停止 |
| 账号还有多少共享额度 | 可选的本机全局登记目录，按账号读取手工记录 | 供应商此刻的实时余额 |
| 设备最近是否有响应 | 本机 Worker Host 数据库或同步来的心跳报告 | 某项任务正在执行 |

工具包仓库维护协议、Python 服务和 React 源码。开发 MADK 自身时，它也充当业务仓库。例如 #231 的代码从 `fix/react-workbench-28` 的 `09c9050` 合到 `main`，合并提交为 `fc9f67a`。这条 Git 记录可以证明代码交付，是否走过派单流程仍需查项目记录。

## 2. 打开页面后，刷新一次会发生什么？

[启动器](../src/madk_core/local_launcher/)在本机回环地址提供 `web/dist` 和[同源 API](../src/madk_core/web_read_api/)。[React 工作台](../web/Workbench.tsx)只接收筛选过的字段。GitHub 令牌和 Agent 凭证留在服务端。当前启动方式无需部署跨设备 Web 服务。

```mermaid
sequenceDiagram
    participant T as 私人终端
    participant R as React 工作台
    participant P as 本机 Python 服务
    participant M as 项目管理仓库
    participant B as 业务仓库
    T->>P: pair
    R->>P: POST /pair/request
    T->>P: 60 秒内 confirm-workbench 并核对八位码
    loop 授权期内每 30 秒
        R->>P: GET /v1/workbench
        P->>M: 检查 HEAD（间隔至少 25 秒）
        alt 项目版本变化或首次读取
            P->>M: 按同一 SHA 读取配置、登记、派单和事件
        else 版本未变
            P->>P: 复用已校验的项目数据
        end
        opt 指定业务仓库
            P->>B: 独立查询开放的 Issue、PR 和检查结果
        end
        P->>P: 补充已配置的额度与设备观测
        P-->>R: 返回项目快照与核对时间
    end
```

- **代码已更新，项目版本却没变。** [项目读取](../src/madk_core/overview/source.py)和[业务查询](../src/madk_core/overview/business.py)各自更新。`revision` 指向管理仓库，`as_of` 表示项目数据生成时间，`checked_at` 表示最近一次核对时间。业务页仅展示有限的开放记录，查历史合并请回到 GitHub。
- **页面仍有内容，能否操作？** 刷新失败时旧内容只供核对。授权失效会清空视图。一次配对授权有效 15 分钟，同一服务重新配对会撤销之前的授权。

## 3. 如何从一个 Issue 找到正在干活的会话？

```mermaid
flowchart TD
    A["账号 account_id"] -->|在项目中登记| W["成员 agent_id"]
    W -->|登记执行实例| S["会话 session_id"]
    I["任务 owner/repo#N"] -->|Leader 派单| D["派单 assignment_id"]
    D -->|指定成员| W
    D -->|成员和会话同时匹配| S
    D -->|进入执行| L["租约 lease_id"]
    D -->|交付证据| G["分支、已推送 SHA、PR"]
```

同一个账号可以在不同项目中有不同成员身份。[详情抽屉](../web/RecordDrawer.tsx)关联任务与会话时同时检查成员和会话编号。仅凭同名成员、相同 Issue 编号或最近一次活跃时间，无法确定该控制哪个线程。

协议中每个项目同时只有一个活跃 Leader。每名 Worker 最多有一项执行中任务和一项预留任务。预留不持有租约，同一账号不能借多个成员身份在同一项目并行执行两项任务。

## 4. 提了 PR，为什么还不能直接换人？

以下是协议中的职责分工。工作台提供核查入口，图中的 Leader 判断需要单独完成。

```mermaid
flowchart TD
    A["Worker 推送检查点并提交报告"] --> B["Leader 核对派单、会话与 SHA"]
    B --> C{"原会话已停工且报告已保存？"}
    C -->|无法确认| D["保留占用，继续核查"]
    C -->|确认| E["Leader 明确记录租约释放"]
    E --> F{"还有未完成的工作？"}
    F -->|有| G["核对 Issue 和项目历史中的交接记录"]
    G --> H["新 Worker 从已推送 SHA 接手"]
    F -->|无| J["完成资源回收"]
    A --> K["代码评审与 CI"]
    K --> M["按合并规则和授权处理 PR"]
```

两条线分别回答“谁还可以写”和“代码能否合入”。交接记录应包含分支、完整提交 SHA、已通过及未运行的测试、剩余工作和风险。仅存在于原设备的未提交改动无法让下一台设备复现。

## 5. 第二台设备能解决什么问题？

```mermaid
flowchart LR
    A["本机 Host"] -->|只读 SQLite| P["本机服务"]
    B["另一台设备的 Host"] --> C["心跳发布进程"]
    C -->|默认每 3 秒导出观测| D["受信任的同步目录"]
    D -->|同步工具传输| P
    P --> E["工作台按时效显示状态"]
```

[心跳发布](../src/madk_core/overview/heartbeat.py)只转发已有观测。文件同步成功不会让过期心跳重新有效。已有本机心跳优先，未来时间的报告会被忽略，过期后按未知处理。同步目录由操作者维护，报告本身没有身份认证，不能用作控制授权。

单机可以测试界面、协议校验、模拟时钟和过期逻辑。两机联调重点验证实际同步延迟、断网后状态过期、恢复后重新观测，以及两端时间偏差。整个过程中，丢失心跳都不应触发租约释放。

## 6. 点击管理按钮后，谁真正执行操作？

```mermaid
sequenceDiagram
    participant R as React
    participant P as 本机管理服务
    participant T as 操作者终端
    participant X as 指定目标
    R->>P: POST /v1/workbench/proposals
    P-->>R: 返回申请编号，一次仅一笔待确认
    T->>P: 120 秒内 apply 并输入完整 request_id
    P->>P: 再核对 Leader、项目版本与目标
    alt 校验通过
        P->>X: 执行批准的操作
        X-->>P: 返回结果
    else 过期或目标改变
        P->>P: 拒绝执行
    end
    R->>P: 刷新并核对回执
```

默认只读。启用 `--manage` 后，[页面](../web/Management.tsx)可以发起申请，[管理服务](../src/madk_core/overview/management.py)在终端确认后处理。

| 操作 | 生效位置 | 边界 |
| --- | --- | --- |
| 暂停或恢复新派单 | 管理仓库 `main` 的 `.madk/project.json` | 现有任务和租约保持原状 |
| 登记额度 | `--global-registry` 指向的本机目录 | 共用账号的成员共享读数 |
| 补充指令 | 显式绑定的本机 Codex 轮次 | 接受指令不代表任务已完成 |
| 中断与继续 | [Codex App Server 适配器](../src/madk_core/codex_session/control.py) | 仅可在原线程继续本实例刚中断并确认空闲的轮次，继续会创建新轮次 |

会话控制还需 `--codex-control`。操作者负责核对项目、成员、派单、会话与实际线程和轮次的映射。设备报告不能赋予远程控制权。若显示“结果未核实”，先检查目标状态和本机 `workbench-audit.jsonl`，避免重复执行。
