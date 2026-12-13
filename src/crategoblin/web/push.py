"""Phone alerts when a crate turns up something good (Web Push, standard VAPID).

On an iPhone this works once the app is on the Home Screen (iOS 16.4 or later). The
signing key is CG_VAPID_KEY from .env when set, else one made on first use and kept in
[web] data_dir/vapid.pem (never in git). Without pywebpush installed alerts are off.
"""
from __future__ import annotations

import base64
import json
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

from crategoblin.web.store import Store

TIERS = ["black", "bronze", "silver", "gold", "platinum", "legendary", "mythic"]
SCHEMA = """
create table if not exists push (
  endpoint text primary key, owner text not null, sub text not null, at real not null);
create table if not exists alerted (job text primary key, at real not null);
"""
Send = Callable[[dict, str], int]  # (subscription, payload json) -> HTTP status


def rank(tier: str | None) -> int:
    return TIERS.index(tier) if tier in TIERS else -1


def wanted(r: dict) -> bool:
    """A want-list hit that counts as a find: a sure match, or one in "check these" whose
    name was read on the cover (an unsure name alone never raises a want-list alarm)."""
    return bool(r.get("quest")) and (not r.get("check") or r.get("name_read") is True)


def alert_for(recs: list[dict], min_tier: str, crate: str) -> dict | None:
    """What to say about a finished crate: its finds at or above `min_tier` (sure
    matches only; a want-list hit counts at any price), or None when there are none."""
    good = [r for r in recs if wanted(r) or not r.get("check") and not r.get("thin")
            and rank(r.get("tier")) >= rank(min_tier)]
    if not good:
        return None
    good.sort(key=lambda r: -(r.get("value") or 0))
    top = good[0]
    from crategoblin.price.rank import money

    tag = " WANT LIST" if top.get("quest") else " FLIP" if top.get("flip") else ""
    n = len(good)
    return {"title": f"{crate}: {n} find{'s' if n > 1 else ''}",
            "body": f"Best: {top.get('title')}, {top.get('artist')}, "
                    f"{money(top.get('value'))}{tag}"}


class Push:
    def __init__(self, store: Store, cfg: dict, send: Send | None = None):
        self.s, self.cfg = store, cfg
        self.db, self._lock = store.db, store._lock
        with self._lock:
            self.db.executescript(SCHEMA)
            self.db.commit()
        self._key = None
        self._send = send

    @property
    def on(self) -> bool:
        if not self.cfg.get("enabled", True):
            return False
        if self._send:
            return True
        try:
            import pywebpush  # noqa: F401
        except ImportError:
            return False
        return True

    def key(self):
        """The VAPID signing key (made and kept on first use)."""
        if self._key is None:
            from py_vapid import Vapid02

            env = os.environ.get("CG_VAPID_KEY", "").strip()
            pem = self.s.root / "vapid.pem"
            if env:
                self._key = Vapid02.from_string(env)
            elif pem.exists():
                self._key = Vapid02.from_file(str(pem))
            else:
                self._key = Vapid02()
                self._key.generate_keys()
                pem.touch(mode=0o600)
                self._key.save_key(str(pem))
        return self._key

    def public_key(self) -> str:
        """The key the browser subscribes with (base64url, uncompressed point)."""
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        raw = self.key().public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    def subscribe(self, owner: str, sub: dict) -> None:
        endpoint = str(sub.get("endpoint", ""))
        if not endpoint.startswith("https://") or not isinstance(sub.get("keys"), dict):
            raise ValueError("not a push subscription")
        with self._lock:
            self.db.execute("insert or replace into push (endpoint, owner, sub, at) "
                            "values (?, ?, ?, ?)", (endpoint, owner, json.dumps(sub),
                                                    time.time()))
            self.db.commit()

    def count(self, owner: str) -> int:
        with self._lock:
            return self.db.execute("select count(*) from push where owner = ?",
                                   (owner,)).fetchone()[0]

    def _deliver(self, sub: dict, payload: str) -> int:
        if self._send:
            return self._send(sub, payload)
        from pywebpush import WebPushException, webpush

        try:
            r = webpush(sub, payload, vapid_private_key=self.key(), timeout=10, ttl=3600,
                        vapid_claims={"sub": self.cfg.get("contact",
                                                          "https://crategoblin.com")})
            return r.status_code
        except WebPushException as e:
            return e.response.status_code if e.response is not None else 0

    def notify_once(self, job_id: str, owner: str, msg: dict) -> int:
        """Send `msg` to every phone of this person, once per job; returns phones
        reached. A phone that has unsubscribed (404 / 410) is forgotten."""
        with self._lock:
            if self.db.execute("select 1 from alerted where job = ?", (job_id,)).fetchone():
                return 0
            self.db.execute("insert into alerted (job, at) values (?, ?)",
                            (job_id, time.time()))
            subs = self.db.execute("select endpoint, sub from push where owner = ?",
                                   (owner,)).fetchall()
            self.db.commit()
        payload, reached = json.dumps(msg), 0
        for endpoint, sub in subs:
            status = self._deliver(json.loads(sub), payload)
            if status in (404, 410):
                with self._lock:
                    self.db.execute("delete from push where endpoint = ?", (endpoint,))
                    self.db.commit()
            elif 200 <= status < 300:
                reached += 1
        return reached

    def later(self, *args) -> None:
        """notify_once without holding up the caller (the push service may be slow)."""
        threading.Thread(target=self.notify_once, args=args, daemon=True,
                         name="cg-push").start()


def read_ranked(path: Path) -> list[dict]:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return []
