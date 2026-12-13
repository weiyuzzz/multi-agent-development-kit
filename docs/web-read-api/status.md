# #27 第一期 · 本机只读状态 API

受信宿主通过 `serve_status(authority=..., load_snapshot=...)` 启动独立的
IPv4 回环端口。仅支持下表 GET。不开启演示账号、静态页面、浏览器配对、
进度缓存或评审报告。HTTP 请求不能登录、派单、控制 Worker 或修改租约。

## 接口

前缀为 `/v1/projects/{project_id}`。每个 ID 为 1 至 128 位 ASCII 字符，
首字符为字母或数字，其余允许字母、数字、点、下划线和短横线。

| 路径 | 成功响应的 data |
| --- | --- |
| /status | Worker 总数 workers、派单总数 assignments、按可用性及派单状态分组的 by_availability、by_status |
| /assignments | 按 assignment_id 排序的派单数组 |
| /assignments/{assignment_id} | 单项 assignment_id、agent_id、status、lease_status |
| /workers | 按 agent_id 排序的 Worker 数组 |
| /workers/{agent_id} | 单项 agent_id、membership、availability、freshness、assignment_id（可为 null） |

状态汇总涵盖快照中本项目的所有唯一记录，包括历史派单。未出现的分组省略。
空表返回空数组，缺失所需表拒绝查询。详情与列表使用同一字段白名单。
遵循 [monitoring v1](../monitoring/README.md) 的心跳及状态规则。
`unknown` 不代表空闲或授权。成功示例：

~~~json
{
  "schema_version": "1.0",
  "project_id": "demo",
  "resource": "status",
  "as_of": "2026-01-01T12:00:00Z",
  "data": {
    "workers": 1,
    "assignments": 1,
    "by_availability": {"online": 1},
    "by_status": {"active": 1}
  }
}
~~~

## 宿主接入与安全边界

1. 宿主独立验证操作者身份，配置 [Authority](../web-access/README.md)。
   Leader 须同时匹配项目授权和 Leader 映射。管理员也只可读授权项目。
   不从网络位置、路径、请求头或 GitHub 登录推断角色。
2. 在宿主进程内对已验证主体调用 `api.grant(subject)`，仅在
   `Authorization: Bearer <handle>` 传递短期句柄。60 秒到期，同主体
   重发使旧句柄失效。可调用 `api.revoke(subject)`。退出时清除本监听器的句柄。
3. 每次通过鉴权后，调用一次线程安全的 `load_snapshot(project_id)`。
   返回稳定的 monitoring v1 字典，包含 projects、workers、assignments。
   宿主须保证快照一致、读取有界且无副作用，标识符可对授权读者公开。
   本接口不主动同步或访问 GitHub。读取后复查授权，as_of 为服务端复查时间，
   不保证源数据新鲜。不同请求可能看到不同快照。
4. 响应省略 Issue 引用、Session、原始主机数据、额度、凭据及自由文本。
   禁止把秘密编码在公开 ID 内。所有响应禁用缓存，不记录访问日志。
   不转发本机端口。此阶段未提供生产登录、TLS 或跨实例撤销。

精确 Host 为 127.0.0.1 加本次端口。沿用[回环请求约束](README.md#请求约束)。
200 表示成功。缺失或无效授权、跨项目、详情不存在、冲突快照或读取异常均返回
403。格式非法、额外头或查询串返回 400，非 GET 返回 405。
错误体统一为 `{"schema_version":"1.0","error":"forbidden"}`，HEAD 无响应体。

## 最小回环实测

在仓库根目录使用 Python 3.11+ 运行。示例固定时钟和合成数据仅供测试，
实际宿主需提供持续前进的 UTC 时钟。只打印状态响应。

~~~sh
PYTHONPATH=src python - <<'PYTHON'
from contextlib import closing
from datetime import datetime
from http.client import HTTPConnection

from madk_core.monitoring.__main__ import NOW, SNAPSHOT
from madk_core.web_access import Authority, Grant
from madk_core.web_read_api import serve_status

auth = Authority(leaders={"demo": "reader"}, clock=lambda: datetime.fromisoformat(NOW))
auth.provision("reader", Grant("leader", frozenset({"demo"})))
with serve_status(authority=auth, load_snapshot=lambda project: SNAPSHOT) as api:
    with closing(HTTPConnection("127.0.0.1", api.port, timeout=5)) as client:
        client.request("GET", "/v1/projects/demo/status",
                       headers={"Authorization": "Bearer " + api.grant("reader")})
        response = client.getresponse()
        assert response.status == 200
        print(response.read().decode())
PYTHON
~~~

回归命令为 `python -m pytest -q tests/web_read_api tests/web_access tests/monitoring`。
