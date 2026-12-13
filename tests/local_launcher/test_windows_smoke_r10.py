import socket
from urllib.request import ProxyHandler, build_opener

from madk_core import local_launcher as app
from test_local_launcher_entry import paths  # noqa: F401


def test_offline_restart_preserves_cache(paths, monkeypatch):
    root, dist = paths
    root.mkdir()
    cache = root / "progress.db"
    cache.write_bytes(b"offline cache")
    client = build_opener(ProxyHandler({}))
    monkeypatch.setattr("builtins.input", lambda _: "quit")
    for _ in range(2):
        with app.workbench(root, dist) as demo:
            address = ("127.0.0.1", demo.port)
            with client.open(f"http://127.0.0.1:{demo.port}/", timeout=5) as page:
                assert page.status == 200
                assert page.read() == (dist / "index.html").read_bytes()
            app.console(demo)
        with socket.socket() as sock:
            sock.settimeout(3)
            assert sock.connect_ex(address) != 0
        assert cache.read_bytes() == b"offline cache"
