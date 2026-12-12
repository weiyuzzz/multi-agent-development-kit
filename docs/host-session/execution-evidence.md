# MADK-53-R4 单次云任务离线核验

沿用 [R3 最小验收计划](capabilities.md) 的固定回复。仅验证合成事件内容一致性，不连接 Codex，不提交任务，不改变能力矩阵、授权或租约。无需安装 Codex。

## 复现

在安装本分支开发依赖的仓库根目录运行：

```sh
python -m pytest -q tests/host_session/test_execution_evidence.py
python -c "import json, pathlib; from madk_core.host_session.execution_evidence import verify; data=json.loads(pathlib.Path('docs/host-session/execution-example.json').read_text(encoding='utf-8')); print(verify(data,expected_task_id='demo-53',timeout_ms=1000))"
```

[样例](execution-example.json) 返回 passed、synthetic_evidence_only、held、retry=False。1000 毫秒仅为合成样例预算。真实监督者须独立保存首次受理时的任务 ID 和预先批准的时限，不能从待核验文件自行推导。输入为可信采集器已解析的字典，采集器应拒绝重复 JSON 键、隐藏事件及不完整数据。核验器不认证采集者或证明数据来源。

## 证据契约

[Schema v1](../../schemas/host-session/execution-evidence.schema.json) 约束结构。verify 另外校验顺序、绑定、整数类型及结果。每条事件携带同一 task_id，seq 从 1 连续递增，elapsed_ms 从提交前开始按同一单调时钟累计，非负且不倒退。所有事件包括审计封口必须早于外部时限。不得排序、去重、补零或截取成功前缀。

1. 唯一 submitted 记录已受理的提交。提交结果不明时不构造此事件。
2. 可有零到多条 running 观测，快速完成可能未采到中间态。
3. 唯一 terminal 必须有明确 succeeded 和逐字匹配的 MADK-R3-OK，保留大小写与空白。
4. 唯一 audit 必须最后出现。complete=true 表示独立审计覆盖整个受控窗口，包括未获回执的提交、其他任务 ID 的重复提交及派生执行。submissions、attempts、executions 分别为提交请求、实际尝试、实际执行次数，均须为 1。tool_calls、files_changed 必须为 0，包括随后撤销的改动。范围无法确认时不得声明完整。

完整证据违反验收条件返回 failed。缺项、超时、身份冲突、重复或乱序事件及未知状态返回 unknown。所有结果均保留 held、retry=False，原因只返回固定分类。即使通过也只说明所给合成证据符合约束。结果不明时停止自动操作，交负责人核验，禁止自动重试、转派或释放。

## R3 同版接口对照

依据 OpenAI Codex CLI 0.172.0-alpha.2 的官方源码，未实际调用任务接口。以下字段需要单独采集、核实并转换，CLI 原始输出不能直接作为输入。

| 来源 | 可见信息 | 尚缺证据 |
| --- | --- | --- |
| [cloud exec](https://github.com/openai/codex/blob/3abf31016e5dce07567454292571151829135df0/codex-rs/cloud-tasks/src/lib.rs#L237-L261) | 创建后打印含 ID 的任务 URL，[attempts](https://github.com/openai/codex/blob/3abf31016e5dce07567454292571151829135df0/codex-rs/cloud-tasks/src/cli.rs#L29-L46) 为请求参数 | 实际提交总数、额外任务或异常重试需独立提交记录 |
| [cloud status](https://github.com/openai/codex/blob/3abf31016e5dce07567454292571151829135df0/codex-rs/cloud-tasks/src/lib.rs#L576-L590) | 按 ID 取摘要，非 Ready 时退出 1 | Ready 和退出码不能单独证明成功终态或完整最终回复，需可关联的终态与原始回复 |
| [cloud list JSON](https://github.com/openai/codex/blob/3abf31016e5dce07567454292571151829135df0/codex-rs/cloud-tasks/src/lib.rs#L610-L638) | id、status、updated_at、summary.files_changed、attempt_total 等 | 单任务摘要不能覆盖所有提交、执行、工具和瞬时文件写入，缺值不能按零处理 |
| 监督者和独立审计 | 另行提供 seq、elapsed_ms、预核准时限、完整审计范围和计数 | 需核对工具与文件活动、尝试与执行记录、耗时及实际费用。费用与授权由负责人另行验收 |

本轮未实测字段可用性。没有完整来源时不得将合成通过结果作为真实任务完成证明。
