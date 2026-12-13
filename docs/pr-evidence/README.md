# #22 公开 PR 证据核验（MADK-22-R1）

这是为 #48 生命周期复验准备的只读证据输入。核验对象固定为公开仓库 `weiyuzzz/madk-live-business` 的 PR #4。预期它处于 open 状态，目标为 `main`，来源是同仓库的 `madk-live/issue-3-normalize-fa3c596`。核验要求 Mac 检查点出现在完整的 PR 提交列表中，并能从固定 HEAD 沿父提交关系追溯到它。[公开验收 PR #4](https://github.com/weiyuzzz/madk-live-business/pull/4)

## 复现

在工具库根目录运行以下命令。自动测试使用内存中的合成响应。

~~~text
python -m pip install -e ".[dev,yaml]"
python -m pytest -q tests/pr_evidence
python -m madk_core.pr_evidence
python -m madk_core.pr_evidence --live
~~~

默认命令保持离线，返回 `unknown`、`live_flag_required` 和退出码 2。显式 `--live` 只对固定的 PR 元数据和提交列表地址发送匿名 HTTPS GET。它忽略环境代理，不加载 GitHub 或 MADK 凭据，不跟随重定向，也不会请求响应提供的 URL。分页时核对报告的总数、每页记录数及下一页元数据，并从固定路径构造请求。GitHub 的此端点最多返回 250 条提交，超出时返回未知。[GitHub PR 提交列表](https://docs.github.com/en/rest/pulls/pulls#list-commits-on-a-pull-request) · [REST 分页](https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api)

输出是一行 JSON，只有 UTC 核验时间、PR 状态、已确认的 HEAD 和检查点 SHA、结果以及原因代码。无法核验的字段为 `null`。日志不包含原始 HTTP 响应、提交消息或个人资料。

| 退出码 | status | 含义 |
| ---: | --- | --- |
| 0 | `match` | 仓库、分支、PR 状态、固定 HEAD 和 Mac 检查点祖先关系全都通过。读取提交列表前后，参与核验的 PR 元数据一致。 |
| 1 | `mismatch` | 发现仓库、分支、状态或 SHA 漂移，或完整列表中的检查点不是 HEAD 的祖先。 |
| 2 | `unknown` | 缺少足够证据，包括未启用网络、超时、匿名限流、重定向、分页缺失、响应畸形或提交缺失。 |

这个结果只用于确认 GitHub 上可读的 PR 和提交证据。会话是否停止、测试是否通过以及执行租约是否释放，分别需要独立的权威证据。
