# 工具库公开进度快照 · MADK-26-R4

本模块只列出 weiyuzzz/multi-agent-development-kit 的开放 Issue 和开放 PR。
它不读取业务仓库，不生成 Ownership Event，也不能用来判断授权、执行位或租约状态。
进度同步不使用 GitHub 登录身份、令牌或现有适配器的认证配置。

## Windows 运行

在仓库根目录使用 Python 3.11+，无需新增依赖。选择当前用户专用的本地缓存目录，
与源码、同步宿主及 RegistrySync 数据目录分开。

~~~powershell
$env:PYTHONPATH = (Resolve-Path src).Path
$cache = Join-Path $env:LOCALAPPDATA 'MADK-public-progress'
# 仅读缓存。首次没有快照时返回 unknown。
python -m madk_core.public_progress --cache-dir $cache
# 显式执行一次匿名同步。
python -m madk_core.public_progress --cache-dir $cache --live
# 再次本地读取，消费 JSON 时也要检查 status。
$view = python -m madk_core.public_progress --cache-dir $cache | ConvertFrom-Json
$view | Select-Object repository, observed_at, status, complete, stale, issue_count, pr_count
~~~

退出码 0 表示 fresh，1 表示旧数据或未知，2 表示命令行参数错误。
只有完整参数 --live 才触发同步。没有后台进程、端口、定时轮询或自动重试。

## 数据来源与完整性

- 只向 api.github.com 发送固定的 HTTPS GET，路径为
  `/repos/weiyuzzz/multi-agent-development-kit/issues` 和
  `/repos/weiyuzzz/multi-agent-development-kit/pulls`。
  仅请求 open，按创建时间升序，每页 100 条。读取 Link 中的下一页提示，自行构造同一端点的连续页码，不请求响应给出的 URL。无 Link 的满页额外确认后续页。非 200、跳转、截断、单页超过 16 MiB 或无效结构都不能发布。
- issues 混合列表中带 pull_request 的条目只用于交叉核对。PR 的 head_sha
  来自 pulls 的 head.sha。按编号去重，输出按编号升序。重复项字段冲突、两个端点的
  PR 编号、标题或更新时间不一致时，整次同步失败。跨页 REST 查询没有原子快照保证，
  在同步期间新增或关闭条目仍可能引起差异。遇到 inconsistent_pages 可在数据稳定后手动重新检查。
- HTTP 429 或携带限流信号的 403 返回 rate_limited。DNS、超时、TLS、其他网络问题、
  HTTP 失败、分页及数据问题分别用固定的 error_code 表示，不输出原始异常。
  不跟随重定向，不切换网络路径，不尝试认证或规避限流。
- 每次只缓存编号、标题、更新时间和 PR 的完整 HEAD SHA。所有条目均为 open，
  仓库和状态由固定契约给出。原始响应、正文、评论、提交内容、作者和个人资料不落盘。

## 缓存、失败与重启

progress.db 使用 SQLite 应用 ID 0x4D505231 和版本 1。snapshot 单行保存最后尝试时间、
成功观测时间和固定错误码。items 按编号作主键，head_sha 为空表示 Issue。
writer.db 只用于进程间互斥。两个数据库都可重建；需要重建时，停止使用旧目录，
选择空白新目录再显式执行一次同步。不要单独替换运行中的锁文件。

写入者在首个请求前记录 unconfirmed，只有两组分页和交叉核对都通过后才在一个事务中
整体替换 items 并更新观测时间。中途读取或进程异常退出会看到未确认状态，失败不会
留下半份新数据。竞争写入返回 busy，不覆盖进行中的尝试。下次手动同步可以恢复。

| 状态 | complete / stale | 展示约定 |
| --- | --- | --- |
| fresh | true / false | 完整成功，距观测不足 5 分钟 |
| stale | true / true | 完整缓存达到 5 分钟或本机时钟回退，展示历史时间 |
| stale | false / true | 尝试失败、尚未确认或写入竞争，仍展示上一份完整数据 |
| unknown | false / true | 没有可用完整快照；两类计数及数组均为 null |

5 分钟是本轮显示策略，每次读取时重算。observed_at 是最近完整采集完成的 UTC 时间，
last_attempt_at 是本机开始最近一次同步的时间，updated_at 是 GitHub 返回的条目更新时间。
正常的空集合为 0 和 []，不能用它代替 unknown。

## 后续 Web 对接

[响应 Schema](../../schemas/public-progress/snapshot.schema.json) · [合成的限流回退样例](example.json)

从本地进程读取 JSON，先验证 Schema，按 status 决定是否展示历史数据。标题作为不可信
纯文本渲染。不要用仓库开放状态推断谁在工作，也不要在页面加载时自动同步。

~~~js
function progressSummary(view) {
    if (view.status === "unknown") return "尚无可用快照"
    const label = view.stale ? "历史快照" : "最近快照"
    return [label, view.observed_at, view.issue_count + " 个 Issue",
            view.pr_count + " 个 PR", view.error_code].filter(Boolean).join(" · ")
}
~~~

## 验证记录

Windows 10 19045，Python 3.11.9。初次请求的混合列表不含 #79，后一秒的 PR 列表已含
#79，因而返回 unknown / inconsistent_pages，没有发布部分数据。加入该回归用例后，
按创建时间升序完成一次手动同步。以下为提交本轮 PR 前的观测，不代表当前数量。

- 2026-12-13T06:00:01.209088Z，开放 Issue 17 个，编号 19、22、23、24、25、26、
  27、28、29、30、48、51、52、53、54、56、61。
- 开放 PR 2 个。#79 的 HEAD 为 `c68e19185d16f4cb683e061227e39d4402bac37c`，
  #80 为 `2021adac2bab9589397c492c8c1a94ecaed37953`。
- 06:00:02–06:00:04 UTC，使用同一固定仓库的匿名 GET 按更新时间降序独立对照。
  两个端点各一页，分类后数量、编号、标题、状态、更新时间及 PR HEAD 均无差异。
  快照通过响应 Schema 校验。实机数据量未触发第二页。
- 运行 `python -m pytest -q tests/public_progress` 离线验证分页、限流、中断、
  断网、重复、并发写入和 SQLite 事务中硬退出后的重启。测试不访问 GitHub。
