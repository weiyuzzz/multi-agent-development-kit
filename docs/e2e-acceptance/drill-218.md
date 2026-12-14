# #218 人工确认后的真实会话与 PR 交接

2026-12-14，工具包基线 `c278803`。本轮使用 [#218](https://github.com/weiyuzzz/multi-agent-development-kit/issues/218) 的新派单 `asg_aed46cb681e5`，保留 #203 已交接的历史状态。演练只向独立只读 Codex 线程写入任务上下文，不启动模型轮次。

## Worker 实测

| 步骤 | 观察结果 |
| --- | --- |
| 身份与注册 | cloud-codex-03，Worker，Session `ses-cloud-codex-03-218-aed46cb681e5`，事件修订号 100 |
| 轮询 | 默认预览在管理仓库 `947df60` 返回 `would_claim`，实际认领在 `5a13652` 返回 `awaiting_confirmation` |
| 人工确认 | 两次轮询和终端提示中的 Packet SHA-256 均为 `2adb0be817ff52d44548f8c271f7cc2d170a46d25f89854b76763e332274acc9`。操作者确认后启动器重新核验派单 |
| 上下文与心跳 | 703 字节，同一线程于 UTC 11:56:41.847、11:56:43.853、11:56:45.858 依次返回序号 1、2、3 |
| 清理 | UTC 11:56:46.728 收到 `stopped`，计数 3，进程退出码 0。全部回执均为 `dry_run=false`、`execution_authorized=false`、`lease_released=false` |

启动器标准输出的四行原始 JSONL 的 SHA-256 为 `a84ee1b3149f1b5d5523bba1b554270e118910a5113fec29f1116df68865a658`。摘要供核对私有回执，不能代替管理仓库的交付证据。

## Leader 如何核验剩余两步

PR 交付使用 `assignment.delivered`，其中包含 PR 地址、检查点和注册 Session。对同一派单再发 `assignment.handed_off` 会造成冲突。请用 muse-leader 的已登记身份，在两个独立的私有游标目录分别读取通知和评审。复用同一个游标会让第二个命令跳过已读事件。

~~~sh
madk github poll --project-repository weiyuzzz/madk-cloud-leader --cache-dir "$STATE/notice" --limit 50
madk github auto-review --project-repository weiyuzzz/madk-cloud-leader --cache-dir "$STATE/review" --limit 50
~~~

在两个结果中按派单 ID 定位本次交付。若有截断，检查游标和历史事件。将通知中的 PR、Worker、检查点与 #218 的交接记录逐项比对，再核对评审中的 HEAD、CI、越界文件、建议及原因。将两份脱敏结果附到 #218。即使建议为 merge，也须另行人工确认。Worker 的本机停工回执无法证明 Leader 已收件、完成评审或释放租约。
