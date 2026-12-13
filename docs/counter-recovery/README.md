# MADK-53-R8 · cloud-codex-02 · cc02-53-b824fa

仓库根目录运行下列演示。每次指定新的输出文件。检查可在新的进程中重复运行。

```sh
export PYTHONPATH=src
d=$(mktemp -d)
for mode in before after unrecorded normal; do
  python -m madk_core.counter_recovery demo "$mode" "$d/$mode.jsonl"
  python -m madk_core.counter_recovery inspect "$d/$mode.jsonl"
  python -m madk_core.counter_recovery inspect "$d/$mode.jsonl" --json
done
```

观察器在独立临时目录运行包内父端。父端仅运行 #110 的 _counter.py，
向自有 JSONL 追加随机命令 ID、随机会话目标摘要、固定 stop、阶段及证据，
每行 flush 和 fsync。仅正常路径在 stopping 回执后 wait 得到 0 才记录退出。
观察器等父端结束并读取共享标准错误管道至 EOF，随后独占新建导出副本。
parent_exit 是演示父端的退出码。pipe_eof 仅说明所有写端关闭。

| 实测模式 | 父端退出码 | 最后落盘阶段 | 检查结果 |
|---|---|---|---|
| before 发出前 | 41 | prepared | 未知 |
| after 发出后 | 42 | sent | 未知 |
| unrecorded 已读回执未落盘 | 43 | sent | 未知 |
| normal 正常 | 0 | exited | 确认退出 |

四次均观察到 EOF。中断会关闭控制管道，孤儿计数器的实际退出码无法从
共享管道取得。另用 python -m pytest -q tests/counter_recovery 直接关闭
受监督计数器输入，持有子进程句柄时可 wait 核验 EOF 退出码 3。
此对照不能替代中断实例缺失的证据。after 存在子进程处理时序竞争。

只读检查仅用于可信的本地 UTF-8 副本，最多 4096 字节。逐行核对身份、
阶段顺序、应答和退出码。截断、混入其他实例、缺证据均未知。
无签名，不能发现完整伪造或证明实时状态。检查器不打印标识或路径，
不查询 PID，不重放、不重领、不处理租约。与 R7 无依赖。
