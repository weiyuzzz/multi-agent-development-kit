# MADK-53-R9 · cloud-codex-02 · cc02-53-b824fa

安装本项目后运行 `python -m madk_core.counter_console demo --fail-first-sync`。
在源码根目录也可先设置 PYTHONPATH 为 src。逐行输入下列内容，在第二行后等一秒。

```text
A direct pause 1
B leader progress 1
A direct retry 1
A direct pause 1
A direct progress 2
B leader progress 2
A leader resume 3
A direct stop 4
B leader stop 3
exit
```

每行使用单个空格分隔。A/B 是独立临时目录中的固定计数器。每个会话独立编号
1 至 9999。相同编号和指令显示历史结果，改变动作或渠道须用新编号。
retry 使用原直达编号，仅补本地模拟 Leader 通知。去掉 --fail-first-sync
即不模拟首次直达通知失败。Leader 渠道 known 表示已知。
实测暂停 A 保持 1，B 从 0 增至 19，补同步 failed → synced，两者均 exited。
计数随调度改变。

请求不代表执行成功。unknown 时停止下发新动作，历史回执不代表实时状态。
stop 要求回执和退出码 0。exit、EOF 或 Ctrl+C 均退出上下文并回收进程，
清理不补发 stop，也不证明历史请求已确认。输出为 UTF-8。
只支持固定计数器，无外部任务、执行授权或持久化。运行
`python -m pytest -q tests/counter_console` 复查实际管道及中断清理。
