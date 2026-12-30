# 私网 Web 登录与退出 · #235

这是独立的私网 Web 试点，默认仅显示本人登录状态。它与[本机配对工作台](../overview/README.md)使用不同进程和入口。现有启动命令不变。按需配置项目授权和隔离账号管理，均不接入真实派单。

第二轮请参阅[组织身份接入准备、公开项目与 GitHub App 导入](ROUND2.md)。

## GitHub.com 人员登录（可选）

启动参数 `--github-login` 选择独立的 GitHub OAuth App。默认仍为 OIDC。两种方式不能同时生效。要求签名 MFA 声明的部署继续使用 OIDC，GitHub 登录与 `--require-mfa` 同时配置会停止启动。

1. 在 GitHub 的 Developer settings → OAuth Apps 注册专用登录应用。Homepage URL 填工作台 HTTPS 来源，Authorization callback URL 为同一来源加 `/auth/callback`。本机示例为 `https://localhost:9643` 和 `https://localhost:9643/auth/callback`。先部署浏览器信任的本机 HTTPS 证书。
2. 服务进程单独注入 `MADK_GITHUB_CLIENT_ID`、`MADK_GITHUB_CLIENT_SECRET`、`MADK_WEB_ORIGIN` 和 `MADK_WEB_SUBJECTS`。主体键使用十进制 GitHub 用户 ID 字符串。策略 issuer 为 `https://github.com/login/oauth`，管理员必须显式列入策略。不得根据用户名、仓库所有权或首次登录自动授权。
3. 按下文准备独立策略与试点目录，运行 `python -m madk_core.web_login --github-login --check --policy "$PolicyFile" --pilot-accounts "$PilotDir"`。该模式仅核对本地配置，不联系 GitHub。去掉 `--check` 后，使用登录页的“使用组织账号登录”入口。回调校验 state 和 PKCE，通过用户接口读取数字 ID，拒绝额外 OAuth scope。服务不保存 GitHub 访问令牌。退出 MADK 只结束本地会话。仓库安装授权、撤销 OAuth 应用和停用 MADK 主体需要分别处理。
4. 一人管理多个执行账号时，只需一个管理主体。按独立的执行账号标识登记账号，不能将共用的 GitHub ID 用作多个 Codex 账号的平台标识。设备或进程数量不代表账号数量。在每个项目分别添加成员，由管理员显式指定 Leader。某项目的 Leader 不自动成为另一项目的 Leader。项目成员登记不产生后台登录权限，也不启动执行服务。

## 统一工作台 · #262

在 /login 登录后，工作台根据 GET /api/access 的结果显示入口。下表适用于同时配置 --policy 和 --pilot-accounts 的隔离服务。查看[桌面端](workspace-1280.png)、[手机端](workspace-390.png)和[集成验证记录](INTEGRATION.md)。

| 登录角色 | 入口及数据范围 |
| --- | --- |
| admin | 账号、项目与成员、任务、占用与额度、访问审计。可管理全局隔离登记目录和导入记录。同步占用仍受策略中的项目列表限制。 |
| leader | 在明确授权的项目核对摘要、已导入任务和占用。没有全局账号、项目变更、导入操作或审计入口。 |
| worker | 仅查看所属项目的名称、项目 ID 和成员数。没有任务清单、租约、额度或管理权限。 |

项目角色的策略 actor 须与该项目的成员 ID 一致，不能用显示名代替。已登记项目还要核对当前角色和关联账号是否可用。交接、暂停和成员移除会缩小访问范围。新 Leader 需运维更新独立策略并重新登录。尚未登记、仅在策略中配置的旧项目保留 Leader 原有的只读摘要和同步核查。Worker 必须有实际隔离登记记录。

从「任务」查看 GET /api/tasks 的当前导入结果。管理员可点击「成员与导入」回到对应 ID 的项目。标签同名时核对仓库和编号。切换入口重新读取数据，页面每 30 秒复查访问范围，写入和回读期间暂停切换。最新导入和现有来源或项目版本不一致时，重新核对后再导入。访问审计只读，展示最近 100 条记录。撤权和恢复仍通过管理员接口操作。

## 启用前

1. 先确认有获准的隔离身份源、测试用户及私网 HTTPS 入口。使用专用主机名，不与其他应用共享源。只允许 Tailscale 私网访问，禁止 Funnel 或公开预览。入口须保留原始 Host，丢弃外来身份头，限制每来源请求，关闭回调查询、请求体、Cookie 与响应头日志。
2. 在身份源注册机密客户端，精确登记 `MADK_WEB_ORIGIN` 加 `/auth/callback`，不使用通配。要求授权码模式、PKCE S256、client_secret_basic、RS256、单一 audience 与带 kid 的公开签名密钥。身份源须通过 HTTPS 提供发现文档并声明 S256，启用 MFA 和账号级限速。使用独立的组织身份恢复通道。
3. 由服务管理器向独立进程注入下列配置。不要在命令行、仓库、前端构建参数、日志、截图或 Issue 中保存实际值。不要让服务继承 GitHub 或 Worker 凭据。

| 变量 | 用途 |
| --- | --- |
| MADK_WEB_ORIGIN | 完整 HTTPS 源，私网主机名以 .ts.net 结尾，隔离测试可用 localhost。可含非默认端口，无路径或末尾斜线。 |
| MADK_WEB_ISSUER | 精确匹配发现文档与 ID Token 的 HTTPS 发行方。只信任运营方预先核实的身份源与发现端点。 |
| MADK_WEB_CLIENT_ID | 该发行方的客户端编号 |
| MADK_WEB_CLIENT_SECRET | 仅由私密配置服务提供给后台进程 |
| MADK_WEB_SUBJECTS | [JSON 对象](../../schemas/web-access/login-subjects.schema.json)，键为稳定 subject，值为唯一的内部显示名。更换发行方必须重新核对全部映射。 |

## 构建与运行

在仓库根目录使用 Python 3.11+、Node.js 22.12+ 和独立虚拟环境。前端构建环境不应持有登录服务配置。

```sh
python -m pip install '.[web-login]'
(cd web && npm ci && npm run build)
python -m madk_core.web_login --dist web/dist/login --port 9045
```

服务只监听 127.0.0.1，使用单进程 Waitress。将私网 HTTPS 入口转发到该地址，保留 Host。不要直接通过 HTTP 使用。打开私网源的 /login，点击「使用组织账号登录」。身份源完成验证后，页面按服务端返回的角色与范围展示。若失败，先核对发行方、客户端、回调地址、代理 Host、时钟、身份源可用性及映射，避免输出原始请求。错误统一显示，不能通过网络身份降级登录。

## 会话与恢复

- 登录发起和退出均使用同源 POST，内容类型 application/json，正文固定为 `{}`。退出另需当前会话的 CSRF 请求头。登录事务 5 分钟有效，仅使用一次。单实例每分钟最多发起 12 次登录。
- 仅服务端处理身份源令牌。浏览器以 Secure、HttpOnly、SameSite=Lax 的主机 Cookie 维持会话。会话检查重置 15 分钟空闲期限，最长 8 小时。退出立即撤销当前 MADK 会话，不影响组织登录和其他已登录设备。退出失败须刷新核对。
- 忘记账号或丢失 MFA 设备时，管理员经独立渠道双人核实身份，在组织身份源完成恢复并重新绑定 MFA。紧急撤销先停止试点服务，移除或更正映射并复核，再启动单一进程。所有旧会话和未完成登录均失效。不要按邮箱自动迁移身份。记录脱敏时间、操作和结果。
- 回退时关闭此服务与专用代理路由，撤销试点客户端并移除私密配置。本机配对不依赖它。

## 验收边界

运行 `python -m pytest -q tests/web_login` 和在 web 目录运行 `npm test -- webLogin.spec.ts`。前者使用临时签名密钥与隔离发行方响应，后者模拟浏览器 API。实际验收需在获批私网完成登录、刷新、退出、过期、恢复和撤销，记录代码 SHA、时间、身份源类型及脱敏结果。身份验证本身不授予项目或管理权限。

[390 像素宽登录页截图](login-390.png)来自隔离环境的本机 HTTPS 生产构建。仅展示未登录状态，未连接组织账号。

## 可选的服务端授权试点 · #236

独立身份只回答“谁已登录”。仅限隔离环境，由服务管理员在静态目录外维护[授权快照](../../schemas/web-access/policy.schema.json)，以 `--policy /private/web-policy.json` 指向它。文件不得由项目成员、客户端或业务仓库控制。按可信登记源及当前 Leader 记录生成，设置短有效期并原子替换。尚未接入自动同步，过期后须重新核对，禁止直接延长期限。

新建授权快照使用 `schema_version` 字符串 `1.0`。读取器兼容第一轮已有的无版本文件，沿用相同的角色和成员校验。显式未知版本、空值或数字版本均拒绝授权。迁移前备份原文件，核对身份映射、当前成员和有效期，添加版本后按 Schema 校验并原子替换。内容变化后须重新登录。回退到无版本读取器前，恢复与目标版本兼容且仍有效的已核准快照。仅支持 admin 和 leader 的旧服务不能使用含 worker 的文件，不要将 Worker 改成更高权限角色。

以下是已过期的结构示例。issuer 必须匹配身份提供方，principals 的键对应稳定 subject，actor 是唯一内部标识，不能按可变显示名授权。

```json
{
  "schema_version":"1.0",
  "issuer":"https://identity.invalid",
  "expires":1700000000,
  "principals":{
    "subject-a":{"actor":"ops","role":"admin","enabled":true,"projects":["alpha"]},
    "subject-b":{"actor":"lead","role":"leader","enabled":true,"projects":["alpha"]},
    "subject-c":{"actor":"dev","role":"worker","enabled":true,"projects":["alpha"]}
  },
  "projects":{"alpha":{"name":"测试项目","enabled":true,"leader":"lead","members":["lead","dev"]}}
}
```

- 登录前仅静态资源与登录流程可用。登录后本人可查看身份、退出。未配置授权文件不获得任何业务权限。
- GET /api/access 仅返回本人角色及可见项目的 ID、名称、成员数。GET /api/projects/项目ID 只允许读取对应摘要。管理员也需显式项目范围，Leader 还必须是项目内当前 Leader。不存在与不可见均返回 403。
- 每次受保护请求按原始 subject 重新读取文件并比对登录时的内容摘要。文件变化、失效、缺失或解析失败均拒绝；已授权会话在下次受保护请求时失效，须重新登录。未授权会话不能在原地获得权限。紧急撤销请停服、更新文件并重启。单进程检查不能撤回已经返回的数据。

## 隔离账号登记 API · #237

仅用于测试账号。必须另外配置 `--pilot-accounts /private/pilot`，该目录预先创建，仅服务管理员可访问，独立于前端目录、授权文件及真实登记仓库。停用此参数并重启即可关闭 API，保留日志。账号日志仅是独立试点数据，不同步 GitHub、实际调度器或 Worker，不导入真实账号和凭据。

管理员通过 GET /api/accounts 读取当前版本、账号投影和最近 20 条审计。POST 同一路径需要同源 JSON、当前会话的 X-MADK-CSRF 及严格的[变更字段](../../schemas/web-access/account-command.schema.json)，仅允许 admin；不接受客户端 actor、角色或租约结论。成功后用 GET 核对事件 ID 和版本。409 先回读，不自动覆盖或重试。503 停止写入，核对私有目录的权限和日志完整性。

- register 登记平台、平台账号 ID、账号 ID 和显示名。相同平台身份不能重复登记，退役后仍保留原始记录。
- suspend 进入 suspending，模拟引擎阻止新工作，取消未启动预留并保留执行租约。试点不会向任何项目发送命令。
- finalize 在全部项目核实无在途租约后才进入 suspended。restore 仅从 suspended 恢复。retire 还需所有项目确认无成员关系，进入不可恢复的 removed。
- 完成暂停或退役前，由受信运维人员独立核实隔离项目，原子写入目录下的 [clearance.json](../../schemas/web-access/account-clearance.schema.json)。event 必须等于当前全局最新审计 ID，account_id 必须匹配，observed_at 为最近五分钟内的 UTC 秒数，all_projects_checked 为真，open_leases 为空，退役还需 memberships 为空。没有证据时保留当前状态。该文件依赖本机目录的访问权限，不提供生产级跨项目同步或签核。
- 每次变更以单条 [事件](../../schemas/event.schema.json) 追加到 accounts.jsonl，用 expected_revision 做并发校验，payload.command 用于回放。它仅保存隔离账号事件，不保存 Web 会话或项目执行状态。只在专用小规模隔离环境使用，生产接入仍需权威 Global Registry 和各项目的执行回读。

## 账号管理页面 · #241

使用上述两项配置启动独立服务，管理员登录后进入账号管理。Leader 和 Worker 按下文的角色表显示只读入口。已授权页面每 30 秒复查一次权限，服务端在每次读写时独立校验。撤权后已经显示的数据可能短暂可见。

1. 点击「登记账号」，填写独立测试 ID、显示名、平台标识和平台账号 ID。核对目标与影响后确认，取消不会写入。
2. 搜索账号，选择「暂停」。确认后核对「暂停中」和「最近操作」中的版本、操作者及事件 ID。完成暂停与退役须按上节独立对账。暂停完成后可恢复或退役。
3. 如果发生并发冲突，先核对回读的新状态，再决定是否重新操作。网络中断或审计记录已移出最近 20 条时，请联系运维核实日志后再操作。
4. 使用完毕退出 MADK。停用隔离账号目录参数并重启服务即可隐藏入口。

[桌面 1280px](accounts-1280.png) · [手机 390px](accounts-390.png) 均来自本机 HTTPS、模拟身份源、临时目录和虚构测试账号。

## 隔离项目登记 · #238

开启 --pilot-accounts 也启用同目录的 projects.jsonl。仅全局管理员可管理这份独立的测试目录。它不修改 --policy 中的项目、登录授权或真实 GitHub 数据。可选的 GitHub App 读取入口见 [ROUND2.md](ROUND2.md)。每个目录仅供一个服务进程使用。

GET /api/registry 返回项目、全局版本和最近 20 条前后对照。POST 使用与账号相同的同源和 CSRF 校验，按[项目命令](../../schemas/web-access/project-command.schema.json)提交 create 或 configure。每个项目绑定 1 至 4 个 owner/repo，忽略仓库名大小写并拒绝重复。请求上限 1024 字节。409 后重新读取再确认，503 时停写检查日志。成功事件按[事件格式](../../schemas/event.schema.json)保存，payload.command 保存原命令。

GET /api/registry/项目ID/issues/所有者/仓库名/编号 仅解析已绑定的引用，如 org/web#7 和 org/core#7。不会访问 GitHub 或验证 Issue 是否存在。

## 成员与 Leader · #239

同一管理员接口接受[成员命令](../../schemas/web-access/member-command.schema.json)。add 将项目内唯一的 agent 关联到 active 账号，默认角色为 Worker。leader 从已加入的可用成员中指定唯一 Leader，原 Leader 同时恢复为 Worker。remove 仅可移除非 Leader。项目初建未指定 Leader，不具备执行权。暂停不会自动交接。任何试点成员关系都会阻止对应账号通过 Web 退役。

项目和成员共用全局版本。每个事件回放出变更前后快照。账号状态独立读取，新增和交接在写入前重新检查。凭据状态固定为 unknown，未连接凭据服务。隔离角色不授予登录、派单或执行权限。不要让其他进程直接写入这两份日志。

## 项目配置页面 · #242

管理员登录后从「账号」切换至「项目」。点击「创建项目」，输入稳定 ID、名称及每行一个的仓库名。核对配置后确认保存。后续用「修改配置」编辑名称和仓库，项目 ID 固定。冲突会重新读取最新版本并提示，不会重试。按项目展开「最近变更」查看事件和变更前后内容。

[配置示例](projects-1280.png) 使用本机 HTTPS、模拟身份源和虚构仓库。

## 成员页面 · #243

在「项目」中选择项目，添加成员时选择隔离账号并填写项目内唯一的成员 ID，核对后确认。点击「指定 Leader」或「交接 Leader」，核对旧、新成员身份。当前 Leader 必须先交接才能移除。展开「最近变更」检查操作者、版本、事件 ID、前后成员与负责人。账号可用和凭据已核验是独立状态，本轮仅显示「凭据未核验」。

全局管理员之外无此管理入口。权限失效后受限接口拒绝访问，页面在下一次权限复查时清除成员和审计详情。项目角色不会改变私网登录策略。

本机 HTTPS 联调使用模拟身份源、临时日志、虚构项目和三个测试账号。查看交接后刷新并展开审计的[桌面截图](members-1280.png)与[手机截图](members-390.png)。

## 隔离访问撤销与审计 · #240

开启 --pilot-accounts 后，管理员可 GET /api/access-log 查看最近 100 条[记录](../../schemas/web-access/access-log.schema.json)。同源 POST 仍需 CSRF。请求示例为 `{"action":"revoke","target":"pilot-operator"}`，target 是私有策略中的 actor。操作前独立核对标识，禁止操作本人。restore 仅撤除本地禁用，两个操作均使目标旧会话失效，恢复后必须重新登录且策略仍须有效。重复操作返回 409。用 GET 核对返回的 event 和记录 id。

私有目录下的 access.sqlite3 记录撤销、恢复、业务 API 写入和拒绝结果。使用 UTC，只记录服务端操作名、状态码和可确定的操作者，未认证请求的 actor 为空。详细变更仍以各自事件日志为准。跨文件写入不保证原子性，503 后先核对实际状态。禁用记录依赖此数据库，请勿删除、替换或复用 actor。此机制仅覆盖本机试点，不会更改组织身份、Worker 或执行租约。

## 占用与额度 · #244

在试点专用目录的 sync 子目录按[离线同步说明](../registry-sync/README.md)用合成事件完成 queue 和 recover。--policy 显式列出可见项目 ID，须与同步项目 ID 一致。不要复制真实数据库。管理员打开「占用与额度」，Leader 登录后直接进入只读页面。GET /api/usage 仅返回授权项目各自的成员、租约与本项目上报的额度。即使账号共享也不会把另一项目的观测混入本项目。此范围独立于项目登记页面。

按账号筛选后分别核对租约、来源、置信度、观测时间和同步时间。页面时间使用浏览器本地时区。观测或项目同步超过 15 分钟会标为过期。额度有重置时间时，窗口一到期即标为历史，保留当时的读数和来源。未提供重置时间时只按观测时间判断。未来时间、冲突和缺失单独显示。离线或过期仍保留已知租约。缺少记录不能推断空闲。存在待恢复批次时暂停展示，完成 recover 后刷新。只读取隔离同步结果，不查询平台或分配执行权。

页面使用 `/api/usage` 的 `generated_at` 和浏览器经过的时间复核有效期。请同时更新服务与页面，缺少服务时间时页面提示无法核对。页面打开时会在到期处更新显示，刷新请求等待期间仍会到期。管理员的设备读数按窗口分别失效，最近读取超过 240 秒不显示余量，心跳超过 60 秒显示中断，会话状态变为未知。重新显示隐藏的页面时会重新核对授权和记录。

[两个项目的共享账号](usage.png) 来自本机 HTTPS 与 registry-sync 合成样例。

## 已有 Issue 与首次派单演练 · #245

1. 管理员在隔离目录登记项目并绑定仓库。由运维将[示例](issues.example.json)按[输入格式](../../schemas/web-access/issue-input.schema.json)保存到试点目录的 issues.json。示例项目 atlas 绑定 example/atlas-api 和 example/atlas-web。仅使用脱敏的开放 Issue 清单，每个项目最多 500 项，整个文件不超过 4 MB。
2. 进入「项目」，选择目标并点击「预览清单」。核对标签、Fibonacci 点数和所有者优先级。priority 字段与 priority:P0 至 priority:P3 标签冲突时停止导入。缺少明确值时，type:bug 建议 P1，其他建议 P2。建议不参与正式排序。不同仓库同号独立，重复引用或未绑定仓库拒绝导入。
3. 点击「导入清单」并确认。已指定可用 Leader 且优先级明确的 Issue 可单独点击「核对首次派单」。确认前可取消。确认只记录一次隔离演练，未连接执行器，任何阶段均不创建派单、预留或租约。
4. 重新预览核对事件 ID。GET /api/intake/项目ID 读取当前来源及对应记录，POST 使用同源 CSRF，提交 action、digest 和 ref。导入时 ref 为 null。源清单或该项目版本变化时，旧摘要不能继续确认，须重新预览和导入。历史[事件](../../schemas/event.schema.json)保留在 imports.jsonl，含[导入快照或确认记录](../../schemas/web-access/import-payload.schema.json)。页面依赖来源文件，历史快照仅供离线复核。

本机 HTTPS 模拟身份源和示例文件的[桌面截图](import-1280.png)与[手机截图](import-390.png)。

### 分流建议

管理员预览和授权项目的任务页先显示原始标签、所有者优先级和清单点数，再列出建议。建议仅供复核。公开快照没有读取 GitHub Projects 的估算字段，清单中显示点数缺失时仍需核对原项目。

- 类型缺失时，只识别标题开头的 `fix:`、`feat:`、`docs:`、`test:` 及可选作用域，或原标签 bug、enhancement、documentation。多个信号冲突时不建议类型。领域缺失时可按标题开头的 `[Web]` 或 `fix(worker):` 等明确标记建议单一领域。只使用[管理手册](../ISSUE-MANAGEMENT.zh-CN.md)列出的六个领域。建议类型不参与原有优先级计算。
- 清单已有点数时保留原值。点数缺失且类型明确时，按标题的多环境信号建议 8 点，多领域按接口联调建议 5 点，单领域的局部文档和单模块改动分别参考 1、3 点。页面标明估算假设。仅有设备依赖、外来点数标签、分类缺失或矛盾时请人工核对。大型跟踪单先拆分。暂缓或已替代的项目不补标签和点数。
- `GET /api/intake/<project>` 和 `GET /api/tasks` 在授权的 Issue 上返回 `planning`，包含建议标签 `labels`、参考点数 `points` 与依据 `basis`。PR 无此字段。建议与导入摘要、历史记录和排序分开，不能提交为正式值，不会触发首次派单、预留或 GitHub 写入。

任务页的 `confirmed` 记录当前导入版本的演练回执，`available` 单独表示 Leader 现在是否可用。暂停后刷新任务页和项目预览，两处均保留已确认记录并提示 Leader 不可用。恢复后重新读取，无需重复确认。项目版本或来源变更后不展示旧确认。

### 在工作台管理访问

管理员打开「访问审计」，从当前策略中的其他 actor 选择目标，核对标识后确认撤销或恢复。页面回读最新状态和最近 100 条记录。撤销状态取自该目标最后一次决定，即使决定已滚出列表也有效。「未撤销」仅表示没有本地禁用，仍须通过身份源、策略、项目和账号检查。不能为未知 actor 预先写入决定。遇到冲突或结果不明确，先刷新对照目标和审计编号，再决定是否继续。

### 核对业务仓库的 GitHub App 权限

在私有试点目录（传给 --pilot-accounts 的目录）可选放置 [app-coverage.json](../../schemas/web-access/app-coverage.schema.json)。由管理员从可信来源核对每个业务仓库的实际授权后，原子替换此文件。仅记录观测时间（Unix 秒）与完整的有效权限，不放入任何密钥、令牌或身份信息。以下时间仅为格式示例，已过期。

```json
{
  "observed": 1767225600,
  "repositories": {
    "example/atlas-api": {"metadata": "read", "contents": "read", "issues": "write"}
  }
}
```

在「项目」刷新并展开「GitHub App · 业务仓库授权核对」。管理员读取项目时，服务按[业务仓库权限矩阵](../GITHUB-APP-PERMISSIONS.md)逐项比对，缺少权限或多余授权均需复核。未列出的仓库无法确认。快照满一小时即过期，时间超前、超过 64 KiB、符号链接和大小写重复仓库均视为无效。读取失败不影响项目管理。页面显示读取时的结果。

该快照仅供核对，不连接 GitHub，不授予访问权，不改变 Broker、真实安装、任务或租约。Project MADK 仓库权限须单独核实。真实安装、轮换和撤销仍需在授权环境验收。

## 账号池、设备与手工额度 · #241

在「账号」中按执行账号独立登记。平台可填 codex，平台账号 ID 使用稳定的隔离代号，不能把多个执行账号共用的 GitHub 用户 ID 当成各自的标识。账号数量按登记记录动态计算，筛选包含退役历史，状态以各行标签为准。全局管理员可搜索设备、项目、成员和角色。角色从「项目」中实际登记的成员与 Leader 读取，同一账号可以跨项目承担不同角色。此页不指派 Leader。

- 点击「设备与额度」，选择本地或云端，填写设备代号并确认。每个账号记录一个当前部署位置，多个账号可共用同一设备。已共用的设备代号必须保持一致的位置。更换绑定会替换当前登记。暂停状态仍能解绑，退役前必须解绑。
- 这是人工登记，不建立机器连接，不验证在线状态，不授权 Worker。不得填写密码、令牌或私钥。
- 手工额度同时登记 5 小时和每周两个窗口的剩余百分比。整数范围为 0 到 100，留空将对应窗口置为未知。0 表示已耗尽。时间来自服务端，刷新时标注超过 15 分钟的旧记录。手工记录不改变租约、调度或「占用与额度」中的项目同步观测。
- 每次更改先核对再确认。刷新后可在「最近操作」查看操作人、版本和记录时间。发生冲突后重新读取，不自动重试。

### 存储及并发

仅管理员可通过 GET /api/accounts 读取附加的 pool（profiles、version、最近 20 条 audit）。POST /api/accounts/pool 使用同一登录、Origin 与 CSRF 校验。命令必须同时携带账号目录版本 accounts_version 和设备额度日志版本 version。命令 [JSON Schema](../../schemas/web-access/account-pool-command.schema.json) 包括 bind、unbind 和 quota。重复绑定、状态不符、设备位置冲突或版本落后返回 409。

隔离目录新增 account-pool.jsonl，按标准事件封装写入 payload.command。日志独立于账号生命周期和项目记录，目录仍只允许单个服务实例写入。重启按版本回放，备份须涵盖整个隔离目录。没有该文件的旧目录从空台账开始，不自动推断设备或额度。
