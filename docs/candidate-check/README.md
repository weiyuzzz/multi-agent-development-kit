# 通知与本地领取资格核验

本命令接受 [团队收件箱 2.0 结果](../../schemas/assignment-inbox/team-result.schema.json)
与一个评论 ID。使用者显式选择本人账号，并按需提供已由授权操作者核实的
[正式映射](../../schemas/candidate-check/mapping.schema.json)及已获准读取的
Project MADK Git 检出。命令全程离线，任何结果都不授予执行权。

```sh
python -m madk_core.candidate_check \
  --notification ./team-inbox.json --account JohnBrown-31243 --comment-id 123

python -m madk_core.candidate_check \
  --notification ./team-inbox.json --account JohnBrown-31243 --comment-id 123 \
  --mapping ./operator-mapping.json --project ./local-project --revision FULL_SHA
```

映射由操作者提供，包含版本、账号、评论 ID、评论 UTC 更新时间、任务编号、
仓库限定 Issue、正式项目 ID、Worker Agent ID、分配 ID 和固定提交 SHA。
评论字段只用于匹配已有映射。映射的来源及真实性由提供者负责；程序无法证明
JSON 文件的签发者身份。缺少映射时只报告待人工核实，不读取项目检出。
映射须绑定评论的准确版本及本地完整提交。预留、撤回、账号或 Issue 不一致
会阻止后续核验。

本地核验复用 #93 的只读审计，核对项目配置、分配及有序事件证据。同一提交
中的分配还必须与映射的项目、Issue、Worker 和分配编号一致，并处于 Active
阶段。Git 禁用传输、懒加载和 hooks。检出保持原状；输入可来自已经存在的
Git 提交与团队收件箱文件。公开评论原文、私库路径、映射字段值与账号凭据
均不出现在 [结果](../../schemas/candidate-check/result.schema.json) 中。

| 状态 | 退出码 | 含义 |
| --- | --- | --- |
| `manual_check` | 4 | 缺少由操作者确认的正式映射，待人工核实。 |
| `blocked` | 1 | 发现预留、撤回、错人、分配不符或其他阻止条件。 |
| `unknown` | 2 | 输入、版本或本地证据不足，或发现冲突。 |
| `needs_live_check` | 3 | 本地记录匹配，仍需有权操作者核实实时证据。 |

macOS 演示使用本轮 R9 首项和 R10 预留的真实通知文件，两条均因缺少正式映射
返回 `manual_check`。完整链路使用临时合成 Git 仓库验证。

## Worker 范围

v3 通知须同时指定 --worker-id mac 或 --worker-id cloud-codex-02。
操作者提供的 [2.0 映射](../../schemas/candidate-check/worker-mapping.schema.json)
新增 worker_id，绑定公开选择器。worker_agent_id 仍对应正式项目分配。
账号、Issue、任务、评论编号及更新时间都须匹配。v2 继续使用原映射。
