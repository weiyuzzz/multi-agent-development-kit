# Leader 本地待审提醒

本工具在前台运行一次或两次，仅输出待人工核查的变化。不会发消息、写 GitHub、启动 Agent、判断停工、批准或合并。使用已安装的开发包，或在仓库根目录将 PYTHONPATH 指向 src。

## 运行

默认从 #81 已有缓存读取，不初始化缓存或联网。输出位置应为自己控制的独立本地目录。请为缓存和在线来源使用不同输出目录，避免两种来源的字段差异触发状态变化。

```sh
python -m madk_core.review_watch --cache-dir ../madk-progress --output ../review-offline
python -m madk_core.review_watch --live --pr 101 --output ../review-live --cycles 2 --interval 120
```

只有显式 --live 和单个正整数 --pr 才查询固定工具库，沿用 #94 的匿名 HTTPS、分页上限、超时、前后 HEAD 核对及六格 CI 判断。每次默认 1 轮，最多 2 轮。首轮完成后等待至少 120 秒。限流、断网、身份漂移、作业缺失、响应不完整或过期时立即停止，不自动重试。不要用外部循环绕过匿名限额。

离线快照超过 5 分钟即不可信。新鲜缓存只含 PR 编号和 HEAD，草稿及目标未知，CI 未知。在线只接受 24 小时内的运行。完整的失败、取消和运行中状态也会报告，均不判绿。草稿或历史 PR 仍需人工核查。

## 读取报告与恢复

成功时终端显示相对报告路径和中文摘要。读取方先读一次输出目录的 CURRENT，再进入其中指定的 review- 开头的目录，避免混用两轮文件。以下示例适用于 Linux。

```sh
root=../review-live
current=$(cat "$root/CURRENT")
cat "$root/$current/summary.txt"
cat "$root/$current/report.json"
```

- report.json 是完整 UTF-8 观测，符合 schemas/review-inbox/report.json，保留重复项。summary.txt 独立列出新增、HEAD 变化及同 HEAD 的 CI 或审核信息变化。相同状态不重复提醒。
- cursor.json 沿用 schemas/review-inbox/cursor.json。SQLite 写锁从读游标一直持有至本次所有轮次结束，等待期间也拒绝第二个写入者。不要删除活动锁。
- 每轮在独立暂存目录写入并同步报告和摘要，再写游标。整目录就绪后才原子替换 CURRENT。进程中断后只按 CURRENT 恢复，未发布的变化可再次观测。若切换成功后终端中断，请读取该轮摘要，重启不会重复通知。历史报告及中断残留不会自动清理，确认无读写者后可清理非当前目录。
- 退出码 0 表示发布成功，1 表示观测未知，2 表示参数、目录锁或读写错误，130 表示人工中断。失败时旧文件仅供历史复核。需要支持 SQLite 锁和同文件系统原子替换的可信本地目录。轮询无法捕获两轮之间已消失的短暂状态。

离线验证可运行 `python -m pytest -q tests/review_watch tests/review_inbox`。
