# MADK-26-R6 手动前台同步

从工具库根目录安装 `python -m pip install -e ".[dev,yaml]"`。默认只读现有本地快照，一次输出，不创建缓存或联网。显式 `--live` 复用 #81 的匿名读取，仅访问固定公开工具库。每次启动最多三轮，上一轮结束后至少等待 120 秒。无需后台服务。

macOS：

~~~sh
cache=$(mktemp -d)
python -m madk_core.progress_watch --cache-dir "$cache" --live --cycles 2 --interval 120
python -m madk_core.progress_watch --cache-dir "$cache"
python -m madk_core.web_read_api --cache-dir "$cache"
~~~

PowerShell：

~~~powershell
$cache = Join-Path ([System.IO.Path]::GetTempPath()) ("madk watch " + [guid]::NewGuid())
python -m madk_core.progress_watch --cache-dir $cache --live --cycles 2 --interval 120
python -m madk_core.progress_watch --cache-dir $cache
python -m madk_core.web_read_api --cache-dir $cache
~~~

在 #83 的控制台键入 `operator`，再输入 `get /v1/projects/madk/progress` 和 `quit`。对照观测与尝试时间、Issue/PR 计数、状态及错误码。HEAD 对照可用 #81 的离线完整快照 `python -m madk_core.public_progress --cache-dir <目录>` 和 #83 输出按 PR 编号比较。watch 的 JSON 行仅含轮次、时间、数量、状态和错误码，未知数量为 null。

同一目录的 watcher 通过本机 SQLite 排他锁互斥，退出后可重启。#81 自有每轮写锁与原子替换保护原缓存格式。限流立即停止，普通错误受三轮上限约束。失败保留上次完整数据并标旧。Ctrl+C 返回 130。刷新中断由 #81 保留 unconfirmed 状态，等待期间中断保留最近已提交轮次。最终轮失败、限流或锁冲突返回 1。离线输出及退出码需结合 status 判断新鲜度。

专项复验用 `python -m pytest -q tests/progress_watch`，采用合成网络响应及可控时钟。缓存记录公开进度，当前任务与租约需独立证据。

## Mac 实机记录

macOS 27.2.1 arm64，Python 3.12.13。2026-12-13 UTC，两轮公开刷新观测时间为 06:33:42.234500 和 06:35:44.550752。两轮均为 17 个开放 Issue、0 个开放 PR，fresh，无错误，退出 0。#83 的回环 HTTP 两次均返回 200，与 watcher 和 #81 缓存的时间、计数及状态相同。公开 PR HEAD 集合两次均为空，非空 HEAD 的保留和更新由合成离线测试覆盖。

单独用合成来源在 Mac 运行真实进程，等待中发 SIGINT 得到退出 130，并保留已有新鲜快照。另在刷新中强制终止子进程，旧快照读为 stale/unconfirmed，重启后成功刷新。Windows 命令已记录，Windows 尚未实机验证。
