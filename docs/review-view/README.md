# 待审 PR

MADK-28-R7 · Windows · feature/28-review-view · 60a3d02c4af31b312202fd3451a08a7cdc822937 · Refs #28

从中文侧栏选择「待审 PR」，手机先打开菜单。导入 [review_inbox](../review-inbox/README.md) 或 [review_watch](../review-watch/README.md) 的单份 report.json，勿选游标或多行日志。可用 web/samples/review/example.json 演练。只在浏览器内解析，点击编号才打开固定工具库。返回模拟工作台后丢弃报告。

校验 report schema、仓库、正安全整数编号唯一性及观测时间。失败保留上一份报告。观测失败可能只含部分行，总数未知。页面保守地将满五分钟的报告标为历史，时间取决于本机时钟。即使 CI 全部通过，仍需核对当前 HEAD、开放状态、目标、交付与审核意见。页面不批准或合并。

## Windows 实测

2026-12-13 UTC 在基线用 python -m madk_core.review_inbox --live --cursor ../r7cursor.json 导出的报告（13:57:57）为空。另用独立游标加 --pr 103（13:58:06）核对已关闭历史记录、完整 HEAD 和六格缺失。两份标准输出分别以 UTF-8 保存到仓库外，Chromium 实际导入验证通过。

在 web 目录将 REVIEW_OPEN 与 REVIEW_HISTORY 设为上述 JSON 的绝对路径，运行 npm test -- review.spec.ts。可设置 REVIEW_CAPTURE=1 重做合成样例截图。手机采用视口模拟。[桌面](1440.png) · [手机](390.png) · [窄屏](320.png)。
