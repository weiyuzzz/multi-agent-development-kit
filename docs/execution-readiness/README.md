# MADK-53-R10 · cloud-codex-02 · cc02-53-b824fa

在已安装工具包的环境运行 `python -m madk_core.execution_readiness`。
默认离线，无 Git 或 Codex 子进程。以下示例在仓库根目录用 POSIX shell
单独准备一次性空白库。预检自身不创建、不写入仓库。

```sh
export PYTHONPATH=src
d=$(mktemp -d)
git init -q "$d"
git -C "$d" -c user.name=Demo -c user.email=demo@example.invalid commit --allow-empty -m blank
head=$(git -C "$d" rev-parse HEAD)
python -m madk_core.execution_readiness --local --repo "$d" --head "$head" --json
```

使用可信、独占的空白测试库根目录和事先核准的完整 SHA-1。不要使用业务库或验收库。
clean_blank 要求 HEAD 两次匹配、提交树和索引为空、工作目录仅有 .git 目录。
忽略文件和空目录也算 dirty。drift 表示 HEAD 漂移，not_blank 表示提交非空。
无仓库、未提交、工具缺失、超时或格式不符均无法确认。检查是瞬时观察，
不验证库来源、历史、远端、配置可信度或后续变化。

显式 --local 复用 host_session.capabilities 的版本和固定帮助探测。
实测云 Linux 临时库 clean_blank，Codex 0.172.0-alpha.2，help_present
表示本地启动帮助可见。status 仅有事件流，append 仅有入队说明。
未验证执行、暂停、停止、账户、配额或收费。手动核实费用上限、单次授权、
停机负责人和回执证据后仍须另行派单。无任何执行权。

移除 --json 查看中文摘要。UTF-8 报告契约见 schemas/execution-readiness/report-v1.json。
退出码 0 仅表示报告已生成。测试命令为 python -m pytest -q tests/execution_readiness。
