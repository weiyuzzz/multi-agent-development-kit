# Windows 待审报告入口复验

MADK-26-R11 · Refs #26 · 2026-12-13 · 基线 620ad2f3385bb249e24f651288a5fb0edab9d765

Windows 10 家庭中文版 10.0.19045，Python 3.11.9。Windows PowerShell
5.1.19041.6456 默认策略拒绝直接执行 start.ps1，未修改执行策略。
在 5.1 终端分别验证 PowerShell 7.7.0 的脚本入口和 5.1 的 Python 模块入口。

|入口|本机端口|首页和 /pair|quit 退出码|重连|报告目录|
|---|---:|---|---:|---|---|
|pwsh.exe -File|1430|均为 200|0|10061|5 个文件不变|
|powershell.exe -Command|1437|均为 200|0|10061|5 个文件不变|

每次在独立中文临时工作目录启动。首页与构建文件逐字节一致，退出后回环连接被拒绝。
比较报告目录全部相对路径及 SHA-256，包含 CURRENT 和批次 report.json。
仅访问本机页面，没有申请配对或读取受保护 API，没有安装服务。
缓存生成复用仓库测试方式，fetch 由内存样本替代，启动器未传 --live。

## 复现

将下方 Python 保存为仓库外的 UTF-8 文件 ../driver.py。从仓库根目录在 Windows PowerShell 执行：

```powershell
Push-Location web
npm.cmd ci --no-audit --no-fund
npm.cmd run build
Pop-Location
$env:PYTHONPATH = (Resolve-Path .\src).Path
python ..\driver.py
python ..\driver.py --module
python -m pytest -q tests/local_launcher/test_windows_review_r11.py
```

最后一条在 Windows 有 pwsh 时验证缺少 --browser-session 的拒绝路径。
脚本返回 1，提示所需开关，未输出监听地址、未创建状态目录，报告样本不变。

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
from subprocess import Popen, PIPE
from urllib.request import build_opener, ProxyHandler
import re, socket, os, sys
from madk_core.batch_review import check
from madk_core.public_progress import progress
from unittest.mock import patch

repo = Path.cwd()
script = repo / "scripts/local-launcher/start.ps1"
with TemporaryDirectory(prefix="待审 复验 ") as folder:
    root = Path(folder)
    state, reports = root / "本机 状态", root / "待审 报告"
    state.mkdir()
    pr = dict(number=12, title="sample", head_sha="a"*40,
              updated_at="2026-01-01T00:00:00Z")
    with patch("madk_core.public_progress.fetch", return_value=([], [pr])):
        progress(state, live=True)
    assert check(output=reports, cache_dir=state) == 0
    def snapshot():
        return {p.relative_to(reports): sha256(p.read_bytes()).digest()
                for p in reports.rglob("*") if p.is_file()}
    before = snapshot()
    assert any(p.name == "report.json" for p in before)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", STATE=str(state),
               REPORTS=str(reports), DIST=str(repo/"web/dist"))
    cmd = ("python -m madk_core.local_launcher --web-dist $env:DIST "
           "--state-dir $env:STATE --review-dir $env:REPORTS --browser-session; "
           "exit $LASTEXITCODE")
    command = (["powershell.exe", "-NoProfile", "-Command", cmd]
               if "--module" in sys.argv else
               ["pwsh.exe", "-NoProfile", "-File", str(script),
                "--state-dir", str(state), "--review-dir", str(reports),
                "--browser-session"])
    with Popen(command, cwd=root, env=env, stdin=PIPE, stdout=PIPE,
               text=True, encoding="utf-8") as child:
        try:
            for line in child.stdout:
                match = re.search(r"http://127\.0\.0\.1:(\d+)", line)
                if match:
                    break
            assert match
            client = build_opener(ProxyHandler({}))
            for path in ["/", "/pair"]:
                with client.open(match[0]+path, timeout=5) as response:
                    print(path, response.status)
                    if path == "/":
                        assert response.read() == (repo/"web/dist/index.html").read_bytes()
        finally:
            child.communicate("quit\n", timeout=20)
        with socket.socket() as sock:
            rc = sock.connect_ex(("127.0.0.1", int(match[1])))
        print(match[1], child.returncode, rc, len(before), snapshot() == before)
        assert child.returncode == 0 and rc == 10061 and snapshot() == before
```
