# 完整版端到端演练与验收清单

一条命令离线跑完整链路，输出验收报告。合成数据、不访问 GitHub、
不使用真实凭证、不拉起真实 Worker 会话。

```sh
madk e2e-drill                      # JSON 报告
madk e2e-drill --format markdown    # Markdown 报告
madk e2e-drill --format markdown --output report.md
```

退出码 0 表示七阶段全过，1 表示有阶段失败。

## 演练阶段

| 阶段 | 验证内容 | 复用的生产逻辑 |
| --- | --- | --- |
| dispatch | 派单守卫放行且不授予执行权 | `planning.check_dispatch` |
| claim_discovery | Worker 发现指派给自己的派单 | `dispatch_watch` 通知关联 |
| launch_gate | 无人工确认不执行 | 确认门约定（模拟会话） |
| delivery_notice | Leader 收到交付摘要（checkpoint + PR） | `dispatch_watch` 通知关联 |
| review_advice | 证据齐全才建议评审，永不自动合并 | 建议规则 |
| quota_scheduling | 低额度账号建议暂停，其余可用 | `quota.resolve_latest_quota` |
| fault_report | 心跳过期检测，只建议不自动重试/释放 | `heartbeat.freshness` |

## 验收清单

- [ ] `madk e2e-drill` 七阶段全 passed
- [ ] `python -m pytest -q -m 'not live'` 全量离线通过（既有基线失败除外并注明）
- [ ] 真实环境：至少一台 Worker 常驻进程自动认领真实派单并停在确认门
- [ ] 真实环境：Leader 交付通知能发现真实交付事件
- [ ] 真实环境：额度手动登记后 leader-status 显示暂停建议
- [ ] 发版前逐项裁决下方已知限制

## 已知限制

- 离线合成演练：不访问 GitHub、不使用真实凭证、不拉起真实 Worker 会话。
- 真实额度无官方采集接口，额度阶段只验证手动登记读数的调度建议。
- 评审阶段只给建议，不自动合并；合并仍需 Leader 独立评审与 CI 全绿。
- 拉起阶段只验证人工确认门，真实会话拉起依赖各设备常驻进程启用。
- 故障阶段只检测与建议，不自动重试、释放租约或改分支。
- 演练通过不能替代真实环境验收，也不能单独放行发版。
