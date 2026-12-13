# 一次性导出 GitHub 进度

MADK-26-R5 · Windows · feature/26-progress-export · 基线 f1b77109e61e3478b35343bbd73d6b83c32c2c8b · Refs #26

仅依赖已合并的 #81 和 Python 3.11+ 标准库。从仓库根目录在 PowerShell 运行。请使用自己控制的本地目录，将目标放在缓存外，目标父目录须已存在。

```powershell
$env:PYTHONPATH = "src"
$cache = Join-Path $env:TEMP "MADK 进度缓存"
$out = Join-Path $env:TEMP "GitHub 进度.json"
# 首次获取或更新缓存时，显式允许一次匿名同步
python -m madk_core.progress_export --cache-dir "$cache" --output "$out" --live
if ($LASTEXITCODE -ne 0) { throw "未能导出，请检查目标和缓存" }
# 使用刚才的缓存，默认不联网
$copy = Join-Path $env:TEMP "离线 副本.json"
python -m madk_core.progress_export --cache-dir "$cache" --output "$copy"
if ($LASTEXITCODE -ne 0) { throw "离线导出失败" }
Get-FileHash -Path $out,$copy
```

- 直接生成 UTF-8 无 BOM 的 snapshot v1，不需要 PowerShell 重定向。只读固定公开库 weiyuzzz/multi-agent-development-kit 的开放 Issue 和 PR，无需账号或页面。
- 默认拒绝覆盖。需要替换时显式加 `--overwrite`。不存在、过期（观测满五分钟）、未知、不完整或同步失败的缓存都不发布。离线失败不会自动联网。同步成功后即使目标被占用，缓存也可能已经更新。
- 返回码 0 表示已发布，1 表示导出失败，2 表示参数错误，捕获键盘中断时返回 130。先检查路径、占用及缓存状态，必要时更换文件名或显式重新同步。
- 在目标目录写临时文件，刷盘关闭后再原子发布。默认竞争同一新路径时只有一个成功，Windows 使用不覆盖的重命名，POSIX 需要硬链接支持。显式覆盖使用原子替换，多次成功以最后发布者为准。仅针对本地文件系统，不保证突然断电后的目录持久性。
- 强制杀进程可能留下 .madk- 前缀的临时文件。确认所有写入者已退出且文件确属本次导出后再清理。发布瞬间中断请先检查目标内容，再决定是否重试。

## Windows 验证记录

2026-12-13 06:21:03 UTC 匿名同步得到 17 个开放 Issue 和 5 个开放 PR。使用含空格中文路径，离线副本与原件均通过字节比对，SHA-256 为 `7C8B32D8273A354D73CBC3B99DA29F08B7DB166CA42C7540FE34649AA73162FB`。解码、BOM 检查和现有 Schema 校验通过。实际持有读句柄时替换失败，原件保持不变。子进程在刷盘时强制退出，原件保留，临时目录内有一个残留文件。

运行 `python -m pytest -q tests/progress_export` 复测。断网通过注入 #81 的网络错误模拟，旧缓存通过推进时钟模拟。并发测试同步两个写入者至发布前，检查仅一个成功。
