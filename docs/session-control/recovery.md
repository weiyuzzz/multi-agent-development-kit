# MADK-53-R1 本地恢复试验

## 接口能力与证据（开发前静态核对）

候选接口为 Codex App Server。Linux x86_64 安装包元数据 codex-package.json 标示 0.172.0-alpha.2。静态检索该版本 bin/codex 的字节串得到下表。仅确认名称存在，未启动 Codex，未访问设备、会话数据或远程服务。

| 候选能力 | 静态证据 | 运行验证 |
| --- | --- | --- |
| 创建与重新打开线程 | thread/start、thread/resume | 未验证，重新打开不保证继续执行 |
| 发起及中断一轮 | turn/start、turn/interrupt | 未验证，中断请求不能作为已停止证明 |
| 命令审批请求 | item/commandExecution/requestApproval | 未验证，不能据此推定具备 MADK 审批授权 |
| 跨重启去重、结果查询、远程唤醒、租约确认 | 无可用运行证据 | 均未验证 |

本轮只使用合成指令和模拟执行器。真实集成仍依赖 #52。

## 四次独立进程演示

在已安装本分支开发依赖的仓库根目录运行。选择仅供演示的本地空闲文件名，重复演示请换新文件。不要提交数据库。

```sh
python -m madk_core.session_control.recovery_demo demo53.db start
python -m madk_core.session_control.recovery_demo demo53.db retry
python -m madk_core.session_control.recovery_demo demo53.db verify
python -m madk_core.session_control.recovery_demo demo53.db resume
```

| 步骤 | 指令 | Worker | Leader | 当前会话 |
| --- | --- | --- | --- | --- |
| start | 直达暂停，模拟回执丢失 | unknown | failed | unknown |
| retry | 同 ID 重投，单独重试同步 | unknown | synced | unknown |
| verify | 查证原始结果 | confirmed | synced | paused |
| resume | Leader 转达新 ID 的恢复请求 | confirmed | known | running |

前三行 issued_at 相同。所有行 lease 均为 held。恢复操作要求显式发出新指令。没有自动恢复、转派或释放入口。两处真实子进程异常退出测试可运行：

```sh
python -m pytest -q tests/session_control/test_recovery.py -k process_dies
```

## 本地格式与兼容性

LocalSession.create 独占创建合成 SQLite 文件，LocalSession(path, target) 只打开已有文件。每次操作在 BEGIN IMMEDIATE 后重新读取绑定和当前状态。仅支持本地可信文件，禁止用副本并行执行同一任务。位置由调用方保留，文件丢失或损坏须人工核对，不能新建空库冒充恢复。

SQLite user_version 固定为 1。三张表如下。

| 表 | 字段和约束 |
| --- | --- |
| session | 唯一一行。target 是 [四字段 JSON](../../schemas/session-control/target.schema.json)，state 为当前会话状态，pending 为唯一未决 command_id 或 NULL |
| receipts | id 主键为 command_id，snapshot 是 [v1 回执 JSON](../../schemas/session-control/receipt.schema.json)，包含完整命令、UTC issued_at、审批决定、Worker 结果、Leader 同步结果及尝试数。历史行内会话状态是写入时观测，当前状态以 session 为准 |
| evidence | id 主键引用 receipts.id，result 为模拟 Worker 的 confirmed、failed 或 rejected |

固定绑定加 command_id 定位记录，命令正文、动作、通道均须一致。未知库版本、不同绑定、同 ID 内容冲突均拒绝。#57 的内存 API 和演示保持原样。单条旧回执缺少完整未决状态及执行证据，不能导入为恢复库。原有审批、拒绝、暂停与恢复规则见 [状态表](README.md)。

## 提交边界

1. 发出及模拟 Leader 通知结果同事务记录。同步重试只更新失败的同步结果，不进入执行路径。
2. 只有看到 sent 的调用方能提交 unknown/held 再进入模拟执行。此前退出仍为未执行的 sent，重新打开不会主动投递。
3. 模拟执行后独立提交 evidence。此提交前崩溃或暂停无响应时，缺少结果无法证明未执行。即使显式 reconcile 也保持 unknown，禁止继续派发。
4. 控制端单独核验并提交回执。证据已提交但回执未提交时，重新打开、重复投递及同步均不会消费证据。显式 reconcile 才按原始结果更新状态。模拟失败或拒绝表示已确认未生效。

此设计优先避免重放，可能永久停在 unknown。SQLite 文件只供本地试验，未修改 MADK 事件存储。未验证跨设备、真实执行器、真实通知、断电或数据库被篡改后的恢复。
