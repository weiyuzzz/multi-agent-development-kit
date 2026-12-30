# 代码检查和里程碑核验

[任务 #321](https://github.com/weiyuzzz/multi-agent-development-kit/issues/321) · [工作流](../.github/workflows/ci.yml) · [选择规则](../src/madk_core/review_inbox/matrix.py)

## 日常提交

普通分支推送只保存检查点。开 PR 后由 CI 统一判断本次影响。更新同一个 PR 时取消旧版本的未完运行。对于已通过 PR 验证的代码，合并到 main 后不重复启动相同矩阵。直接推送 main 不产生 PR 证据，仍应遵守分支和审批流程。

| 变更 | 选中的测试 |
|---|---|
| 仅说明文档或模板 | 快速编译 Python 源码与测试 |
| 仅 Web 前端 | Ubuntu 构建、检查演示内容及 Chromium 测试 |
| Python 普通变更 | Ubuntu、Windows，Python 3.12 全量测试 |
| 平台适配、设备、路径、进程等敏感变更 | 在上述 Python 测试基础上增加 Intel macOS 的 Python 3.12 |
| 桌面端 | 三平台 Python 3.12，加 Windows 桌面测试与未签名构建 |
| Web 接口、审核数据或共享 Schema | 同步检查 Python 与 Web，涉及桌面契约再包含桌面及 macOS |
| CI 自身、公共依赖、不确定的范围 | 三平台 Python 3.12、浏览器和 Windows 桌面 |

按 PR 预合并提交对第一父提交的净差异取并集。Git 按删除和新增分别列出重命名。根目录的 `CHANGELOG.md`、`CONTRIBUTING.md` 与 `README.md` 同属说明文档。仅变更这些文件时快速编译，混合提交时按其余路径选择套件。文档目录里的脚本、未知根文件和未知目录继续保守处理。普通 Python 文件的增删行出现进程、路径、系统等常见平台接口时也加测 macOS。比较失败时不放行。新引入的跨平台行为应同步补充路径规则和测试。

## macOS 架构与桌面无界面检查

日常敏感 PR 只选一个 [GitHub 标准 Intel 运行器](https://docs.github.com/en/actions/reference/runners/github-hosted-runners#standard-runners-for-public-repositories) `macos-26-intel`，Python 3.12。对应范围名为 `platform-intel`、`platform-web-intel`、`desktop-intel` 或 `all-intel`。里程碑、候选、标签与手动完整核验继续使用 `macos-latest` ARM，Python 3.11 和 3.12。任务名保留实际运行器，不能拿旧 ARM 作业抵扣 Intel，也不能用日常结果替代完整核验。

矩阵包含桌面套件时，Windows 在原桌面测试中检查无界面入口。Ubuntu、macOS 的 Python 3.12 作业各执行一次 Node 24 测试，无界面步骤本身不下载桌面依赖。只检查无界面进程与离线输入，详见 [D10 验收边界](v3-desktop/D10.zh-CN.md)。

同一 Ubuntu 作业另做 [D12 写满恢复](v3-desktop/D12.zh-CN.md#独立临时卷写满)。仅完整矩阵、归档读写和校验模块、相应测试、桌面依赖、两份观测契约或 CI 工作流变更时运行。按锁文件安装桌面测试依赖，禁用安装脚本。复用运行器 Node 与系统库，不拉取基础镜像。此步骤不增加作业或 macOS 运行次数。

## 完整核验

- 关闭 GitHub 里程碑时检查默认分支的当次版本。关闭动作本身不构成放行，提前签核请先手动复验。
- 候选使用以 `release/`、`rc/` 或 `milestone/` 开头的来源或目标分支发起 PR。推送 `v*`、`rc-*`、`milestone-*` 标签也会运行全套检查。未经批准不要创建标签。
- 在 Actions 的 CI 页面选择 Run workflow 和要复验的分支，或执行 `gh workflow run ci.yml --ref BRANCH`。手动运行前核对引用，运行后回读实际 SHA。
- 全套包含 Ubuntu、Windows、macOS 各 Python 3.11 和 3.12，Web 浏览器与 Windows 桌面共八项。另有选择与汇总两个作业。检查不签名、不安装到用户设备、不发布。候选仍需逐项现场证据和所有者批准。
- Issue classification 仅核对管理数据，保留周计划与手动入口，未接入代码检查。

## 读结果和恢复

`scope` 产生本轮矩阵。`required (范围)` 仅在选择与全部测试成功后通过。审核清单按相同运行和提交核对预定作业，不能用另一 PR、旧提交或里程碑的结果填补缺项。仅重跑失败作业时，沿用 GitHub 最新列表中同次运行已通过的其他作业，汇总须来自最新一次尝试。缺失、重复、未知、取消、超时和失败均不通过。

老报告保留六项固定 Python 检查与原有尝试校验。新报告的 `ci` 映射按 [Schema](../schemas/review-inbox/report.json) 中对应范围列出精确键集，未选择的任务不记录为成功。缓存仍只有原六项 missing。升级读取器后重取实时报告，旧读取器不应消费新映射。旧游标按内容变化更新，无需改写历史。

如果平台运行器因容量取消，先查看具体失败原因，再在同一 SHA 上只重试失败项。失败或取消不构成豁免。若要回退，工作流、组合动作和读取器一起回退，并保留既有报告。
