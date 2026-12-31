# 日常开发与发布核验

[任务 #478](https://github.com/weiyuzzz/multi-agent-development-kit/issues/478) · [工作流](../.github/workflows/ci.yml) · [选择规则](../src/madk_core/review_inbox/matrix.py)

## DEV 日常交付

本机只跑受影响的专项和 Packet 明定命令。纯文档核对内容及链接。普通提交和推送保存检查点。开 PR 或更新 PR 后按预合并提交相对第一父提交的净差异选测，重命名按删除和新增处理。新版本取消同一 PR 未完成的旧检查。合入 main 后独立核对合并内容，不重跑矩阵。

| 变更 | PR 检查范围 | 并行作业 |
|---|---|---|
| 仅允许的文档或模板 | docs | 快速编译 |
| 仅 Web 前端 | web | Ubuntu 构建及 Chromium 测试 |
| Python、脚本或平台适配 | dev-python | Ubuntu Python 3.12 全量 |
| Web 接口、审核数据、共享 Schema 或 Python 与 Web 混合 | dev-python-web | Ubuntu Python 和浏览器 |
| 桌面 | dev-desktop | Ubuntu Python 和 Windows 桌面测试、未签名构建 |
| 桌面与 Web 混合、桌面契约、CI、公共依赖或未知范围 | dev-all | Ubuntu Python、浏览器、Windows 桌面 |

Ubuntu Python 包含编译、pytest、发行包与已安装 CLI 检查。涉及桌面时同时验证无界面入口，Windows 通过桌面套件验证。Ubuntu 在归档读写、相关测试、桌面依赖、观测契约或工作流变化时还验证临时卷写满恢复。完整发布核验始终包含该恢复检查。

Leader 在 CI 期间看差异，不重复跑相同检查。授权、并发、迁移和恢复改动仍需专项验证。涉及特定系统的进程、路径、权限或安装行为时，补受影响平台的证据，缺证据不得宣称已通过。需要远端单平台 Python 3.12 回归时，在下方手动入口选 `windows` 或 `macos`。这两种运行不能代替 PR 检查、完整发布或真实设备验收。

本规则只用于 MADK 仓库。受监督的 Worker Host 仅识别白名单内的测试命令。需要单模块测试时走已授权的人工流程，已有 Packet 明确要求全量时仍须执行。不得将专项结果登记为全量通过。

## RELEASE 发布核验

1. 冻结候选提交，核对完整 SHA。先查该 SHA 的既有运行和失败记录。已有有效的完整成功证据就引用原链接。标签、里程碑关闭、分支前缀和定时任务均不自动启动全量。候选 PR 仍执行 DEV。
2. 缺少证据时，在 Actions → CI → Run workflow 选择候选分支、`full` 和预期完整 SHA，或运行下列命令。工作流核对事件实际 SHA，版本不符则停止。不要为验证创建标签。

   ```sh
   gh workflow run ci.yml --ref BRANCH -f suite=full -f sha=FULL_SHA
   ```

3. 回读该次运行的 SHA、`scope`、八个作业及 `required (full)`。八项为 Ubuntu、Windows、macOS 各 Python 3.11 和 3.12，另加浏览器和 Windows 桌面。Ubuntu 和 macOS 的 3.12 作业也跑无界面检查。候选改变后重新验证，按[发布清单](RELEASE-PREP.md)单独完成离线和现场验收。CI 不签名、不发布、不授予批准。

## 读结果和恢复

`scope` 产生本轮矩阵。`required (范围)` 仅在选择与全部测试成功后通过。审核清单按相同运行和提交核对预定作业，不能用另一 PR、旧提交或里程碑的结果填补缺项。仅重跑失败作业时，沿用 GitHub 最新列表中同次运行已通过的其他作业，汇总须来自最新一次尝试。缺失、重复、未知、取消、超时和失败均不通过。

历史六项、ARM 和 Intel 组合按原有名称与要求核验。旧组合缺少 Windows 或 macOS 时不能按新的 dev 范围判绿。新报告的 `ci` 映射按 [Schema](../schemas/review-inbox/report.json) 中对应范围列出精确键集，未选择的任务不记录为成功。缓存仍只有原六项 missing。升级读取器后重取实时报告，旧读取器不应消费新映射。旧游标按内容变化更新，无需改写历史。

如果平台运行器因容量取消，先查看具体失败原因，再在同一 SHA 上只重试失败项。失败或取消不构成豁免。若要回退，工作流、组合动作和读取器一起回退，并保留既有报告。
