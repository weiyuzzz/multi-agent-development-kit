"""One configured OpenID Connect issuer, authorization code + S256, RS256 only."""

import base64
import hashlib
import secrets
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit

import jwt
import requests


def https_url(value: str) -> str:
    url = urlsplit(value)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.query
        or url.fragment
        or "\\" in value
        or not value.isascii()
        or any(ord(char) <= 32 for char in value)
    ):
        raise ValueError("Invalid HTTPS endpoint")
    return value


def _fetch(url, **kwargs):
    with requests.Session() as client:
        client.trust_env = False
        response = client.request(
            "POST" if "data" in kwargs else "GET",
            https_url(url),
            timeout=(3, 6),
            allow_redirects=False,
            **kwargs,
        )
        if response.status_code != 200:
            raise ValueError("Provider unavailable")
        return response.json()


@dataclass(frozen=True)
class Flow:
    state: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    nonce: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    verifier: str = field(default_factory=lambda: secrets.token_urlsafe(48), repr=False)


@dataclass(frozen=True)
class Provider:
    issuer: str
    client_id: str
    secret: str = field(repr=False)
    authorization: str
    token: str
    jwks: str
    require_mfa: bool = False

    @classmethod
    def discover(cls, issuer, client_id, secret, *, require_mfa=False):
        if not client_id or not secret:
            raise ValueError("Missing client configuration")
        doc = _fetch(https_url(issuer).rstrip("/") + "/.well-known/openid-configuration")
        if (
            doc["issuer"] != issuer
            or "RS256" not in doc["id_token_signing_alg_values_supported"]
            or "S256" not in doc.get("code_challenge_methods_supported", [])
            or "client_secret_basic"
            not in doc.get("token_endpoint_auth_methods_supported", ["client_secret_basic"])
        ):
            raise ValueError("Incompatible issuer")
        return cls(
            issuer,
            client_id,
            secret,
            https_url(doc["authorization_endpoint"]),
            https_url(doc["token_endpoint"]),
            https_url(doc["jwks_uri"]),
            require_mfa,
        )

    def start(self, callback, flow):
        digest = hashlib.sha256(flow.verifier.encode()).digest()
        params = {
            "client_id": self.client_id,
            "response_type": "code",
            "scope": "openid",
            "redirect_uri": callback,
            "state": flow.state,
            "nonce": flow.nonce,
            "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
            "code_challenge_method": "S256",
            "prompt": "login",
        }
        return self.authorization + "?" + urlencode(params)

    def identify(self, callback, flow, code):
        token = _fetch(
            self.token,
            auth=(self.client_id, self.secret),
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": callback,
                "code_verifier": flow.verifier,
            },
        )["id_token"]
        header = jwt.get_unverified_header(token)
        keys = [
            key
            for key in _fetch(self.jwks)["keys"]
            if key.get("kid")
            and key["kid"] == header.get("kid")
            and key.get("kty") == "RSA"
            and key.get("use", "sig") == "sig"
            and key.get("alg", "RS256") == "RS256"
        ]
        if len(keys) != 1:
            raise ValueError("No unique signing key")
        public = jwt.PyJWK.from_dict(keys[0], algorithm="RS256").key
        claims = jwt.decode(
            token,
            public,
            algorithms=["RS256"],
            issuer=self.issuer,
            audience=self.client_id,
            options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"], "strict_aud": True},
        )
        if (
            claims["nonce"] != flow.nonce
            or claims.get("azp", self.client_id) != self.client_id
            or not isinstance(claims["sub"], str)
            or not claims["sub"]
        ):
            raise ValueError("Invalid identity")
        methods = claims.get("amr")
        if self.require_mfa and not (
            isinstance(methods, list)
            and all(isinstance(m, str) for m in methods)
            and "mfa" in methods
        ):
            raise ValueError("MFA evidence required")
        return claims["sub"]
