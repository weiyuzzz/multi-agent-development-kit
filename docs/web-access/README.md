# MADK-27-R1 离线只读授权

在仓库根目录使用 Python 3.11+ 和已安装的开发依赖运行：

```sh
python -m madk_core.web_access
python -m pytest -q tests/web_access tests/monitoring
```

演示不监听端口、不联网、不读取凭据。六个结果依次为 Leader 读取 alpha 成功、跨项目拒绝、管理员读取 beta 成功、管理员写入拒绝、退出后拒绝、过期后拒绝。测试另用两个项目中相同的分配和会话 ID、不同 Worker、额度及会话数量验证隔离。

## 边界与调用

可信测试入口构造 Authority，传入当前项目 Leader 映射和服务端 UTC 时钟。provision 设置明确的项目集合与单一角色，issue 模拟独立登录成功后的会话签发。测试入口持有这些方法，不能把它们发布为 API。模拟身份只在同一可信 Python 进程中有效，不能防御进程内任意代码执行。

唯一请求入口为 ReadAPI.read(request, session=handle)。服务端绑定会话和快照，客户端只提供[封闭请求结构](../../schemas/web-access/request.schema.json)。例如：

```json
{"method":"GET","project_id":"alpha","resource":"sessions","detail_id":"same"}
```

| 角色 | 服务端检查 |
| --- | --- |
| admin | 仅明确授权项目，无通配或默认全局范围 |
| leader | 同时在项目授权集合中且当前 Leader 映射指向该主体 |
| 其他或无授权 | 拒绝 |

两种角色均只能读取 summary、workers、assignments、sessions。后两者允许按项目内 ID 查看详情。角色、主体、授权集合、网络身份、会话及时间等额外请求字段均拒绝。Web 登录会话与被查询的 Worker Session 分离。只把本次已核准的单个项目和服务端时间传给 [monitoring.query](../monitoring/README.md)，不直接公开底层查询。管理员也不能经此入口更改成员、Leader、额度或执行状态。

签发实例以对象身份核验。退出撤销单个句柄，重新授权或撤销主体使其全部旧句柄失效。绝对到期时刻起拒绝，检测到时钟倒退时清空会话。Leader 映射为构造时快照，变更时须替换整个授权实例和读取入口，丢弃旧句柄。授权以查询前检查时刻为准，不能撤回已返回的数据。

结果沿用 [monitoring 响应格式](../../schemas/monitoring/response.schema.json)。拒绝、查询异常、冲突和找不到数据均返回固定 forbidden，不回显异常、输入、项目或详情是否存在。成功字段由 monitoring 白名单投影。输入快照必须由可信来源生成；不能识别伪装成合法 ID 的敏感值。此离线演示没有持久化会话或真实认证。另见[独立登录试点](LOGIN.md)与[身份选择及恢复流程](ADR-001-independent-login.md)。
