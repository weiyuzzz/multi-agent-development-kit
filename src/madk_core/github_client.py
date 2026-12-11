"""Minimal GitHub REST client built on the Python standard library.

The client deliberately does not retry writes: callers must make mutations
idempotent and handle Contents API SHA conflicts explicitly.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from .errors import ConflictError, MadkError, NotFoundError

_DEFAULT_API_URL = "https://api.github.com"
_API_VERSION = "2022-11-28"


class GitHubApiError(MadkError):
    """An HTTP or transport error returned by GitHub."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        method: str | None = None,
        path: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.method = method
        self.path = path


class GitHubConflictError(ConflictError):
    """GitHub rejected a write because the remote resource changed or conflicted."""

    def __init__(self, message: str, *, status_code: int, path: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.path = path


@dataclass(frozen=True, slots=True)
class GitHubFile:
    """Decoded text file returned by the GitHub Contents API."""

    content: str
    sha: str


class GitHubClient:
    """Small authenticated GitHub REST client with injectable HTTP transport."""

    def __init__(
        self,
        token: str,
        *,
        api_base_url: str = _DEFAULT_API_URL,
        timeout: float = 20.0,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        if not isinstance(token, str) or not token.strip():
            raise ValueError("A GitHub token is required")
        parsed = urlsplit(api_base_url)
        if parsed.scheme not in {"https", "http"} or not parsed.netloc:
            raise ValueError("api_base_url must be an absolute HTTP(S) URL")
        if timeout <= 0:
            raise ValueError("timeout must be greater than zero")
        self._token = token.strip()
        self.api_base_url = api_base_url.rstrip("/")
        self.timeout = timeout
        self._opener = opener or urlopen

    def request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str | int] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("GitHub API paths must start with one slash")
        url = f"{self.api_base_url}{path}"
        if params:
            url = f"{url}?{urlencode(params)}"

        data = None
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self._token}",
            "X-GitHub-Api-Version": _API_VERSION,
            "User-Agent": "madk-core",
        }
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"

        request = Request(url, data=data, headers=headers, method=method.upper())
        try:
            with self._opener(request, timeout=self.timeout) as response:
                status = getattr(response, "status", None)
                if status is None:
                    status = response.getcode()
                raw_body = response.read()
        except HTTPError as exc:
            raw_body = exc.read()
            self._raise_http_error(
                method=method.upper(),
                path=path,
                status=exc.code,
                raw_body=raw_body,
            )
        except URLError as exc:
            raise GitHubApiError(
                f"GitHub transport failed for {method.upper()} {path}: {exc.reason}",
                method=method.upper(),
                path=path,
            ) from exc
        except TimeoutError as exc:
            raise GitHubApiError(
                f"GitHub request timed out for {method.upper()} {path}",
                method=method.upper(),
                path=path,
            ) from exc

        if status < 200 or status >= 300:
            self._raise_http_error(
                method=method.upper(),
                path=path,
                status=status,
                raw_body=raw_body,
            )
        if not raw_body:
            return None
        try:
            return json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GitHubApiError(
                f"GitHub returned a non-JSON response for {method.upper()} {path}",
                status_code=status,
                method=method.upper(),
                path=path,
            ) from exc

    def get_json(self, path: str, *, params: dict[str, str | int] | None = None) -> Any:
        return self.request_json("GET", path, params=params)

    def post_json(self, path: str, payload: dict[str, Any]) -> Any:
        return self.request_json("POST", path, payload=payload)

    def put_json(self, path: str, payload: dict[str, Any]) -> Any:
        return self.request_json("PUT", path, payload=payload)

    def get_contents(
        self, repository: str, path: str, *, ref: str | None = None
    ) -> GitHubFile:
        api_path = f"/repos/{_quote_repository(repository)}/contents/{_quote_path(path)}"
        params = {"ref": ref} if ref else None
        response = self.get_json(api_path, params=params)
        if not isinstance(response, dict) or response.get("type") != "file":
            raise GitHubApiError(
                f"Expected a file at {repository}/{path}",
                method="GET",
                path=api_path,
            )
        if response.get("encoding") != "base64":
            raise GitHubApiError(
                f"Unsupported GitHub Contents encoding for {repository}/{path}",
                method="GET",
                path=api_path,
            )
        try:
            decoded = base64.b64decode(response.get("content", ""), validate=False).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise GitHubApiError(
                f"Could not decode UTF-8 contents for {repository}/{path}",
                method="GET",
                path=api_path,
            ) from exc
        sha = response.get("sha")
        if not isinstance(sha, str) or not sha:
            raise GitHubApiError(
                f"GitHub did not return a blob SHA for {repository}/{path}",
                method="GET",
                path=api_path,
            )
        return GitHubFile(content=decoded, sha=sha)

    def put_contents(
        self,
        repository: str,
        path: str,
        content: str,
        *,
        message: str,
        sha: str | None = None,
        branch: str | None = None,
    ) -> Any:
        api_path = f"/repos/{_quote_repository(repository)}/contents/{_quote_path(path)}"
        encoded = base64.b64encode(content.encode("utf-8")).decode("ascii")
        payload: dict[str, Any] = {"message": message, "content": encoded}
        if sha:
            payload["sha"] = sha
        if branch:
            payload["branch"] = branch
        return self.put_json(api_path, payload)

    @staticmethod
    def _raise_http_error(
        *,
        method: str,
        path: str,
        status: int,
        raw_body: bytes,
    ) -> None:
        detail = ""
        try:
            decoded = json.loads(raw_body.decode("utf-8"))
            if isinstance(decoded, dict) and isinstance(decoded.get("message"), str):
                detail = decoded["message"]
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass
        summary = f"GitHub API returned HTTP {status} for {method} {path}"
        if detail:
            summary = f"{summary}: {detail}"
        if status == 404:
            raise NotFoundError(summary)
        if status in {409, 422}:
            raise GitHubConflictError(summary, status_code=status, path=path)
        raise GitHubApiError(
            summary,
            status_code=status,
            method=method,
            path=path,
        )


def _quote_repository(repository: str) -> str:
    parts = repository.split("/")
    if len(parts) != 2 or any(not part for part in parts):
        raise ValueError("Repository must use owner/name format")
    from urllib.parse import quote

    return "/".join(quote(part, safe="") for part in parts)


def _quote_path(path: str) -> str:
    from urllib.parse import quote

    normalized = path.strip("/")
    if not normalized or any(part in {".", ".."} for part in normalized.split("/")):
        raise ValueError("Repository file path must be a non-empty relative path")
    return quote(normalized, safe="/")
