# 状态总览 · #28 第一期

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

可信调用方将独立的快照、授权会话和候选项目交给 `render(api, session, projects)`。ReadAPI 在每次 GET 时校验项目权限。拒绝、冲突或计数不一致时整页生成失败。调用方应保证同一轮查询使用不可变数据。页面不会携带会话句柄。已导出的内容无法通过注销远程收回，仅用于合成演示。角色开关只选择测试夹具，不能用于生产认证。

页面的查询时刻固定，所有在线状态均指查询当时。没有新数据时须重新生成。未提供的额度来源、观测时间和同步时间均明确标为未知。业务 Issue 和 PR 状态以 GitHub 为准。

## 测试

```sh
python -m pip install playwright
python -m pytest -q tests/overview
python -m pytest -q -m 'not live'
```

浏览器测试需要 PATH 上的 chromium 和 Python Playwright。缺少任一时跳过该项。测试只在随机回环端口提供合成页面，检查键盘、窄屏、筛选、切换、空状态及交互期间无网络请求。其余测试覆盖角色隔离、撤销、查询中途过期、冲突拒绝和字段投影。
