"""Load the trusted Vite build once. Request paths never reach the filesystem."""

import re
from pathlib import Path

BROWSER_HEADERS = {
    "accept-language",
    "cache-control",
    "pragma",
    "priority",
    "upgrade-insecure-requests",
    "sec-ch-ua",
    "sec-ch-ua-mobile",
    "sec-ch-ua-platform",
    "sec-fetch-dest",
    "sec-fetch-mode",
    "sec-fetch-site",
    "sec-fetch-user",
    "origin",
    "referer",
}
# The shipped Web bundle compiles Ajv validators with new Function at startup.
CSP = (
    "default-src 'none'; script-src 'self' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'none'"
)


def same_origin(headers, port):
    origin = f"http://127.0.0.1:{port}"
    return (
        headers.get("Origin", origin) == origin
        and headers.get("Referer", origin + "/") in (origin + "/", origin + "/index.html")
        and headers.get("Sec-Fetch-Site") in (None, "same-origin", "none")
    )


def _file(path: Path):
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("expected regular build file")
    return path.read_bytes()


def load_build(root: Path):
    if root.is_symlink() or (root / "assets").is_symlink():
        raise ValueError("invalid build directory")
    root = root.resolve(strict=True)
    index = _file(root / "index.html")
    html = index.decode("utf-8")
    entry = ("text/html; charset=utf-8", index)
    files = {"/": entry, "/index.html": entry}
    for name, ext, mime in (
        ("index", "js", "text/javascript"),
        ("index", "css", "text/css"),
        ("mark", "svg", "image/svg+xml"),
    ):
        matches = re.findall(rf'(?:src|href)="(/assets/{name}-[a-zA-Z0-9_-]+\.{ext})"', html)
        if len(matches) != 1:
            raise ValueError("unexpected build manifest")
        url = matches[0]
        files[url] = (mime, _file(root / url[1:]))
    return files
