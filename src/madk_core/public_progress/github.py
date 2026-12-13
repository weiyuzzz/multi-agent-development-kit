"""One anonymous pass over the two allowlisted, open GitHub collections."""

import http.client
import json
import re
import socket
import ssl
from contextlib import closing
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

REPO = "weiyuzzz/multi-agent-development-kit"
_HOST = "api.github.com"
_PAGE_SIZE = 100


class Failed(Exception):
    """Only fixed codes cross the network boundary."""


def _get(collection, page):
    if collection not in ("issues", "pulls") or type(page) is not int or page < 1:
        raise Failed("invalid_request")
    # Append newly opened items at the end rather than shifting earlier pages.
    target = f"/repos/{REPO}/{collection}?state=open&sort=created&direction=asc&per_page={_PAGE_SIZE}&page={page}"
    with closing(http.client.HTTPSConnection(_HOST, timeout=15)) as connection:
        connection.request(
            "GET",
            target,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "madk-public-progress"},
        )
        response = connection.getresponse()
        if response.status != 200:
            if response.status == 429 or (
                response.status == 403
                and (
                    response.getheader("X-RateLimit-Remaining") == "0"
                    or response.getheader("Retry-After")
                )
            ):
                raise Failed("rate_limited")
            raise Failed("http_error")
        limit = 16 * 1024 * 1024
        raw = response.read(limit + 1)
        if len(raw) > limit or response.length:
            raise Failed("incomplete_response")
        return json.loads(raw), response.getheader("Link")


def _more(link, collection, page):
    # Links are pagination hints only. Never send a request to a supplied URL.
    if link is None:
        return False
    seen = set()
    for part in link.split(","):
        match = re.fullmatch(r'<([^>]+)>;\s*rel="(first|prev|next|last)"', part.strip())
        if not match or match[2] in seen:
            raise Failed("bad_pagination")
        seen.add(match[2])
        url = urlsplit(match[1])
        if (
            url.scheme != "https"
            or url.netloc != _HOST
            or url.fragment
            or not (
                url.path == f"/repos/{REPO}/{collection}"
                or re.fullmatch(rf"/repositories/[0-9]+/{collection}", url.path)
            )
        ):
            raise Failed("bad_pagination")
        query = parse_qs(url.query, keep_blank_values=True)
        if match[2] == "next" and query.get("page") != [str(page + 1)]:
            raise Failed("bad_pagination")
    if "last" in seen and "next" not in seen:
        raise Failed("bad_pagination")
    return "next" in seen


def _item(raw, pull):
    number, title, updated = raw["number"], raw["title"], raw["updated_at"]
    if (
        type(number) is not int
        or not 0 < number < 2**63
        or raw["state"] != "open"
        or not isinstance(title, str)
        or not title.strip()
        or not isinstance(updated, str)
        or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", updated)
    ):
        raise Failed("invalid_response")
    datetime.fromisoformat(updated)
    title.encode("utf8")
    row = {"number": number, "title": title, "state": "open", "updated_at": updated}
    if pull:
        sha = raw["head"]["sha"]
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise Failed("invalid_response")
        row["head_sha"] = sha
    return row


def _collect(collection):
    records = {}
    page = 1
    promised = False
    while True:
        rows, link = _get(collection, page)
        if not isinstance(rows, list) or len(rows) > _PAGE_SIZE:
            raise Failed("invalid_response")
        if promised and not rows:
            raise Failed("bad_pagination")
        previous = len(records)
        for raw in rows:
            if not isinstance(raw, dict):
                raise Failed("invalid_response")
            item = _item(raw, collection == "pulls")
            if collection == "issues":
                item["is_pr"] = "pull_request" in raw
                if item["is_pr"] and not isinstance(raw["pull_request"], dict):
                    raise Failed("invalid_response")
            if records.setdefault(item["number"], item) != item:
                raise Failed("inconsistent_pages")
        more = _more(link, collection, page)
        if not more and (link or len(rows) < _PAGE_SIZE):
            return records
        if len(records) == previous:
            raise Failed("bad_pagination")
        promised = more
        page += 1


def fetch():
    try:
        combined = _collect("issues")
        pulls = _collect("pulls")
        if {n for n, item in combined.items() if item["is_pr"]} != pulls.keys():
            raise Failed("inconsistent_pages")
        issues = []
        for n, item in combined.items():
            if not item.pop("is_pr"):
                issues.append(item)
            elif item["title"] != pulls[n]["title"] or item["updated_at"] != pulls[n]["updated_at"]:
                raise Failed("inconsistent_pages")
        return issues, list(pulls.values())
    except (socket.gaierror, socket.herror):
        raise Failed("dns_error") from None
    except TimeoutError:
        raise Failed("timeout") from None
    except ssl.SSLError:
        raise Failed("tls_error") from None
    except OSError:
        raise Failed("network_error") from None
    except (
        http.client.HTTPException,
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        OverflowError,
    ):
        raise Failed("invalid_response") from None
