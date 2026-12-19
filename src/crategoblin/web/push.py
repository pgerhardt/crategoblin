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
from crategoblin.web.variants import NOTABLE
from crategoblin.web.words import W

TIERS = ["black", "bronze", "silver", "gold", "platinum", "legendary", "mythic"]

SCHEMA = """
create table if not exists push (
  endpoint text primary key, owner text not null, sub text not null, at real not null);
create table if not exists alerted (job text primary key, at real not null);
create table if not exists alert_log (
  owner text not null, at real not null, title text not null, body text not null,
  url text not null);
create index if not exists alert_log_owner on alert_log (owner, at);
create table if not exists settings (
  owner text not null, name text not null, value text not null, at real not null,
  primary key (owner, name));
"""
# what can send a phone alert (Settings page): (name, label, on by default)
KINDS = [("gold", W["a_gold"], True),
         ("quest", W["a_wantlist"], True),
         ("pressing", W["a_pressing"] + " (a dearer pressing at that tier or up)", True),
         ("wanted", W["a_demand"] + " (many want it, few have it)", False),
         *((k, W[f"a_{k}"] + " (on the record itself)", False) for k in NOTABLE),
         ("keeper", W["a_essentials"] + " (worth owning for the music)", False)]
DEFAULTS = {k: on for k, _, on in KINDS}
Send = Callable[[dict, str], int]  # (subscription, payload json) -> HTTP status


def rank(tier: str | None) -> int:
    return TIERS.index(tier) if tier in TIERS else -1


def wanted(r: dict) -> bool:
    """A want-list hit that counts as a find: a sure match, or one in "check these" whose
    name was read on the cover (an unsure name alone never raises a want-list alarm)."""
    return bool(r.get("quest")) and (not r.get("check") or r.get("name_read") is True)


def why_alert(r: dict, min_tier: str, on: dict[str, bool], keeper_min: float) -> str:
    """Which switched-on kind of find this record is ('' for none). Sure matches only,
    apart from a want-list hit whose name was read on the cover (see wanted)."""
    if on.get("quest", True) and wanted(r):
        return W["b_wantlist"]
    if r.get("check"):  # an unsure name: its claimed price still alerts, said unsure
        if (on.get("gold", True) and not r.get("thin") and not r.get("set_missing")
                and rank(r.get("tier")) >= rank(min_tier)):
            return "UNSURE"
        return ""
    if (on.get("pressing", True) and r.get("upside_clears") and r.get("check_pressing")
            and r.get("value_upside")):  # upside.annotate marks it
        return "pressing"
    if (on.get("gold", True) and not r.get("thin") and not r.get("set_missing")
            and rank(r.get("tier")) >= rank(min_tier)):
        return "FLIP" if r.get("flip") else "money"
    if on.get("wanted") and r.get("mw_hot") and not r.get("check_pressing"):
        return W["b_demand"]
    for v in r.get("variants") or []:  # on this very record; "possible" never alerts
        if v["state"] == "flag" and on.get(v["kind"]):
            return v["label"].upper()
    if on.get("keeper") and (r.get("keeper") or 0) >= keeper_min:
        return W["essentials"].upper()
    return ""


def alert_for(recs: list[dict], min_tier: str, crate: str, on: dict[str, bool] | None = None,
              keeper_min: float = 3.0) -> dict | None:
    """What to say about a finished crate: its finds of the kinds switched on (`on`, the
    owner's Settings; by default finds at or above `min_tier` and want-list hits), or None
    when there are none."""
    on = {**DEFAULTS, **(on or {})}
    tagged = [(r, why_alert(r, min_tier, on, keeper_min)) for r in recs]
    tagged = [(r, w) for r, w in tagged if w]
    if not tagged:
        return None
    # money and want-list finds lead; then the rest, dearest first
    tagged.sort(key=lambda rw: (rw[1] not in (W["b_wantlist"], "FLIP", "money", "pressing"),
                                -(rw[0].get("value") or 0)))
    good = [r for r, _ in tagged]
    top, why = tagged[0]
    from crategoblin.price.rank import money

    n = len(good)
    title = f"{crate}: {n} find{'s' if n > 1 else ''}"
    if why == "pressing":
        return {"title": title, "body": pressing_words(top)}
    tag = "" if why == "money" else " (unsure match)" if why == "UNSURE" else f" {why}"
    return {"title": title,
            "body": f"Best: {top.get('title')}, {top.get('artist')}, "
                    f"{money(top.get('value'))}{tag}"}


def pressing_words(r: dict) -> str:
    """'Check pressing: Firesides And Guitars, 1974 original $222 / 2014 reissue $11 ·
    sold-based VG': both editions."""
    from crategoblin.price.rank import money
    from crategoblin.web import upside

    if r.get("editions"):
        return f"{W['check_pressing']}: {r.get('title')}, {upside.line(r)}"
    return f"{W['check_pressing']}: {r.get('title')}, {money(r.get('value_upside'))}"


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

    def settings(self, owner: str) -> dict[str, bool]:
        """This person's alert switches, with the defaults for any not set."""
        with self._lock:
            rows = self.db.execute("select name, value from settings where owner = ?",
                                   (owner,)).fetchall()
        return {**DEFAULTS, **{n: v == "1" for n, v in rows if n in DEFAULTS}}

    def set(self, owner: str, values: dict[str, bool]) -> None:
        with self._lock:
            for n, v in values.items():
                if n in DEFAULTS:
                    self.db.execute("insert or replace into settings (owner, name, value, at) "
                                    "values (?, ?, ?, ?)", (owner, n, "1" if v else "0",
                                                            time.time()))
            self.db.commit()

    def pref(self, owner: str, name: str, default: str = "") -> str:
        """One other setting of this person's (Settings > Pressings)."""
        with self._lock:
            row = self.db.execute("select value from settings where owner = ? and name = ?",
                                  (owner, name)).fetchone()
        return row[0] if row else default

    def set_pref(self, owner: str, name: str, value: str) -> None:
        with self._lock:
            self.db.execute("insert or replace into settings (owner, name, value, at) "
                            "values (?, ?, ?, ?)", (owner, name, value, time.time()))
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

    def claim(self, keys: list[str]) -> list[str]:
        """Of these alert keys (a job id, or 'job:kind:id' for one live record), the ones
        not alerted before, now marked as alerted."""
        new = []
        with self._lock:
            for k in keys:
                if not self.db.execute("select 1 from alerted where job = ?", (k,)).fetchone():
                    self.db.execute("insert into alerted (job, at) values (?, ?)",
                                    (k, time.time()))
                    new.append(k)
            self.db.commit()
        return new

    def claimed(self, prefix: str) -> set[str]:
        with self._lock:
            return {r[0] for r in self.db.execute(
                "select job from alerted where job like ?", (prefix + "%",))}

    def notify_once(self, job_id: str, owner: str, msg: dict) -> int:
        """Send `msg` to every phone of this person, once per job; returns phones
        reached. A phone that has unsubscribed (404 / 410) is forgotten."""
        if not self.claim([job_id]):
            return 0
        return self.send_all(owner, msg)

    def log(self, owner: str, msg: dict) -> None:
        """Every alert is kept, phone or not: the Settings page lists the latest, and the
        native app shows them as its own notifications (recent)."""
        with self._lock:
            self.db.execute("insert into alert_log (owner, at, title, body, url) "
                            "values (?, ?, ?, ?, ?)",
                            (owner, time.time(), str(msg.get("title") or ""),
                             str(msg.get("body") or ""), str(msg.get("url") or "/")))
            self.db.commit()

    def recent(self, owner: str, since: float = 0.0, n: int = 50) -> list[dict]:
        """This person's alerts after `since` (epoch seconds), newest first."""
        with self._lock:
            rows = self.db.execute(
                "select at, title, body, url from alert_log where owner = ? and at > ? "
                "order by at desc limit ?", (owner, since, n)).fetchall()
        return [{"at": a, "title": t, "body": b, "url": u} for a, t, b, u in rows]

    def send_all(self, owner: str, msg: dict, keep: bool = True) -> int:
        if keep:
            self.log(owner, msg)
        with self._lock:
            subs = self.db.execute("select endpoint, sub from push where owner = ?",
                                   (owner,)).fetchall()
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

    def send_later(self, owner: str, msg: dict) -> None:
        threading.Thread(target=self.send_all, args=(owner, msg), daemon=True,
                         name="cg-push").start()


def read_ranked(path: Path) -> list[dict]:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return []
