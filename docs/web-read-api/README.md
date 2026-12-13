# MADK-27-R2 本机只读 HTTP 演示

仅供单机合成数据验证。导入模块不会监听。仅显式进入 serve() 或运行下列命令时绑定 IPv4 127.0.0.1，端口由系统临时分配。默认关闭进度读取。没有外部地址、固定端口或真实账号配置入口。不要做端口转发或公开预览。

## 启动与关闭

在安装了本分支开发依赖的仓库根目录运行：

```sh
python -m madk_core.web_read_api
```

终端显示本次监听地址和提示符。依次输入下面的控制台命令，每次 get 都由内置客户端发出真实回环 HTTP 请求。切换身份会撤销上一次授权。控制台仅供本机测试操作者使用，身份选择不属于 HTTP 接口。

```text
get /v1/projects/alpha/summary
alice
get /v1/projects/alpha/summary
get /v1/projects/beta/summary
bob
get /v1/projects/beta/agents
operator
get /v1/projects/alpha/assignments/task
get /v1/projects/beta/sessions/run
revoke
get /v1/projects/beta/summary
quit
```

预期 HTTP 状态依次为 403、200、403、200、200、200、403。alice 和 bob 分别是 alpha 和 beta 的测试 Leader，operator 为明确授权两个项目的测试管理员。选择身份后 60 秒到期，不自动续期。另开终端直接请求默认没有授权。用 quit、输入结束或在提示符按 Ctrl+C 退出。退出时注销句柄、停止轮询、等待请求线程并释放套接字，重启后须重新授权。

## 请求约束

- GET /v1/projects/{project_id}/{resource}。summary、agents、assignments、sessions 对应 [monitoring v1](../monitoring/README.md)，agents 映射为 workers，也可直接使用 workers。仅 assignments 和 sessions 支持追加 /{detail_id}。两个项目均有 task 和 run，按项目隔离。
- 仅受信进程内控制台能签发测试授权。内置客户端在 Authorization 请求头中发送随机短期句柄，服务端查表后把会话对象交给 [ReadAPI](../web-access/README.md)。时间、主体、角色、可见范围均由服务端确定。不得把句柄放进 URL、命令行、日志、文件或报告。服务不记录访问日志，不打印句柄或异常正文。
- 仅接受精确的回环 Host（含当前端口）。请求头白名单为 Host、Authorization、Accept、Accept-Encoding、User-Agent、Connection。拒绝重复头、自报身份、方法覆盖、请求体、查询串、编码路径及跨站 Origin。不开放 CORS。HTTP/1.0 和 1.1 每次响应后关闭连接。
- 200 响应复用 [monitoring 响应 Schema](../../schemas/monitoring/response.schema.json)，无需新增持久化格式。非法路径或头返回 400，非 GET 返回 405，缺少授权、过期、跨项目、详情不存在或底层查询异常统一返回 403。错误 JSON 仅含版本与 forbidden。HEAD 无响应体。传输中断可能直接断开。所有响应禁用缓存。

## 验证与限制

```sh
python -m pytest -q tests/web_read_api tests/web_access tests/monitoring
```

测试用真实 TCP 连接和可控服务端时钟，覆盖授权、过期、撤销、并发、解析异常、脱敏和资源释放。只允许在可信单机短时演示。进程内授权不验证操作者身份，明文回环不抵御本机窃听或恶意进程。未实现生产级负载防护、跨实例撤销或在途响应撤回。

按 [独立登录提案](../web-access/ADR-001-independent-login.md)，正式接入前仍需确定身份提供方，验证私网 HTTPS、独立登录、MFA 与恢复、Cookie 和 CSRF、限速、审计、真实授权同步与撤销。网络可达性不能授予权限。本轮未接入真实身份或设备，不支持任何管理写操作。

## 可选本地进度读取（R3）

仅在受信本机上显式选择 [#81 工具库公开进度缓存](../public-progress/README.md) 的目录。不要指向其他数据源。示例：

```sh
python -m madk_core.web_read_api --cache-dir ../madk-progress
```

在控制台依次输入：

```text
get /v1/projects/madk/progress
operator
get /v1/projects/madk/progress
revoke
get /v1/projects/madk/progress
quit
```

预期 403、200、403。未指定目录、项目不匹配或非 operator 均拒绝。仅此资源沿用 [snapshot v1](../../schemas/public-progress/snapshot.schema.json) 原结构，不加 monitoring 包装，不支持详情。Authority 使用原有 60 秒会话；快照年龄按 #81 读取时的 UTC 时间单独计算。缺库返回 unknown，空文件、格式错误或损坏返回 unknown/cache_error，不把未知计数当零。刷新中保留上次完整数据并标 stale/unconfirmed。超过五分钟或上次刷新失败也标旧。调用方必须检查 status、complete、stale 和 error_code，HTTP 200 不保证数据新鲜。

读取使用独立 SQLite mode=ro 连接和 #81 的内部 v1 读取、响应函数，绕过会初始化空库的公开入口。此处依赖同版库格式，升级时需重验。不执行同步、修复或目录创建。仅适用 #81 创建的可信本地缓存，不能鉴别被替换的合法标题。禁止将输出或缓存作为执行权依据。

离线复验使用 `python -m pytest -q tests/web_read_api/test_progress_http.py`。测试用合成数据写入临时库，通过真实回环请求核对刷新前后快照及失效边界。
