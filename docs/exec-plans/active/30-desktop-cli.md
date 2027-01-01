# #30 · 桌面和命令行交付范围

2026-12-31 所有者取消独立 Web。#19 汇总范围，#30 汇总回归与发布差异。保留已有历史证据。
本次只调整产品范围、代码和 Issue。禁止借此操作设备、派单、释放或发布。

- 清除浏览器产品、登录、配对启动器、专用依赖和 CI。保留桌面、CLI、授权及进度和评审快照读取。
- 替换活跃文档及示例中的旧入口。保留历史报告的精确 CI 要求，禁止旧结果误判。
- 迁移验收标准后按 Not planned 归档；#223、#225 单独保留阻塞，原派单不因范围调整而释放。
- 验证 CLI、自检、编译、pytest、隔离安装和桌面检查，结果记在 #30。合并须另获批准。

## 回读进展

- #19 下保留 #25、#30、#265、#283。#283 下保留四组、12 项和 48 条标准。#471 独立追踪。8 条按范围取消或并入现有入口，均不计完成。
- #223、#225 仍缺原释放记录。项目 4 的原视图已就地改为桌面工作台。未操作实际派单或租约。
- 首轮全量发现同名测试模块导致收集冲突。读取权限测试采用独立名称，复核该模块与 Broker 测试及完整收集。

## v1.0.0-rc.1 准备

按所有者要求从 #480 合入的 `185929c596b3f86bf5b25e831199c70bb4704441` 准备候选。
现有配置已支持按业务仓设置启动检查。初始化时由操作者显式指定命令，不推断、不执行。
旧项目可继续读取并按安装指南离线预检。新项目保持暂停。

- 核对安装指南、拒绝非法参数且不留下半成品、旧项目兼容性、Worker 的原有启动检查。
- 统一 Python、桌面应用、锁文件和发布材料。核对源码包、wheel、空环境安装和桌面构建。
- 评审和合入后由 #30 记录冻结 SHA。#265 人工演练、完整发布矩阵、安全签核及发布均留待后续。

## RC1 冻结后的证据核对

- [#30 冻结记录](https://github.com/weiyuzzz/multi-agent-development-kit/issues/30#issuecomment-8262112383)和同版完整 CI 已回读。三份发布文档引用同一记录，保持暂缓发布。
- 2027-01-01 UTC，[同一派单的释放、回读和合并](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8275041027)完成。受监督计划累计验收 2/2。[新设备登记](https://github.com/weiyuzzz/multi-agent-development-kit/issues/30#issuecomment-8275357833)与[常驻恢复](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8275522234)已核对，后续范围决定见下文。
- 本次文档提交不改变冻结版本。若要并入后续候选，按新 SHA 重跑放行检查。

## 2027-01-01 · 安全复核与范围更新

- [历史停工和释放对账](https://github.com/weiyuzzz/multi-agent-development-kit/issues/19#issuecomment-8283036581)已完成。#223、#225 按取消归档。#471 采集进程专项已关闭，主进程长尾仍由 #295 跟踪。
- #483、#482 已合入。基于主线 c887904172bc90d6e6c548f1f4e18949cc547770 按[本轮范围决定](https://github.com/weiyuzzz/multi-agent-development-kit/issues/30#issuecomment-8285142313)执行三组独立复核，记录在 [V1 安全评审](../../V1-SECURITY-REVIEW.md)。补充客户端错误路径脱敏及回归，保留实际请求和冲突处理语义。
- [Windows 10 整机重启登录](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8290666735)与整机离线期间新增真实事件均已裁减。#265 已按原版本关闭，最终候选的同版验收保留在 #30。所有者保留安全签核与发布批准。
