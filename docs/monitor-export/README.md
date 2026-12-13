# MADK-27-R4 单项目快照导出

使用 Python 3.11+，在安装了本分支开发依赖的仓库根目录执行。选择已存在的输出目录和未使用的文件名，勿将输出加入 Git。

```sh
python -m madk_core.monitor_export --project alpha --output ../alpha-workers.json
```

仅支持 alpha 或 beta。命令自行启动基线 #79 的 serve，选择对应合成项目的测试 Leader，使用一次真实的 IPv4 回环 GET 读取 /v1/projects/{project_id}/workers。无外部地址、凭据、缓存或同步参数。句柄仅在进程内用于请求头，HTTP 客户端和服务在发布文件前关闭。失败不自动重试。无需启动 R3 服务。

输出为一个 UTF-8 [monitoring v1 响应](../../schemas/monitoring/response.schema.json)，不超过 1 MiB。保留服务器原始响应字节。为防止混入其他项目或额外字段，校验只允许 #79 的固定合成单行记录和有效 UTC 时间。基线样例变化后需复验；不支持任意生产快照。导入页展示历史观测，不能据此推断当前执行权。

先在目标文件同一目录写临时文件并同步，再通过硬链接发布新文件名。目标已存在（包括符号链接）或发布时被其他写入者抢先创建均拒绝覆盖。要求本地文件系统支持硬链接。正常错误会清理临时文件，进程被强制终止或断电时可能遗留临时文件。检查目录后再决定是否另选文件名。

## 现有 Web 导入实证

在已有 Web 工作台选择“导入快照”，填写预期项目 ID alpha，选择导出的文件，确认仅显示 alpha-worker。更换 beta 文件时同时修改预期 ID。无需修改 Web 或上传文件。

自动复现（项目根目录，需 Node 和 Chromium，默认 /usr/bin/chromium，可按现有 Web 测试约定设置 CHROMIUM_PATH）：

```sh
python -m pytest -q tests/monitor_export
cd web
npm ci
npm run build
npm test
cd ..
node tests/monitor_export/check_import.mjs
```

独立检查脚本使用已构建的 Web 页面和临时回环预览，逐个调用导出命令生成两个文件。Chromium 验证项目、记录数、执行者、无错误提示及导入期间零页面请求。完成后关闭浏览器、预览并清理专用临时目录。Python 专项覆盖授权失效、跨项目混入、重复字段和记录、体积边界、读取中断、写入失败、竞争创建及端口释放。
