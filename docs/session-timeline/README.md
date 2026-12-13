# MADK-53-R6 · cloud-codex-02 · cc02-53-b824fa

从仓库根目录使用基线演示生成离线副本。每步均启动新的 Python 进程。

```sh
export PYTHONPATH=src
d=$(mktemp -d)
for step in start retry verify resume; do
  python -m madk_core.session_control.recovery_demo "$d/demo.db" "$step" >> "$d/copy.jsonl"
done
python -m madk_core.session_timeline "$d/copy.jsonl"
python -m madk_core.session_timeline "$d/copy.jsonl" --project demo --task assignment --session session --json
```

只读显式指定的本地普通文件。使用可信导出的 UTF-8 JSONL，每行一个
LocalSession.snapshot 或 HostSession.snapshot 的 v1 对象，lease 为 held。
保留 command（四元 target、command_id、channel、action）、issued_at（带时区）、
worker、leader、attempts、session_state 和 decision。导出前删除 message
或一致替换为脱敏值。Host 导出时可在顶层附加 binding.task_id 和
online_status。--task 精确匹配 task_id，缺省使用 target.assignment_id。
其他筛选分别匹配 project_id、session_id。不要指向在线数据库或工作目录。
非法结构退出 2，不回显参数、路径和原文。

按项目、Agent、分派、会话和指令 ID 分组。展示标签为 SHA-256 前 16 位，
只用于关联，低熵标识仍可能被猜测。发出时间转 UTC 排序，回执按副本行序，
没有推测回执时间。重复观察折叠，冲突保留首次身份并告警。
历史异常保留，即使后续已收到确认。基线没有连续事件序号，无法识别整条
指令被删或证明实时在线、任务完成和进程停止。空结果同样待复核。
JSON 输出契约见 schemas/session-timeline/timeline-v1.json。

实测四行归为两条指令。直达暂停先失联、同步失败，重试同步后核实 Worker
确认，随后 Leader 恢复指令已知且收到确认。重复导入仍为两条。

## MADK-53-R6-F1 · cloud-codex-02 · cc02-53-b824fa

输入 JSONL、中文摘要、JSON 和错误提示均按 UTF-8 读写。重定向到文件或管道时
同样使用 UTF-8。Python 调用方请在 subprocess.run 中指定 encoding="utf-8"，
或对捕获的字节执行 decode("utf-8")。先核对退出码再解析 JSON。
编码设置仅作用于 CLI 进程，不需要修改系统代码页。
