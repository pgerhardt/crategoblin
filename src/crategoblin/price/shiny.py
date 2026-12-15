"""Shiny: an album has a pressing collectors look for (a hint to check, not a claim).

A "Shiny" pressing is a desirable variant of an album: cut by a noted engineer (RL =
Robert Ludwig, RVG = Rudy Van Gelder, Bernie Grundman, Doug Sax, Kevin Gray, Sterling
Sound ...), an audiophile label (MFSL, Analogue Productions ...), or a promo. The
pressing in the crate may or may not be that one: the details say what to look for in
the runout or on the label. It never raises a price and never sends an alert.

Built once from the Discogs releases dump into a side table (data/discogs/shiny.db,
`cg shiny-build`), vinyl only, so the catalog itself is not rebuilt:

    shiny(release_id, master_id, kind, detail, label, catno, year)
    kind: 'cut' (Lacquer Cut By / Mastered By credit), 'runout' (matrix text naming a
    cutter), 'audiophile' (label), 'promo' (format description)

Which names count is decided when reading ([shiny] in config.toml), so the list can
change without a rebuild; the build keeps every cut credit and broad runout tokens.
"""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable, Iterator
from pathlib import Path

# short tokens as etched (upper case); names in any case
RUNOUT = re.compile(r"\b(RL|RVG|BG|KG|TML|DMM|MFSL|QUIEX|PORKY|PECKO)\b|(?i:\b(van gelder|"
                    r"sterling|masterdisk|bellingham|calbi|mastered by)\b)")
AUDIOPHILE = ("mobile fidelity", "analogue productions", "classic records", "audio fidelity",
              "nautilus", "sheffield lab", "mofi", "speakers corner", "impex", "pure pleasure",
              "original recordings group", "music matters", "blue note tone poet",
              "acoustic sounds", "half speed", "direct disk", "crystal clear")
SCHEMA = """
CREATE TABLE IF NOT EXISTS shiny (release_id INTEGER, master_id INTEGER, kind TEXT,
    detail TEXT, label TEXT, catno TEXT, year INTEGER);
"""


def parse(path: Path) -> Iterator[tuple]:
    """Shiny rows for every vinyl release of a dump that has a master."""
    from crategoblin.identify.catalog import _DISAMBIG, _int, _records, _text, _year

    for r in _records(path, "release"):
        if not any(f.get("name") == "Vinyl" for f in r.iterfind("formats/format")):
            continue
        mid = _int(_text(r, "master_id"))
        if not mid:
            continue
        rid = int(r.get("id"))
        lab = r.find("labels/label")
        label = _DISAMBIG.sub("", lab.get("name") or "").strip() if lab is not None else ""
        catno = (lab.get("catno") or "").strip() if lab is not None else ""
        year = _year(_text(r, "released"))
        base = (rid, mid)
        tail = (label or None, catno or None, year)
        for a in r.iterfind("extraartists/artist"):
            role = (a.findtext("role") or "").lower()
            if "lacquer cut" in role or "mastered by" in role or role.startswith("mastered"):
                name = _DISAMBIG.sub("", (a.findtext("name") or "").strip())
                if name:
                    yield (*base, "cut", name[:80], *tail)
        for i in r.iterfind("identifiers/identifier"):
            v = (i.get("value") or "").strip()
            if (i.get("type") or "").startswith("Matrix") and RUNOUT.search(v):
                yield (*base, "runout", v[:80], *tail)
        low = label.lower()
        if any(a in low for a in AUDIOPHILE):
            yield (*base, "audiophile", label[:80], *tail)
        descs = {(d.text or "").strip().lower()
                 for d in r.iterfind("formats/format/descriptions/description")}
        if "promo" in descs or "test pressing" in descs:
            yield (*base, "promo", "test pressing" if "test pressing" in descs else "promo",
                   *tail)


def build(dump: Path, out: Path, rows: Iterable[tuple] | None = None,
          log=print) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    n, batch = 0, []
    for row in rows if rows is not None else parse(dump):
        batch.append(row)
        if len(batch) >= 50_000:
            con.executemany("INSERT INTO shiny VALUES (?,?,?,?,?,?,?)", batch)
            n += len(batch)
            batch.clear()
            if n % 500_000 == 0:
                log(f"shiny: {n:,} rows")
    con.executemany("INSERT INTO shiny VALUES (?,?,?,?,?,?,?)", batch)
    n += len(batch)
    con.execute("CREATE INDEX shiny_master ON shiny(master_id)")
    con.execute("CREATE INDEX shiny_release ON shiny(release_id)")
    con.commit()
    con.close()
    tmp.replace(out)
    log(f"shiny: {n:,} rows -> {out}")
    return n


def _match(text: str, names: Iterable[str]) -> str | None:
    t = text.lower()
    for n in names:
        if re.search(r"(?<![a-z])" + re.escape(n.lower()) + r"(?![a-z])", t):
            return n
    return None


def hints(con: sqlite3.Connection, master_id, cfg: dict, limit: int = 3,
          first_year: int | None = None, by: str = "master_id") -> list[str]:
    """What to look for, for an album with a Shiny pressing: ["RL (Robert Ludwig) in the
    runout: Columbia KCS 9914, 1969", ...]; empty when it has none. by="release_id": the
    same for one pressing."""
    if by not in ("master_id", "release_id"):
        raise ValueError(by)
    try:
        rows = con.execute("SELECT kind, detail, label, catno, year FROM shiny "
                           f"WHERE {by} = ? ORDER BY year", (int(master_id),)).fetchall()
    except (sqlite3.Error, TypeError, ValueError):
        return []
    cutters = cfg.get("cutters") or {}      # credit name -> what the runout shows
    tokens = cfg.get("runout") or {}        # runout token -> who it means
    labels = [x.lower() for x in cfg.get("labels") or []]
    promo = bool(cfg.get("promo", False))
    out: list[str] = []
    seen: set[str] = set()

    def where(label, catno, year) -> str:
        bits = [b for b in (label, catno) if b]
        return " ".join(bits) + (f", {year}" if year else "")

    within = cfg.get("within_years")
    for kind, detail, label, catno, year in rows:
        if within is not None and first_year and (not year or year > first_year + within):
            continue  # a modern reissue cut by a noted engineer is not the one to look for
        line = None
        if kind == "cut":
            who = _match(detail, cutters)
            if who:
                line = f"cut by {who} (look for {cutters[who]} in the runout)"
        elif kind == "runout":
            # "RL 43519" is an RCA catalog number, not Robert Ludwig: a token followed by
            # digits is part of a number
            tok = next((t for t in tokens if re.search(
                r"\b" + re.escape(t) + r"\b(?![\s-]*\d)", detail if t.isupper() and len(t) <= 4
                else detail.upper())), None)
            if tok:
                line = f"{tok} ({tokens[tok]}) in the runout"
        elif kind == "audiophile":
            if any(lb in detail.lower() for lb in labels):
                line = f"{detail} pressing"
        elif kind == "promo" and promo:
            line = f"{detail} (label says promotional / not for sale)"
        if line and line not in seen:
            seen.add(line)
            out.append(f"{line}: {where(label, catno, year)}")
            if len(out) >= limit:
                break
    return out


class Shiny:
    """Read-only lookups of the side table, remembered per album (thread-safe)."""

    def __init__(self, db: Path, cfg: dict, catalog: Path | None = None):
        import threading

        self.db, self.cfg, self._con, self.catalog = db, cfg, None, catalog
        self._memo: dict[str, list[str]] = {}
        self._lock = threading.Lock()

    def hints_for(self, master_id) -> list[str]:
        if not self.cfg.get("enabled", True) or not master_id:
            return []
        key = str(master_id)
        with self._lock:
            if key in self._memo:
                return self._memo[key]
            if self._con is None:
                if not self.db.exists():
                    return []
                self._con = sqlite3.connect(f"file:{self.db}?mode=ro", uri=True,
                                            check_same_thread=False)
            h = hints(self._con, master_id, self.cfg, first_year=self._first_year(master_id))
            self._memo[key] = h
            return h

    def of_releases(self, ids: list[str]) -> str:
        """What makes this copy Shiny, when every pressing it can be is one; else ''."""
        if not self.cfg.get("enabled", True) or not ids or not self.db.exists():
            return ""
        with self._lock:
            if self._con is None:
                self._con = sqlite3.connect(f"file:{self.db}?mode=ro", uri=True,
                                            check_same_thread=False)
            got = [hints(self._con, i, self.cfg, limit=1, by="release_id") for i in ids]
        return got[0][0] if all(got) else ""

    def _first_year(self, master_id) -> int | None:
        if not self.catalog or not self.catalog.exists():
            return None
        try:
            c = sqlite3.connect(f"file:{self.catalog}?mode=ro", uri=True)
            row = c.execute("SELECT year FROM masters WHERE master_id = ?",
                            (int(master_id),)).fetchone()
            c.close()
        except (sqlite3.Error, ValueError, TypeError):
            return None
        return row[0] if row and row[0] else None

    def annotate(self, recs: list[dict]) -> list[dict]:
        """r["shiny"]: what to look for, on sure album matches with a Shiny pressing."""
        for r in recs:
            h = self.hints_for(r.get("id")) if r.get("kind") == "master" and not r.get(
                "check") and not r.get("renamed") else []
            if h:
                r["shiny"] = h
            else:
                r.pop("shiny", None)
        return recs
