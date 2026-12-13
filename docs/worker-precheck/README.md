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
