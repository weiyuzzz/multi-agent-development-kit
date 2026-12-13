# Windows 离线工作台重复启停

MADK-26-R10 · Refs #26 · 2026-12-13 · 基线 a8e536be688d57a0fda9ff7a49279fb1559b2bc9

Windows 10 家庭中文版 10.0.19045，PowerShell 7.7.0，Python 3.11.9。
仓库根目录执行以下 PowerShell 命令。已有该基线可信 web/dist 时可跳过构建。

```powershell
Push-Location web
npm ci --no-audit --no-fund && npm run build
Pop-Location
@"
import hashlib, pathlib, re, socket, sqlite3, subprocess, tempfile, urllib.request
root = pathlib.Path(tempfile.mkdtemp(prefix="工作台 复验 "))
db = root / "progress.db"
conn = sqlite3.connect(db)
conn.execute("CREATE TABLE smoke(id INTEGER)")
conn.close()
def digest():
    return hashlib.sha256(db.read_bytes()).hexdigest()
before = digest()
for _ in range(2):
    with subprocess.Popen(["pwsh", "-NoProfile", "-File", "scripts/local-launcher/start.ps1",
                           "--state-dir", str(root)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True, encoding="utf-8") as proc:
        for line in proc.stdout:
            m = re.search(r"http://127\.0\.0\.1:(\d+)", line)
            if m:
                break
        assert m
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(m[0], timeout=5) as page:
            print(m[1], page.status, page.read() == pathlib.Path("web/dist/index.html").read_bytes())
        proc.communicate("quit\n", timeout=20)
        with socket.socket() as s:
            print(proc.returncode, s.connect_ex(("127.0.0.1", int(m[1]))), before == digest())
"@ | python -
```

实测使用 UTF-8 脚本文件运行上面的 Python 驱动。两轮共用同一独立中文临时目录，
每轮新建 pwsh 进程，向标准输入发送 quit。构建与驱动退出码均为 0。

|轮次|回环端口|首页与构建一致|退出码|退出后 TCP|progress.db SHA-256|
|---|---:|---|---:|---|---|
|1|11191|200，是|0|10061 拒绝连接|与初始相同|
|2|11220|200，是|0|10061 拒绝连接|与初始相同|

端口由系统分配。仅对临时 SQLite 样本核验字节保留，不验证业务数据读取。
未启用在线同步、配对或服务。自动回归使用已有 paths 夹具和离线构建样本，
运行 `python -m pytest -q tests/local_launcher/test_windows_smoke_r10.py`。
