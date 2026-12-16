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

## GitHub App 后续验收

当前只支持匿名公开读取。组织批准后单独安装验收 App，仅选择目标仓库，仅申请元数据、Issue 和 PR 读取权限，不启用写权限、Webhook 或派单。后续需接入服务端安装授权，核对安装范围和仓库标识，测试撤销安装、超出范围、过期及限流。受限项目读取失败时必须明确停止，不回退到匿名或个人凭据。公开读取成功不能作为 App 验收证据。
