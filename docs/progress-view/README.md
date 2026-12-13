# GitHub 进度

MADK-28-R2 · Windows · feature/28-progress-view · 基线 f1b77109e61e3478b35343bbd73d6b83c32c2c8b · Refs #28

在中文后台侧栏选择「GitHub 进度」，手机先打开菜单。选「导入快照」读取 #81 的 snapshot v1 JSON。可用 web/samples/progress/stale.json 演练失败回退。更换文件失败会保留上次有效内容。返回模拟工作台即丢弃本页数据。

文件导入仅在浏览器内读取，不发请求，不显示 Worker 指标。按现有 Schema 检查固定仓库和字段，再核对列表长度、编号唯一性和时间顺序。观测时间满五分钟或来源已标过期时显示历史状态。时间依赖本机时钟，未来时间会被拒绝。未知与零分开显示。格式校验无法证明文件来源，请使用可信导出。

## Windows 实测

使用基线命令 python -m madk_core.public_progress --cache-dir ../cache28 --live 匿名读取公开库，将标准输出以 UTF-8 保存到仓库外。2026-12-13 06:14:12 UTC 观测到 17 个开放 Issue、3 个开放 PR。Playwright 在 Windows Chromium 核对两类数量、各编号、标题和 PR 完整 HEAD。手机为视口模拟。

在 web 目录设置 PROGRESS_FILE 为公开 JSON 的绝对路径，再运行 npm test -- progress.spec.ts 可复测并更新[桌面截图](1440.png)及[手机截图](390.png)。不设置时仅跑离线合成用例。截图反映该次导入，不代表当前进度。

## 从本机刷新

MADK-28-R3 · Windows · feature/28-local-refresh · 基线 7b10d74e1d838049bc64b2b47e8cd71f70010901 · Refs #28

仅在可信的本机演示服务同时提供页面和 API 时使用。浏览器地址须为 `http://127.0.0.1:端口`，使用显式非默认端口。localhost、其他主机和文件页面均禁用刷新。只在本人控制的演示环境输入合成授权，勿输入真实密码或 GitHub 令牌。

选择「从本机刷新」，输入演示终端主动交接的 operator 临时授权并确认。页面立即清空输入，仅通过当次同源 GET /v1/projects/madk/progress 的 Authorization 请求头发送，不带 Cookie，不跟随重定向，不保存授权。取消或按 Esc 可放弃。刷新期间不能重复提交，离开页面取消请求。只读缓存，不触发 GitHub 同步。

- 查看来源和观测时间。未知表示没有可用计数，零表示列表确实为空。过期记录仅供参考。
- 授权自签发后 60 秒有效。403 可能表示撤销、过期或无权访问。检查本机终端授权后手动重试。网络错误、超时和无效快照均保留上次结果与来源。
- 基线 #83 CLI 不展示句柄。单独启动 Vite 无法取得真实缓存。没有使用 #27 新分支或网页签发接口。

### Windows 验证边界

在 web 目录运行 npm ci 和 npm run build。设置环境变量 PROGRESS_CAPTURE 为 1 后运行 npm test -- progressRefresh.spec.ts 可生成[桌面截图](refresh-1440.png)和[手机视口截图](refresh-390.png)。截图使用合成历史数据和空授权框。

Playwright 运行实际中文页面，以同源响应替身验证 1440、390 和 320 像素宽度，覆盖身份失效的统一 403、网络错误、非法响应、重定向、并发点击、返回、来源切换和离线导入。另在根目录运行 python -m pytest -q tests/web_read_api/test_progress_http.py 验证 #83 真实回环 HTTP。两部分独立验证，未做终端授权到浏览器的端到端联调。

## 搜索与跳转

MADK-28-R4 · Windows · feature/28-progress-navigation · 基线 ab1820d66c4e07f12be92b32b776e24b44e85e0c · Refs #28

导入或刷新后，输入标题片段或编号（如 #28），再选类型。搜索忽略英文大小写。PR 与 Issue 分组显示，各组可按编号或更新时间双向排序，时间相同时按编号升序。匹配数随筛选变化，总数按整份快照计算。清空筛选恢复全部类型和编号升序，焦点回到搜索框。切换文件或本机来源时沿用查询，刷新失败保留原结果。

只在本地计算，不自动访问 GitHub。按 Tab 到标题、按 Enter 或手动点击可在新标签页打开公开条目。链接只使用固定仓库和已校验的编号，标题中的 URL 不作为地址。过期标记仍适用，未知计数、空快照和无匹配分别显示。

Windows Chromium 用 #81 匿名观测的公开文件（2026-12-13 06:52:24 UTC，17 Issue、3 PR）核对全部 20 个链接目标。测试未访问外部详情页面。本机刷新使用同源替身。手机为视口模拟。截图见 [1440](navigation-1440.png)、[390](navigation-390.png)、[320](navigation-320.png)。

在 web 目录设置 NAV_SNAPSHOT 为 #81 导出的非空公开 JSON 路径，运行 npm test -- progressNavigation.spec.ts 可重做公开文件检查并更新截图。未设置时只用离线合成数据。

## 自动对比进度

MADK-28-R5 · feature/28-progress-diff · 基线 7fcfaa0c173cfd4660cf88fcbc5f894b6a7ce04c · Refs #28

首次读取完整且新鲜的快照后建立基准。再次导入或主动刷新时，页面仅对同仓库、同来源、观测时间递增的快照计算变化。文件与本机缓存各自保留最近一次有效基准，离开进度页即清除。不会自动轮询或上传文件。

选择「查看变化明细」展开新增、退出开放列表、标题变更和 PR HEAD 更新。退出开放列表无法证明已合并或关闭。同一 PR 可以同时计入标题和 HEAD 两类。对比使用整份快照，不受下方搜索、排序或类型筛选影响。

合法空列表可作为基准。未知、部分同步失败、过期、重复及时间倒退时保留原基准。请求失败或校验失败时仍显示上次有效结果。恢复后继续与该来源最近有效基准比较。

### Windows 与 Chromium

在 web 目录运行 npm test -- progressDiff.spec.ts。可设置 DIFF_CAPTURE=1 更新合成数据截图：[桌面](diff-1440.png)、[手机](diff-390.png)、[窄屏](diff-320.png)。手机为视口模拟。将 DIFF_FIRST 与 DIFF_SECOND 设为依次采集的公开 JSON 路径可核对实际变化，两份文件在导入时均须未满五分钟。

2026-12-13 UTC 使用 #81 独立匿名采集。07:11:39 为 17 Issue、3 PR，07:13:47 为 17 Issue、5 PR。Windows Chromium 导入原始文件显示新增 2，其余三类为 0，与按编号和字段独立核算一致。另将两份公开列表依次重放到临时 #81 缓存（重放时重新计时），使用基线 #89 真实回环服务和内存传递的合成 operator，构建页面连续刷新得到新增 2，再次读取相同版本提示未重复比较。自动化失败恢复使用同源响应替身。

## 终端配对与连续手动刷新

MADK-28-R6 · Windows · feature/28-paired-refresh · 85d0fce9c910e059353d09d5925b5dfbce9ec162 · Refs #28

构建 web 后，在仓库根目录私人终端运行 python -m madk_core.web_read_api --cache-dir "独立缓存目录" --browser-session --web-dist web/dist。打开打印的 127.0.0.1 根地址，进入「GitHub 进度」。终端输入 pair，页面点击「申请配对」，60 秒内在终端输入 confirm，再输入本人页面所示八位核对码。确认后点击「配对刷新」，可在确认后 60 秒内重复点击。服务器判定有效期，页面不会轮询或续期，下一次请求才知道撤销或到期。

句柄只在本页内存使用。退出配对或离开页面会清除并尝试注销，网络异常时终端输入 revoke。改用一次性手工方式前先退出，再点「从本机刷新」。未启用服务或拒绝时不会自动切换。只在可信本机使用，勿录制请求或共享调试信息。

### Windows 验收

独立 #81 公开缓存 17 Issue、0 PR。真实 CLI 与 Chromium 实测三次刷新、终端撤销、自然到期后 403 保留结果、未启用开关时拒绝。截图为[桌面](pair-1440.png)、[手机](pair-390.png)、[窄屏](pair-320.png)，手机为模拟尺寸。

设置 CHROMIUM_PATH 后，先在服务终端输入 pair，再在另一私人终端运行 node tests/progress_pair/check_progress_pair.mjs 端口号，按提示确认和撤销。另一次等待确认后超过 60 秒再继续。默认服务在端口号后加 disabled。npm test -- progressPair.spec.ts 通过同源替身补测退出、离页、手工切换和文件导入。
