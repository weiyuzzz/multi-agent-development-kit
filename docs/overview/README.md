# React 工作台

正式界面为 `web/` 的 React 应用。旧版 `python -m madk_core.overview` 已停止生成 HTML。请停止旧的 watch 进程，妥善处理此前导出的私有文件。新版不读取这些 HTML 文件。

## 启动与授权

安装 Python 包和 YAML 依赖后，在仓库根目录用 Node.js 22.12+ 构建。将只读私有项目仓库的访问令牌通过密钥管理器注入 `GITHUB_TOKEN`。已配置 `MADK_LEADER_PAT` 的环境优先使用该变量。浏览器不需要 GitHub 或 Agent 凭证。

```sh
(cd web && npm ci && npm run build)
python -m madk_core.local_launcher --state-dir ~/.madk-state --project-repository weiyuzzz/madk-cloud-leader --open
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
- 不提供派单、合并、额度修改等写入操作。不得将私有页面、截图、配对信息或真实快照提交到仓库。
