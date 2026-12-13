# MADK-53-R16 · cloud-codex-02 · cc02-53-b824fa

使用同一项目的可信、完整、干净 Git 检出根目录。在已安装本项目的环境执行。
从派单和已记录的检查点独立取得分支及完整 SHA，不以待查结果代替预期值。

```sh
python -m madk_core.review_watch.submission --checkout "$checkout" \
  --repository weiyuzzz/multi-agent-development-kit \
  --branch feature/53-delivery-dashboard \
  --sha aec1bad0d7bf406f76a4fd53ace73178d3d92938 --live --json
```

默认离线仅检查本地根目录、origin 读取和推送 URL、当前分支、完整提交和工作树。
仅 --live 发起最多五次固定仓库匿名 GET。不 fetch，不改引用或索引。
先读分支与按来源分支筛选的全部状态 PR，再读唯一详情，最后回读列表、
分支和本地检出。可加 --pr 149 约束编号，仍检查唯一性。拒绝默认分支及
指定隔离分支和可能列出它的前缀。去掉 --json 输出中文。

| 状态 | 处理 |
|---|---|
| offline、checkout、dirty、local_drift、invalid | 核对本地输入与工作树 |
| missing_branch | 未见精确远端分支，不能推断从未推送 |
| unpushed | 本地历史可证实远端提交是本地祖先，当前成果尚未出现在该分支 |
| no_pr | 远端匹配，未发现同分支 PR |
| draft、open | 分支、完整 SHA、唯一同仓 PR 与 main 相符，仍需核对 CI 和交付回执 |
| closed | 已关闭历史，即使远端分支已删除也不视为当前交付 |
| ambiguous、drift | 分页或唯一性不明，或引用、目标、编号不符。缺本地祖先证据时不推断领先 |
| rate_limited、unknown | 停止，待恢复后重新只读核对 |

仅 draft 或 open 返回 0，其余诊断返回 1，参数错误返回 2。
若写入响应不明，先按分支回读，再用发现的编号重复核对。即使返回无分支或
无 PR，也要排除可见性延迟，不要直接重发。多次 GET 无法构成原子快照。
不输出本机路径、远端 URL、自由正文或错误原文。无自动发布、停工或释放。

本轮匿名实测按分支发现唯一草稿 #149，指定 #146 返回已关闭历史。
运行 python -m pytest -q tests/review_watch/test_submission_r16.py 复验。
