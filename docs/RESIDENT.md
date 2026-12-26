# 登录后常驻与故障恢复

适用于已有设备登记、gh 登录和私有状态目录的可信用户。每个角色只启动一份服务。Worker 只认领，不启动模型、注册 Session、发布或释放任务。Leader 只读通知。先退出同目录的旧轮询器。服务每轮重新核验身份，不能以管理员或系统账号替代已登记用户。不要同步凭据或 SQLite。

## Windows Worker

计划任务使用 pythonw.exe。常驻轮询通过 CREATE_NO_WINDOW 启动 gh.exe，避免每次读取 GitHub 时弹出控制台。前台命令和 RUN、DELIVER 人工确认保持原样。可通过 --status 检查后台错误。已运行的进程需要在空闲时切换至新版并重新启动才能生效。

在独立且不移动的固定版本目录安装。使用普通 PowerShell，先阅读安装脚本。以下示例需要填入实际管理仓库、设备、原状态目录。请勿启用未经审核的 hooks，勿降低系统脚本执行策略。

```powershell
py -3.12 -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install ".[device,dev]"
& $py -m pip check
& $py -m pytest -q tests/test_resident.py
$settings = @{ ProjectRepository='OWNER/PROJECT'; Device='WORKER'; StateDir="$env:LOCALAPPDATA\MADK\worker" }
$opts = @('--project-repository',$settings.ProjectRepository,'--device',$settings.Device,'--state-dir',$settings.StateDir)
& $py -I -m madk_core.cli worker resident @opts --probe
.\scripts\resident\install-worker.ps1 @settings -WhatIf
.\scripts\resident\install-worker.ps1 @settings
& $py -I -m madk_core.cli worker resident @opts --status
```

逐条执行。预检异常请停止。计划任务名为 MADK-Worker-加设备名，交互用户登录时启动，当前安装也会启动一次。普通权限、同名任务拒绝覆盖、重复启动忽略、允许电池运行、无固定运行时限。任务异常失败后每分钟尝试恢复，最多十次。若本机策略不允许注册请保留错误，勿提权或改用 SYSTEM。

出现 awaiting_confirmation 或 already_claimed 后核对任务 ID 与摘要，按[分步执行与交付](SUPERVISED-WORKER.md)在终端运行 worker execute 和 worker deliver。必须另行人工确认。此时不要再开 worker run。后台显示 busy 时先核对前台执行情况。不要删除认领记录。

停止及卸载（保留本机数据）：

```powershell
$name = 'MADK-Worker-' + $settings.Device
Get-ScheduledTask -TaskName $name | Select-Object TaskName, State, Actions
Stop-ScheduledTask -TaskName $name
Unregister-ScheduledTask -TaskName $name -Confirm
```

## Mac Leader

在不依赖当前工作目录、登录用户可读的独立虚拟环境安装固定版本及 device 依赖。避免让登录服务依赖桌面或文稿目录。以下 PY 指向该环境的绝对路径。STATE 为私有绝对路径，权限 0700。迁移已有通知时，在旧进程停止后用 SQLite backup 复制 notifications/dispatch-v1.sqlite3，评审游标独立保留。空目录会回放历史。

```sh
"$PY" -I scripts/resident/launch_agent.py --project-repository OWNER/PROJECT --device LEADER --state-dir "$STATE"
plist="$HOME/Library/LaunchAgents/org.madk.leader.plist"
plutil -lint "$plist"
launchctl bootstrap "gui/$(id -u)" "$plist"
launchctl print "gui/$(id -u)/org.madk.leader"
"$PY" -I -m madk_core.cli leader resident --project-repository OWNER/PROJECT --device LEADER --state-dir "$STATE" --status
```

卸载时先执行 `launchctl bootout "gui/$(id -u)/org.madk.leader"`，再将上述 plist 移出 LaunchAgents。单独终止进程会触发重新拉起。不要在运行期间切换安装版本。

## 状态与边界

- 两端均在登录后运行。未登录、关机或系统休眠时没有轮询保证。默认每轮结束后等待 180 秒。每 5 秒检查一次时钟跳变或进程长暂停，发现异常间隔即提前重查。clock_gap 也可能由时钟调整或调度延迟触发，不能单独证明真实睡眠。
- --status 读取本机状态。running 表示服务锁被占用。stale 代表锁空闲、时间回退或状态过期。还需核对 latest.status 与 last_success。starting 尚未完成首轮，offline 等待重连，blocked 需核查设备登录、项目权限与状态。时间为 Unix 秒。offline 时不清除有效游标，不能将上次成功当作当前同步。
- --probe 在临时目录中通过进程级本机无监听代理阻断首轮 gh 请求，恢复环境后再读一次。只预览，不认领、不推进正式游标。验证相同 PID 的 offline 和成功回执。--once 则是真实单轮，会写游标或本机认领。
- 状态目录的 resident 子目录按角色、管理仓库和设备隔离。owner.sqlite3 用于进程锁，state.sqlite3 的 history 保存最近 256 条[状态](resident-status.schema.json)，inbox 按通知内容摘要去重。先保存通知再推进原游标，重启时可重复读取而不重复入库。--status 只展示最近 10 条通知。超过 50 条积压会阻止推进，须人工处理。
- 实机验收应逐项记录登录重启后的新 PID、原游标与认领、唤醒前后时间、断网前后状态、事件顺序与重复数。仅验证服务重拉或进程代理故障不能替代整机重启和物理断网测试。
