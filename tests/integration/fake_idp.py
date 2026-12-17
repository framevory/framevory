import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import respx
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

ISSUER = "https://idp.example.test"
CLIENT_ID = "framevory"
CLIENT_SECRET = "fake-idp-client-secret"


@dataclass
class PendingCode:
    """What the provider remembers between authorization and token exchange."""

    subject: str
    nonce: str
    challenge: str
    redirect_uri: str


@dataclass
class FakeIdp:
    """In-process OpenID provider served through respx; tamper alters issued tokens."""

    key: rsa.RSAPrivateKey = field(
        default_factory=lambda: rsa.generate_private_key(public_exponent=65537, key_size=2048)
    )
    kid: str = "key-1"
    tamper: str | None = None
    codes: dict[str, PendingCode] = field(default_factory=dict)

    def install(self, router: respx.MockRouter) -> None:
        """Serve discovery, keys and the token endpoint."""
        router.get(f"{ISSUER}/.well-known/openid-configuration").respond(
            json={
                "issuer": ISSUER,
                "authorization_endpoint": f"{ISSUER}/authorize",
                "token_endpoint": f"{ISSUER}/token",
                "jwks_uri": f"{ISSUER}/jwks",
                "token_endpoint_auth_methods_supported": ["client_secret_basic"],
            }
        )
        public = json.loads(RSAAlgorithm.to_jwk(self.key.public_key()))
        public.update(kid=self.kid, use="sig", alg="RS256")
        router.get(f"{ISSUER}/jwks").respond(json={"keys": [public]})
        router.post(f"{ISSUER}/token").mock(side_effect=self._token)

    def authorize(self, authorization_url: str, subject: str) -> tuple[str, str]:
        """Act as the user signing in at the provider; return the code and state."""
        query = {
            key: values[0] for key, values in parse_qs(urlparse(authorization_url).query).items()
        }
        assert query["client_id"] == CLIENT_ID
        assert query["code_challenge_method"] == "S256"
        code = secrets.token_urlsafe(16)
        self.codes[code] = PendingCode(
            subject, query["nonce"], query["code_challenge"], query["redirect_uri"]
        )
        return code, query["state"]

    def _token(self, request: httpx.Request) -> httpx.Response:
        """Exchange a code for an ID token after checking client and PKCE verifier."""
        form = {key: values[0] for key, values in parse_qs(request.content.decode()).items()}
        expected_auth = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
        pending = self.codes.pop(form.get("code", ""), None)
        if (
            request.headers.get("authorization") != f"Basic {expected_auth}"
            or pending is None
            or form.get("redirect_uri") != pending.redirect_uri
            or _challenge(form.get("code_verifier", "")) != pending.challenge
        ):
            return httpx.Response(400, json={"error": "invalid_grant"})
        return httpx.Response(200, json={"id_token": self._id_token(pending)})

    def _id_token(self, pending: PendingCode) -> str:
        """Sign an ID token, altered according to the tamper mode."""
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "sub": pending.subject,
            "aud": CLIENT_ID,
            "iat": now,
            "exp": now + 300,
            "nonce": pending.nonce,
        }
        key: Any = self.key
        algorithm = "RS256"
        match self.tamper:
            case "nonce":
                claims["nonce"] = "another-nonce"
            case "audience":
                claims["aud"] = "another-client"
            case "issuer":
                claims["iss"] = "https://evil.example.test"
            case "expired":
                claims["exp"] = now - 3600
            case "signature":
                key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            case "hs256":
                algorithm = "HS256"
                key = "attacker-chosen-shared-secret-of-32-bytes"
        return jwt.encode(claims, key, algorithm=algorithm, headers={"kid": self.kid})


def _challenge(verifier: str) -> str:
    """Return the S256 PKCE challenge for a verifier."""
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
