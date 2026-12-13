# GitHub 进度

MADK-28-R2 · Windows · feature/28-progress-view · 基线 f1b77109e61e3478b35343bbd73d6b83c32c2c8b · Refs #28

在中文后台侧栏选择「GitHub 进度」，手机先打开菜单。选「导入快照」读取 #81 的 snapshot v1 JSON。可用 web/samples/progress/stale.json 演练失败回退。更换文件失败会保留上次有效内容。返回模拟工作台即丢弃本页数据。

页面仅在浏览器内读取，不发请求，不显示 Worker 指标。按现有 Schema 检查固定仓库和字段，再核对列表长度、编号唯一性和时间顺序。观测时间满五分钟或来源已标过期时显示历史状态。时间依赖本机时钟，未来时间会被拒绝。未知与零分开显示。格式校验无法证明文件来源，请使用可信导出。

## Windows 实测

使用基线命令 python -m madk_core.public_progress --cache-dir ../cache28 --live 匿名读取公开库，将标准输出以 UTF-8 保存到仓库外。2026-12-13 06:14:12 UTC 观测到 17 个开放 Issue、3 个开放 PR。Playwright 在 Windows Chromium 核对两类数量、各编号、标题和 PR 完整 HEAD。手机为视口模拟。

在 web 目录设置 PROGRESS_FILE 为公开 JSON 的绝对路径，再运行 npm test -- progress.spec.ts 可复测并更新[桌面截图](1440.png)及[手机截图](390.png)。不设置时仅跑离线合成用例。截图反映该次导入，不代表当前进度。
