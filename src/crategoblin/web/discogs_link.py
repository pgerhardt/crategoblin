"""Link a person's own Discogs account (OAuth 1.0a), for per-person want lists later.

Off unless DISCOGS_CONSUMER_KEY and DISCOGS_CONSUMER_SECRET are in the environment (from
.env: a Discogs app that pmg creates at discogs.com/settings/developers). Until a person
links, everything keeps using the box's personal token as before, and prices always do.

The flow (https://www.discogs.com/developers/#page:authentication,header:authentication-oauth-flow):
1. POST /oauth/request_token (with our callback) -> a request token and secret;
2. the person approves on discogs.com/oauth/authorize?oauth_token=...;
3. Discogs sends them back to the callback with oauth_token and oauth_verifier;
4. POST /oauth/access_token -> their access token and secret (kept in jobs.db);
5. GET /oauth/identity -> their Discogs username.
Signatures are PLAINTEXT over HTTPS, as Discogs allows. Only reads are made with a
person's token (identity now; want list and collection later). Tokens and secrets are
never logged or shown; errors name the step and the HTTP status only.
"""
from __future__ import annotations

import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

API = "https://api.discogs.com"
AUTHORIZE = "https://www.discogs.com/oauth/authorize"
UA = "crategoblin/0.1"
# (method, url, headers, body) -> (status, text)
Transport = Callable[[str, str, dict, bytes], tuple[int, str]]
KEY, SECRET = "DISCOGS_CONSUMER_KEY", "DISCOGS_CONSUMER_SECRET"


class LinkError(Exception):
    pass


def http(method: str, url: str, headers: dict, body: bytes) -> tuple[int, str]:
    req = urllib.request.Request(url, data=body or None, method=method,
                                 headers={"User-Agent": UA, **headers})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, ""


def configured(env=os.environ) -> bool:
    return bool(env.get(KEY) and env.get(SECRET))


class Link:
    def __init__(self, env=os.environ, transport: Transport = http,
                 clock: Callable[[], float] = time.time):
        self.key, self.secret = env.get(KEY, ""), env.get(SECRET, "")
        self.transport, self.clock = transport, clock

    @property
    def on(self) -> bool:
        return bool(self.key and self.secret)

    def header(self, token: str = "", token_secret: str = "", **extra: str) -> dict:
        """The OAuth Authorization header (PLAINTEXT)."""
        p = {"oauth_consumer_key": self.key, "oauth_nonce": secrets.token_hex(16),
             "oauth_signature": f"{self.secret}&{token_secret}",
             "oauth_signature_method": "PLAINTEXT",
             "oauth_timestamp": str(int(self.clock())), "oauth_version": "1.0", **extra}
        if token:
            p["oauth_token"] = token
        return {"Authorization": "OAuth " + ", ".join(
            f'{k}="{urllib.parse.quote(v, safe="")}"' for k, v in sorted(p.items())),
            "Content-Type": "application/x-www-form-urlencoded"}

    def _call(self, step: str, method: str, url: str, headers: dict) -> str:
        if not self.on:
            raise LinkError("Discogs linking is not set up on this box")
        status, text = self.transport(method, url, headers, b"")
        if status != 200:
            raise LinkError(f"Discogs {step} failed (HTTP {status})")
        return text

    def _pair(self, step: str, text: str) -> tuple[str, str]:
        q = urllib.parse.parse_qs(text)
        token, secret = q.get("oauth_token", [""])[0], q.get("oauth_token_secret", [""])[0]
        if not token or not secret:
            raise LinkError(f"Discogs {step}: no token in the answer")
        return token, secret

    def start(self, callback: str) -> tuple[str, str, str]:
        """(request token, its secret, the URL to send the person to)."""
        text = self._call("request token", "POST", f"{API}/oauth/request_token",
                          self.header(oauth_callback=callback))
        token, secret = self._pair("request token", text)
        return token, secret, f"{AUTHORIZE}?oauth_token={urllib.parse.quote(token)}"

    def finish(self, token: str, secret: str, verifier: str) -> tuple[str, str, str]:
        """(username, access token, access secret) once the person approved."""
        text = self._call("access token", "POST", f"{API}/oauth/access_token",
                          self.header(token, secret, oauth_verifier=verifier))
        a_token, a_secret = self._pair("access token", text)
        ident = self._call("identity", "GET", f"{API}/oauth/identity",
                           self.header(a_token, a_secret))
        try:
            username = str(json.loads(ident).get("username") or "")
        except ValueError:
            username = ""
        if not username:
            raise LinkError("Discogs identity: no username in the answer")
        return username, a_token, a_secret
