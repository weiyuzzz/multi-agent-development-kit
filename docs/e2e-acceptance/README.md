# #54 多项目调度、额度提示和故障恢复验收

2026-12-13，Linux / Python 3.12，基线 `ea27552f1cf38274cbc49628cab9e32f08f87866`。
[派单](https://github.com/weiyuzzz/multi-agent-development-kit/issues/54#issuecomment-7682045737)
限定测试和文档。**本地演练通过，保留 PR 待审。** 每个用例使用可丢弃项目或独立临时目录。
真实运行参考引擎、Worker Host、RegistrySync、SQLite 和子进程。任务执行器、额度读数、
GitHub 写入及安装授权使用测试替身。下表按场景归纳同一次运行的结果。

## 复现

从安装了开发依赖的工具包根目录执行，保留 `-s` 可查看演练提示。无需在线账号。

```sh
python -m pytest -q -s \
  tests/integration/test_multi_project_acceptance.py \
  tests/token_broker/test_server.py::test_unapproved_mutations_never_reach_transport \
  tests/test_delivery.py::test_reconcile_lost_release_response \
  tests/test_delivery.py::test_lost_response \
  tests/test_delivery.py::test_authority_and_stop \
  tests/test_worker_host.py::test_cli_two_processes_and_hard_crash_reconcile_same_mock_run \
  tests/host_session/test_bridge.py::test_unknown_restart_sync_and_duplicate \
  tests/session_control/test_control.py::test_review \
  tests/sync_host/test_process.py::test_kill_after_import_before_ack \
  tests/sync_host/test_process.py::test_registry_replay_after_process_restart --tb=short
```

## 取证结果

| 场景与入口 | 通过依据 |
| --- | --- |
| 1 · [跨项目调度](../../tests/integration/test_multi_project_acceptance.py) | alpha、beta 各有 first、alias 和 second。前两者共享账号，second 使用备用账号。同账号跨项目各持有一个租约。同项目第二 Active、同 Worker 第二 Reserved、错账号和跨项目 Session 均被拒。Unknown 不能执行预留任务或释放原租约。全局暂停撤销预留并阻止新任务，仍有租约时无法完成暂停。 |
| 2 · [额度提示](quota_prompt.py) | 用同一组引擎事件向 SQLite 追加合成额度，两个项目读到一致的共享额度，各自看不到对方任务。关闭再打开、重复导入和全新目录重建后的报告相同。16% 不触发交接建议，15%、10%、5%、0% 提示人工检查并考虑交接，未知值提示核实，未被替换为 0。离线或项目不符输出 STOP。两条原租约保留，备用账号无新增租约。 |
| 3 · [断网至交接](../../tests/integration/test_multi_project_acceptance.py) | 断开本地任务源四轮，前两轮零告警，第三轮日志上报一次，第四轮未重复。恢复后同一 run_id 推进一步，错误计数归零。所有者冲突使任务阻塞。停止回执为 stopped / checkpointed，此时仍持有租约。未推送的模拟检查点被拒，确认推送后才交接。跨项目和禁用成员均不能接手。重新授权后新任务引用原任务，审计中原租约释放一次，交接 ID 匹配，投影只剩新租约。 |
| 4 · [#48 写入响应丢失](../../tests/test_delivery.py) | 在报告、交付事件、释放事件落地后分别丢弃响应。新适配器在释放回执丢失时先核实远端，检查点和释放状态匹配，读回未增加写入，交付和释放各一次。非 Leader、错误 Session 或 SHA 无法释放。 |
| 5 · [#52 进程](../../tests/test_worker_host.py) 与 [#53 干预](../../tests/host_session/test_bridge.py) | 强杀并重启宿主后 run_id、启动时间不变，仅一个工作区。暂停回执丢失且 Leader 离线时停止推进，重启后只补同步，不重放执行。核实回执前拒绝恢复，租约仍持有。 |
| 6 · [#25 同步与重建](../../tests/sync_host/test_process.py) | 在导入提交后、确认前终止进程。恢复时游标保持 3、活跃租约仅一条，重建前后报告相等。另一组双项目输入断档时 alpha 游标停在 4/7，补第 5 条后升至 7/7。再次重放无差异，空队列应用数为 0。 |
| 7 · [人工审批](../../tests/session_control/test_control.py) 与 [Broker 拒绝](../../tests/token_broker/test_server.py) | 高风险、权限变更和扩围在审批前不执行，拒绝后仍不执行。Broker 对合并 PR、删除分支、删除仓库的请求均拒绝，未签发令牌、未创建传输客户端。 |

合计 **26 项通过**。额度阈值取自 [Worker 协议](../WORKER-EXECUTION-PROTOCOL.md)。
人工复核时可将仓库自带 alpha 夹具导入后的 `python -m madk_core.registry_sync --state-dir DIR show alpha`
输出通过管道传给 `python docs/e2e-acceptance/quota_prompt.py alpha alpha-worker`。
提示脚本仅读取标准输入，不代替授权判定。读数未知应先核实，低额度时先保全检查点，
由 Leader 确认停工和授权接替，禁止自动换号。

## 未覆盖项

本轮没有真实额度采集、生产告警投递、真实 Codex 远程唤醒或生产部署。
断网通过本地任务源状态注入，未断开主机网络。模拟检查点没有推送到真实验收库。
Broker 此路径根本不开放合并或删除，不能据此证明审批后的写入、GitHub 分支保护
或绕过该 Broker 的客户端行为。以上结果不能单独放行 [#30](https://github.com/weiyuzzz/multi-agent-development-kit/issues/30)。
