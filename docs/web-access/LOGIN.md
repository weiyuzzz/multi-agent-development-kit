# 私网 Web 登录与退出 · #235

这是独立的身份试点，仅显示本人登录状态。它与[本机配对工作台](../overview/README.md)使用不同进程和入口。现有启动命令不变。此次不提供项目数据、管理员功能、自动派单或浏览器端令牌管理。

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
python -m madk_core.web_login --dist web/dist --port 9045
```

服务只监听 127.0.0.1，使用单进程 Waitress。将私网 HTTPS 入口转发到该地址，保留 Host。不要直接通过 HTTP 使用。打开私网源的 /login，点击「使用组织账号登录」。身份源完成验证后页面仅显示服务端映射的名称。若失败，先核对发行方、客户端、回调地址、代理 Host、时钟、身份源可用性及映射，避免输出原始请求。错误统一显示，不能通过网络身份降级登录。

## 会话与恢复

- 登录发起和退出均使用同源 POST，内容类型 application/json，正文固定为 `{}`。退出另需当前会话的 CSRF 请求头。登录事务 5 分钟有效，仅使用一次。单实例每分钟最多发起 12 次登录。
- 仅服务端处理身份源令牌。浏览器以 Secure、HttpOnly、SameSite=Lax 的主机 Cookie 维持会话。会话检查重置 15 分钟空闲期限，最长 8 小时。退出立即撤销当前 MADK 会话，不影响组织登录和其他已登录设备。退出失败须刷新核对。
- 忘记账号或丢失 MFA 设备时，管理员经独立渠道双人核实身份，在组织身份源完成恢复并重新绑定 MFA。紧急撤销先停止试点服务，移除或更正映射并复核，再启动单一进程。所有旧会话和未完成登录均失效。不要按邮箱自动迁移身份。记录脱敏时间、操作和结果。
- 回退时关闭此服务与专用代理路由，撤销试点客户端并移除私密配置。本机配对不依赖它。

## 验收边界

运行 `python -m pytest -q tests/web_login` 和在 web 目录运行 `npm test -- webLogin.spec.ts`。前者使用临时签名密钥与隔离发行方响应，后者模拟浏览器 API。实际验收需在获批私网完成登录、刷新、退出、过期、恢复和撤销，记录代码 SHA、时间、身份源类型及脱敏结果。未接入 #236 的角色和项目授权，不能据此开放管理接口。
