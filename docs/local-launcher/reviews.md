# 工作台读取待审报告

在可信仓库根目录运行。需要 Python 3.11+ 和 SQLite，先在 web 目录运行 npm ci 与 npm run build。使用已有的 #81 新鲜缓存。下列导出和读取命令均不联网。已有 #112 完整发布目录时可略过导出。

## Windows PowerShell

```powershell
$state = Join-Path $env:LOCALAPPDATA 'MADK 公开进度'
$reviews = Join-Path $env:LOCALAPPDATA 'MADK 待审批次'
$env:PYTHONPATH = (Resolve-Path .\src).Path
python -m madk_core.batch_review --cache-dir $state --output $reviews
if ($LASTEXITCODE -ne 0) { throw '请检查缓存，待审批次未更新' }
.\scripts\local-launcher\start.ps1 --state-dir $state --browser-session --review-dir $reviews --open
```

## Linux

```sh
export PYTHONPATH="$PWD/src"
state="$HOME/.madk-progress"
reviews="$HOME/.madk-reviews"
python -m madk_core.batch_review --cache-dir "$state" --output "$reviews" &&
python -m madk_core.local_launcher --state-dir "$state" --browser-session --review-dir "$reviews" --open
```

## 终端授权

报告目录必须已经存在，不能是链接，不能与状态目录或 Web 构建目录相同或互相嵌套。启动器只将它交给本机只读服务，不传给同步进程。启动时不生成报告。单独启用配对不会开放报告，指定报告目录但没有 --browser-session 时拒绝启动。

1. 在私人交互终端输入 pair，然后在同源配对页面申请。在 60 秒内输入 confirm-reviews，再输入本页的八位核对码。普通 confirm 仅授权进度。两者互斥，重新发起会使旧会话失效。
2. 授权后仅同文档持有句柄的客户端可以读取同源 GET /v1/projects/madk/reviews，按 #107 契约发送 X-MADK-Session。句柄仅在内存中，不要复制、记录或放进 URL。配对页的读取按钮仍只读进度，用报告授权点击它会被拒绝。此处提供 API，未增加报告展示页面。
3. 会话 60 秒后失效。页面退出、终端 revoke 或 quit 均可终止访问。报告独立时效 300 秒。过期或损坏返回 503，需重新发布完整报告。未授权或作用域错误返回 403。详情见 [Web API 契约](../web-read-api/README.md)。

## Linux 开发验收

下列自测使用临时合成缓存、真实批量导出、交互伪终端和 Chromium。两条浏览器命令分别等待 61 秒验证到期，第二条还复测默认手动入口。

```sh
export PYTHONPATH="$PWD/src"
export CHROMIUM_PATH=/usr/bin/chromium
python -m pytest -q tests/local_launcher tests/web_read_api
python tests/local_launcher/check_launcher_reviews.py
python tests/local_launcher/check_launcher_pairing.py
```

### 待审页实测记录

2026-12-13，在 Linux、Chromium 156 上运行上述两条浏览器命令，均通过。基线为 `620ad2f`。第一条命令将合成缓存批量导出到独立报告目录，打开工作台的「待审 PR」页，在终端执行 `pair`，从页面申请待审配对，再用 `confirm-reviews` 确认页面核对码。

- 点击「刷新待审报告」收到 HTTP 200。来源显示「本机服务」，页面显示 PR #7 和完整 HEAD `aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa`。
- 终端执行 `revoke` 后再次刷新收到 HTTP 403。页面显示「仍显示上次有效报告。仅供历史参考。」，原 PR 编号和完整 HEAD 仍可见。

上述编号和 HEAD 仅为本地夹具数据。脚本不访问真实 PR，也不输出核对码。

### 配对后按 PR 编号筛选

2026-12-13，在基线 `9614674` 上使用 Linux PTY 和 Chromium 156 运行上述两条脚本，均通过。待审页从终端确认配对后开始统计页面请求，实测如下。

- 刷新成功后输入 `#7`，匹配 1 条，完整 HEAD 可见。改为 `#70`，匹配 0 条，列表中没有 PR 链接。按 Escape 后输入框清空，PR #7 和完整 HEAD 恢复。
- 撤销并再次刷新后重复上述操作。无匹配和清空筛选时均保留「仅供历史参考」提示。
- 两轮筛选都没有新增请求。统计期间仅有两次手动刷新，分别返回 200 和 403。退出和 61 秒到期检查均通过。
