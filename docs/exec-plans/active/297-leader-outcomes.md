# #297 · Leader 成果调度与验收基线

[父任务 #51](https://github.com/weiyuzzz/multi-agent-development-kit/issues/51) · [验收记录 #297](https://github.com/weiyuzzz/multi-agent-development-kit/issues/297) · [配置与升级](../../LEADER-OUTCOMES.zh-CN.md)

## 目标与边界

在 #281 后的主线上展示可复算的验收进度，并按已批准范围、依赖、账号和占用推荐执行者。
本单只整合基础能力。#279 的持续派单、模型调用、自动返工和回写另行评审。
保留人工批准和释放，实机、两机与完整真实闭环延期未验收。

## 2026-12-28 · 集成记录

从 0969c77 建独立分支，保留 22397cd、4871d5d、08f2429 的祖先关系。
原分支的 GSD 计划与历史验证位于 [固定样例](../../../examples/leader/planning/)。
真实项目使用各自的规划目录。修改路线图无需改测试样例。
旧配置迁移先核对不可变派单和事件。原包缺失且没有计划时停止自动补写。

- [x] 检查旧计划、暂停、同 ID 恢复与缺失证据。
- [x] 回放撤销、实机候选变化、失败修复、账号冲突与预留启动。
- [x] 对比 CLI 和 Web 的验收结果，检查七项 GSD 示例与正式记录的差异。
- [x] 用模拟客户端验证临时验收仓预检。缺失计划或暂停时不写入，编号不符时不登记会话。
- [ ] 以子任务回读的最终 SHA、全量回归、CI 和所有者结论为准。

复验入口为 `python init`、`python -m pytest -q`、`python -m compileall -q src tests`
以及 web 目录中的 `npm run build` 和 `npm test -- --workers=2`。
仅在独立的受信任环境中使用真实配置。不要将管理仓资料写入示例。
