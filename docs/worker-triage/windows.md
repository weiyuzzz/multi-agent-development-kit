# Windows 待办 CLI 重定向

MADK-26-R12 · Refs #26 · 2026-12-13 · Windows 10 19045，Python 3.11.9。

在仓库根目录运行下方 PowerShell。驱动只对公开 #26 执行一次匿名扫描，
随后离线读取同一临时中文目录。退出时自动清理。需要网络，可能受 GitHub
匿名限流、分页失败和扫描期间评论变化影响。

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
@"
import datetime, json, os, subprocess, sys, tempfile

with tempfile.TemporaryDirectory(prefix="待办 缓存 ") as tmp:
    base = [sys.executable, "-m", "madk_core.worker_triage",
            "--cache-dir", tmp, "--account", "zephyrlin72-source", "--issue", "26"]
    for flags, enc in [(["--live", "--json"], "cp1252"), ([], "ascii"),
                       (["--json"], "ascii"), ([], "cp1252")]:
        p = subprocess.run(base + flags, capture_output=True, check=False,
                           env=dict(os.environ, PYTHONIOENCODING=enc), timeout=120)
        text = p.stdout.decode("utf-8")
        print(datetime.datetime.now(datetime.UTC), flags, enc, p.returncode, len(p.stderr))
        assert "历史通知可能已交付" in text
        if "--json" in flags:
            data = json.loads(text)
            print(data["source"], len(data["items"]), data["execution_authorized"],
                  [i["state"] for i in data["items"] if i["task_id"] == "MADK-26-R12"])
        else:
            print(text.splitlines()[0], "MADK-26-R12" in text)
"@ | Set-Content -Encoding utf8 "$env:TEMP\triage-$PID.py"
python "$env:TEMP\triage-$PID.py"
```

## 观测结果

修复前，ASCII 管道写入中文 JSON 时触发 UnicodeEncodeError。修复后，仅在
模块入口分别对重定向的 stdout 和 stderr 设置 UTF-8，保留交互终端编码。
接收端仍需按 UTF-8 解码。外层日志若按本地代码页再次转码，仍可能显示乱码。
本次用子进程原始字节严格解码，并核对中文警告和 JSON 字段。

|UTC 时间|管道编码设置|输入与输出|退出码|结果|
|---|---|---|---|---|
|15:43:21|CP1252|公开扫描 JSON|0|refreshed，7 条|
|15:43:22|ASCII|离线中文|0|命中 MADK-26-R12|
|15:43:22|ASCII|离线 JSON|0|cache，7 条|
|15:43:22|CP1252|离线中文|0|命中 MADK-26-R12|

四次 stderr 均为空。两份 JSON 中本项均为 candidate，execution_authorized
均为 false。历史通知可能已交付，条数不能解释为未完成任务数。扫描没有领取任务。
离线空目录是正常空清单。回归测试在独立临时目录损坏模拟缓存，核对 unknown
和退出码 2，不触碰已有缓存。

```powershell
python -m pytest -q tests/worker_triage tests/local_launcher/test_windows_review_r11.py
```
