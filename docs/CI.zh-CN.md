# 日常开发与发布核验

[当前任务 #30](https://github.com/weiyuzzz/multi-agent-development-kit/issues/30) · [历史任务 #478](https://github.com/weiyuzzz/multi-agent-development-kit/issues/478) · [工作流](../.github/workflows/ci.yml) · [选择规则](../src/madk_core/review_inbox/matrix.py)

## DEV 日常交付

本机跑受影响的专项和 Packet 明定命令。纯文档核对内容及链接。开 PR 或更新 PR 时，按预合并提交相对第一父提交的净差异选测，重命名按删除和新增处理。新版本取消同一 PR 未完成的旧检查。合入 main 后用 [Verify main after merge](../.github/workflows/verify-main.yml) 独立核对合并内容。日常合并不冻结候选，不启动发布矩阵。

| 变更 | PR 检查范围 | 验证内容 |
|---|---|---|
| 仅允许的文档或模板 | `docs` | 快速文档专项 |
| 仅新增或修改可独立运行的常规 pytest 测试文件 | `dev-tests` | 只运行变更的测试文件 |
| 仅改 `desktop/ui/` 或 `desktop/index.html` | `dev-ui` | Windows 桌面套件和未签名构建，Ubuntu 无界面入口、归档检查和 Python 桌面契约 |
| Python、脚本、非桌面 Schema 或平台适配 | `dev-python` | Ubuntu Python 3.12 全量 |
| 桌面其他改动、桌面契约、CI、公共依赖或未知范围 | `dev-desktop` | Ubuntu Python 3.12 全量及桌面相关检查，Windows 桌面套件和未签名构建 |

使用 Git 索引核对文件名与其他测试中的文本引用。同名模块、被引用的测试、辅助文件、删除和重命名均不走单文件选测。混合改动按涉及的范围扩大验证。不能确定影响时采用保守范围。专项通过只证明所选检查通过。

Ubuntu Python 全量包含编译、pytest、发行包与已安装 CLI 检查。涉及桌面时还验证无界面入口。Ubuntu 的[归档检查](../desktop/test/archive-full.sh)在归档读写、相关测试、桌面依赖、观测契约或工作流变化时验证临时卷写满恢复。完整发布核验始终包含该恢复检查。

Leader 在 CI 期间看差异，不重复跑相同检查。授权、并发、迁移和恢复改动仍需专项验证。涉及特定系统的进程、路径、权限或安装行为时，补受影响平台的证据。需要远端单平台 Python 3.12 回归时，在 Actions 手动选择 `windows` 或 `macos`，填写所选提交的完整 SHA。这两种运行不能代替 PR 检查、完整发布核验或真实设备验收。

本规则只用于 MADK 仓库。受监督的 Worker Host 仅识别白名单内的测试命令。需要单模块测试时走已授权的人工流程，已有 Packet 明确要求全量时仍须执行。

## RELEASE 发布核验

1. 只有所有者明确决定进入最终发布准备后，才对最新 main 集中冻结一次。在 #30 记录完整的 40 位小写十六进制提交 SHA，#265 使用同一提交。先查该 SHA 的既有运行和失败记录。已有有效完整成功证据时直接引用。候选 PR 仍执行 DEV。标签、里程碑关闭、分支前缀和定时任务均不触发发布矩阵。
2. 缺少完整证据时，在 Actions → CI → Run workflow 选择 `main`、`full`，填写已冻结的 SHA，明确勾选 `final_candidate`。默认选项 `select` 不执行测试。也可将下方 `FULL_SHA` 替换为已核对的值后运行。工作流要求 `refs/heads/main`、显式确认和事件 SHA 匹配。不要为验证创建标签。

   ```sh
   gh workflow run ci.yml --ref main -f suite=full -f final_candidate=true -f sha=FULL_SHA
   ```

3. 回读该次运行的 SHA、`scope`、七个作业及 `required (release)`。七项为 Ubuntu、Windows、macOS 各 Python 3.11 和 3.12，另加 Windows 桌面。Ubuntu 和 macOS 的 3.12 作业也跑无界面检查。按[发布清单](RELEASE-PREP.md)完成同一提交的离线和现场验收。CI 不签名、不发布。发布须由所有者另行批准。
4. 若 main 再次变更，原结论只保留为历史证据。停止放行，不自动重新冻结或重跑。待所有者再次明确进入最终发布准备时，再对最新 main 核验。

## 读结果和恢复

`scope` 产生本轮矩阵。`required (范围)` 仅在选择与全部测试成功后通过。审核清单按同一次运行和提交核对预定作业。其他 PR、旧提交或里程碑的结果不能填补缺项。缺失、重复、未知、取消、超时和失败均不通过。

若运行器容量不足，记录原因，等容量恢复后只在原 SHA 的同一次运行中重试失败作业。不得另开全量运行或把取消当作通过。沿用 GitHub 最新列表中同次运行已通过的其他作业，汇总须来自最新一次尝试。

手动输入 `full` 的新报告标为 `release`。旧 `full`、`dev-all` 以及含浏览器的报告沿用原检查项，缺项仍失败。历史六项、ARM 和 Intel 组合按原有名称与要求核验。旧组合缺少 Windows 或 macOS 时不能按新的 DEV 范围判绿。新报告的 `ci` 映射按 [Schema](../schemas/review-inbox/report.json) 中对应范围列出精确键集，未选择的任务不记录为成功。缓存仍只有原六项 missing。升级读取器后重取实时报告，旧读取器不应消费新映射。旧游标按内容变化更新，无需改写历史。若要回退，工作流、组合动作和读取器一起回退，并保留已有报告。
