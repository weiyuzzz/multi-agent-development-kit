# 历史交接的所有者取消

Refs #19、#223、#225。仅处理已停止、清理完毕并由所有者逐项批准取消的早期 Active。原始派单、会话、交接、评论和 PR 保持原状。此路径不验收成果，不允许接手、合并、重新派单或发布。

## 适用边界

- 通过 GitHub CLI 登录管理仓和业务仓的同一个个人所有者，要求两个仓库均有管理和推送权。仅支持私有管理仓的 main、JSON 项目及成员登记、已分区且当前分区有余量的事件历史。预演、确认和回读均按固定提交核对完整文件树。项目及成员登记必须是普通 JSON 文件。任一项同时存在优先级更高的 .yml 或 .yaml、使用符号链接或文件树被截断时停止。
- 原派单人已停用，当前 Leader 有效，项目没有受管理的生命周期。仅支持未带 baseline、缺少新验收清单的单次历史交接。必须逐一匹配派单、会话登记、交接、业务单评论和推送的完整提交。存在单独开始、后续接手、身份冲突或重复释放即拒绝。
- 业务单仍开放并标有 superseded 与 stage:blocked。原分支已删除，同仓 PR 关闭未合并，PR 头与历史检查点相同。先在原单记录停工、安全清理范围、检查点和剩余限制。证据评论由所有者撰写，包含完整检查点。命令校验评论归属和摘要，不能自动判断停工事实。失联、重启、超时或标签都不能替代明确确认。
- 信任边界是受控的管理仓事件历史。只有可信维护者可写主线。离线回放核对事件关联，无法认证远端调用者。写入时核实 GitHub 身份，回读时核实提交作者和唯一父提交。旧客户端无法解释新释放原因时须停止写入，升级核对后再继续。

## 预演、执行和恢复

在仓库外准备私有 JSON。下例只演示结构。revision 是当前管理仓完整提交，evidence_comment_id 是本业务单的停工核验评论编号。每批 1 至 10 项，未取得具体授权不得将 cleanup_confirmed 设为 true。

~~~json
{
  "repository": "example/control",
  "project_id": "sample",
  "revision": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "requests": [{
    "issue_ref": "example/demo#7",
    "assignment_id": "a7",
    "handoff_id": "h7",
    "stopped_session": "s7",
    "checkpoint_commit": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "pull_number": 8,
    "evidence_comment_id": 12345,
    "cleanup_confirmed": false
  }]
}
~~~

1. 核实每项授权、停工和清理证据，完成私有输入。运行 `python -m madk_core.github_cancel plan.json`。默认仅预演，摘要绑定具体版本、请求和证据。预演不代表授权。
2. 逐项确认后使用同一命令附加 `--confirm <摘要>`。命令重新核对证据，通过 GitHub 条件提交同时追加每项一条 lease.released 并仅将相应计划项标为 deferred。保留全局暂停状态。满足同一管理仓版本前提才会写入。业务仓检查只读，两个仓库之间没有分布式事务。
3. 一旦结果不明确，使用原输入附加 `--verify` 只读核对。验证原头的直接后继、作者、文件范围、事件前缀、计划差异和释放投影。若头再次前进或结果不符，人工检查提交链和实际回执，严禁重新生成批次盲写。每次重试均需确认原授权仍有效。
4. 确认回读成功，再核对业务仓是否存在冲突。按原单逐项附证据，以 Not planned 归档。软件交付 PR 保持独立评审。

事件使用 owner_cancelled 原因、cancel- 前缀的执行租约标识和所有者身份，复用同一派单的释放幂等键。取消本身是终止状态。原交接不能转为接手权，已取消项不计为验收通过。见[事件模式](../schemas/event.schema.json)与[协议](CORE-PROTOCOL.md)。
