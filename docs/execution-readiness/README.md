# MADK-53-R10 · cloud-codex-02 · cc02-53-b824fa

在已安装工具包的环境运行 `python -m madk_core.execution_readiness`。
默认离线，无 Git 或 Codex 子进程。以下示例在仓库根目录用 POSIX shell
单独准备一次性空白库。预检自身不创建、不写入仓库。

```sh
export PYTHONPATH=src
d=$(mktemp -d)
git init -q "$d"
git -C "$d" -c user.name=Demo -c user.email=demo@example.invalid commit --allow-empty -m blank
head=$(git -C "$d" rev-parse HEAD)
python -m madk_core.execution_readiness --local --repo "$d" --head "$head" --json
```

使用可信、独占的空白测试库根目录和事先核准的完整 SHA-1。不要使用业务库或验收库。
clean_blank 要求 HEAD 两次匹配、提交树和索引为空、工作目录仅有 .git 目录。
忽略文件和空目录也算 dirty。drift 表示 HEAD 漂移，not_blank 表示提交非空。
无仓库、未提交、工具缺失、超时或格式不符均无法确认。检查是瞬时观察，
不验证库来源、历史、远端、配置可信度或后续变化。

显式 --local 复用 host_session.capabilities 的版本和固定帮助探测。
实测云 Linux 临时库 clean_blank，Codex 0.172.0-alpha.2，help_present
表示本地启动帮助可见。status 仅有事件流，append 仅有入队说明。
未验证执行、暂停、停止、账户、配额或收费。手动核实费用上限、单次授权、
停机负责人和回执证据后仍须另行派单。无任何执行权。

移除 --json 查看中文摘要。UTF-8 报告契约见 schemas/execution-readiness/report-v1.json。
退出码 0 仅表示报告已生成。测试命令为 python -m pytest -q tests/execution_readiness。

## MADK-53-R14 · cloud-codex-02 · cc02-53-b824fa

沿用上方一次性空白库和固定 head，另选独立可信的私有计划目录。
以下入口仅保存计划和检查文件。未提供提交、登录、查账或重试操作。

```sh
plans=$(mktemp -d)
python -m madk_core.execution_readiness.trial plan --repo "$d" --head "$head" --plans "$plans" --number 1 --timeout-ms 60000
```

plan 显式复用 #131 本机预检，核对固定版本和帮助、空树与 HEAD，保存无路径
的仓库绑定摘要、基线、时限、编号和预检结果。同一目录独占编号，不覆盖旧计划。
预检失败不保存。默认未批准。只有已有独立书面批准时才在创建时加
--approval-recorded，此声明无法认证批准。不得换目录或编号绕过停止决定。

### 下一次单次授权与停止

1. 操作者与负责人另行书面确认一次本机试用的账号、固定空白库和 HEAD、
   模型、时限、计费币种与硬上限、停机负责人和证据保存人。仅准一次提交、
   一次尝试、一次执行，只回复 MADK-R3-OK。禁止工具、文件写入、派生任务、
   业务数据或额外联网。无法限制费用或无法独立审计时不开始。
2. 操作者在平台侧人工核对计费基线与剩余额度，留存审批和独立单调计时起点。
   受理时独立记录平台编号，保存原始 UTF-8 回执和审计，不从待查文件推导编号。
3. 达到时限、费用临界、失联、异常活动或回执不明时立即停止提交，由停机负责人
   使用平台正式取消入口并核实终态。关闭本地终端不能证明远端停止。无法核实时
   标未知并上报，不重试、不转派、不释放执行位。结束后独立复查账单增量与延迟费用。

已有材料时只读检查，变量由操作者提供。缺审计时省略 --audit。

```sh
python -m madk_core.execution_readiness.trial check --repo "$d" --plans "$plans" --number 1 --receipt "$receipt" --expected-id "$observed_id" --audit "$audit"
```

仅识别单轮 JSONL 子集，依次为 thread.started（thread_id）、turn.started、
item.completed（agent_message 及固定 text）、turn.completed。多余事件、
重复键、截断或不明格式不推断成功。每份文件最大 1 MiB。
fields_match_only 仅表示字段相符。--audit 接受独立采集并映射到
[原 #74 格式](../host-session/execution-evidence.md) 的文件，
仅在标识语义一致时比较。线程号不天然等于云任务号，不能人工补造事件。
输出的 audit 是 #74 结构核验原因，synthetic_evidence_only 不证明实际执行。
本地计划无签名，原生事件无法证明材料来源、提交与执行总数、审计完整性、
瞬时写入、单调耗时、实际费用或批准。前后快照也不能排除已撤销的变化。
所有输出均无授权、无重试、未验证真实执行。退出码 0 仅表示已生成报告。

本轮云 Linux 实测 0.172.0-alpha.2，未批准计划前后均 clean_blank。
未提交真实任务，无实际平台回执或费用证据。测试只用静态文件和临时 Git 库。
