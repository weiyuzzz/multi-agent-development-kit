# Windows 前台同步

MADK-26-R7 · feature/26-windows-monitor · 基线 ab1820d66c4e07f12be92b32b776e24b44e85e0c · Refs #26

需要 Python 3.11+。在可信工具库根目录打开普通用户 PowerShell。使用本人独占的本地新目录，避开共享盘、链接和其他项目数据库。无需管理员、系统服务、计划任务或账号。

```powershell
$dir = Join-Path $env:LOCALAPPDATA "MADK 公开进度"
$entry = ".\scripts\windows-monitor\monitor.ps1"
& $entry start --state-dir $dir
& $entry start --state-dir $dir --live --cycles 2 --interval 120
```

第一条只查离线状态。第二条前台运行，只有显式 --live 才会通过 #88 和 #81 匿名读取固定公开工具库。默认一轮，最多三轮，两轮间至少等待 120 秒。第二个窗口在同一工作目录运行以下命令。

```powershell
$dir = Join-Path $env:LOCALAPPDATA "MADK 公开进度"
$entry = ".\scripts\windows-monitor\monitor.ps1"
& $entry status --state-dir $dir
& $entry stop --state-dir $dir
& $entry status --state-dir $dir
```

也可在已安装本包的环境用 python -m madk_core.windows_monitor 替换 & $entry。脚本仅临时设置本进程 Python 路径和输出编码，退出时还原。不需要调整执行策略。

## 停止与恢复

- start 默认离线。status 显示实例状态及最后成功的 UTC 时间、计数、错误和建议。未知数量与零分开。退出码 0 表示命令成功，1 表示失败，2 表示参数错误，捕获 Ctrl+C 返回 130。请同时核对新鲜度。
- 每目录用 monitor-lock.db 的 SQLite 事务排他。monitor-control.db 中每次启动生成新标识。stop 只对观察到的同一代实例设置停止请求。等待期间约每 250 毫秒检查，网络轮进行中等该轮返回。请求成功不等于已退出，请再次查询。也可在原窗口按 Ctrl+C。不会按 PID 结束进程，也不控制独立的 #88 watcher。
- 异常退出后系统释放事务，重启会换标识。状态未知或锁忙时检查原窗口及目录权限，保留原件，不要手动删锁。限流时结束本次运行，请稍后重试。失败后旧数据可能标为过期或未确认。
- 清理前确认前台窗口已退出、status 未运行，其他缓存读写者也已退出。保留进度时仅清理上述两个 monitor 数据库。完全清理时先备份，再用资源管理器核对并删除专用目录。不要清理来源不明的文件。

## Windows 实机记录

含空格中文目录，PowerShell 两轮退出 0。逐轮调用 #81 离线读取，观测时间和数量与入口一致。

| UTC | 开放 Issue | 开放 PR |
| --- | ---: | ---: |
| 2026-12-13 06:45:59.225029 | 17 | 1 |
| 2026-12-13 06:48:01.741639 | 17 | 2 |

等待期间重复启动被拒绝，结束后状态为未运行。初次重定向的中文乱码已在脚本中通过 UTF-8 输出修复并复查。另用合成缓存跨进程实测 stop。运行 python -m pytest -q tests/windows_monitor 默认离线，Ctrl+C 通过注入 KeyboardInterrupt，限流通过 #81 错误模拟，崩溃通过子进程突然退出复现。
