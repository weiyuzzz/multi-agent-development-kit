# Worker 单命令领取预检

在已安装 madk-core 的环境执行。以下示例只读本地缓存。

```sh
python -m madk_core.worker_precheck --account JohnBrown-31243 --issue 52 --comment-id 7673449791 --cache-dir ./inbox-cache
```

增加 `--live` 可匿名读取指定公开 Issue 并刷新团队缓存。增加 `--json`
可获得[版本化检查表](../../schemas/worker-precheck/result.schema.json)。
完整扫描无新版本时从该范围的缓存查找。离线缓存无法证明时效，始终标明可能过期。
读取失败时返回未知。首次观察撤回时显示撤回，后续若已不在可见缓存中则显示未知。

如有授权，可同时传入 `--mapping operator.json --project LOCAL_PROJECT --revision FULL_SHA`。
[映射](../../schemas/candidate-check/mapping.schema.json)由操作者提供。
只有明确的首项候选才继续核验。预留和撤回退出 1，未知退出 2，
本地匹配待实时核验退出 3，缺映射待人工核实退出 4。所有结果均无执行权。
该命令只观察派单评论和指定提交，无法从后续接单回执推断当前授权。

## 同任务历史核验（输出 1.1）

原命令参数和退出码继续使用。检查表及 JSON 的 history_status 说明当前评论版本
与同一项目、账号、Issue、任务下的历史关系。

- single 表示当前只有一条可见派单。replacement 表示首项明确替代旧预留。
  两者仍须经过映射与资格检查。
- superseded 表示旧预留已被替代，withdrawn 表示本轮撤回，均阻止领取。
- conflict 表示存在歧义、循环或多步替换。missing 表示旧缓存没有完整历史。
  changed 表示读取时版本不一致或缓存并发变化。unknown 表示缺少可核对的通知。
  请刷新后人工核对。预留始终阻止领取。

程序在读取历史前后检查 SQLite 数据版本，核对可见评论及更新时间，并在资格
检查后复核历史关系。所有结果仅反映本地观测，execution_authorized 恒为 false。

## 共享账号预检

```sh
python -m madk_core.worker_precheck --worker-id mac --account JohnBrown-31243 --issue 52 --comment-id 7674449817 --cache-dir ./cache --live --json
python -m madk_core.worker_precheck --worker-id cloud-codex-02 --account JohnBrown-31243 --issue 53 --comment-id 7674446424 --cache-dir ./cache --json
```

指定 worker-id 时读取对应 v3 通知和同范围历史，返回带身份的 2.0 检查表。
原 v2 入口保留独立缓存。缺证据、版本变化和替代歧义需人工核实。
历史模块对正文中出现“替代”但未明确指定原预留的情形会保守报告冲突。
