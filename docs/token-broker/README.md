# Token Broker 第一期

[ADR-0010](../decisions/ADR-0010-token-broker.md) 记录信任边界、签发与分发流程、威胁和失败处理。下方 R1 是原有离线模型。服务端实现位于 `madk_core.token_broker.server`，不通过 CLI 暴露，尚未部署到生产环境。

## 本地验证

在隔离开发环境执行以下命令。签名测试临时生成 RSA 密钥，只在内存中验签。其余测试模拟 GitHub，未使用真实安装。

```sh
python -m pip install -e '.[dev,yaml]' cryptography
python -m pytest -q tests/token_broker
```

服务端单独安装 cryptography。缺少该依赖时签发失败，普通 CLI 不需要它。以下函数仅供可信服务端组合入口调用。参数来自已验证的服务端安装清单和密钥管理器。禁止将函数暴露为 Worker 接口。

```python
from madk_core.github_adapter import GitHubProjectAdapter
from madk_core.token_broker.server import ServerBroker


def connect(grant, canonical_names, app_id, rsa_key):
    broker = ServerBroker(grant, canonical_names, app_id, rsa_key)
    project = canonical_names[grant.project_repository_id]
    return broker, GitHubProjectAdapter(broker.client, project)
```

`grant` 为下述 Installation，`canonical_names` 将每个授权数字 ID 映射到唯一的 owner/repo。主机保留 broker 以便撤销。只将经过过滤的操作结果返回 Worker。服务端只允许仓库元数据、项目 .madk/ Contents、业务 Issue 与评论、父子关系读取、分支、提交和 compare，以及身份探测。拒绝 PR 接口、任意 URL 和未纳入白名单的操作。不能用手动 CLI 令牌兜底。

签发请求可能跨秒。Broker 收到响应时重新读取时钟，要求令牌剩余有效期大于 60 秒且不超过 3600 秒。缓存和请求前复查均以 GitHub 返回的绝对到期时间为准，网络延迟不会延长有效期。

上线前须完成 #23 清单，并确认显式 metadata 读的签发请求、selected、repositories、permissions 和过期时间的实际返回格式。缺失或不一致即拒绝。跨安装项目、授权变更通知、限流恢复和持久审计仍待决。

## MADK-24-R1 服务端授权离线验证

在安装本分支开发依赖的仓库根目录运行：

```sh
python -m madk_core.token_broker
python -m pytest -q tests/token_broker
```

演示使用合成安装 7、项目库 10、业务库 20 和 30。模拟时钟从 0 到 3600 秒。项目写入、业务评论的截止时间均为 3600，刷新后的业务分支读取截止时间为 7200。混用、错库和撤销均输出 denied。日志写入 stderr，顺序可能先于 stdout。Observation 仅表示策略检查通过，不表示 GitHub 操作已发生。

## 决策记录 R1（实验性）

依据[权限矩阵](../GITHUB-APP-PERMISSIONS.md)，单个合成安装仅授予 Metadata 读、Contents 写、Issues 写。Contents 写包含读。项目库与业务库不重叠，业务集合非空。签发请求和返回均核对精确范围。客户端只接受表中固定操作名和正整数仓库 ID。

| 进程内句柄 | 仓库范围 | 权限（均含 Metadata 读） | 操作 |
|---|---|---|---|
| project | 单个状态库 | Contents 写 | get_contents、put_contents |
| business | 该项目指定的业务库集合 | Contents 读、Issues 写 | get_issue、get_parent、list_sub_issues、list_comments、post_comment、get_commit、get_branch、compare |

- 信任边界位于服务端组合入口。仅可信代码可以构造 Installation、MockIssuer、Broker 并选定客户端。禁止把构造器暴露给请求反序列化、CLI、环境变量、Agent 或仓库配置。模拟安装与句柄依赖对象身份，复制句柄、外部数字、其他签发器以及字段相同的票据副本均不授予权限。模拟票据没有凭据字符串。
- 模型假设进程代码可信，无法抵御进程内任意代码执行或恶意签发器。真实部署需隔离 Worker，仅服务端持有私钥、JWT 和安装令牌。本轮无签名、网络传输、持久化或生产鉴权。没有新增存储格式。
- 签发器只登记自己生成的对象。每次调用校验安装、票据身份、作用域与有效期。两客户端分开缓存，单 Broker 串行刷新。有效期一小时，最后 60 秒内刷新，刷新失败清除缓存并拒绝，不使用旧值。时钟倒退、撤销、授权对象替换均拒绝。恢复需可信入口重新核实授权。拒绝仅记录固定文本，成功仅记录白名单操作名。禁止记录请求正文、异常原文、请求头及局部变量。
- 选择固定操作路由以约束混用和任意 URL。权限误配、身份冒用、过期缓存与异常泄露均有离线测试。跨进程撤销传播、撤销与在途请求竞态、持久审计仍待验证。

## #25 Windows 隔离服务验收

[2027-01-01 的验收记录](https://github.com/weiyuzzz/multi-agent-development-kit/issues/25#issuecomment-8291494449)覆盖独立低权限服务身份、两次按需启动和普通进程的访问边界。验证时只载入了导入密钥。测试 App 私钥轮换和签发能力独占仍待验证，不能据此批准上线。

[权限测试](../../tests/token_broker/test_windows_boundary.py)只适用于已部署的隔离验收服务。安装根目录必须是当前 Program Files 下的同名目录，包含 Private、Runtime 和 Report。运行前由管理员核对本机安装清单和受保护的目录布局。请用获准的普通 Worker 账户打开独立的非提升 PowerShell，在仓库根目录运行以下命令。只输入本地服务短名，不提供凭据。

~~~powershell
$env:MADK_TEST_BROKER_SERVICE = Read-Host '验收服务短名'
python -m pytest -q -rs tests/token_broker/test_windows_boundary.py
~~~

两项均通过才算本机权限检查完成。其他平台或未指定服务时仅验证检查清单，现场测试会跳过。每次单独申请一个权限的句柄并随即关闭，不读取文件内容，不启动、停止或修改服务。四项文件读取和一项服务查询须成功，60 项文件权限与 6 项服务控制权限须返回拒绝访问。其他错误不能计作拒绝。此结果只适用于运行测试的身份和当时的安装。

关闭 #25 前还需在隔离管理环境轮换 App 私钥。比较首次导入和服务重启后的新公钥指纹，两次均须区别于旧钥且彼此一致。每轮核对双仓分别缩权、逐枚撤销和撤销后拒绝。签发结果不明时暂停重试并核对。确认新钥有效后再撤销旧钥，验证旧钥失效、新钥仍有效，清理旧副本和临时明文，复核权限。公开记录只保留脱敏结论。

## #23 一次性环境实测清单

[#25 验收记录](https://github.com/weiyuzzz/multi-agent-development-kit/issues/25)包含一次隔离安装的双私仓只读探测。两种令牌各自只能列出目标仓，交叉读取均返回 404，撤销后回读返回 401。写入、自然到期刷新和完整权限矩阵仍需单独验证。

- [ ] 获得单独授权，使用一次性 App、安装、状态库和业务库。记录脱敏安装范围、仓库 ID、实际授权、时间及测试版本，不在生产库操作。
- [ ] 两种缩权请求均显式限定仓库和权限。核对 Metadata 基线、实际可见集合、有效期和刷新。确认错库、未选库、项目 Issues、业务 Contents 写均被拒绝。
- [ ] 对照矩阵逐项执行项目 Contents 读写，业务 Issue 读取与 PR 排除、评论分页和发布、父子 Issue 读取、提交、分支与 compare。验证无需管理、PR、Webhooks、Workflows、Actions 或 Members 权限。
- [ ] 核对用户身份与安装上下文冲突、过期、撤销及失去可见性，区分关系不存在与无权访问，无法判断时拒绝。
- [ ] 单独评审 GraphQL 子 Issue 添加、移除、改父项；同所有者、跨所有者及条件允许的跨组织分别记录，未证实的操作列为不支持，不扩展本轮白名单。
- [ ] 发布脱敏报告，记录操作、预期和实测状态码及异常类别。发现差异时更新权限矩阵、适配器指南、合规清单与 ADR，关联后续 Issue。
