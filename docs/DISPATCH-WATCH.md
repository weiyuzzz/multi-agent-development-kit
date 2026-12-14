# #51 第一期：派单与交付提醒

`madk github poll` 在前台读取一个私有 Project MADK 仓库。Worker 和 Leader
使用同一个命令，身份来自已认证 Agent 和项目配置。每轮向终端输出一行 JSON。
只在指定本机目录写入可重建的 SQLite 游标。不会认领、注册 Session、创建工作区、
发布评论、启动 Agent、改变派单状态、释放租约或合并 PR。

## 启动

在已安装此版本和 device 依赖的环境中，用自己的已登记设备替换示例名。
缓存应使用仓库外的个人目录，不向其他用户开放。示例仓库和身份均为占位符。

~~~sh
madk github poll --project-repository owner/project --device worker-a --cache-dir ../private-cache
madk github poll --project-repository owner/project --device leader-a --cache-dir ../leader-cache --rounds 3 --interval 120
~~~

默认只查一次。可设置 1 至 30 轮，上一轮结束后等待 60 至 3600 秒，默认 120 秒。
可用 Ctrl+C 停止。仅使用 github.com、默认分支和默认配置路径。设备模式沿用
gh 与原生凭证存储。无桌面且已获授权的宿主可省略 --device，按现有 GitHub
适配器流程由安全环境提供 GITHUB_TOKEN 和 MADK_AGENT_CREDENTIAL。
不要将凭据值放在参数、缓存、测试输出或 Issue 中。

## 谁会看到什么

| 身份 | 事件 | 提示后的人工操作 |
| --- | --- | --- |
| Worker | 当前 Leader 发布给本人的 assignment.created，保留 active 或 reserved | 核对 Issue 原始 Packet、项目授权、暂停状态和执行位。预留不授予执行权 |
| Leader | assignment.delivered | 独立核对已持久化的交付报告、PR、完整提交和停工证据 |
| Leader | assignment.handed_off | 核对 Issue 和管理库的交接报告、提交及原 Session，确认剩余工作 |

例如 Worker 的 notifications 数组中一项为：

~~~json
{"event_type":"assignment.created","assignment_id":"asg_example","issue_ref":"owner/business#12","assignment_type":"active"}
~~~

使用返回的两个标识回读，不能从提醒直接开始工作：

~~~sh
madk github context --project-repository owner/project --device worker-a --issue "owner/business#12" --assignment-id asg_example
~~~

Leader 通知用 worker 字段标明原 Worker，并附有界摘要：交付事件含 checkpoint_commit 与 pr_url，交接事件含 checkpoint_commit、handoff_id 与 branch；格式不合法的字段直接丢弃，不回显原始载荷。--limit 控制每轮最多输出条数（默认 10，1–50），超出部分计入 truncated，游标仍推进到本轮末尾，重复运行零新增。
事件可能早于报告文件或 Issue 评论到达。若缺件，保留记录并交由 Leader 核对，
不能把事件本身当成交付完成或授权。普通 PR、自由文本评论及未写入管理仓库的
人工派单不会触发提醒。与针对公开 Issue 的 [inbox-watch](inbox-watch/README.md)
独立，游标不共用。

## 读取、去重和恢复

1. 固定默认分支 HEAD 的完整 SHA，按该版本核验私有仓库、Agent、角色与配置，
   复用适配器读取分区或旧格式事件。输出前再向当前分支核对身份。只投影允许的
   业务仓库。交付必须与原派单的 Worker 和 Issue 对应。
2. 每行包含 project_id、role、revision、initial、notifications、prompt 和
   恒为 false 的 execution_authorized。首次 initial=true 回放历史，Leader 可能看到
   早已评审的记录。Worker 跳过同一快照中已有交付或交接的派单。旧人工释放、
   暂停或外部变更可能没有对应事件，不能由列表推断当前占用。
3. 后续只提示上次成功输出后的新增事件。无提醒时数组为空，prompt 为 null。
   SQLite 按仓库和认证身份（含项目和角色）分区，只保存作用域摘要、条数及
   有序事件前缀摘要。每轮仍需读取完整历史，适用于小规模受监督试点。
4. 在本机写事务中核对前缀，刷新标准输出后提交。并发使用同一缓存时串行推进。
   输出后、提交前中断可能重放。输出成功不代表人已阅读。不同缓存独立提醒。
5. 认证、网络、历史冲突或存储失败时停止，检查身份、远端历史和本机目录。
   不自动重置游标。确认历史后可另选空目录回放。新旧身份不可共用授权。

## 离线验证

~~~sh
python -m pytest -q tests/test_dispatch_watch.py tests/test_delivery.py tests/test_outcome_context.py
~~~

测试使用内存 GitHub 替身和临时 SQLite，通过真实适配器发布派单、交接和 PR
交付事件，检查角色隔离、历史回放、失败重试、身份变化、预留提示及无远端写入。
无需生产部署或运行后台服务。
