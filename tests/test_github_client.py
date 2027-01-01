from __future__ import annotations

import base64
import io
import json
import unittest
from urllib.error import HTTPError

from madk_core.errors import NotFoundError
from madk_core.github_client import (
    GitHubClient,
    GitHubConflictError,
    GitHubApiError,
)


class FakeResponse:
    def __init__(self, payload: object, status: int = 200) -> None:
        self.status = status
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def getcode(self) -> int:
        return self.status

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        return None


class GitHubClientTests(unittest.TestCase):
    def test_request_adds_auth_version_and_json_headers(self) -> None:
        captured = {}

        def opener(request, timeout):
            captured["request"] = request
            captured["timeout"] = timeout
            return FakeResponse({"ok": True})

        client = GitHubClient("test-secret", opener=opener, timeout=7)
        result = client.post_json("/repos/acme/demo/issues/1/comments", {"body": "hello"})

        request = captured["request"]
        self.assertEqual(result, {"ok": True})
        self.assertEqual(request.get_header("Authorization"), "Bearer test-secret")
        self.assertEqual(request.get_header("X-github-api-version"), "2022-11-28")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertEqual(json.loads(request.data.decode("utf-8")), {"body": "hello"})
        self.assertEqual(captured["timeout"], 7)

    def test_diagnostic_path_excludes_inline_query_and_fragment(self) -> None:
        route = "/user?ref=private#section"

        for status, kind in ((409, GitHubConflictError), (503, GitHubApiError),
                             (200, GitHubApiError), (None, GitHubApiError)):
            def opener(request, timeout):
                self.assertEqual(request.full_url, "https://api.github.com" + route)
                if status is None:
                    raise TimeoutError
                response = FakeResponse({}, status=status)
                response._body = b"invalid"
                return response

            with self.subTest(status=status):
                with self.assertRaises(kind) as error:
                    GitHubClient("token", opener=opener).get_json(route)
                self.assertEqual(error.exception.path, "/user")
                self.assertNotIn("private", str(error.exception))
                self.assertNotIn("section", str(error.exception))

    def test_404_maps_to_not_found(self) -> None:
        def opener(request, timeout):
            raise HTTPError(
                request.full_url,
                404,
                "Not Found",
                None,
                io.BytesIO(b'{"message":"Not Found"}'),
            )

        client = GitHubClient("token", opener=opener)
        with self.assertRaises(NotFoundError):
            client.get_json("/repos/acme/demo/issues/404")

    def test_sha_conflict_maps_to_conflict_error(self) -> None:
        def opener(request, timeout):
            raise HTTPError(
                request.full_url,
                409,
                "Conflict",
                None,
                io.BytesIO(b'{"message":"sha does not match"}'),
            )

        client = GitHubClient("token", opener=opener)
        with self.assertRaises(GitHubConflictError):
            client.put_json("/repos/acme/demo/contents/file.txt", {"sha": "old"})

    def test_other_http_errors_keep_status_without_exposing_token(self) -> None:
        def opener(request, timeout):
            raise HTTPError(
                request.full_url,
                403,
                "Forbidden",
                None,
                io.BytesIO(b'{"message":"Resource not accessible"}'),
            )

        client = GitHubClient("private-token", opener=opener)
        with self.assertRaises(GitHubApiError) as raised:
            client.get_json("/repos/acme/demo")
        self.assertEqual(raised.exception.status_code, 403)
        self.assertNotIn("private-token", str(raised.exception))

    def test_credential_transport_requires_https_and_no_redirects(self) -> None:
        from madk_core.github_client import NoRedirect

        for url in ("http://example.invalid", "https://user@example.invalid",
                    "https://example.invalid/?query", "https://example.invalid/#fragment"):
            with self.assertRaises(ValueError):
                GitHubClient("fixture", api_base_url=url)
        client = GitHubClient("fixture", api_base_url="https://example.invalid/api/v3")
        handlers = client._opener.__self__.handlers
        self.assertTrue(any(isinstance(h, NoRedirect) for h in handlers))
        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, "", {}, ""))

    def test_provider_diagnostics_are_not_forwarded(self) -> None:
        from urllib.error import URLError

        for error in (
            URLError("untrusted-diagnostic"),
            HTTPError("https://example.invalid", 403, "denied", {},
                      io.BytesIO(b'{"message":"untrusted-diagnostic"}')),
        ):
            def fail(request, timeout, error=error):
                raise error

            with self.assertRaises(GitHubApiError) as raised:
                GitHubClient("fixture", opener=fail).get_json("/user")
            self.assertNotIn("untrusted-diagnostic", str(raised.exception))
            self.assertEqual(raised.exception.path, "/user")

    def test_contents_api_decodes_utf8(self) -> None:
        expected = "line one\n你好\n"
        encoded = base64.b64encode(expected.encode("utf-8")).decode("ascii")

        def opener(request, timeout):
            self.assertIn("/repos/acme/demo/contents/.madk/project.json", request.full_url)
            return FakeResponse(
                {"type": "file", "encoding": "base64", "content": encoded, "sha": "blob-sha"}
            )

        client = GitHubClient("token", opener=opener)
        result = client.get_contents("acme/demo", ".madk/project.json", ref="main")
        self.assertEqual(result.content, expected)
        self.assertEqual(result.sha, "blob-sha")

    def test_contents_api_encodes_write_payload(self) -> None:
        captured = {}

        def opener(request, timeout):
            captured["request"] = request
            return FakeResponse({"content": {"sha": "new-sha"}})

        client = GitHubClient("token", opener=opener)
        client.put_contents(
            "acme/demo",
            ".madk/events/events.jsonl",
            '{"event_id":"evt-1"}\n',
            message="append event",
            sha="old-sha",
            branch="main",
        )
        payload = json.loads(captured["request"].data.decode("utf-8"))
        decoded = base64.b64decode(payload["content"]).decode("utf-8")
        self.assertEqual(decoded, '{"event_id":"evt-1"}\n')
        self.assertEqual(payload["sha"], "old-sha")
        self.assertEqual(payload["branch"], "main")

    def test_invalid_api_path_is_rejected(self) -> None:
        client = GitHubClient("token", opener=lambda *_args, **_kwargs: None)
        with self.assertRaises(ValueError):
            client.get_json("//evil.example/path")

    def test_missing_token_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            GitHubClient(" ")


if __name__ == "__main__":
    unittest.main()
