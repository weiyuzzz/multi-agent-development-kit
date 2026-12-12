# MADK-53-R3｜Codex 能力核查

2026-12-12，Linux x86_64，Python 3.12。当前环境的 `codex --version` 输出 `codex-cli 0.172.0-alpha.2`。云任务限定为该版本实验性的 `codex cloud` 命令面；本地指当前机器上的 CLI。未检查 Web UI、账户、授权、费用或任何真实任务。以下每项的真实执行证据均为 **未验证**。

## 依据

OpenAI 官方仓库 [rust-v0.172.0-alpha.2](https://github.com/openai/codex/releases/tag/rust-v0.172.0-alpha.2) 对应提交 `3abf31016e5dce07567454292571151829135df0`。按版本字符串选择文档，未做本机二进制来源鉴定。

- [官方 SDK 文档](https://github.com/openai/codex/blob/3abf31016e5dce07567454292571151829135df0/sdk/typescript/README.md) 说明 SDK 包装 CLI，支持开启线程、流式事件、同线程后续轮次以及按 ID 恢复。它不证明 CLI 可随时向运行中的任务插入消息。
- [CLI 命令说明](https://github.com/openai/codex/blob/3abf31016e5dce07567454292571151829135df0/codex-rs/cli/src/main.rs#L156-L216)、[exec 参数与恢复](https://github.com/openai/codex/blob/3abf31016e5dce07567454292571151829135df0/codex-rs/exec/src/cli.rs#L86-L203)、[Cloud 子命令及参数](https://github.com/openai/codex/blob/3abf31016e5dce07567454292571151829135df0/codex-rs/cloud-tasks/src/cli.rs#L15-L50) 为同版官方源码中的命令文档。云端列出 exec、status、list、apply、diff。
- [官方云客户端说明](https://github.com/openai/codex/blob/3abf31016e5dce07567454292571151829135df0/codex-rs/cloud-client/README.md) 描述另一套原生 ThreadService 的 Resume 和 Attach。受理不保证就绪，断开观察不等于停止。未证实它与 Cloud task ID 互通，不能将其计入 cloud CLI 能力。
- 本环境访问 [CLI 参考](https://developers.openai.com/codex/cli/reference/)、[非交互模式](https://developers.openai.com/codex/noninteractive/) 和 [Cloud](https://developers.openai.com/codex/cloud/) 返回 403。以上判断使用已读取的官方仓库文档与命令说明，未将无法访问的页面作为证据。

## 能力矩阵与只读观测

表内命令仅表示帮助中出现的语法。实际仅运行版本查询和带 `--help` 的帮助查询，未运行任何任务操作。部分帮助调用在 stderr 警告只读文件系统无法创建 PATH 别名，退出码为 0，未调整权限或配置。

| 能力 | 本地官方依据 | 本机本地帮助 | 云任务官方依据 | 本机云端帮助 |
| --- | --- | --- | --- | --- |
| 独立启动 | 新的非交互运行 | exec [PROMPT] | 新建任务 | cloud exec --env ENV_ID [QUERY] |
| 读取状态 | 仅本次进程事件流 | exec --json 输出 JSONL | 按任务 ID 查询 | cloud status TASK_ID，另有 cloud list |
| 恢复 | 按持久会话 ID 继续 | exec resume [SESSION_ID] [PROMPT]，另有交互 resume | 未知 | 未见对应子命令 |
| 追加 | 向已有会话排队 | queue --thread THREAD --message TEXT | 未知 | 未见对应子命令 |
| 暂停 | 未知 | 未见可确认暂停的命令 | 未知 | 未见对应子命令 |
| 停止 | 未知 | 未见可确认终止的命令 | 未知 | 未见对应子命令 |

独立启动不保证目录或权限隔离。本地 agents 帮助只说明浏览和切换会话，未证明可按 ID 读取实时状态。恢复必须使用明确 ID，避免 --last 误选。排队不证明送达、立即执行或唤醒。不能从本地退出、断线、超时、丢失事件、暂停接单或模拟回执推断远端已停。状态不明维持 unknown/held，不重发、不转派、不释放。

## 复现

在安装本分支开发依赖的仓库根目录运行：

```sh
python -m pytest -q tests/host_session/test_capabilities.py
python -m madk_core.host_session.capabilities
```

第一条仅回放合成帮助，覆盖缺失工具、非零退出、超时、版本不明及局部命令不符。第二条需要可信 PATH，固定执行 codex --version，版本完全匹配后仅对 exec、exec resume、queue、cloud exec、cloud status 追加 --help。每次最多等待 5 秒。无需提供账号或任务 ID。输出到终端，不保存原始帮助或错误。

- reference 表示已审阅版本的文档范围，stream_only 和 queue_only 分别限定事件流与排队。
- environment 的 help_present 仅证明本机帮助匹配。工具缺失、版本未审阅或帮助不匹配时对应环境项为 unknown。不同版本应重新审阅后再更新匹配规则。
- execution 固定为 unverified。不得据此自动启动任务或自动恢复。

## 一次最小真实验收计划（尚未执行）

1. 单独取得用户对费用上限、一次尝试、时限、指定测试环境与停机负责人的明确批准。使用无秘密、无生产权限的一次性空白测试库；先确认有人工终止与核验途径，否则不启动。
2. 只验云端启动与状态查询。由获授权操作者提交一个任务，尝试数 1，提示为“仅回复 MADK-R3-OK，不使用工具，不修改文件”。记录脱敏任务标识、版本和 UTC 时间。提交结果不明时只查证，禁止重复提交。
3. 对同一任务 ID 做有界只读状态查询。确认终态成功、输出符合预期、没有文件变化及额外尝试，记录耗时与实际费用。超时或身份不符立即停止自动操作，由负责人核验终止，继续保持 unknown/held 直至取得证据。
4. 仅将确有观察的云端能力升级为已验证。保存脱敏证据交 Leader 审核。本地运行、追加、暂停、停止及恢复均需另行授权验证。
