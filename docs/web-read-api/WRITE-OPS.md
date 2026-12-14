# Web 写操作第一期（本地回环）

默认关闭。宿主显式传入 `WriteOps` 才启用：

```python
from madk_core.web_read_api import serve
from madk_core.web_read_api.writes import WriteOps

ops = WriteOps(
    audit_path=Path("audit.jsonl"),
    set_paused=lambda project_id, paused: True,   # 宿主持久化派单暂停状态
    record_quota=lambda project_id, fields: "obs-id",  # 宿主持久化额度登记
)
with serve(write_ops=ops) as demo:
    ...
```

接口（均需 `Authorization: Bearer <handle>`，且主体对该项目有 leader/admin 授权）：

- `POST /v1/projects/{id}/dispatch/pause` — 暂停派单
- `POST /v1/projects/{id}/dispatch/resume` — 恢复派单
- `POST /v1/projects/{id}/quota` — 额度登记，JSON 体含
  `account_id`、`remaining`（0–100）、`reset_at`、`source`、`session_id`

边界：仅回环绑定；请求体上限 4 KiB；未启用时写路由返回 405；
鉴权失败与校验失败统一返回 forbidden，不泄露细节；
每次尝试追加审计日志（时间、主体、项目、动作、结果），不记录凭证。
暂停不自动恢复，额度登记不触发自动暂停——决策仍归 Leader/所有者。
