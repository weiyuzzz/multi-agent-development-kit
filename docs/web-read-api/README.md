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

## R5 · 本机 Web 与进度 API 同源运行

只在可信的私人终端使用刚从本仓库构建的 Web。不要使用第三方构建、录屏、会话记录、终端日志、端口转发或共享预览。在安装本项目开发依赖的仓库根目录运行：

```sh
cd web
npm ci
npm run build
cd ..
python -m madk_core.web_read_api --web-dist web/dist --cache-dir ../madk-progress
```

1. 浏览器在本机打开终端显示的 127.0.0.1 临时端口根地址。不要改成 localhost。页面静态资源可以直接读取，但这不授予 API 权限。未授权访问 /v1/projects/madk/progress 返回 403。
2. 现有基线页面支持打开“GitHub 进度”和离线导入。自动化验收从页面内发起真实同源 fetch。#28 的授权输入和在线刷新按钮不在本次改动内。
3. 仅当对接已实现 #28 输入框的可信构建时，操作者在 Web 模式控制台主动输入 `handoff`。程序核验标准输入、输出、错误流均为交互终端（POSIX 还要求同一终端），轮换 operator 授权并在备用屏幕显示一次临时值。将值直接输入同源页面的一次性密码框，按 Enter 清屏。不要将值放进 URL、命令、文件、浏览器存储、工单、截图或剪贴板历史。仅在支持备用屏幕的终端使用；清屏无法清除外部录制。
4. 页面契约为提交时立即清空输入框，仅把临时值用于同源 GET 的 Authorization Bearer 请求头，不持久化，不记录日志。签发后 60 秒失效，清屏不等于撤销。用 `revoke` 立即撤销，或用 `quit` 关闭服务并撤销全部授权。终端输入结束或 Ctrl+C 也会退出。无网页登录、签发或续期路由。
5. 缺少缓存时，授权后返回 v1 unknown，读取不创建缓存。未传 --web-dist 时保留原 API 和命令行为，单独传 --web-dist 而缺少 --cache-dir 时拒绝启动。

### 限制与验收

启动时只加载 index.html 及其引用的三个 Vite 哈希文件（主脚本、样式和图标），不列目录，不按请求路径读盘，不返回源码、映射或其他构建文件。更换构建需重启。仅支持当前产物布局，拒绝链接文件。可信本地目录在加载期间不得被替换。

仅 Web 模式接受浏览器所需的附加请求头。Host 必须精确匹配，Origin、Referer 和 Sec-Fetch-Site 若存在则检查来源，拒绝跨站和其他端口。拒绝查询串、重复头、Cookie 和自报身份，不启用 CORS。CSP 限制连接与脚本来源为同源，禁止嵌入。当前 Ajv 在启动时动态编译校验器，故此演示需要 script-src 的 unsafe-eval；样式允许内联。正式部署前需改用预编译校验器并复审策略。此处未实现独立登录、HTTPS、生产认证及对本机恶意进程的隔离。

构建后在仓库根目录复现：

```sh
python -m pytest -q tests/web_read_api
python tests/web_read_api/check_dashboard.py
```

第二条使用已安装的 Python 包、web/node_modules 和 Chromium（默认 /usr/bin/chromium，可指定 CHROMIUM_PATH）。临时合成 SQLite 快照与测试身份只用于本机验收。测试进程通过内存管道传递短期值，不经过终端交接。浏览器打开当前构建，确认运行总览和进度页可用、匿名访问 403、四个并发同源请求均匹配原始快照、无外部请求。结束后关闭浏览器和监听并清理临时目录。

浏览器验收还通过页面的“从本机刷新”输入测试授权，检查真实回环响应 200 和合成行。测试在第五次读取快照后撤销 operator，再次点击确认 403、提示及原行保留。

回环监听使用数字地址直接绑定，绕开标准 HTTPServer 在输出就绪提示前的 getfqdn 反查。原 macOS 超时没有阶段输出，无法仅凭旧日志确定唯一原因。回归禁止启动时调用 getfqdn，并用无缓冲子进程在原 10 秒上限内检查管道输入、交接拒绝、403 与正常退出。超时只报告最后可确定的阶段。
