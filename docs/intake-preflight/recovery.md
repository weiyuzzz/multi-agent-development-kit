# 中断后的只读复核

在可信终端使用原操作者留存的正式映射、固定项目检出、分配编号、Worker、
基线、分支和原始目录。示例中的变量须对应原准备记录。

```sh
python -m madk_core.intake_preflight.recovery --marker "$MARKER" --mapping ./mapping.json --project ./project --revision "$PROJECT_SHA" --assignment-id "$ASSIGNMENT_ID" --worker "$AGENT_ID" --worker-id mac --issue 52 --source ./trusted-source --destination ./fresh --baseline "$BASE_SHA" --branch "$ASSIGNED_BRANCH"
```

#145 的标记文件名绑定项目和分配，内容只记录基线。它没有记录目录、设备、
会话或远端推送结果。请从原操作者记录核实目录与此次准备的对应关系，确认后
在命令末尾加 --confirm-binding。缺证据时保留现场。此选项仅确认路径绑定。
共享账号须选 mac 或 cloud-codex-02，其他账号省略 --worker-id。

- marker_only 或 partial 表示只找到标记或目标尚不完整。保留标记及目录。
- clean 表示检出匹配本地来源、分支、基线，工作树干净。由 Leader 核实是否继续。
- dirty 表示有未提交、未跟踪或忽略文件。local_commits 表示有基线后的提交。
  请保留成果，核对远端完整 SHA，按 Worker Skill 处理检查点、交接和停工。
- project、identity、drift、unbound 和 unknown 均需人工核查。

仅 clean 返回 0，其他情况返回 1。此命令离线运行，不确认推送或租约状态，
不清理、不重领。请勿在其他进程仍写入时据结果作决定。

## 临时 Git 演练

```sh
python -m pytest -q tests/intake_preflight/test_workspace_recovery_r23.py
```

测试使用 #145 的合成正式项目和本地 Git 源，分别在写完标记、创建目录后中断，
并演练完整检出、未提交、额外本地提交、错误来源、错人、漂移与未绑定。
每种状态连续复核两次，逐文件比对临时目录内容，包括 Git 元数据及标记。
