"""Bought: a record the person took home (pmg, 2026-12-15: "Pulls it from the store
inventory. Puts it in our own").

One row per record seen (job and moment, as ratings are kept), with the price paid and the
day. A bought record leaves Finds and its visit's list; Search still finds it, marked. My
records (/mine, web/mine.py) lists them all, with the records added by hand: those have no
crate, their job is OWN. What it was called and worth when bought is kept beside it,
so the row outlives a deleted crate or a re-run that names the moment differently.
Only the person's own word: who may be believed when many people report is not built
(docs/bought-2026-12-15.md).
"""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta

from crategoblin.web.stores import store_name

SCHEMA = """
create table if not exists bought (
  owner text not null, job text not null, rkey text not null,
  price real,                        -- paid, if they said
  at real not null, visit text not null default '', store text not null default '',
  kind text, id text, artist text, title text, value real,
  primary key (owner, job, rkey));
"""
# added since: when a hand-added record was entered, when a row was removed (kept, so Undo
# can bring it back), what tells the record (label, number, year), and whether the name was
# unsure when it was bought
EXTRA = {"added": "real", "removed": "real", "line": "text", "unsure": "integer"}
COLS = ("job", "rkey", "price", "at", "visit", "store", "kind", "id", "artist", "title", "value",
        *EXTRA)
OWN = "own"  # the "job" of a record added by hand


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


def parse_day(s: str) -> float:
    """"2026-12-15" as that day's noon; "" (not said) is 0. ValueError for anything else."""
    if not s.strip():
        return 0.0
    d = date.fromisoformat(s.strip())
    if not 1900 < d.year or d > date.today() + timedelta(days=1):
        raise ValueError("a day that has been")
    return datetime(d.year, d.month, d.day, 12).timestamp()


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
    return ", ".join(x for x in ("Yours" if b["job"] == OWN else "Bought by you", paid(b),
                                 b["day"]) if x)


def told(b: dict) -> str:
    """My records' line: 'Paid $0.50, Dec 15' / 'Price not said, Dec 15'."""
    return ", ".join(x for x in (f"Paid {paid(b)}" if paid(b) else "Price not said", b["day"]) if x)


class Bought:
    def __init__(self, store, cfg: dict | None = None):
        self.db, self._lock = store.db, store._lock
        self.cfg = cfg or {}
        self.grade = str(self.cfg.get("grade", "VG"))
        self.most = float(self.cfg.get("max_price", 10000))
        with self._lock:
            self.db.executescript(SCHEMA)
            have = {r[1] for r in self.db.execute("pragma table_info(bought)").fetchall()}
            for c, kind in EXTRA.items():
                if c not in have:
                    self.db.execute(f"alter table bought add column {c} {kind}")
            self.db.commit()

    def usual(self, owner: str, store: str, kind: str) -> float | None:
        """The store's usual price for an LP or a 45 ([[bought.usual]])."""
        at = store_name(store)
        for u in self.cfg.get("usual") or []:
            if at and at.startswith(store_name(u.get("store", "-"))):
                return u.get("s45" if kind == "45" else "lp")
        return None

    def save(self, owner: str, job: str, rkey: str, price: float | None, r: dict,
             visit: str = "", store: str = "", at: float | None = None, line: str = "") -> None:
        """Bought today (or `at`); saying it again changes the price and keeps the day."""
        with self._lock:
            was = self.db.execute("select at from bought where owner = ? and job = ? and rkey = ?",
                                  (owner, job, rkey)).fetchone()
            self.db.execute(
                f"insert or replace into bought (owner, {', '.join(COLS)}) "
                f"values ({', '.join('?' * (len(COLS) + 1))})",
                (owner, job, rkey, price, at if at is not None else was[0] if was else time.time(),
                 visit, store, r.get("kind"), str(r.get("id") or ""), r.get("artist"),
                 r.get("title"), worth(r), time.time(), None, line, int(bool(r.get("check")))))
            self.db.commit()

    def edit(self, owner: str, job: str, rkey: str, price: float | None, at: float,
             store: str) -> None:
        """Another price, day or place; the same day keeps its hour (the list's order)."""
        with self._lock:
            row = self.db.execute("select at from bought where owner = ? and job = ? and rkey = ?",
                                  (owner, job, rkey)).fetchone()
            if row and row[0] and at and date.fromtimestamp(row[0]) == date.fromtimestamp(at):
                at = row[0]
            self.db.execute("update bought set price = ?, at = ?, store = ? "
                            "where owner = ? and job = ? and rkey = ?",
                            (price, at, store, owner, job, rkey))
            self.db.commit()

    def undo(self, owner: str, job: str, rkey: str, gone: bool = True) -> None:
        """Off My records, or (gone=False) back on it as it was."""
        with self._lock:
            self.db.execute("update bought set removed = ? where owner = ? and job = ? and rkey = ?",
                            (time.time() if gone else None, owner, job, rkey))
            self.db.commit()

    def removed(self, owner: str, job: str, rkey: str) -> str:
        """The name of a row that was removed, "" when there is none."""
        with self._lock:
            row = self.db.execute("select coalesce(nullif(title, ''), 'a record') from bought where "
                                  "owner = ? and job = ? and rkey = ? and removed is not null",
                                  (owner, job, rkey)).fetchone()
        return row[0] if row else ""

    def all(self, owner: str) -> dict[tuple[str, str], dict]:
        """(job, rkey) -> what was said, latest first (no day said: by when it was added)."""
        with self._lock:
            rows = self.db.execute(f"select {', '.join(COLS)} from bought where owner = ? "
                                   "and removed is null order by case when at > 0 then at "
                                   "else coalesce(added, 0) end desc", (owner,)).fetchall()
        out = {}
        for row in rows:
            b = dict(zip(COLS, row, strict=True))
            d = datetime.fromtimestamp(b["at"])
            b["day"] = (f"{d:%b} {d.day}" + (f", {d.year}" if d.year != date.today().year else "")
                        if b["at"] else "")
            b["iso"] = f"{d:%Y-%m-%d}" if b["at"] else ""
            b["said"], b["paid"], b["told"] = said(b), paid(b), told(b)
            out[b["job"], b["rkey"]] = b
        return out


def totals(rows: list[dict]) -> dict:
    """Paid and worth over My records' rows, and how many each is known for."""
    cost = [x["b"]["price"] for x in rows if x["b"]["price"] is not None]
    val = [x["worth"] for x in rows if x["worth"] is not None]
    return {"n": len(rows), "paid": sum(cost), "n_paid": len(cost),
            "worth": sum(val), "n_worth": len(val)}
