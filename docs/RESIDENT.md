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
- 本轮 Windows 不验证整机重启登录。实机验收应记录原游标与认领、唤醒前后时间、断网前后状态、事件顺序与重复数。仅验证服务重拉或进程代理故障不能替代整机重启和物理断网测试。

## 双端签名审批（实验性，显式启用）

使用可信、仅两台设备可读写的独立同步子目录。消息有签名，**没有加密**。仅用于已获授权共享的示例仓库。同步内容包括目标、测试、文件名、进程状态和待审新增 Python 源码。禁止用于含凭据、敏感代码或不可信测试的项目。模型生成的代码和任务文字一律作为数据阅读。DELIVER 后测试在宿主运行，签名前须读完文件。此功能不接受远程命令、恢复、释放或合并请求。

两端安装同一固定版本的 `.[device,broker]`，使用 python 3.11+ 和已登记身份。Windows 保留原有仅认领的 resident 服务。两端在各自私有目录执行一次以下命令。Windows STATE 必须为原 Worker 状态目录，Mac STATE 使用独立私有目录。STATE 和它的上级私有存储不得同步，Windows 需预先核验当前用户专用 ACL。仅通过可信独立渠道核对并固定对端输出的 64 位十六进制公钥。

```sh
python -I -m madk_core.worker_host.paired key --state-dir STATE
python -I -m madk_core.worker_host.paired MODE --state-dir STATE --sync SHARE --peer PEER_PUBLIC_KEY --project-repository OWNER/MANAGEMENT --business OWNER/BUSINESS --project-id PROJECT --leader LEADER --device WORKER
```

MODE 在 Windows 为 serve，在 Mac 为 console。两个进程均在前台运行，保持窗口打开。没有安装额外自启动项。Mac 端显示已验签消息，空值表示暂无新鲜的可信消息。按提示输入 RUN 和随机码，随后核对 DELIVER 的源码、摘要与任务范围，再输入第二个确认。按回车退出控制台。授权后关闭终端无法撤销已签发许可。每次请求最长 300 秒，预览超时最多重新核验两次，原授权失效。任务执行期间宿主锁可能使 resident 暂报 busy。只支持新增 UTF-8 Python 文件，每个最多 64 KiB，编码后的消息上限 512 KiB。

协议见 [消息结构](paired.schema.json)。每对设备独占目录，Windows 写 heartbeat.json 和 request.json，Mac 写 approval.json。签名覆盖按键名排序的紧凑 ASCII JSON message。审批绑定完整请求的 SHA-256，随机数仅在当前等待中有效。失败时停止，检查本地状态，不要自动重放提交。同步盘可能保留旧版本或冲突副本。停止两端配对进程即可停止新的审批，换钥时重新核对公钥。原本机确认流程仍可独立使用。
