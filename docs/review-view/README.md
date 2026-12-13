# 待审 PR

MADK-28-R7 · Windows · feature/28-review-view · 60a3d02c4af31b312202fd3451a08a7cdc822937 · Refs #28

从中文侧栏选择「待审 PR」，手机先打开菜单。导入 [review_inbox](../review-inbox/README.md) 或 [review_watch](../review-watch/README.md) 的单份 report.json，勿选游标或多行日志。可用 web/samples/review/example.json 演练。文件导入只在浏览器内解析，点击编号才打开固定工具库。返回模拟工作台后丢弃报告。

校验 report schema、仓库、正安全整数编号唯一性及观测时间。失败保留上一份报告。观测失败可能只含部分行，总数未知。页面保守地将满五分钟的报告标为历史，时间取决于本机时钟。即使 CI 全部通过，仍需核对当前 HEAD、开放状态、目标、交付与审核意见。页面不批准或合并。

## Windows 实测

2026-12-13 UTC 在基线用 python -m madk_core.review_inbox --live --cursor ../r7cursor.json 导出的报告（13:57:57）为空。另用独立游标加 --pr 103（13:58:06）核对已关闭历史记录、完整 HEAD 和六格缺失。两份标准输出分别以 UTF-8 保存到仓库外，Chromium 实际导入验证通过。

在 web 目录将 REVIEW_OPEN 与 REVIEW_HISTORY 设为上述 JSON 的绝对路径，运行 npm test -- review.spec.ts。可设置 REVIEW_CAPTURE=1 重做合成样例截图。手机采用视口模拟。[桌面](1440.png) · [手机](390.png) · [窄屏](320.png)。

## 从本机服务刷新待审报告

MADK-28-R8 · Windows · feature/28-review-refresh · 基线 828ad25c6371a0120757e1c9af7bece78c07618f · Refs #28

准备可信本机工作区并构建 web/dist。使用已有的新鲜公开进度缓存，从仓库根目录执行。缓存与报告各用独立目录。

~~~powershell
$env:PYTHONPATH = "src"
$cache = "../madk-progress"
$reviews = "../madk-reviews"
python -m madk_core.batch_review --cache-dir $cache --output $reviews
if ($LASTEXITCODE -ne 0) { throw "请先检查缓存与报告发布结果" }
python -m madk_core.web_read_api --cache-dir $cache --review-dir $reviews --web-dist web/dist --browser-session
~~~

1. 打开终端显示的 127.0.0.1 根地址，在侧栏选择「待审 PR」。离线导入仍可独立使用，不需要配对。
2. 在本人控制的私人终端输入 pair，页面点击「申请待审配对」。此操作与进度配对互斥，重新发起将废止此前的会话。
3. 在 60 秒内输入 confirm-reviews，按提示输入本人页面的八位核对码。普通 confirm 只授权进度。点击「刷新待审报告」读取当前发布版本，确认后 60 秒内可多次手动读取。不会续期、轮询、转发或触发外部同步。
4. 选择「退出配对」或离开待审页会清除内存句柄并尝试注销。若网络异常请在终端输入 revoke，quit 关闭服务。请勿记录终端或请求。

403 表示授权无效，请重新配对。503 分为已过期与不可用，需检查发布目录、重新发布后手动读取。读取失败保留原报告和来源，仅作历史参考。报告观测满 300 秒会标为历史，与配对有效期分开计算。来源标识区分本地文件与本机服务，另行显示报告本身的缓存或公开查询来源。缓存导出没有 CI 证据。

### Windows 联调复验

在 web 目录运行 npm test -- reviewRefresh.spec.ts review.spec.ts。另可在仓库根目录设置 CHROMIUM_PATH 后，在服务终端输入 pair，再用另一私人终端运行 node tests/review_refresh/check_reviews.mjs 端口号 报告目录 capture。按照提示完成确认和撤销。最后一个参数改为 denied 可检查普通 confirm 的越权拒绝，改为 stale 可在报告满五分钟后检查 503。仅对公开或合成数据使用截图选项。

实测 #112 离线发布合成缓存，基线 #107 服务，实际终端确认。普通 confirm 被拒绝，confirm-reviews 后三次读取均与发布文件一致，revoke 后 403 保留服务来源及内容。报告满五分钟后实测 503，原文件来源和内容保留。

首次匿名查询限流，未发布新版本。额度恢复后用独立目录执行 python -m madk_core.batch_review --live --output ../reports8public，于 2026-12-13 14:42:31 UTC 发布 7 条开放 PR。实际服务改用该报告目录，三次读取的完整响应、页面条数和 HEAD 均与文件一致，撤销后保留原报告。公开报告截图见 [1440](refresh-1440.png)、[390](refresh-390.png)、[320](refresh-320.png)。空报告、重复点击、拒绝跳转和来源切换通过 Playwright 同源替身补测。

## 复制待审 HEAD

在目标 PR 下点击「复制 HEAD」，或从 PR 链接按 Tab 后用 Enter 或空格。
按钮只将该行报告中已校验的完整 SHA 写入剪贴板，不刷新报告，不读取配对信息。
历史报告的 HEAD 可能已经变化，审核前请核对最新提交。

若浏览器不支持剪贴板或拒绝写入，按该行提示选取完整 SHA，
再用系统复制命令。示例使用两条合成记录，分别模拟拒绝写入和接口缺失。
见[桌面截图](head-copy-1440.png)和[窄屏截图](head-copy-320.png)。

在 web 目录运行 `npm test -- reviewHeadCopy.spec.ts`。
浏览器测试替换剪贴板接口，核对写入值、键盘操作、失败提示、手动选取和请求数量。

## 按 PR 编号筛选

在报告下方输入 `12` 或 `#12` 只显示 PR #12，不会匹配 #123。
摘要保留原报告总数，输入框旁显示当前匹配数。筛选在本地完成，
不会发起请求。点「清除筛选」或在输入框按 Esc 恢复全部记录。

刷新报告后保留输入，重新匹配新报告中的编号。「复制 HEAD」取当前行的完整值。
若匹配数为零，可清除筛选后核对报告内容和时间。

合成报告示例见[桌面](filter-1440.png)、[窄屏](filter-320.png)和[无匹配](empty-320.png)。
在 web 目录运行 `npm test -- reviewFilter.spec.ts`。测试使用同源响应和剪贴板替身，
刷新时对调两行顺序并更新 #12 的 HEAD，再检查复制值。

## 只看新增或 HEAD 变动

勾选后只显示报告中首次出现（`new`）或 HEAD 变更（`updated`）的 PR。
仅状态变化（`status_changed`）和无变化（`duplicate`）的行会隐藏。
同时填写编号时，两项条件都要满足。报告摘要保留原始总数，筛选栏显示匹配数。
本地筛选不发请求，也不重新计算报告中的变化类型。

用 Tab 移到复选框、空格切换。点「清除筛选」或在编号框按 Esc 可重置两个条件。
刷新成功后按原条件筛选新报告。刷新失败时，页面保留上次有效报告的来源和历史提示。
即使匹配数为零，也要先核对报告时间和错误提示。

合成样本见[桌面](changes-1440.png)、[窄屏](changes-320.png)和[刷新失败时的空结果](changes-empty-320.png)。
在 web 目录运行 `npm test -- reviewChanges.spec.ts`，配对与刷新均使用同源响应替身。

## MADK-53-R15 · cloud-codex-02 · cc02-53-b824fa

在已安装工具包的环境执行一次只读公开扫描。示例使用独立输出目录。

```sh
python -m madk_core.review_watch.deliveries --worker cloud-codex-02 --issue 53 --output ./delivery-cache --live
```

读取 delivery-cache/deliveries-cloud-codex-02-53/CURRENT 指向的目录，
在工作台「待审 PR」点击「导入报告」选择其中的 report.json。
交付格式 version 1 仅从文件接收。原 review_inbox 格式仍支持本地文件和原配对读取。
两种报告互相替换，不合并来源。损坏文件保留上次有效数据。导入不联网，
点击派单或 PR 链接才打开固定工具仓库。文件没有签名或观测时间，
界面只展示历史证据，不能证明当前可合并、已停工或已释放。

实际 #53 样本共 10 条，#146、#144 已关闭，另有预算外和返工记录。
在 web 下运行 npm ci、npm run build 和 npm test。将 DELIVERY_FILE
设为上述 report.json 的绝对路径即可复验真实导入，未设置时使用合成样本。
云 Linux 使用项目已有 CHROMIUM_PATH 选项指定独立 Chromium 158，
验证 320px 和 1440px、完整 SHA、固定链接、零导入请求、错误回退、
旧报告切换和拒绝配对接口注入交付格式。窄屏采用视口模拟。
