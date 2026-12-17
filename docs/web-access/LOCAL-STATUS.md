# 本机只读观测（Refs #244）

仅在受信任的本机隔离目录运行，目录为 Web 的 `--pilot-accounts` 参数值。
在所选 Codex 会话的终端中执行以下命令。默认持续观测，可加 `--once` 单次采集，
或 `--until` 指定截止 Unix 秒。每个目录只启动一个观测进程。

```powershell
python -m madk_core.windows_monitor.live $pilot
```

在该目录创建空文件 `observer.stop` 可停止。重启前确认进程已退出并移除停止文件。
只原子替换 `local-status.json`，格式见 `schemas/web-access/local-status.schema.json`。
使用管理员登录后打开“占用与额度”。页面可见时每 15 秒重新读取，刷新记录不会强制请求额度。

- 本机在线表示观测器近 60 秒上报过心跳。每轮间隔 15 秒，额度请求最多另需约 20 秒。中断无法判定设备已关机。
- 仅按启动环境的 CODEX_THREAD_ID 匹配一个本地会话。仅识别最后 16 MiB 的事件头，未记录会话内容、路径或标识。开始事件后超过 120 秒无活动、日志格式不兼容或找不到会话均显示未知。完成和中止仅表示最近任务的结果。
- 约每 180 秒通过当前 Codex CLI 的 app-server stdio 请求 account/rateLimits/read。仅取 codex 的 300 和 10080 分钟窗口，剩余百分比等于 100 减已用百分比。请求失败、过期、重置时间已到或心跳失效时隐藏相应读数。显示时间使用浏览器所在时区。
- CLI 登录环境和桌面会话可能属于不同账号。其他设备名来自人工登记，全部显示未接入。不写入账号池、租约或派单队列，不推断空闲，也不唤醒 Worker。
