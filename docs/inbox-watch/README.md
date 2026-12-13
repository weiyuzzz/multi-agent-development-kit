# #52 本地派单提醒

本命令复用派单收件箱 1.0 的 Mac Worker 缓存，只读取公开 Issue #52。
在 macOS、Windows 和 Linux 上可由 Python 3.11+ 运行。

```sh
python -m madk_core.inbox_watch --cache-dir ./inbox-cache
python -m madk_core.inbox_watch --cache-dir ./inbox-cache --live --rounds 2 --interval 120
python -m madk_core.inbox_watch --cache-dir ./inbox-cache --ack COMMENT_ID UPDATED_AT
```

第一条只读本地缓存一次。第二条显式请求匿名 GitHub 检查，一次调用最多
三轮，轮与轮之间至少等 120 秒；未指定轮数时只查一轮。此进程在最后一轮
结束，无后台调度。第三条使用提醒行里的评论 ID 和 UTC 更新时间在本机
标记指定版本已读。

提醒行显示评论链接，区分首项候选、预留、本轮发现与缓存。缓存属于历史
观察，所有提醒均无执行授权含义。GitHub 限流时立即退出。普通读取错误显示
未知并在还有预定轮次时继续。Ctrl+C 返回 130，已发现的未读版本保留在本机。

在线检查与已读写入互斥，进程退出自动释放 SQLite 锁。离线读取可以查看
上次已提交的记录。重复通知通过评论 ID 与更新时间去重，同一运行中每个
未读版本最多显示一次，重启后未读版本会以缓存形式重现。已读只影响该
版本，评论的更新版本仍会提示。

本地 `watch-notices.sqlite3` 使用应用标识和存储版本 1，保存版本标识、
任务编号、阶段和已读状态。检查前记录旧缓存，检查后同步新版缓存。如果在
收件箱已写入但提醒记录尚未写入时中断，离线读取或重启会从收件箱补回。
`watch-lock.sqlite3` 仅用于跨进程互斥。跳过的公开评论正文、账户凭据
与 GitHub 回执不会写入提醒记录。

## 三账号团队模式

显式指定操作者本人的账号及一个或多个 Issue。可选账号为
`JohnBrown-31243`、`zephyrlin72-source`、`weiyuzzz`，Issue 限于
#26、#27、#28、#48、#52。账号选择是公开通知过滤条件；匿名读取无法验证
操作者登录身份。省略账号和 Issue 时继续使用原 1.0 命令与缓存。

```sh
python -m madk_core.inbox_watch --cache-dir ./inbox-cache --account JohnBrown-31243 --issue 52
python -m madk_core.inbox_watch --cache-dir ./inbox-cache --account JohnBrown-31243 --issue 52 --issue 48 --live --rounds 2
python -m madk_core.inbox_watch --cache-dir ./inbox-cache --account JohnBrown-31243 --issue 52 --ack COMMENT_ID UPDATED_AT
```

每轮按指定顺序尝试各 Issue。限流会停止本次所有检查。通知标明新增、编辑、
撤回或不再可见，并保留首项或预留阶段。失败仅报告未知，只有成功完成扫描
才能推断撤回。缓存是历史观察，提醒无执行授权含义。

团队提醒以账号和 Issue 隔离存入 `team-watch-v1`，每个 Issue 的 SQLite
存储版本为 1，含上次完整观察的候选快照与按评论 ID、更新时间及撤回标识
去重的提醒。账号内的在线检查与已读写入互斥。离线回读会结合尚未写入提醒
库的收件箱候选。若收件箱提交撤回后进程崩溃，下次成功在线扫描会根据已保存
的快照补回；离线和失败扫描期间不推断撤回。指定版本的本机已读会确认该 Issue
已显示的对应提醒。

## 同任务替代

团队模式按项目、账号、Issue、任务及评论版本核对。仅当同一任务恰有两条
可见派单，首项第三行以“恢复原任务，替代原预留评论 123 和旧基线。”
或“替代原预留评论 123。”开头，且目标为匹配的预留时，提醒只显示首项并
注明旧评论编号。时间仅用于拒绝过时引用。多义、循环、撤回和扫描失败显示
待核对。更复杂的替代链交由人工核实。提醒不改变执行权。

正文中的“已替代”“替代方案”等普通用词不建立关联。疑似替代预留的声明缺少编号、
重复出现或不在第三行开头时，仍显示待核对。旧缓存不保存正文，需成功刷新同一
评论版本才能纠正旧判定。回放 #53 评论 7675188948 时，刷新后 MADK-53-R12
仍显示为预留，不授予执行权。

团队收件箱在同一事务内补充 history 表，按评论编号和更新时间保存任务、
阶段及引用编号，不保存正文。原缓存下次成功扫描时补录。原收件箱结果和
本机版本已读格式保持兼容。用原团队命令选择账号和 Issue 即可复查。

## 共享 GitHub 账号

在团队命令或本机已读命令上增加 `--worker-id mac`（#52）或
`--worker-id cloud-codex-02`（#53），配合 `--account JohnBrown-31243`。
两个范围独立保存通知、版本已读与锁。示例见[收件箱](../assignment-inbox/README.md)。

## 前台发现新首项

```sh
python -m madk_core.inbox_watch.intake --cache-dir ./intake-cache --account JohnBrown-31243 --worker-id mac --issue 52 --live
```

共享账号选择 mac/#52 或 cloud-codex-02/#53。其他账号只传账号及允许的 Issue。
默认离线只给原因。在线可指定 --rounds 1 至 3 和 --interval 120 或更大。
每轮只做一次完整扫描，复用团队缓存、离线预检与核对短句的 24 小时窗口。
指定独立、持续使用的缓存目录。已读状态由操作者管理。新版本提示记录按范围
保存在 intake-ISSUE.sqlite3，仅存编号和时间。中断发生在收件箱提交与打印之间
时可能错过一次提示，可用 worker_triage 复查。旧项、歧义或回执只显示原因。
指令供人工核对，命令不接单或启动模型。

Mac 按上例实读 #52，输出节选如下。

```text
MADK-52-R21 仍为预留
MADK-52-R20 存在同任务回执或关联评论，请人工核对
没有符合条件的新首项。
```
