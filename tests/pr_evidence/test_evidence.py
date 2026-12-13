import io
import json
from email.message import Message
from urllib.error import HTTPError, URLError

import pytest

from madk_core import pr_evidence
from madk_core.pr_evidence import BASE_BRANCH, CHECKPOINT_SHA, HEAD_BRANCH, HEAD_SHA, verify
from madk_core.pr_evidence.__main__ import main
from madk_core.pr_evidence.transport import (
    API_ORIGIN,
    COMMITS_PATH,
    PULL_PATH,
    REPOSITORY,
    AnonymousGitHub,
    Response,
)

BASE = "a" * 40
REPOSITORY_ID = 12345
PRIVATE_MARKER = "unused-user-or-response-field"


def pull(**changes):
    repo = {"full_name": REPOSITORY, "id": REPOSITORY_ID}
    return {
        "number": 4,
        "state": "open",
        "merged": False,
        "commits": 2,
        "base": {"ref": BASE_BRANCH, "repo": dict(repo), "sha": BASE},
        "head": {"ref": HEAD_BRANCH, "repo": dict(repo), "sha": HEAD_SHA},
        "user": {"email": PRIVATE_MARKER},
        **changes,
    }


def commit(sha, *parents):
    return {
        "sha": sha,
        "parents": [{"sha": parent} for parent in parents],
        "commit": {"message": PRIVATE_MARKER},
    }


class FixtureClient:
    def __init__(self, *, metadata=None, pages=None, updated=None):
        self.metadata = pull() if metadata is None else metadata
        self.updated = self.metadata if updated is None else updated
        self.pages = (
            {1: Response([commit(CHECKPOINT_SHA, BASE), commit(HEAD_SHA, CHECKPOINT_SHA)])}
            if pages is None
            else pages
        )
        self.calls = []

    def pull(self):
        value = self.updated if "pull" in self.calls else self.metadata
        self.calls.append("pull")
        return Response(value)

    def commits(self, page):
        self.calls.append(page)
        return self.pages[page]


def test_default_is_offline_and_exit_is_nonzero(monkeypatch, capsys):
    def unexpected():
        raise AssertionError("Offline default constructed a network client")

    monkeypatch.setattr(pr_evidence, "AnonymousGitHub", unexpected)
    assert main([]) == 2
    summary = json.loads(capsys.readouterr().out)
    assert summary["status"] == "unknown"
    assert summary["reason"] == "live_flag_required"


def test_fixture_match_and_checked_fields_exclude_unneeded_data(monkeypatch, capsys):
    client = FixtureClient()
    monkeypatch.setattr(pr_evidence, "AnonymousGitHub", lambda: client)
    assert main(["--live"]) == 0
    raw = capsys.readouterr().out
    result = json.loads(raw)
    assert set(result) == {
        "checked_at",
        "pr_state",
        "head_sha",
        "checkpoint_sha",
        "status",
        "reason",
    }
    assert result["status"] == "match"
    assert result["pr_state"] == "open"
    assert result["head_sha"] == HEAD_SHA
    assert result["checkpoint_sha"] == CHECKPOINT_SHA
    assert result["checked_at"].endswith("Z")
    assert PRIVATE_MARKER not in raw
    assert client.calls == ["pull", 1, "pull"]


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("number", 99, "pr_number_changed"),
        ("state", "closed", "pr_state_changed"),
        ("head.ref", "other-source", "branch_changed"),
        ("base.ref", "other-target", "branch_changed"),
        ("head.sha", "b" * 40, "head_changed"),
        ("head.repo.full_name", "other/fixture", "repository_changed"),
        ("base.repo.full_name", "other/fixture", "repository_changed"),
    ],
)
def test_known_pull_drift_is_a_mismatch(field, value, reason, monkeypatch, capsys):
    metadata = pull()
    path = field.split(".")
    parent = metadata
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value
    client = FixtureClient(metadata=metadata)
    monkeypatch.setattr(pr_evidence, "AnonymousGitHub", lambda: client)
    assert main(["--live"]) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == reason
    assert client.calls == ["pull"]


def test_merged_state_is_reported_without_drawing_lifecycle_conclusions():
    result = verify(FixtureClient(metadata=pull(state="closed", merged=True)))
    assert (result["status"], result["pr_state"], result["reason"]) == (
        "mismatch",
        "merged",
        "pr_state_changed",
    )


def test_conflicting_repository_identity_is_unknown():
    metadata = pull()
    metadata["head"]["repo"]["id"] += 1
    result = verify(FixtureClient(metadata=metadata))
    assert (result["status"], result["reason"]) == ("unknown", "repository_identity_conflict")


def test_pr_change_during_paged_evidence_is_rejected():
    updated = pull()
    updated["base"]["sha"] = "b" * 40
    result = verify(FixtureClient(updated=updated))
    assert (result["status"], result["reason"]) == ("mismatch", "pr_changed_during_read")


@pytest.mark.parametrize(
    ("commits", "reason"),
    [
        ([commit("3" * 40, BASE), commit(HEAD_SHA, "3" * 40)], "checkpoint_missing"),
        ([commit(CHECKPOINT_SHA, BASE), commit("3" * 40, CHECKPOINT_SHA)], "head_commit_missing"),
        ([commit(CHECKPOINT_SHA), {"sha": HEAD_SHA}], "malformed_commits"),
        ([commit(CHECKPOINT_SHA), commit(CHECKPOINT_SHA)], "malformed_commits"),
        ([commit(CHECKPOINT_SHA, HEAD_SHA), commit(HEAD_SHA, CHECKPOINT_SHA)], "malformed_commits"),
        ([commit(CHECKPOINT_SHA)], "pagination_incomplete"),
        ({"message": PRIVATE_MARKER}, "malformed_commits"),
    ],
)
def test_missing_or_malformed_commits_are_unknown(commits, reason):
    result = verify(FixtureClient(pages={1: Response(commits)}))
    assert (result["status"], result["reason"]) == ("unknown", reason)


def test_complete_list_with_disconnected_checkpoint_is_a_mismatch():
    evidence = [commit(CHECKPOINT_SHA, BASE), commit(HEAD_SHA, BASE)]
    result = verify(FixtureClient(pages={1: Response(evidence)}))
    assert result["reason"] == "checkpoint_not_ancestor"
    assert result["status"] == "mismatch"


def test_complete_pagination_matches_without_following_response_urls():
    extra = [f"{index:040x}" for index in range(1, 100)]
    chain = [commit(CHECKPOINT_SHA, BASE)]
    for sha in extra:
        chain.append(commit(sha, chain[-1]["sha"]))
    link = f'<{API_ORIGIN}/repositories/{REPOSITORY_ID}/pulls/4/commits?page=2&per_page=100>; rel="next"'
    pages = {1: Response(chain, link), 2: Response([commit(HEAD_SHA, extra[-1])])}
    client = FixtureClient(metadata=pull(commits=101), pages=pages)
    assert verify(client)["status"] == "match"
    assert client.calls == ["pull", 1, 2, "pull"]


@pytest.mark.parametrize(
    "bad_link",
    [
        None,
        '<https://example.test/other?per_page=100&page=2>; rel="next"',
        f'<{API_ORIGIN}{PULL_PATH}?per_page=100&page=2>; rel="next"',
        f'<{API_ORIGIN}{COMMITS_PATH}?per_page=100&page=3>; rel="next"',
        f'<{API_ORIGIN}{COMMITS_PATH}?per_page=100&page=2&other=1>; rel="next"',
    ],
)
def test_incomplete_or_untrusted_link_never_triggers_a_second_fetch(bad_link):
    rows = [commit(f"{index:040x}") for index in range(1, 101)]
    client = FixtureClient(metadata=pull(commits=101), pages={1: Response(rows, bad_link)})
    assert verify(client)["status"] == "unknown"
    assert client.calls == ["pull", 1]


@pytest.mark.parametrize("count", [None, -1, True, 0, 251])
def test_unusable_reported_count_does_not_allow_a_partial_pass(count):
    client = FixtureClient(metadata=pull(commits=count))
    assert verify(client)["status"] == "unknown"
    assert client.calls == ["pull"]


def message(**headers):
    result = Message()
    for key, value in headers.items():
        result[key.replace("_", "-")] = value
    return result


class MemoryResponse(io.BytesIO):
    def __init__(self, url, body, headers=None):
        super().__init__(body)
        self.url = url
        self.status = 200
        self.headers = headers or message()

    def geturl(self):
        return self.url


def test_http_transport_builds_anonymous_fixed_get_requests(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", PRIVATE_MARKER)
    monkeypatch.setenv("HTTPS_PROXY", f"http://{PRIVATE_MARKER}@example.test")
    client = AnonymousGitHub()
    urls = []

    def open_request(request, *, timeout):
        assert request.get_method() == "GET"
        assert request.get_header("Authorization") is None
        assert request.get_header("Cookie") is None
        assert not request.has_proxy()
        assert timeout > 0
        urls.append(request.full_url)
        body = (
            pull()
            if request.full_url.endswith(PULL_PATH)
            else [
                commit(CHECKPOINT_SHA, BASE),
                commit(HEAD_SHA, CHECKPOINT_SHA),
            ]
        )
        return MemoryResponse(request.full_url, json.dumps(body).encode())

    monkeypatch.setattr(client._opener, "open", open_request)
    assert verify(client)["status"] == "match"
    assert urls == [
        API_ORIGIN + PULL_PATH,
        API_ORIGIN + COMMITS_PATH + "?per_page=100&page=1",
        API_ORIGIN + PULL_PATH,
    ]


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (TimeoutError(PRIVATE_MARKER), "timeout"),
        (URLError(TimeoutError(PRIVATE_MARKER)), "timeout"),
        (URLError(PRIVATE_MARKER), "network_unavailable"),
        (
            HTTPError(
                API_ORIGIN, 302, PRIVATE_MARKER, message(Location="https://example.test"), None
            ),
            "redirect_rejected",
        ),
        (HTTPError(API_ORIGIN, 429, PRIVATE_MARKER, message(), None), "rate_limited"),
        (
            HTTPError(API_ORIGIN, 403, PRIVATE_MARKER, message(X_RateLimit_Remaining="0"), None),
            "rate_limited",
        ),
        (
            HTTPError(API_ORIGIN, 404, PRIVATE_MARKER, message(), None),
            "public_evidence_unavailable",
        ),
    ],
)
def test_network_failures_are_unknown_and_redacted(failure, reason, monkeypatch):
    client = AnonymousGitHub()

    def fail(*args, **kwargs):
        raise failure

    monkeypatch.setattr(client._opener, "open", fail)
    result = verify(client)
    assert (result["status"], result["reason"]) == ("unknown", reason)
    assert PRIVATE_MARKER not in json.dumps(result)


@pytest.mark.parametrize("body", [b'{"number":', b'{"number":4,"number":4}', b'{"number":NaN}'])
def test_invalid_json_is_unknown(body, monkeypatch):
    client = AnonymousGitHub()

    def read(request, *, timeout):
        return MemoryResponse(request.full_url, body)

    monkeypatch.setattr(client._opener, "open", read)
    assert verify(client)["reason"] == "malformed_response"


def test_redirect_handler_disables_following_redirects():
    client = AnonymousGitHub()
    handler = next(
        handler for handler in client._opener.handlers if hasattr(handler, "redirect_request")
    )
    assert handler.redirect_request(None, None, 302, None, None, "https://example.test") is None
