# 双通道指令离线演示（#57）

在已安装开发依赖的仓库根目录执行：

```sh
python -m madk_core.session_control
python -m pytest -q tests/session_control
```

第一条命令输出五行 JSON。用户直达暂停，Leader 暂时离线。Worker 已模拟执行但回执丢失，超时后状态变为 unknown。重试同步成功时仍为 unknown。显式查到原回执后才显示 paused。最后经 Leader 转达一条新的恢复指令，确认后显示 running。

## 关联和边界

一个 Control 绑定一个已授权且正在运行的合成 Target。调用方为每条新指令生成稳定的 command_id。四个关联字段任一不符、同 ID 改变通道、动作或正文、未发出先回执均抛出 ValueError。每次调用传入完整 Command。相同指令重复 issue 返回原记录的最新状态，issued_at 始终是首次发出的 UTC 时间。snapshot 中 session_state 是查询时的观测，查询旧指令不会回滚会话。

同一实例用锁串行处理，允许一条未决 Worker 指令。未决期间新 ID 会被拒绝，调用方需先处理审批或核实原指令。Leader 同步可独立继续。模拟收件箱只同步干预指令，Worker 结果另查。模拟器仅记录调用，message 为不执行的合成文本。调用方负责可信的风险分类和人工审批输入，不从文本推断权限。

## 状态转换

| 输入或条件 | Worker 回执与会话 | Leader 同步 |
| --- | --- | --- |
| issue，leader 转达 | 合法普通操作进入 sent | known，尝试数 0 |
| issue，direct 直达 | 同上 | 自动通知一次，synced 或 failed |
| retry_sync | 保留回执和会话，绝不调用执行器 | 仅 failed 再尝试，次数加一 |
| running 收到 append 或 pause | sent，追加保持 running，暂停进入 pause_requested | 按通道 |
| paused 收到 resume | sent，仍为 paused | 按通道 |
| 运行中请求恢复、暂停中请求其他已支持动作 | rejected，不执行 | 按通道 |
| 未支持动作 | unsupported，不执行 | 按通道 |
| expand_scope、change_permissions、high_risk | awaiting_approval，decide 的 approve 转 sent，deny 转 rejected，冲突决定拒绝 | 按通道，审批不改变同步结果 |
| deliver 收到 confirmed | 暂停转 paused，恢复转 running，其他保持 running | 不变 |
| deliver 收到 failed 或 rejected | 确认操作未生效，保持请求前状态 | 不变 |
| deliver 丢回执 | pending，保留请求状态，重复投递不执行 | 不变 |
| sent 或 pending 超时 | timeout 将回执与会话标为 unknown，禁止新操作 | 不变 |
| reconcile | 只读取模拟执行结果，查无证据保持原状，终态忽略迟到通知 | 不变 |
| verify_not_executed | 显式模拟已核实原投递撤销且未执行，unknown 转 cancelled，恢复请求前观测；已有执行证据时拒绝 | 不变 |

所有路径均保留 held，模型没有释放、转派或自动恢复操作。失败回执要求明确知道未生效，结果不明用超时路径。重新连接本身不构成停止或恢复证据。确认暂停后须用新 ID 显式恢复。

## 序列化样例

第三行示例，字段约束见 [JSON Schema](../../schemas/session-control/receipt.schema.json)。

```json
{
  "schema_version": 1,
  "command": {
    "target": {
      "project_id": "demo",
      "agent_id": "worker",
      "assignment_id": "a1",
      "session_id": "s1"
    },
    "command_id": "c1",
    "channel": "direct",
    "action": "pause",
    "message": ""
  },
  "issued_at": "2026-12-12T19:31:46.269073+00:00",
  "worker": "unknown",
  "leader": "synced",
  "attempts": 2,
  "decision": null,
  "session_state": "unknown",
  "lease": "held"
}
```

本演示仅在单个进程内的同一实例保证去重。输出是诊断快照，不用于重启恢复。未接入真实存储、网络、系统命令、Codex、Worker 主机或 Web。#53 仍依赖 #52。跨进程协调、认证、持久化及真实执行结果核验留给集成阶段。

本机 Codex App Server 的隔离线程、合成追加和重开证据见 [#53 独立会话试点](codex-session.md)。
