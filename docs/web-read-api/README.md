# MADK-27-R2 本机只读 HTTP 演示

需要查询宿主提供的项目、派单和 Worker 快照时，使用[独立只读状态 API](status.md)。以下为原有演示入口。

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

## R6 可选本机浏览器会话

在仓库根目录使用已安装的开发包及 #81 缓存。无需 Web 构建即可单独运行配对页。

```sh
python -m madk_core.web_read_api --cache-dir ../madk-progress --browser-session
```

1. 打开终端显示的 127.0.0.1 随机端口地址下的 `/pair`。只在自己控制的本机私密终端操作。不要转发端口、开启请求录制或分享调试信息。
2. 终端输入 `pair`，随后在页面点击“申请配对”。每次发起都会废止旧会话和待确认申请。只接收首个申请，其他申请被拒绝。若页面没有显示核对码，请重新发起。
3. 在发起后 60 秒内输入终端命令 `confirm`，按提示输入自己页面显示的八位核对码。不要采用他人提供的码。输错即作废。管道或重定向无法发起或确认。核对码不能用于读取数据。
4. 点击“读取进度”，确认后 60 秒内可多次读取，读取不续期。点击“退出”结束会话，或在终端输入 `revoke` 一并撤销配对及当前控制台授权。`quit` 关服后全部失效。已返回的数据和已经授权的在途请求无法收回。刷新整个文档或关闭标签页会丢失内存句柄，需重新配对。退出时若网络异常，请用终端撤销。

### 同源接入约定

不传 `--browser-session` 时没有配对页和配对操作。可额外指定可信 `--web-dist web/dist`。#90 原页面仍手动发送 Authorization Bearer，两个刷新请求均实测为 `credentials: "omit"`，不会自动携带 Cookie，也没有接入配对。独立页不向原页面传递身份。后续前端需在同一文档生命周期内实现以下流程。

- 空体 POST `/pair/request` 成功返回 JSON 的 handle 和 code。只显示 code。handle 来自 32 字节安全随机数，保留在 JS 闭包内，确认前不能读取。不可放进地址、日志、DOM、浏览器持久存储或跨页面消息。
- GET `/v1/projects/madk/progress` 只带自定义头 `X-MADK-Session` 传入 handle。此句柄仅用于该进度读取及退出。不得混用 Authorization。返回原缓存快照或 403，禁止自动降级、轮询试码或续期。
- 空体 POST `/pair/logout` 带相同会话头，成功返回 ok。无论结果都清除本地句柄。终端是唯一发起与确认入口，无对应 HTTP 授权命令。
- 所有请求使用同源模式、omit、no-store、拒绝重定向和 no-referrer。会话读取和 POST 需要浏览器的 Sec-Fetch-Site 为 same-origin，POST 还需精确 Origin。拒绝错误 Host、Cookie、重复头和查询参数。协议不依赖跨端口共享的 Cookie。错误来源或格式返回 400，缺少有效授权返回 403。仅适用可信本机演示，不防范恶意本机进程、扩展或同源脚本。

### 复验

按上文安装 web 依赖并构建后，运行以下命令。

```sh
python -m pytest -q tests/web_read_api
python tests/web_read_api/check_pairing.py
python tests/web_read_api/check_dashboard.py
```

配对检查使用真实 Chromium、临时合成缓存、独立浏览器上下文的跨端口表单和真实回环 HTTP。测试驱动通过私有管道传递核对码，在进程内调用终端侧控制方法，推进测试时钟验证到期。交互控制台分支另由单元测试验证。旧页面回归另测手动授权、刷新和撤销保留数据。

## R8 待审报告读取契约

先用 #104 在独立可信本地目录发布一轮报告，再启动服务。例如在开发环境仓库根目录执行以下命令。

```sh
python -m madk_core.review_watch --cache-dir ../madk-progress --output ../madk-reviews
python -m madk_core.web_read_api --cache-dir ../madk-progress --browser-session --review-dir ../madk-reviews
```

仅三个选项同时指定才启用固定的同源 GET /v1/projects/madk/reviews。未提供报告目录时原有模式不变。接口不会同步 GitHub、刷新缓存、创建目录或写入报告。

1. 沿用 /pair/request 和 /pair/logout 的空体 POST 契约。私人终端输入 pair，浏览器请求后显示核对码。仅终端命令 confirm-reviews 加正确核对码可授权读取报告。confirm 仍只授权进度。两种权限互斥，重新发起会废止旧句柄。确认后有效 60 秒，退出、revoke 和关服均失效。
2. 同文档内存句柄通过 X-MADK-Session 请求头发送。使用 same-origin、credentials omit、no-store、redirect error、no-referrer。禁止混入 Bearer 或 Cookie，禁止在 URL、日志和持久化存储中记录句柄。要求 Sec-Fetch-Site 为 same-origin。现有 /pair 页面仍只展示进度，报告模式供后续 UI 接入，本次没有新增报告页面。
3. 成功响应为 200，正文直接遵循 schemas/review-inbox/report.json。X-MADK-Review-Status 为 fresh，X-MADK-Review-Max-Age 为 300 秒。以 observed_at 为准，满 5 分钟即过期。客户端应按此时间更新展示，fresh 只指观测时间，缓存来源仍无 CI 证据。不得据此做自动审批或停工判断。
4. 未授权返回 403，非法请求返回 400。过期返回 503、状态 stale、错误码 stale_report。缺失、未来时间、损坏或不一致返回 503、状态 unknown、错误码 report_unavailable。任何失败都应取消当前绿色标记。旧记录仅可作为历史展示。

每次授权读取仅解析一次 CURRENT，固定读取该版本的 report.json，核对同目录 summary.txt 及 cursor.json 中相关行的 HEAD 和摘要。单文件限制 4 MiB，拒绝链接、重复键、重复编号、非固定字段及矛盾的 CI 结果。并发切换时本次可能返回切换前的完整观测。只有 CURRENT 指向的版本有效，不扫描暂存目录，不推断后续未发布轮次是否成功。发布端需保持版本目录不可变，保留在读版本。此检查不提供本机恶意篡改防护或数字签名。

按 R6 复验命令运行。check_pairing.py 使用 #104 实际发布器和合成缓存，通过 Chromium 同源请求验证分权、并发切换、撤销与超时。check_dashboard.py 独立验证旧页面。
