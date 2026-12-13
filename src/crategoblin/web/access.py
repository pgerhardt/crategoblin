"""Trust only Cloudflare Access when the app is online.

Cloudflare Access signs in the visitor and forwards each request with a signed token in
the Cf-Access-Jwt-Assertion header. With [web] require_access = true, every request must
carry a token that is signed by one of the team's current keys (fetched from
https://TEAM/cdn-cgi/access/certs), issued by the team, meant for this application (its
AUD tag) and not expired; the email in it says whose jobs these are. A request that
reaches the port some other way, without a valid token, gets 403.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.request
from collections.abc import Callable

HEADER = "Cf-Access-Jwt-Assertion"
CertsFetch = Callable[[str], dict]


def urllib_certs(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "crategoblin"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


class AccessError(Exception):
    pass


class Access:
    def __init__(self, team_domain: str, aud: str, cache_minutes: float = 60,
                 fetch: CertsFetch = urllib_certs, clock: Callable[[], float] = time.time,
                 services: dict[str, str] | None = None):
        if not team_domain or not aud:
            raise ValueError("[web] access_team_domain and access_aud are required "
                             "when require_access is true")
        self.issuer = f"https://{team_domain.removeprefix('https://').rstrip('/')}"
        self.aud, self.fetch, self.clock = aud, fetch, clock
        # an Access service token (the iPhone app) signs in as the person it belongs to:
        # its Client ID ("common_name" in the token) -> that person's email
        self.services = {k: v.lower() for k, v in (services or {}).items()}
        self.ttl = cache_minutes * 60
        self._keys: dict[str, object] = {}
        self._at = -1e18
        self._lock = threading.Lock()

    def _key(self, kid: str, refresh: bool = False):
        from jwt.algorithms import RSAAlgorithm

        with self._lock:
            if refresh or self.clock() - self._at > self.ttl or kid not in self._keys:
                data = self.fetch(f"{self.issuer}/cdn-cgi/access/certs")
                self._keys = {k["kid"]: RSAAlgorithm.from_jwk(json.dumps(k))
                              for k in data.get("keys", []) if k.get("kid")}
                self._at = self.clock()
            return self._keys.get(kid)

    def verify(self, token: str | None) -> str:
        """The signed-in email, or AccessError."""
        import jwt

        if not token:
            raise AccessError("no Access token")
        try:
            kid = jwt.get_unverified_header(token).get("kid", "")
            key = self._key(kid)
            if key is None:
                raise AccessError("unknown signing key")
            claims = jwt.decode(token, key, algorithms=["RS256"], audience=self.aud,
                                issuer=self.issuer, options={"require": ["exp", "iat"]})
        except jwt.PyJWTError as e:
            raise AccessError(type(e).__name__) from None
        email = str(claims.get("email") or "")
        if not email and claims.get("common_name") in self.services:
            return self.services[claims["common_name"]]
        if not email:
            raise AccessError("token has no email")
        return email.lower()
