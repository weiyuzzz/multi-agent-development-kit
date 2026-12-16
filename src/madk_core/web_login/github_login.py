"""GitHub.com OAuth login only. Repository access belongs to a separate installation."""

import base64
import hashlib
from dataclasses import dataclass, field
from urllib.parse import urlencode

from .oidc import _fetch


@dataclass(frozen=True)
class GitHubLogin:
    client_id: str
    secret: str = field(repr=False)
    issuer = "https://github.com"

    def __post_init__(self):
        if not self.client_id.strip() or not self.secret.strip():
            raise ValueError("Missing GitHub login configuration")

    def start(self, callback, flow):
        digest = hashlib.sha256(flow.verifier.encode()).digest()
        params = {
            "client_id": self.client_id,
            "redirect_uri": callback,
            "state": flow.state,
            "scope": "",
            "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
            "code_challenge_method": "S256",
        }
        return self.issuer + "/login/oauth/authorize?" + urlencode(params)

    def identify(self, callback, flow, code):
        result = _fetch(
            self.issuer + "/login/oauth/access_token",
            headers={"Accept": "application/json"},
            data={
                "client_id": self.client_id,
                "client_secret": self.secret,
                "code": code,
                "redirect_uri": callback,
                "code_verifier": flow.verifier,
            },
        )
        if (
            "error" in result
            or result.get("scope") != ""
            or result["token_type"].lower() != "bearer"
            or not isinstance(result["access_token"], str)
            or not result["access_token"]
        ):
            raise ValueError("Expected an identity-only authorization")
        user = _fetch(
            "https://api.github.com/user",
            headers={
                "Authorization": "Bearer " + result["access_token"],
                "Accept": "application/vnd.github+json",
            },
        )
        if type(user["id"]) is not int or user["id"] <= 0 or user["type"] != "User":
            raise ValueError("Expected a GitHub user")
        return str(user["id"])
