# Windows 本地工作台

MADK-26-R8 · feature/26-local-launcher · 7fcfaa0c173cfd4660cf88fcbc5f894b6a7ce04c · Refs #26

普通用户在可信仓库根目录使用 PowerShell。需要 Python 3.11+（含 SQLite），仅构建时需要 Node 与 npm。首次在 web 目录执行 npm ci、npm run build，回到仓库根目录。启动器检查 #89 的构建布局，不能鉴别内容来源，请勿使用其他人可写的构建、缓存或脚本目录。

```powershell
$dir = Join-Path $env:LOCALAPPDATA 'MADK 公开进度'
$start = '.\scripts\local-launcher\start.ps1'
& $start --state-dir $dir
# 退出后，如需先匿名更新固定公开库并打开浏览器
& $start --state-dir $dir --live --cycles 1 --open
```

- 默认离线，创建目录及 launcher-lock.db，不启动同步。显式 --live 才运行 #92 前台子进程，支持 1 至 3 轮，--interval 至少 120 秒。未指定 --concurrent 时所有轮次结束后再启动 #89，周期内不用重复启动。串行模式同步失败时不监听，可去掉 --live 查看旧缓存。
- 在浏览器打开终端显示的随机 127.0.0.1 地址，选择「GitHub 进度」「从本机刷新」。在私人交互终端输入 handoff，仅将临时 operator 测试授权输入该页，60 秒内确认并回车清屏。勿使用真实凭据、共享终端、录屏或日志。网页只读同一目录的缓存。用标题或编号搜索。
- 输入 revoke 撤销，再用原测试身份刷新会收到 403。quit、输入结束或 Ctrl+C 退出。退出关闭本次授权和监听，不关闭用户浏览器。PowerShell 中断时外层退出码可能为 1，Python 捕获中断返回 130。脚本临时设置并还原 Python 路径及编码。
- 同一目录仅一个入口。忙时检查原窗口，勿删除活动锁。退出后可复用缓存。确认全部读写者已退出再备份并清理专用目录。无需管理员、服务或自启。只适用于可信单机演示，不提供生产认证。

## Windows 验证

中文空格路径真实匿名同步于 2026-12-13 07:04:37 UTC 观测 17 Issue、1 PR。实际 PowerShell 离线启动，重复启动返回 1，首页 200，交互窗口 Ctrl+C 后确认端口关闭。默认离线专项 python -m pytest -q tests/local_launcher 覆盖缺构建、同步子进程失败、轮次边界、重复启动及清理。

在开发环境设置 PYTHONPATH 为 src，CHROMIUM_PATH 指向本机 Chromium 可执行文件，使用有公开条目的同一目录：

```powershell
python tests/local_launcher/check_workbench.py --state-dir $dir --test-operator
```

本机实测采用入口相同的 workbench 上下文重新打开上述缓存。真实 Chromium 加载 dist，手动测试命令显式选择合成 operator，经内存管道交给浏览器测试进程。刷新 200 且完整响应与缓存一致，编号搜索命中，撤销后 403、原行保留，停服后连接失败。未手工复制授权，未向产品添加签发接口。

## 可选浏览器配对（MADK-27-R7）

构建可信 Web 后，从仓库根目录启动。Windows PowerShell 沿用透传参数的脚本。

```powershell
$dir = Join-Path $env:LOCALAPPDATA 'MADK 公开进度'
.\scripts\local-launcher\start.ps1 --state-dir $dir --browser-session --open
```

Linux 示例使用独立缓存目录。没有进度缓存时显示未知。

```sh
(cd web && npm ci && npm run build)
export PYTHONPATH="$PWD/src"
python -m madk_core.local_launcher --state-dir "$HOME/.madk-progress" --browser-session --open
```

1. 确认浏览器打开终端显示的回环地址下的 /pair。未指定 --open 时手动打开。配对页与工作台首页共用监听和缓存，首页的 GitHub 进度表单仍使用原手动授权。
2. 私人终端输入 pair，在独立页点击“申请配对”。60 秒内在同一终端输入 confirm，再输入自己页面上的八位核对码。管道或重定向不能确认。码错误或超时请重新发起。不要录制终端或请求。
3. 确认后点击“读取进度”，可在 60 秒内重复读取。读取不会续期。整页重载需重新配对，重新发起会使旧配对失效。会话仅限本机进度，在浏览器页面内存中保存。
4. 页面“退出”结束配对，终端 revoke 立即撤销，quit 停服。配对模式不提供 handoff，去掉 --browser-session 重启即可按原流程手动授权。两种模式使用同一目录锁。配对不触发同步，仍需显式 --live。

Linux 真实 Chromium 验收使用临时合成缓存和伪终端，实际等待 61 秒检查过期，再执行默认手动授权路径的合成 operator 回归。请先构建 Web。

```sh
export PYTHONPATH="$PWD/src"
export CHROMIUM_PATH=/usr/bin/chromium
python -m pytest -q tests/local_launcher
python tests/local_launcher/check_launcher_pairing.py
```


## 面板先启动，同步同时运行

MADK-26-R9 · Windows · feature/26-concurrent-refresh · 60a3d02c4af31b312202fd3451a08a7cdc822937 · Refs #26

在已完成上方构建的仓库根目录，使用本人控制的独立目录。

~~~powershell
$dir = Join-Path $env:LOCALAPPDATA 'MADK 并行工作台'
& .\scripts\local-launcher\start.ps1 --state-dir $dir --live --concurrent --cycles 2 --interval 120 --browser-session
~~~

- --concurrent 必须配合 --live。省略两者仍默认离线。仅使用 --live 保持原串行行为。并行模式先绑定面板、显示地址，再通过本次启动的 #92 子进程匿名读取固定工具库。最多三轮，上一轮完成后至少等 120 秒。一次启动只创建一个同步进程，不注册服务。
- 打开根地址进入「GitHub 进度」。沿用终端 pair、页面申请、终端 confirm、输入本人页面核对码、页面「配对刷新」流程。也可以使用独立 /pair 页，两个页面不共享会话。60 秒授权通常不足以跨两轮，下一轮请重新配对。读取不触发联网或续期。--open 配对模式仍打开独立页。
- 终端输入 sync 查询本次子进程，按各轮输出的 UTC 观测时间核对缓存。首次同步完成前可能显示未知或上一份记录。目录忙、限流或子进程异常退出时面板保留，检查最后成功时间与错误原因，勿将旧数据当成最新。待问题解除后退出并重新启动。
- quit、Ctrl+C 或输入结束时关闭本次子进程的专用管道。父进程崩溃也会使管道断开。子进程先请求中断，网络阻塞时五秒后可自行退出，父进程等待六秒后仅对自己创建的子进程兜底清理。不根据目录、进程名或外部 PID 停止其他同步。异常中止时最近一次完整缓存可能标记未确认。

### Windows 验收记录

2026-12-13 UTC，临时中文空格目录，预先打开的 Chromium 在首轮观测写入前已进入中文进度页。两轮真实匿名同步均与页面刷新响应及缓存一致。

| 观测时间 | Issue | PR |
| --- | ---: | ---: |
| 14:06:26.125205 | 17 | 6 |
| 14:08:31.053297 | 17 | 7 |

已确认两轮结束后退出关闭监听。复验需配置 PYTHONPATH 和 CHROMIUM_PATH，显式执行 python tests/local_launcher/check_concurrent_refresh.py --live。此脚本用内存管道和测试控制函数代替人在终端确认，使用真实页面与回环 API。页面加载与首轮网络请求存在竞速，极快的同步可能先完成。

另以实际 PowerShell 启动，等待下一轮期间输入 sync、pair 和 confirm，Chromium 1440/390/320 视口连续刷新通过，revoke 后 403 保留结果。重复启动被拒绝。Ctrl+C 后状态未运行，端口关闭，最后完整缓存仍为 17 Issue、7 PR。python -m pytest -q tests/local_launcher 默认离线，模拟限流、独立写锁及父进程管道断开，使用合成来源实测子进程突然退出。

### Windows 重定向及父管道断开

MADK-26-R9-F1 · feature/26-concurrent-refresh · 由 ac820b1d7d3bb7b2f4c8f7cfd8a375bf18288818 常规合入 828ad25c6371a0120757e1c9af7bece78c07618f · Refs #26

在 Windows Python 3.11.9 和 3.12.10 复现 Actions 49119939527 的中文输出编码异常。仅将同步子进程的重定向标准流设为 UTF-8。控制台、父进程、系统编码和 CI 配置不变。读取专用父管道遇到断开错误也触发中断。

在仓库根目录使用配置好 src 导入路径的 Python 执行 tests/local_launcher/test_worker_redirect.py。用合成观测、独立中文目录及子进程专用 cp1252:strict 环境，第一轮完成后关闭父写端。两版本修复前均退出 1，修复后均返回 130，重定向中文可解码、无 stderr、完整快照不变且锁可重新获得。原 test_parent_pipe_lost 的退出码断言保留。

另测父进程突然退出并同时关闭输出读端。专用父管道断开后，子进程将管道形式的标准输出转向空设备，避免在中断提示或解释器清理时再次写入无人接收的管道。此时无需依赖最后一条中断提示，应以退出码和缓存核查为准。Windows 两版本实测父进程强制退出后均保留完整缓存、释放锁并返回 130。
