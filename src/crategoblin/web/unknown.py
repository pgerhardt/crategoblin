"""Unknown covers (build plan, Milestone 11): records the app could not name, kept as
pictures and text so they can be named later and become training data for a cover model.

A person saves one from a record's details when it was read clearly but is "not found on
Discogs", or from the Review page after marking a row Incorrect. Kept per person:
- the best still of the record (the crop), and the straightened cover and the label zoom
  when the run has them, copied under the data folder (unknown/<id>/);
- what was read (artist, title, OCR text);
- optionally a Discogs release or master link, or a name typed in.
`cg unknown export` writes them all to data/unknown/ as images plus unknown.csv.

Naming a record from a saved unknown cover the next time it is seen is not switched on:
it needs an exact-enough match that has been measured first (see the notes), so for now
they are stored only.
"""
from __future__ import annotations

import re
import secrets
import shutil
import time
from pathlib import Path

SCHEMA = """
create table if not exists unknown (
  id text primary key,
  owner text not null,
  job text not null,
  t real not null,                 -- the record's moment in its video
  source text not null,            -- 'not found' (clear read, no Discogs match) or 'review'
  read_artist text not null default '',
  read_title text not null default '',
  read_text text not null default '',
  link_kind text not null default '',   -- 'release' or 'master' when a link was given
  link_id text not null default '',
  name text not null default '',        -- a name typed in
  files text not null default '',       -- kept pictures: still,cover,label
  created real not null,
  deleted_at real
);
create unique index if not exists unknown_once on unknown (owner, job, t);
"""
LINK = re.compile(r"discogs\.com/(?:[^/\s]+/)*?(release|master)s?/(\d+)", re.IGNORECASE)
FILES = ("still", "cover", "label")


def parse_link(text: str) -> tuple[str, str]:
    """('release'|'master', id) from a Discogs URL, 'r123' / 'm123' or a bare release
    number; ('', '') when there is none."""
    s = (text or "").strip()
    m = LINK.search(s)
    if m:
        return m.group(1).lower(), m.group(2)
    m = re.fullmatch(r"([rm])?(\d{1,10})", s, re.IGNORECASE)
    if m:
        return ("master" if (m.group(1) or "").lower() == "m" else "release"), m.group(2)
    return "", ""


class Unknowns:
    def __init__(self, store):
        self.store, self.db, self._lock = store, store.db, store._lock
        self.root = store.root / "unknown"
        with self._lock:
            self.db.executescript(SCHEMA)
            self.db.commit()

    def pictures(self, run: Path, crop: str) -> dict[str, Path]:
        """The pictures a run has of one record: the still, straightened cover, label."""
        if not crop or "/" in crop or ".." in crop:
            return {}
        stem = Path(crop).stem
        found = {"still": run / crop, "cover": run / "covers" / crop,
                 "label": run / "labels" / f"{stem}_r0.jpg"}
        return {k: p for k, p in found.items() if p.is_file()}

    def save(self, owner: str, job, rec: dict, source: str, name: str = "",
             link: str = "") -> str:
        """Keep this record as an unknown cover (once per record of a job; saving again
        updates the name and link). Returns its id."""
        t = round(float(rec["t"]), 1)
        with self._lock:
            row = self.db.execute("select id from unknown where owner = ? and job = ? "
                                  "and t = ?", (owner, job.id, t)).fetchone()
        if row:
            self.update(owner, row[0], name, link, restore=True)
            return row[0]
        uid = secrets.token_hex(6)
        pics = self.pictures(self.store.run_dir(job.id), rec.get("crop") or "")
        out = self.root / uid
        out.mkdir(parents=True, exist_ok=True)
        for k, p in pics.items():
            shutil.copy2(p, out / f"{k}.jpg")
        kind, lid = parse_link(link)
        with self._lock:
            self.db.execute(
                "insert into unknown (id, owner, job, t, source, read_artist, read_title, "
                "read_text, link_kind, link_id, name, files, created) "
                "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (uid, owner, job.id, t, source, str(rec.get("artist") or "")[:200],
                 str(rec.get("title") or "")[:200], str(rec.get("text") or "")[:2000],
                 kind, lid, (name or "").strip()[:200], ",".join(pics), time.time()))
            self.db.commit()
        return uid

    def update(self, owner: str, uid: str, name: str, link: str, restore: bool = False,
               remove: bool = False) -> bool:
        kind, lid = parse_link(link)
        with self._lock:
            cur = self.db.execute(
                "update unknown set name = ?, link_kind = ?, link_id = ?, deleted_at = "
                + ("?" if remove else "null" if restore else "deleted_at")
                + " where id = ? and owner = ?",
                ((name or "").strip()[:200], kind, lid,
                 *([time.time()] if remove else []), uid, owner))
            self.db.commit()
        return cur.rowcount == 1

    def get(self, owner: str, uid: str) -> dict | None:
        rows = self._rows("where id = ? and owner = ?", (uid, owner))
        return rows[0] if rows else None

    def of(self, owner: str) -> list[dict]:
        return self._rows("where owner = ? and deleted_at is null order by created desc",
                          (owner,))

    def saved(self, owner: str, job_id: str) -> dict[str, str]:
        """rkey ('12.3') -> unknown id, for the records of one job this person saved."""
        with self._lock:
            rows = self.db.execute("select t, id from unknown where owner = ? and job = ? "
                                   "and deleted_at is null", (owner, job_id)).fetchall()
        return {f"{t:.1f}": uid for t, uid in rows}

    def all(self, owner: str | None = None) -> list[dict]:
        return self._rows("where deleted_at is null" + (" and owner = ?" if owner else "")
                          + " order by created", (owner,) if owner else ())

    def _rows(self, where: str, args: tuple) -> list[dict]:
        with self._lock:
            cur = self.db.execute(f"select * from unknown {where}", args)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def file(self, uid: str, kind: str) -> Path | None:
        if kind not in FILES or not re.fullmatch(r"[0-9a-f]{12}", uid):
            return None
        p = self.root / uid / f"{kind}.jpg"
        return p if p.is_file() else None


def export(store_root: Path, db, out: Path, owner: str | None = None) -> int:
    """Every kept unknown cover to `out`: <id>_still.jpg / _cover.jpg / _label.jpg and
    unknown.csv (no identities in it). Returns how many."""
    import csv

    class _S:  # the parts of Store that Unknowns needs
        pass

    s = _S()
    s.root, s.db = store_root, db
    import threading

    s._lock = threading.Lock()
    u = Unknowns(s)
    rows = u.all(owner)
    out.mkdir(parents=True, exist_ok=True)
    people: dict[str, str] = {}
    with (out / "unknown.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "person", "job", "t", "source", "read_artist", "read_title",
                    "read_text", "discogs_kind", "discogs_id", "discogs_url", "name",
                    "pictures", "saved"])
        for r in rows:
            pics = []
            for k in FILES:
                p = u.file(r["id"], k)
                if p:
                    shutil.copy2(p, out / f"{r['id']}_{k}.jpg")
                    pics.append(f"{r['id']}_{k}.jpg")
            url = (f"https://www.discogs.com/{r['link_kind']}/{r['link_id']}"
                   if r["link_id"] else "")
            person = people.setdefault(r["owner"], f"person {len(people) + 1}")
            w.writerow([r["id"], person, r["job"], r["t"], r["source"], r["read_artist"],
                        r["read_title"], r["read_text"], r["link_kind"], r["link_id"], url,
                        r["name"], " ".join(pics),
                        time.strftime("%Y-%m-%d %H:%M", time.localtime(r["created"]))])
    return len(rows)
