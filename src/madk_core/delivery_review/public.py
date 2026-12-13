"""Fixed public comments route, including hosts requiring an HTTPS proxy."""

import json
from time import monotonic
from urllib.request import build_opener

from madk_core.assignment_inbox import MAX_BYTES, PAGE_SIZE, InboxError
from madk_core.review_inbox import REPO, NoRedirect


def comments(issue):
    def read(page, deadline):
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise InboxError("timeout")
        url = f"https://api.github.com/repos/{REPO}/issues/{issue}/comments"
        with build_opener(NoRedirect).open(
            f"{url}?per_page={PAGE_SIZE}&page={page}", timeout=min(8, remaining)
        ) as response:
            raw = response.read(MAX_BYTES + 1)
            if (
                response.status != 200
                or len(raw) > MAX_BYTES
                or monotonic() >= deadline
                or response.headers.get("Content-Length") not in (None, str(len(raw)))
            ):
                raise InboxError("incomplete_page")
            return json.loads(raw), response.headers.get("Link")

    return read
