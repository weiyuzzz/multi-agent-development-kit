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

- 默认离线，创建目录及 launcher-lock.db，不启动同步。显式 --live 才运行 #92 前台子进程，支持 1 至 3 轮，--interval 至少 120 秒。所有轮次结束后再启动 #89，周期内不用重复启动。同步失败时不监听，可去掉 --live 查看旧缓存。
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
