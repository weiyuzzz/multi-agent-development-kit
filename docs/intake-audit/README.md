# MADK-52-R6 本地领取资格核对

从仓库根目录运行。项目目录必须是操作者已获准读取的 Project MADK Git 检出。传入本地 HEAD 的完整提交 SHA 和项目内 Worker 标识。

~~~sh
python -m madk_core.intake_audit --project /path/to/project --revision FULL_SHA --worker worker-a --assignment-id assignment-1
python -m pytest -q tests/intake_audit
~~~

固定版本只读取提交中的项目配置、指定分配、manifest、有序分区以及相关交接或交付文件。读取禁用 Git 传输、hooks 和缺失对象懒加载。避免读取凭据或 Agent 注册表，不使用工作树中的未提交内容。开始和结束均检查本地 HEAD 与指定版本一致。它只能识别本地引用变化，无法确认未同步的上游变化。

| JSON status | 退出 | 含义 |
| --- | --- | --- |
| blocked | 1 | 已发现错人、预留、旧执行已开始、已经交接、已交付或存在匹配的释放记录等阻止条件。 |
| unknown | 2 | 缺分区、历史重放、证据冲突、过时引用、未知 Session 或其他需对账的分配。 |
| needs_live_check | 3 | 本地记录符合初步检查，下一步仍由有权操作者核实实时状态。 |

输出仅包含 status 和固定 reason。已释放的历史记录不会使同一分配重新可领取。审计只把另一条 Active 分配标为需核对，避免用离线信息判断当前执行位。会话、账号和租约的实时权威证据仍由现有人工监督流程处理，所有退出码均不授予执行权。

Mac 验证使用临时合成 Git 仓库。覆盖错人、预留、缺分区、过时引用、证据冲突、重复事件、交接、交付和释放。本轮无已获准读取的真实项目副本，真实项目核对待验。
