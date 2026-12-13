"""Anonymous HTTPS reads for the two fixed public evidence endpoints."""

import json
from dataclasses import dataclass
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

API_ORIGIN = "https://api.github.com"
REPOSITORY = "weiyuzzz/madk-live-business"
NUMBER = 4
PULL_PATH = f"/repos/{REPOSITORY}/pulls/{NUMBER}"
COMMITS_PATH = f"{PULL_PATH}/commits"
PAGE_SIZE = 100
MAX_COMMITS = 250
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
TIMEOUT = 8


class Unavailable(Exception):
    """A fixed reason code for evidence that could not be verified."""


@dataclass(frozen=True)
class Response:
    body: object
    link: str | None = None


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def _invalid_constant(value):
    raise ValueError("Non-JSON numeric constant")


def _http_reason(code, headers):
    headers = headers or {}
    if 300 <= code < 400:
        return "redirect_rejected"
    if (
        code == 429
        or code == 403
        and (headers.get("X-RateLimit-Remaining") == "0" or headers.get("Retry-After"))
    ):
        return "rate_limited"
    if code in {401, 403, 404, 410}:
        return "public_evidence_unavailable"
    return "http_error"


class AnonymousGitHub:
    """Construct only fixed-URL GET requests, without ambient proxy settings."""

    def __init__(self):
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())

    def pull(self) -> Response:
        return self._get(PULL_PATH)

    def commits(self, page: int) -> Response:
        if type(page) is not int or not 1 <= page <= (MAX_COMMITS + PAGE_SIZE - 1) // PAGE_SIZE:
            raise Unavailable("pagination_incomplete")
        return self._get(f"{COMMITS_PATH}?per_page={PAGE_SIZE}&page={page}")

    def _get(self, path: str) -> Response:
        url = API_ORIGIN + path
        request = Request(
            url,
            method="GET",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "MADK-PR-Evidence/1"},
        )
        try:
            with self._opener.open(request, timeout=TIMEOUT) as response:
                if response.geturl() != url:
                    raise Unavailable("redirect_rejected")
                if response.status != 200:
                    raise Unavailable(_http_reason(response.status, response.headers))
                raw = response.read(MAX_RESPONSE_BYTES + 1)
                link_headers = response.headers.get_all("Link", [])
        except HTTPError as exc:
            with exc:
                raise Unavailable(_http_reason(exc.code, exc.headers)) from None
        except URLError as exc:
            reason = "timeout" if isinstance(exc.reason, TimeoutError) else "network_unavailable"
            raise Unavailable(reason) from None
        except TimeoutError:
            raise Unavailable("timeout") from None
        except (OSError, HTTPException):
            raise Unavailable("network_unavailable") from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise Unavailable("response_too_large")
        try:
            body = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_unique_object,
                parse_constant=_invalid_constant,
            )
        except (ValueError, RecursionError):
            raise Unavailable("malformed_response") from None
        return Response(body, ",".join(link_headers) if link_headers else None)
