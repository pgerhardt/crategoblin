"""Read-only Discogs API client: token auth, a request-rate limit, an on-disk cache.

Only GET requests are made; nothing writes to the account. Responses are cached as JSON
under data/ (one file per URL) so a second run makes no requests. The token comes from
DISCOGS_TOKEN (loaded from .env) and is never logged or written to the cache.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

API = "https://api.discogs.com"
USER_AGENT = "record-prices/0.1"  # generic: no names, accounts or contacts

# fetch(url, headers) -> (status, headers, body bytes)
Fetch = Callable[[str, dict], tuple[int, dict, bytes]]


class DiscogsError(Exception):
    def __init__(self, status: int, path: str, message: str = ""):
        super().__init__(f"Discogs {status} for {path}" + (f": {message}" if message else ""))
        self.status = status


def urllib_fetch(url: str, headers: dict) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read() or b""
    except (urllib.error.URLError, OSError) as e:  # timeout, reset: retried like a 5xx
        return 599, {}, json.dumps({"message": f"network: {type(e).__name__}"}).encode()


class Client:
    def __init__(self, cfg: dict, cache_dir: Path, token: str | None = None,
                 fetch: Fetch | None = None, sleep: Callable[[float], None] = time.sleep,
                 auth: Callable[[], dict] | None = None):
        self.cfg = cfg
        self.auth = auth  # a person's OAuth header (price/peruser.py) in place of the token
        self.cache_dir = cache_dir
        self.token = token if token is not None else os.environ.get("DISCOGS_TOKEN", "")
        self.fetch = fetch or urllib_fetch
        self.sleep = sleep
        self.requests = 0
        self.cache_hits = 0
        self._last = 0.0
        self._remaining: int | None = None
        self.local = None  # identify.details.Local: release details from the dump

    def _cache_path(self, path: str) -> Path:
        h = hashlib.sha1(path.encode()).hexdigest()[:16]
        return self.cache_dir / f"{path.strip('/').split('/')[0]}_{h}.json"

    def cache_days(self, path: str) -> float:
        """How long an answer is reused: [discogs.cache_days_for] by request kind (ids
        written {id}, e.g. "/marketplace/stats/{id}"), else [discogs] cache_days."""
        kind = re.sub(r"/\d+", "/{id}", path.split("?")[0])
        return float((self.cfg.get("cache_days_for") or {}).get(kind, self.cfg["cache_days"]))

    def _wait(self) -> None:
        """Keep under the limit: a fixed gap between requests, a shorter one while the
        X-Discogs-Ratelimit-Remaining header shows plenty of room in the moving window,
        and a pause when it says the window is nearly used."""
        gap = 60.0 / self.cfg["requests_per_minute"]
        burst = self.cfg.get("burst_above")
        if burst and self._remaining is not None and self._remaining > burst:
            gap = self.cfg.get("burst_gap_seconds", 0.25)  # the window has room: go faster
        if self._remaining is not None and self._remaining <= self.cfg["min_remaining"]:
            gap = max(gap, self.cfg["backoff_seconds"])
        wait = self._last + gap - time.monotonic()
        if wait > 0:
            self.sleep(wait)

    def get(self, path: str, params: dict | None = None, max_age_days: float | None = None
            ) -> dict:
        """GET a JSON resource, from the cache when fresh. 4xx answers are cached too
        (as {"_status": n, ...}) so a refused endpoint is not asked again."""
        if params:
            path = path + "?" + urllib.parse.urlencode(sorted(params.items()))
        cache = self._cache_path(path)
        age = self.cache_days(path) if max_age_days is None else max_age_days
        if cache.exists():
            d = json.loads(cache.read_text())
            if time.time() - d.get("_fetched", 0) < age * 86400:
                self.cache_hits += 1
                return self._unwrap(d, path)
        if not self.token and self.auth is None:
            raise DiscogsError(0, path, "DISCOGS_TOKEN is not set")
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json",
                   **(self.auth() if self.auth is not None
                      else {"Authorization": f"Discogs token={self.token}"})}
        for attempt in range(self.cfg["retries"] + 1):
            self._wait()
            status, rh, body = self.fetch(API + path, headers)
            self._last = time.monotonic()
            self.requests += 1
            rem = {k.lower(): v for k, v in rh.items()}.get("x-discogs-ratelimit-remaining")
            self._remaining = int(rem) if rem and str(rem).isdigit() else None
            if status == 429 or status >= 500:
                self.sleep(self.cfg["backoff_seconds"] * (attempt + 1))
                continue
            break
        try:
            data = json.loads(body or b"{}")
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {"items": data}
        record = {**data, "_fetched": time.time(), "_status": status}
        if status < 500 and status != 429:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(record))
        return self._unwrap(record, path)

    @staticmethod
    def _unwrap(d: dict, path: str) -> dict:
        status = d.get("_status", 200)
        if status >= 400:
            raise DiscogsError(status, path.split("?")[0], str(d.get("message", ""))[:120])
        return {k: v for k, v in d.items() if not k.startswith("_")}

    # ---- endpoints (all read-only) -------------------------------------------------

    def identity_username(self) -> str:
        return self.get("/oauth/identity", max_age_days=365)["username"]

    def master(self, master_id: int | str) -> dict:
        return self.get(f"/masters/{master_id}")

    def details(self, release_id: int | str) -> dict:
        """A release's formats, tracks, identifiers and labels: from the dump's side table
        when it has the release (no request), else the API's full answer. Never market data:
        use release() for prices, have / want or ratings."""
        d = self.local.release(release_id) if self.local is not None else None
        return d if d is not None else self.release(release_id)

    def release(self, release_id: int | str) -> dict:
        return self.get(f"/releases/{release_id}")

    def fresh(self, path: str) -> bool:
        """A cached answer for this path young enough to be used (no request)."""
        f = self._cache_path(path)
        if not f.exists():
            return False
        try:
            at = json.loads(f.read_text()).get("_fetched", 0)
        except ValueError:
            return False
        return time.time() - at < self.cache_days(path) * 86400

    def marketplace_stats(self, release_id: int | str) -> dict:
        """Lowest asking price and copies for sale of one release. With [discogs]
        stats_from_release, from GET /releases/{id} (the same two numbers, checked equal on
        251 releases on 2026-12-14), so a pressing that is also rated or described costs
        one request, not two; kept as fresh as a stats answer. A fresh stats answer
        already cached is used as is."""
        stats = f"/marketplace/stats/{release_id}"
        if not self.cfg.get("stats_from_release") or self.fresh(stats):
            return self.get(stats)
        r = self.get(f"/releases/{release_id}", max_age_days=self.cache_days(stats))
        lp = r.get("lowest_price")
        return {"lowest_price": ({"value": lp, "currency": self.cfg.get("currency", "USD")}
                                 if lp is not None else None),
                "num_for_sale": int(r.get("num_for_sale") or 0),
                "blocked_from_sale": bool(r.get("blocked_from_sale"))}

    def price_suggestions(self, release_id: int | str) -> dict:
        return self.get(f"/marketplace/price_suggestions/{release_id}")

    def wantlist(self, username: str) -> list[dict]:
        """Every entry of the user's want list (paged, cached for a day)."""
        out, page = [], 1
        while True:
            d = self.get(f"/users/{urllib.parse.quote(username)}/wants",
                         {"page": page, "per_page": 100}, max_age_days=1)
            out += d.get("wants", [])
            if page >= d.get("pagination", {}).get("pages", 1):
                return out
            page += 1


def details(client, release_id) -> dict:
    """client.details() where the client has it (a recorder or a test double may not)."""
    f = getattr(client, "details", None)
    return f(release_id) if f is not None else client.release(release_id)


CLIENT = Client  # the class itself, kept when Client is swapped for a factory (cli._resident)
