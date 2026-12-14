# 状态总览 · 本地只读快照

## 从私有 GitHub 项目生成（#176）

在已安装工具包及 YAML 支持的 Python 3.11+ 环境运行。需要目标私有项目的
Metadata 和 Contents 读取权限。在受信任终端通过环境注入 `GITHUB_TOKEN`，
不要在命令行粘贴值、开启 shell 跟踪或把输出写进仓库。已用 GitHub CLI 登录时
可在下方子 shell 内运行 `export GITHUB_TOKEN="$(gh auth token)"`。
把 `OWNER/PROJECT` 换成存放 `.madk/` 的项目管理仓库，不能填业务仓库。

```sh
(
  set -eu
  umask 077
  snapshot_dir=$(mktemp -d)
  python -m madk_core.overview --project-repository OWNER/PROJECT > "$snapshot_dir/index.html"
  printf '%s\n' "$snapshot_dir/index.html"
)
```

仅在命令成功后本地打开打印出的 HTML 文件。真实快照含私有 Issue 引用、派单、
Agent 和关联 Session ID，按私有数据保管。不要启动下方演示服务器、上传文件或公开预览。
浏览器不会访问 GitHub。默认导出不启用写操作或自动刷新。持续查看可使用下方实时模式。

[正式管理仓库快照核验（#216）](real-snapshot-216.md) 记录了逐项回读方法和脱敏结果。

### 读数与边界

- 生成器只允许向 GitHub API 发出 GET，不跟随重定向。确认仓库私有后解析一次 HEAD。
  项目配置、注册表、派单目录和文件、事件清单及分区均取同一提交。页面标明短 SHA、
  查询时间和事件条数。它不查询业务 Issue、PR 或 CI。
- 读取每份派单并比对创建事件、项目、业务库白名单、Worker、分支和点数。注册表用于
  读取 Agent ID 和成员状态。当前 Leader 和 pending 账号不计入 Worker。页面不嵌入
  原始注册表、账号标识、凭证摘要、派单目标或事件全文。
- Active 表示派单记录。多条未结记录并列显示“多条待核对”，不能据此推断实际并发。
  只使用交接或交付事件明确关联的 Session。注册不代表在线。没有心跳、额度或明确
  释放证据就显示未知。已交接不等于已合并。交付与对应 Leader 释放事件匹配才显示
  评审中、已释放。快照不能授权执行。
- 本期针对手动 GitHub 适配器的事件格式。派单目录须存在、只包含派单 JSON 且少于
  1000 个条目。访问失败、派单与历史不一致、未支持的派单状态转换等会终止生成，
  不回退为模拟页面。核对权限及同一提交下的数据后重试。输出文件即使为空也不要发布。

## 合成演示（#28）

本地只读演示使用 monitoring v1 和现有的进程内 ReadAPI。所有示例均为合成数据。页面是独立的 HTML 快照，未挂载到 Vite 工作台。没有写接口、真实登录、GitHub 同步、自动刷新或生产部署。

## 启动

在已激活 Python 3.11+ 虚拟环境的仓库根目录执行以下命令。生成目录仅放演示文件。

```sh
python -m pip install -e '.[dev,yaml]'
demo_dir=$(mktemp -d)
python -m madk_core.overview > "$demo_dir/index.html"
python -m madk_core.overview --leader > "$demo_dir/leader.html"
python -m http.server 8765 --bind 127.0.0.1 --directory "$demo_dir"
```

打开 [管理员演示](http://127.0.0.1:8765/) 或 [项目负责人演示](http://127.0.0.1:8765/leader.html)。按 Ctrl+C 关闭。两个文件用于同一位本地测试者模拟不同授权，回环地址没有登录保护。不要转发端口或使用真实数据。允许打开本地文件的浏览器也可以直接查看 HTML。

## 复核路径

1. 管理员选择 atlas。预期 6 个派单，其中执行中 2、受阻 1、预留 1，在线 Worker 4/6。受阻、待交接、未知会话或 Worker 心跳过期任一出现即显示“需关注”。这些计数可能重叠。没有记录时显示“暂无数据”。“已采集”仅表示有记录且未触发上述提醒。
2. 选择“受阻派单”，队列只剩 demo/atlas#88。用 Tab 聚焦行，按 Enter 展开 run-2，确认心跳已过期。状态菜单可切到“已预留”。展开 codex-01 可见派单、心跳和示例额度。心跳满五分钟时在线情况按未知处理，不能据此释放租约。查询时间不代表同步时间。
3. 切换到空项目 orbit，再回到 atlas。筛选和展开状态重置。负责人页面只含 atlas，源文件中也没有 orbit。
4. [桌面 1360](1360.png) · [手机 390](390.png) · [窄屏 320](320.png)。截图取自 Debian Chromium 156 的模拟视口。

## 授权与边界

可信调用方将独立的快照、授权会话和候选项目交给 `render(api, session, projects)`。ReadAPI 在每次 GET 时校验项目权限。拒绝、冲突或计数不一致时整页生成失败。调用方应保证同一轮查询使用不可变数据。页面不会携带会话句柄。已导出的内容无法通过注销远程收回。角色开关只选择测试夹具，不能用于生产认证。

页面的查询时刻固定，所有在线状态均指查询当时。没有新数据时须重新生成。未提供的额度来源、观测时间和同步时间均明确标为未知。业务 Issue 和 PR 状态以 GitHub 为准。

## 测试

```sh
python -m pip install playwright
python -m pytest -q tests/overview tests/test_overview_github.py
python -m pytest -q -m 'not live'
```

浏览器测试需要 PATH 上的 chromium 和 Python Playwright。缺少任一时跳过该项。测试只在随机回环端口提供合成页面，检查键盘、窄屏、筛选、切换、空状态及交互期间无网络请求。其余测试覆盖角色隔离、撤销、查询中途过期、冲突拒绝和字段投影。

## 在真实快照中查看本机 Worker Host 心跳（#225）

指定已有的可信 Host 状态目录。先在受信任终端按上文注入 GitHub 凭证，
将 `HOST_DIR` 设为实际 Worker Host 的 `--state-dir`，替换管理仓库名后运行。

```sh
umask 077
snapshot_dir=$(mktemp -d)
printf '%s\n' "$snapshot_dir/index.html"
python -m madk_core.overview --project-repository OWNER/PROJECT \
  --host-state-dir "${HOST_DIR:?请指定本机 Host 状态目录}" \
  --refresh-seconds 30 --watch 30 --output "$snapshot_dir/index.html"
```

首次生成完成后在浏览器中打开打印的本地文件。每轮完成后等待 30 秒再取数，
实际间隔还包含 GitHub 读取时间。浏览器每 30 秒重载文件，可能多次读到同一版。
按 Ctrl+C 结束 watch。若读取失败，进程报错退出，上次成功的文件仍可打开。
请核对查询时间，静态文件中的在线数只对该次查询有效。

- 每轮先读取固定提交的 GitHub 数据，再以只读模式打开现有 SQLite 库。
  只按项目和已登记 Worker 的 ID 读取本机 Host v2 状态。不会启动 Host、
  领取任务或向 GitHub 写入心跳。目录不存在时不创建数据库。
- 在线人数只计 Host 报告在线且查询时心跳仍在有效期内的成员。超时显示心跳已过期，
  显式停止显示离线。未观测、来自未来或其他项目的心跳不能证明在线。
  缺少本机来源时，零人确认在线不代表所有人离线。Host 在线也不代表正在执行派单。
- 远端 Worker 需要各自的可信观测来源。请勿用页面刷新时间、注册事件或
  其他设备的心跳代填。该模式不更改会话、额度和租约判断。

## 实时刷新与写操作（第一期）

页面侧支持定时刷新、额度暂停提示与写操作入口；写接口本身是本地回环服务，页面不内嵌凭证。

```sh
# 定时重新生成快照到文件（原子替换），页面每 30 秒自动刷新
python -m madk_core.overview --project-repository OWNER/REPO \
  --refresh-seconds 30 --watch 30 --output "$demo_dir/index.html"

# 启用写操作入口（暂停/恢复派单、登记额度），仅允许 http 回环地址
python -m madk_core.overview --refresh-seconds 30 \
  --write-base-url http://127.0.0.1:8766 > "$demo_dir/index.html"
```

- `--refresh-seconds`：页面定时重载间隔，0 关闭，范围 5–3600。
- `--watch SECONDS --output FILE`：进程定时重新生成快照并原子替换文件。
- `--write-base-url`：本地回环写接口源站；非回环、带凭证或路径的地址会被拒绝。写操作提交前有确认框，POST JSON 到 `/pause`、`/resume`、`/quota`。
- 剩余额度 ≤15% 时 Worker 行显示「建议暂停派单」；额度未知提示人工核实。提示仅展示，不自动暂停。
