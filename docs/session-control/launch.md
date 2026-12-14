# 认领后的独立 Codex 会话（#194）

`madk github launch-session` 为一份已核实的 Active 派单创建独立的本机
Codex App Server 线程。仅注入上下文和监控，不调用 `turn/start`、执行测试命令、
检出业务代码、注册远端 Session 或改变租约。启动线程的同意仅对本次启动有效。

## 使用流程

在已安装工具包的可信终端使用当前 Worker 的环境凭证，或给以下命令追加
`--device WORKER_ID`。使用已审阅的 Codex CLI、同一私有本机状态目录及默认项目分支。
先替换仓库和派单 ID。不要将凭证值传入命令行或放入派单正文。

~~~sh
madk github launch-session --project-repository OWNER/PROJECT --assignment-id asg_example
~~~

默认预览与显式 `--dry-run` 等价。它只验证远端候选与上下文大小，输出
`preview`，不要求已有本机认领，不写文件，不拉起 Codex。实际拉起必须先有
[#190 认领](../WORKER-HOST-PILOT.md)。如果尚未认领，先运行第一条并核对返回的
派单 ID、Issue、原始 Packet、摘要、执行位和已有会话，再运行第二条。

~~~sh
madk github auto-claim --project-repository OWNER/PROJECT --claim --state-dir ../private-host
madk github launch-session --project-repository OWNER/PROJECT --assignment-id asg_example --state-dir ../private-host --launch --heartbeats 3
~~~

主持人须在交互终端核对 Worker、Issue 及 Packet SHA-256，逐字输入本次
`LAUNCH` 提示中的派单 ID 和随机码。空答、错误输入和重定向输入均拒绝。
确认绑定项目、Worker、派单 ID 和完整 Packet SHA-256。自提示开始，输入和复核须在 300 秒内完成。超时后即使输入正确也须重新启动确认流程。
确认后重新拉取并核实项目提交、身份、派单计划、事件、Issue 和 Packet。
两次核实之间，其他派单或交接推进 HEAD 不会单独使确认失效。注入使用复核时的快照。
单次读取期间 HEAD 变化仍会中止，以免混用不同版本。
本机锁贯穿核对、确认、注入、监控和清理。认领记录的派单、摘要及历史前缀
必须一致，派单内容变更或暂停将阻止启动。不同机器或目录之间没有分布式锁。

## 隔离、回执和故障

沿用 [#53 的本机隔离](codex-session.md)。在状态目录的 `codex-launch-v1`
下独占创建项目与派单专属目录。独立 HOME、CODEX_HOME 和空工作区只用于
本次只读线程。启动环境不继承 GitHub 或 MADK 凭证。除固定试点标记外只追加
一条 UTF-8 JSON 消息，含项目、Worker、提交、`execution_authorized=false`
和单份 Worker 上下文字段白名单。上限 6000 字节，超限拒绝整包。消息保存在
本机私有线程日志中。勿将秘密写入任何字段。RPC 和日志计数确认消息已落盘，
不证明模型已读。

标准输出每行一条 JSON。所有回执均不授予执行权、不释放租约。实际启动用
`local_session` 关联同一组回执，不暴露原始线程 ID、路径、任务正文或上游错误。

| status | 含义 |
| --- | --- |
| preview | 仅远端预览，报告 context_bytes 和人工确认要求 |
| declined | 确认未通过，未启动 |
| heartbeat | thread/read 核对同一 UUID、目录、日志路径与空闲状态后才发出序号和 UTC 时间 |
| stopped | 预定检查已完成，宿主已等待本机子进程退出，报告检查数和 UTC 停止时间 |
| unknown | 启动、注入、监控或清理中断，禁止据此推断停工或重试 |

默认检查三次，可选 1 至 60 次，检查之间等待两秒，每次 RPC 等待回复最多
15 秒。本机暂停或停止请求在下次检查时阻止继续。预览和正常结束返回 0，
拒绝、未知或校验失败返回 2。进程被强杀或输出中断可能没有最终行，同样按
未知处理。保留原目录，同一派单不自动重开或替换。请人工核对进程、线程及
原 Session，正式停工和交接仍按项目协议办理。

## 复验

~~~sh
python -m pytest -q -m 'not live' tests/test_session_launch.py tests/test_auto_claim.py
MADK_LOCAL_CODEX_PILOT=1 python -m pytest -q tests/test_session_launch.py tests/test_independent_codex_session.py
~~~

第二条仅用于可信测试环境。它用合成 GitHub 派单和测试确认替身，启动真实
本机 App Server，验证注入、心跳及结束。交互确认与拒绝另有独立测试。
