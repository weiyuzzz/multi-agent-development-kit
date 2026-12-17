# 本机只读观测（Refs #244）

仅在受信任的本机隔离目录运行，目录为 Web 的 `--pilot-accounts` 参数值。
在所选 Codex 会话的终端中执行以下命令。默认持续观测，可加 `--once` 单次采集，
或 `--until` 指定截止 Unix 秒。每个目录只启动一个观测进程。

```powershell
python -m madk_core.windows_monitor.live $pilot
```

在该目录创建空文件 `observer.stop` 可停止。重启前确认进程已退出并移除停止文件。
首次运行在私有目录创建 `observer.key`，此后原子替换 `local-status.json`，格式见 `schemas/web-access/local-status.schema.json`。
使用管理员登录后打开“占用与额度”。页面可见时每 15 秒重新读取，刷新记录不会强制请求额度。

- 本机在线表示观测器近 60 秒上报过心跳。每轮间隔 15 秒，额度请求最多另需约 20 秒。中断无法判定设备已关机。
- 仅按启动环境的 CODEX_THREAD_ID 匹配一个本地会话。仅识别最后 16 MiB 的事件头，未记录会话内容、路径或标识。开始事件后超过 120 秒无活动、日志格式不兼容或找不到会话均显示未知。完成和中止仅表示最近任务的结果。
- 约每 180 秒通过当前 Codex CLI 的 app-server stdio 请求 account/rateLimits/read。仅取 codex 的 300 和 10080 分钟窗口，剩余百分比等于 100 减已用百分比。请求失败、过期、重置时间已到或心跳失效时隐藏相应读数。显示时间使用浏览器所在时区。
- CLI 登录环境和桌面会话可能属于不同账号。仅登记但无采集器的设备显示未接入。不写入账号池、租约或派单队列，不推断空闲，也不唤醒 Worker。

## 多账号和多设备

安装本项目的 `[web-login]` 依赖。每个实例使用独立的私有工作目录、Codex 登录环境及设备代号。
只把输出目录交给经批准的私有同步工具。工作目录和 Web 的 pilot 目录均不得共享。
签名保护来源和完整性，不加密内容。不得使用公开网盘、Git 或公共目录传输。
对端可上报自己的状态，没有派单、控制、登录或写回 GitHub 的接口。

1. 在第二台电脑创建空的私有工作目录 `$private`，另准备独立的私有同步目录 `$outbox`。
   在目标 Codex 会话中运行下面两条命令。第一条只显示公钥。通过独立可信渠道在管理机核对公钥。
   不要复制或上传 observer.key。设备代号以小写字母开头，仅用小写字母、数字、下划线和短横线，最长 40 字符，local 留给本机。

```powershell
python -m madk_core.windows_monitor.relay $private
python -m madk_core.windows_monitor.live $private --device pc-2 --export $outbox
```

2. 在管理机用已核对的公钥作为 `$pin`，从本地只读同步副本 `$inbox` 接收。每个设备只运行一个接收进程。接收目录须只有本机管理服务和接收者可以写入。

```powershell
python -m madk_core.windows_monitor.relay $pilot --device pc-2 --receive "$inbox/pc-2.json" --pin $pin
```

   接收器每 5 秒核对 Ed25519 签名、设备代号、时钟和上次心跳，仅接受 60 秒以内、严格更新的报告。
   报文格式见 `schemas/web-access/device-report.schema.json`。签名输入为 Python json.dumps 对
   ["madk-status-v1", device, data] 使用 sort_keys=True、separators=(",",":") 后的 UTF-8 字节。
   断联保留上次时间，恢复后自动读取新报告。创建 `$pilot/pc-2.stop` 停止接收，重启前移除。
   更换公钥时先停接收并使用新代号，旧记录转为心跳中断。

3. 管理员在“占用与额度”核对设备和登录标识。到“账号 → 设备与额度”选择部署位置及登录标识，核对账号并确认绑定。本机选本地和 local。
   仅在当前 CLI 登录身份已由操作者核实时关联。只登记设备不关联实测值。解除绑定会解除标识关联。
   同一实例可轮换多个账号，一个账号在当前台账只绑定一个实例。按实例分配不同目录与密钥，同一账号跨机标识不同，不能相加。
   账号暂停、标识变更或读数失效时不再归属实测额度，手工记录独立保留。

每次采集额度前后使用 [Codex App Server](https://learn.chatgpt.com/docs/app-server) 的 account/read 核对登录。
仅在内存中使用 ChatGPT 登录邮箱计算带实例密钥的 HMAC 标识，只保留 24 位十六进制字符。
同一邮箱的不同工作区无法区分。两次标识不同则丢弃额度，跨轮切换在下一次成功采样时体现。
无身份时读数不归属账号。新密钥生成后需重新确认绑定。CLI 以外的云端会话不自动接入。
