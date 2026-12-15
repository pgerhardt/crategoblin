"""Bought: a record the person took home (pmg, 2026-12-15: "Pulls it from the store
inventory. Puts it in our own").

One row per record seen (job and moment, as ratings are kept), with the price paid and the
day. A bought record leaves Finds and its visit's list; Search still finds it, marked. My
records (/mine) lists them all. What it was called and worth when bought is kept beside it,
so the row outlives a deleted crate or a re-run that names the moment differently.
Only the person's own word: who may be believed when many people report is not built
(docs/bought-2026-12-15.md).
"""
from __future__ import annotations

import time
from datetime import datetime

from crategoblin.web.stores import store_name

SCHEMA = """
create table if not exists bought (
  owner text not null, job text not null, rkey text not null,
  price real,                        -- paid, if they said
  at real not null, visit text not null default '', store text not null default '',
  kind text, id text, artist text, title text, value real,
  primary key (owner, job, rkey));
"""
COLS = ("job", "rkey", "price", "at", "visit", "store", "kind", "id", "artist", "title", "value")


def parse_price(s: str, most: float) -> float | None:
    """"$0.50", ".5" or "" (not said: None). ValueError for anything else."""
    s = s.strip().removeprefix("$").strip()
    if not s:
        return None
    if "," in s and "." not in s:
        s = s.replace(",", ".")
    v = float(s)
    if not 0 <= v <= most:  # nan fails this too
        raise ValueError(f"a price from 0 to {most:g}")
    return round(v, 2)


def worth(r: dict) -> float | None:
    """What a record counts for in a total: never an unsure name's price, nor one seller's
    asking price."""
    return None if r.get("check") or r.get("thin") else r.get("value")


def pressings(r: dict, most: int = 4) -> list[str]:
    """The releases a record is, when that much is known (not just the album)."""
    if r.get("check"):
        return []
    ids = [r.get("fixed_release")] if r.get("fixed_release") else (
        r.get("pressing_ids") or ([r.get("id")] if r.get("kind") == "release" else []))
    return [str(i) for i in ids if i][:most]


def paid(b: dict) -> str:
    return f"${b['price']:,.2f}" if b.get("price") is not None else ""


def said(b: dict) -> str:
    """'Bought by you, $0.50, Dec 15'."""
    return ", ".join(x for x in ("Bought by you", paid(b), b["day"]) if x)


class Bought:
    def __init__(self, store, cfg: dict | None = None):
        self.db, self._lock = store.db, store._lock
        self.cfg = cfg or {}
        self.grade = str(self.cfg.get("grade", "VG"))
        self.most = float(self.cfg.get("max_price", 10000))
        with self._lock:
            self.db.executescript(SCHEMA)
            self.db.commit()

    def usual(self, owner: str, store: str, kind: str) -> float | None:
        """The store's usual price for an LP or a 45 ([[bought.usual]])."""
        at = store_name(store)
        for u in self.cfg.get("usual") or []:
            if at and at.startswith(store_name(u.get("store", "-"))):
                return u.get("s45" if kind == "45" else "lp")
        return None

    def save(self, owner: str, job: str, rkey: str, price: float | None, r: dict,
             visit: str = "", store: str = "") -> None:
        """Bought today; saying it again changes the price and keeps the day."""
        with self._lock:
            was = self.db.execute("select at from bought where owner = ? and job = ? and rkey = ?",
                                  (owner, job, rkey)).fetchone()
            self.db.execute(
                "insert or replace into bought values (?,?,?,?,?,?,?,?,?,?,?,?)",
                (owner, job, rkey, price, was[0] if was else time.time(), visit, store,
                 r.get("kind"), str(r.get("id") or ""), r.get("artist"), r.get("title"), worth(r)))
            self.db.commit()

    def undo(self, owner: str, job: str, rkey: str) -> None:
        with self._lock:
            self.db.execute("delete from bought where owner = ? and job = ? and rkey = ?",
                            (owner, job, rkey))
            self.db.commit()

    def all(self, owner: str) -> dict[tuple[str, str], dict]:
        """(job, rkey) -> what was said, latest first."""
        with self._lock:
            rows = self.db.execute(f"select {', '.join(COLS)} from bought where owner = ? "
                                   "order by at desc", (owner,)).fetchall()
        out = {}
        for row in rows:
            b = dict(zip(COLS, row, strict=True))
            d = datetime.fromtimestamp(b["at"])
            b["day"] = f"{d:%b} {d.day}"
            b["said"], b["paid"] = said(b), paid(b)
            out[b["job"], b["rkey"]] = b
        return out


def totals(rows: list[dict]) -> dict:
    """Paid and worth over My records' rows, and how many each is known for."""
    cost = [x["b"]["price"] for x in rows if x["b"]["price"] is not None]
    val = [x["worth"] for x in rows if x["worth"] is not None]
    return {"n": len(rows), "paid": sum(cost), "n_paid": len(cost),
            "worth": sum(val), "n_worth": len(val)}
