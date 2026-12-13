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
