# React 工作台

正式界面为 `web/` 的 React 应用。旧版 `python -m madk_core.overview` 已停止生成 HTML。请停止旧的 watch 进程，妥善处理此前导出的私有文件。新版不读取这些 HTML 文件。

## 启动与授权

安装 Python 包和 YAML 依赖后，在仓库根目录用 Node.js 22.12+ 构建。将只读私有项目仓库的访问令牌通过密钥管理器注入 `GITHUB_TOKEN`。已配置 `MADK_LEADER_PAT` 的环境优先使用该变量。浏览器不需要 GitHub 或 Agent 凭证。

```sh
(cd web && npm ci && npm run build)
python -m madk_core.local_launcher --state-dir ~/.madk-state --project-repository weiyuzzz/madk-cloud-leader --business-repository weiyuzzz/multi-agent-development-kit --open
```

1. 核对私人终端中显示的项目仓库，输入 `pair`。
2. 在本机工作台点击「申请工作台配对」。
3. 在同一终端输入 `confirm-workbench`，核对并输入页面上的八位码。申请窗口为 60 秒。
4. 点击「读取项目」。授权有效期为 15 分钟。终端输入 `revoke` 可撤销，输入 `quit` 停止服务。浏览器「断开连接」立即清空当前视图。

每台服务只允许一个配对。重新发起配对会撤销上一次授权。`confirm` 仅授权进度缓存，`confirm-reviews` 仅授权待审报告。旧的 `--live` 参数仍然用于独立的进度同步流程。未指定项目时可使用离线导入。

## 数据边界

- 工作台每 30 秒请求一次同源 `GET /v1/workbench`。服务仅绑定本机回环地址。仓库由启动参数指定，浏览器无法切换数据源。
- 服务读取私有项目的 GitHub HEAD，按完整提交 SHA 读取注册表、事件和派单，复用 monitoring v1 的字段白名单。相同版本复用已校验数据，GitHub 检查间隔至少 25 秒。首次读取及版本变化时需要逐条核对派单。
- 响应包含 project_id、revision、as_of、checked_at、event_count、workers、assignments、sessions。as_of 表示项目数据生成时间，checked_at 表示最近一次 GitHub 核对时间。如事件时间齐全，activity 提供截至最近核对时刻的 60 个 UTC 分钟计数，含当前未结束的一分钟。浏览器不接收事件正文。断网时显示历史提示，授权失效时清空。
- 如有本机 Worker Host，可追加 `--host-state-dir /path/to/host`，指向含 worker-host.sqlite3 的独立可信目录。每次读取按项目和成员重新采样，只读打开，未观测到的状态保持未知。页面展示采样时的状态，刷新间隔可能大于心跳期限。Host 在线不能证明任务运行或租约释放。
- 默认只读。不得将私有页面、截图、配对信息、审计记录或真实快照提交到仓库。

## 核对任务、成员与会话

点击列表行可快速展开，点击「详情」可在右侧抽屉查看记录。也可以从「租约核查」或「Issue 与 PR」中的关联派单进入。抽屉内可以逐层返回，按 Esc 关闭后保留原列表的搜索和筛选条件。

任务与会话必须同时匹配会话编号和成员编号。成员页列出该成员登记的会话与派单，两份列表之间不推断绑定关系。详情随工作台刷新，刷新失败时标明历史数据，记录消失时停止展示旧详情，授权失效时清空。默认仅供核对。只有明确启用下述本机 Codex 控制时，详情页才提供会话操作申请。

## 可选的终端确认管理

仅在私人终端启动时追加 `--manage`，并通过密钥管理器向启动器提供 `MADK_AGENT_CREDENTIAL`。服务会核对当前项目的 Leader 身份、默认分支和版本。浏览器配对后只能提交申请，不能自行批准或写入。

- 「项目管理」可申请暂停或恢复新派单。批准后会直接向**项目管理仓库的 main 分支**提交 `.madk/project.json` 变更，需要对应的仓库写入权限。已有任务和租约保持原状。工作台不会合并业务 PR。
- 同时指定 `--global-registry /path/to/private-registry` 才能在「成员额度」手工登记。请选择已启用的成员，输入 0 到 100 的整数和浏览器本地时区的未来重置时间。记录写入本机全局目录，共用该账号的成员共享读数。重置时间一到，尚未写入的申请就会失效。
- 「租约核查」只列出需核对的记录。请根据交付、停工和释放事件判断状态，页面不会自动释放租约。

一次只能等待一笔申请。提交后 120 秒内在启动器终端输入 `apply`，核对目标仓库、版本、操作及参数，确认时输入完整的 `request_id`，其他输入取消。回到工作台刷新查看回执。显示「结果未核实」时，先核查目标仓库或本机记录及状态目录下的 `workbench-audit.jsonl`，不要直接重试。

## 可选的本机 Codex 轮次控制

适用于一个已授权的本机 Codex App Server 正在执行的轮次。需要原客户端保持线程加载，且操作者能够核对项目、派单、会话与实际 Codex 线程的对应关系。工作台不会自动接管桌面应用里的任意对话、启动新线程、连接远程 Worker 或修改租约。

1. 在仓库根目录安装 `python -m pip install -e ".[yaml,control]"`，按上文构建工作台。
2. 使用已有的、由操作者控制的本机 App Server。测试使用 Codex CLI 0.177.4，服务监听 `ws://127.0.0.1:PORT`，开启 `--ws-auth capability-token --ws-token-file <私有绝对路径>`。只连接可信端口。通过密钥管理器向启动器注入同一令牌 `MADK_CODEX_WS_TOKEN`，不要放在命令行或仓库中。
3. 从项目记录核对 PROJECT、AGENT、ASSIGNMENT、SESSION，从执行客户端的 `thread/start` 与 `turn/start` 响应或 `thread/read` 取得 THREAD 和当前 TURN。**对应关系由终端操作者指定**。GitHub 登记本身不能证明某个本机线程属于该派单。无法核对时不要绑定。
4. 在原启动命令追加以下参数（大写项替换为实际值），按上文完成配对。一次只绑定一个轮次。

```text
--manage --codex-control PORT PROJECT AGENT ASSIGNMENT SESSION THREAD TURN
```

在「任务看板」或「Codex 会话」打开相应详情，核对「本机 Codex」标识和轮次。项目会话记录与本机观测分别展示。仅对已启用的非 Leader 成员、已登记会话、唯一活跃且尚未交付或释放的派单开放。服务仅接受指定轮次正在执行或由本次启动器中断后仍处于空闲的线程。轮次漂移、身份或版本不符、控制端不可用时停止操作。

每次申请仍需在私人终端输入 `apply` 并核对完整请求，再输入请求编号。等待回执期间不要同时在其他客户端操作同一线程。点击「刷新状态」或等待自动刷新。

| 操作 | 回执依据与限制 |
| --- | --- |
| 追加指令 | 最多 500 个单行可打印字符。`turn/steer` 必须返回相同轮次编号。接收不表示任务完成。 |
| 暂停任务 | 发送 `turn/interrupt`，再读到原轮次为 `interrupted` 且线程空闲。已发生的写入不会撤销，外部进程是否停止需另行核对。 |
| 继续任务 | 仅允许本次启动器确认中断的轮次。在同一线程用 `turn/start` 开启新轮次，提示先检查已完成操作，再回读新编号与运行状态。可能消耗额度。 |

回执不确定时不会自动重试。请核对原客户端和审计记录。启动器重启会丢失继续权限，需在原客户端由用户处理。每次成功调用都会更换提交票据。工作台的[轮次审计条目](../../schemas/monitoring/turn-audit.schema.json)记录目标、请求编号、操作与回执，不记录票据、令牌或指令正文。指令会显示在确认终端，并可能保留在 Codex 自身会话中。请勿输入凭证。

协议参考 [Codex App Server](https://developers.openai.com/codex/app-server)。

## 业务仓库与项目事件

`--business-repository` 是启动者授权查询的单个业务仓库，必须与该项目配置中登记的全名一致。省略时只读项目仓库。令牌还需要读取业务仓库的 Issues、Pull requests、Checks 和 Commit statuses。请仅在私人终端确认上述仓库的查看权限。每次重新核对项目时同时刷新业务数据，即使管理仓库的提交没有变化。

「Issue 与 PR」按更新时间展示最近 100 条开放记录中的 Issue（过滤 PR）和最多 10 个开放 PR。CI 使用该 PR 的 HEAD 聚合 Checks 和提交状态。未能取得完整证据时显示未知。未出现在清单中的 Issue 可能较旧或已关闭，不能据此解除任务。任务按完整仓库名与 Issue 编号匹配，注册会话仅在派单明确绑定后才显示关联。项目事件只提供最近 30 条中可识别的类型与时间，不提供正文。

## 跨设备心跳

可选功能。需要已有的受信任私有同步目录。不要使用 Git 仓库、公开目录或 web/dist。只有受信任的设备可写入这个目录。报告没有数字签名，不能作为身份验证、派单或释放租约的依据。同步传输和目录权限由部署者管理。每个项目与 Worker 只运行一个发布进程。

在 Worker 上使用实际项目 ID、Agent ID 和包含 worker-host.sqlite3 的本机目录运行以下命令。去掉 `--watch` 可只发布一次。

```sh
python -m madk_core.overview.heartbeat --project multi-agent-development-kit --agent mac --host-state-dir /path/to/host --heartbeat-dir /path/to/private-sync --watch
```

发布器每 3 秒原子替换对应的[心跳报告](../../schemas/monitoring/heartbeat-report.schema.json)，不修改数据库，不生成新的 Host 心跳。报告只包含版本、项目、Worker、观测与心跳时间、过期阈值和在线状态。

在工作台启动命令追加 `--heartbeat-dir /path/to/private-sync`，填入本机对应的同步路径。工作台只读注册表中的成员，优先本机观测。未来时间、跨项目、过期或无效记录不会计为在线。同步报告最长有效期 300 秒，实际采用更短的 Host 阈值。页面按秒检查过期，获取新观测仍按 30 秒的工作台周期。若同步慢于 Host 阈值，页面会出现未知状态。
