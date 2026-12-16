# 第二轮 · 组织身份接入准备与公开项目导入

## 组织登录预检

按 [登录指南](LOGIN.md) 准备独立的 HTTPS 来源、受信任证书、客户端、主体映射和策略。回调精确登记为工作台来源加 `/auth/callback`。管理员须核对 issuer 和不可变的 sub，分别绑定测试主体。不要把 GitHub 用户名或显示名当作授权依据。密钥只由服务端运行环境提供。

在仓库根目录构建登录前端并配置指南中的环境变量后执行（PowerShell，目录变量指向独立验收环境）。

```powershell
python -m madk_core.web_login --check --require-mfa --policy "$PolicyFile" --pilot-accounts "$PilotDir"
```

预检读取发现文档和配置，提供策略时要求至少一个可解析主体。它不会监听端口，也不验证客户端密钥、实际回调或 MFA。启动时去掉 `--check`，保留 `--require-mfa`。先由组织身份服务强制 MFA，确认签名 ID Token 的 amr 数组包含 mfa。缺少该声明的提供方须先完成兼容性评估。模拟登录不证明组织 MFA 可用。分别验收三种角色、撤权和退出。

## 导入一份公开项目快照

1. 在独立目录登记项目 madk，只绑定 weiyuzzz/multi-agent-development-kit。配置成员、Leader 和对应策略。不要复用生产目录。
2. 在单写者窗口执行下列一次性命令。它匿名读取 GitHub.com 的开放条目，不使用浏览器或 gh 的授权。刷新前先结束其他清单编辑。

```powershell
python -m madk_core.web_login.github_public --pilot "$PilotDir" --project madk --repo weiyuzzz/multi-agent-development-kit
```

3. 管理员在“成员与导入”打开“预览清单”，核对来源、时间、Issue 和展开的 PR，再确认“导入清单”。在“任务”核对导入结果。Leader 仅可查看授权项目，Worker 仅看项目摘要。PR 不进入演练。
4. 手动重复命令刷新。内容或项目版本改变后须重新预览和导入；仅时间变化不改变摘要。列表分页期间上游仍可变化，验收前核对数量。失败时保留原快照，核对读取时间后再使用。

`issues.json` 保留既有数组格式兼容性。公开项目使用 github-public/1.0 对象，含仓库、读取时间（Unix 秒）、issues 和 pulls。只保存引用、标题、标签和规划字段，不保存正文。两类各最多 500 项，源文件最多 4 MB。重复编号、冲突优先级、非法字段、不同来源、限流或网络错误会中止刷新。导入回执写入独立 imports.jsonl，不回写 GitHub。

## 通过 GitHub App 读取指定仓库

管理员的登录身份与仓库读取身份相互独立。私有 GitHub App 只安装到选定仓库，权限严格限定为 Metadata、Issues 和 Pull requests 只读。禁用 Webhook，勿启用其他权限。此入口只用于本地清单，不代表业务派单权限矩阵已经满足。

### 配置隔离服务

由受信任的本地启动器向 `madk_core.web_login.__main__.main(github_reader=reader)` 注入 `madk_core.web_login.github_app.Installation` 实例。参数依次为应用数字 ID、安装数字 ID、所有者数字 ID、允许导入的项目映射、无参私钥加载函数。项目映射的键为本地项目 ID，值为二元组（小写 owner/repo、仓库数字 ID）。加载函数仅在服务端调用，从操作系统保护的存储中返回 App 私钥。示例配置结构如下。

```python
from madk_core.web_login.github_app import Installation

reader = Installation(
    app_id, installation_id, owner_id,
    {"demo": ("example/product", repository_id)},
    load_protected_key,
)
```

当前 Windows 试点启动器使用 pywin32 调用当前用户的 DPAPI。私钥密文、账号策略、启动器和导入目录均位于源码与前端部署目录之外。OAuth 登录密钥单独在本机交互输入。未注入 reader 或未开启隔离登记目录时，不提供仓库同步入口。工作台显示本地配置的候选仓库，每次实际读取时向 GitHub 核验安装及单仓库授权。它不自动枚举其他仓库。

### 导入与更新

1. 全局管理员进入「项目」中的「从 GitHub 导入」，在对应仓库点击「创建项目并读取」。同一项目已存在时，按钮为「刷新清单」。系统检查绑定关系，已存在的项目必须只绑定该仓库。
2. 在「已有 Issue 导入」点击「预览清单」，核对仓库、读取时间和条数。确认后点击「导入清单」及「确认导入」。空仓库也可保存导入记录。不自动指派成员或 Leader。
3. 进入「任务」查看已导入 Issue，展开 PR 核对链接。更新时再次点击对应仓库的「刷新清单」。仅点击「重新读取」或刷新浏览器只会读取本机数据。内容变化后重新预览和导入；内容未变则沿用已有回执。
4. 手动刷新使用管理员权限和 CSRF 校验，读取结束时再次核对登录权限与目录版本。仓库名、数字 ID、所有者或权限不符时停止。暂停或卸载 App 后无法再次读取，不回退到个人凭据或匿名读取。已导入的历史数据仍保留在本地。如需停止人员访问，同时撤销 MADK 策略权限。若登记项目后写入快照失败，可核对目录与来源后重新刷新。

`github-app/1.0` 快照和导入回执增加正整数 `installation_id`、`repository_id`，二者参与内容摘要。禁止用 App 来源覆盖另一安装、另一仓库或既有匿名来源。每次读取只为一个仓库申请临时权限，完成后请求撤销本次临时令牌。读取失败不会以空结果替换历史数据。安装实际撤销和恢复需在获准窗口单独验收。
