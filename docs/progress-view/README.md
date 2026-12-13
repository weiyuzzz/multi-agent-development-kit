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
