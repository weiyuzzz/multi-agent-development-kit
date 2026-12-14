"""One terminal-approved, memory-only scoped reader per loopback server."""

import re
import secrets
from datetime import timedelta
from threading import Lock

from madk_core.web_access import Authority, Grant

PROGRESS = "/v1/projects/madk/progress"
HEADER = "X-MADK-Session"
TTL = timedelta(seconds=60)


class Pairing:
    def __init__(self, clock):
        self._clock = clock
        self._auth = Authority(leaders={}, clock=clock)
        self._lock = Lock()
        self._closed = False
        self._clear()

    def _clear(self):
        self._auth.provision("operator", Grant("admin", frozenset({"madk"})))
        self._reviews = self._workbench = False
        self._started = self._key = self._code = self._session = None

    def begin(self):
        with self._lock:
            if self._closed:
                return False
            self._clear()
            self._started = self._clock()
            return True

    def _pending(self):
        return self._started is not None and timedelta() <= self._clock() - self._started < TTL

    def request(self):
        with self._lock:
            if not self._pending() or self._key:
                return None
            self._key = secrets.token_urlsafe(32)
            self._code = f"{secrets.randbelow(100_000_000):08d}"
            return {"handle": self._key, "code": self._code}

    def confirm(self, code, *, reviews=False, workbench=False):
        with self._lock:
            if not self._pending() or not self._code:
                return False
            if not re.fullmatch("[0-9]{8}", code) or not secrets.compare_digest(code, self._code):
                self._clear()
                return False
            self._reviews = reviews
            self._workbench = workbench
            self._session = self._auth.issue("operator", ttl=timedelta(minutes=15) if workbench else TTL)
            self._started = self._code = None
            return True

    def _matches(self, key):
        return self._key and key.isascii() and secrets.compare_digest(key, self._key)

    def authorized(self, key, *, reviews=False, workbench=False):
        with self._lock:
            if workbench != self._workbench or reviews != self._reviews or not self._matches(key):
                return False
            try:
                return self._auth.authorize(self._session, "madk") is not None
            except ValueError:
                self._clear()
                return False

    def logout(self, key):
        with self._lock:
            if not self._matches(key):
                return False
            self._clear()
            return True

    def revoke(self, *, close=False):
        with self._lock:
            self._closed |= close
            self._clear()


PAGE = """<!doctype html><html lang="zh"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>MADK 本机配对</title><link rel="icon" href="data:,">
<link rel="stylesheet" href="/pair.css"><main><h1>本机进度配对</h1>
<p>在本机终端输入 pair，然后点击申请。只在该终端输入 confirm，再输入本页核对码。</p>
<button id="pair">申请配对</button> <button id="read">读取进度</button>
<button id="exit">退出</button>
<p role="status">等待终端发起配对</p><output></output>
<p>确认后可连续读取 60 秒。重新加载页面需重新配对。</p>
<pre></pre></main><script src="/pair.js"></script></html>"""

SCRIPT = """(() => {
let key = "";
const select = s => document.querySelector(s);
const buttons = document.querySelectorAll("button");
const status = select('[role="status"]');
const reset = () => {
  key = "";
  select("output").textContent = select("pre").textContent = "";
};
window.addEventListener("pagehide", reset);
async function run(action) {
  buttons.forEach(b => b.disabled = true);
  const start = action === "pair", read = action === "read";
  const url = start ? "/pair/request" : read ? "/v1/projects/madk/progress" : "/pair/logout";
  try {
    const response = await fetch(url, {
      method: read ? "GET" : "POST", credentials:"omit", mode:"same-origin",
      cache:"no-store", redirect:"error", referrerPolicy:"no-referrer",
      headers: start ? {} : {"X-MADK-Session": key},
      signal: AbortSignal.timeout(5000)
    });
    if (!response.ok) {
      select("pre").textContent = "";
      status.textContent = "请求被拒绝，请确认配对或重新在终端输入 pair。";
      return;
    }
    const data = await response.json();
    if (start) {
      reset();
      key = data.handle;
      select("output").textContent = data.code;
      status.textContent = "请在终端确认核对码，然后点击读取进度。";
    } else if (read) {
      select("output").textContent = "";
      select("pre").textContent = JSON.stringify(data, null, 2);
      status.textContent = "已读取本机进度";
    } else {
      status.textContent = "已退出";
    }
  } catch {
    status.textContent = "请求失败，请在终端撤销后重试。";
  } finally {
    if (action === "exit") reset();
    buttons.forEach(b => b.disabled = false);
  }
}
buttons.forEach(b => b.onclick = () => run(b.id));
})();"""

STYLE = """
body { margin:0; background:#f1f5f9; color:#14263d; font:16px/1.65 system-ui,sans-serif }
main { max-width:44rem; margin:6vh auto; padding:clamp(1rem,4vw,3rem); background:white;
       border:1px solid #d8e2ed; border-radius:1rem }
h1 { margin:0; font-size:1.6rem }
button { padding:.65rem 1rem; border:0; border-radius:.5rem; font:inherit;
         color:white; background:#1751aa; cursor:pointer; margin:.25rem 0 }
button:disabled { opacity:.6 }
#exit { color:#253852; background:#e7eef7 }
output { font:bold 1.8rem monospace; letter-spacing:.18em }
[role=status] { color:#1751aa }
pre { white-space:pre-wrap; overflow-wrap:anywhere }
"""

PAIR_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)

FILES = {
    "/pair.css": ("text/css", STYLE.encode()),
    "/pair": ("text/html; charset=utf-8", PAGE.encode()),
    "/pair.js": ("text/javascript", SCRIPT.encode()),
}
