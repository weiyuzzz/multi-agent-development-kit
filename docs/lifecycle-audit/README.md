# MADK-22-R2 双机证据核对

从工具库根目录执行。仅使用操作者已经获准读取的验收项目检出目录和 #77 的脱敏摘要。

~~~text
python -m pip install -e ".[dev,yaml]"
python -m pytest -q tests/lifecycle_audit
python -m madk_core.lifecycle_audit --project /path/to/madk-live-project --pr-summary /path/to/public-pr-summary.json
~~~

审计固定读取本地项目的一个 Git HEAD 版本，按 manifest 顺序核对分区。Git 读取禁用网络和缺失对象的懒加载。工作树中的未提交文件不参与检查。报告只包含 [约定字段](../../schemas/lifecycle-audit/report.schema.json)，可分享前仍由操作者核对本地提交指纹是否允许披露。所有核对项确认时退出 0，其余退出 1。

- 按既有格式核对项目标记、Issue #3、两个分配、Mac 交接事件及文件、Windows Session 登记和交付文件。
- 已存的 #77 摘要提供 PR #4 的 HEAD 和 Mac 检查点关系。然后核对交付事件中的报告哈希，以及其后的 Leader 释放事件、停止确认绑定和幂等键。
- 冲突、分区缺口及重放会阻止确认释放。缺文件或事件标记为 `missing`，依赖证据不完整或无法解析时标记为 `unknown`。
- `confirmed` 表示观察到匹配的历史记录。实际测试结果、当前会话状态和当前执行权仍需独立人工核验。本工具没有获授权的私库副本时，可用专项测试中的合成样例重现完整链及缺失分支。
