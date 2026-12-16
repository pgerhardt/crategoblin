"""Local Discogs catalog: build a SQLite index from the monthly XML dumps, and search it.

The dumps (data.discogs.com, CC0) are tens of GB of XML once unzipped, so they are
stream-parsed: each <master> / <release> element is read, turned into a row and cleared.

Tables in the database:
  masters(master_id, artist, title, year, main_release_id, fmts)
  releases(release_id, master_id, artist, title, label, catno, country, year, fmt)
    -- vinyl only; fmt is its kind ('LP', '7"', '10"', '12"', 'other': price/formats.py)
    -- and a master's fmts the kinds of its vinyl releases ('LP,7"'; '' for no vinyl)
  masters_fts(artist, title), releases_fts(artist, title, label, catno)       -- FTS5
  meta(key, value)                                                             -- build info
"""

from __future__ import annotations

import dataclasses
import gzip
import itertools
import math
import os
import re
import sqlite3
import sys
import threading
import time
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from rapidfuzz import fuzz, utils

TOKENIZER = "unicode61 remove_diacritics 2"
_DISAMBIG = re.compile(r"\s+\(\d+\)$")  # Discogs adds " (2)" to tell same-named artists apart
_WORD = re.compile(r"\w+", re.UNICODE)
_ACRONYM = re.compile(r"\b(?:\w\.){2,}")  # "S.R.O." -> "SRO", so it can match a typed "SRO"
_STOPWORDS = {"a", "an", "and", "the", "of", "on", "in", "to", "for", "with", "by", "at", "de"}

SCHEMA = f"""
CREATE TABLE masters (
    master_id INTEGER PRIMARY KEY, artist TEXT, title TEXT, year INTEGER,
    main_release_id INTEGER, fmts TEXT);
CREATE TABLE releases (
    release_id INTEGER PRIMARY KEY, master_id INTEGER, artist TEXT, title TEXT, label TEXT,
    catno TEXT, country TEXT, year INTEGER, fmt TEXT);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE VIRTUAL TABLE masters_fts USING fts5(
    artist, title, content='masters', content_rowid='master_id', tokenize='{TOKENIZER}');
CREATE VIRTUAL TABLE releases_fts USING fts5(
    artist, title, label, catno, content='releases', content_rowid='release_id',
    tokenize='{TOKENIZER}');
"""


# ---------------------------------------------------------------- parsing


def _open(path: Path):
    return gzip.open(path, "rb") if str(path).endswith(".gz") else open(path, "rb")


def _records(path: Path, tag: str) -> Iterator[ET.Element]:
    """Yield each top-level <tag> element of a dump, clearing it once the caller is done."""
    with _open(path) as f:
        depth = 0
        root = None
        for event, elem in ET.iterparse(f, events=("start", "end")):
            if event == "start":
                if root is None:
                    root = elem
                depth += 1
                continue
            depth -= 1
            if depth == 1 and elem.tag == tag:
                yield elem
                root.clear()  # drops this record and anything before it


def _text(elem: ET.Element, path: str) -> str | None:
    t = elem.findtext(path)
    t = t.strip() if t else None
    return t or None


def _year(s: str | None) -> int | None:
    if s and len(s) >= 4 and s[:4].isdigit() and s[:4] != "0000":
        return int(s[:4])
    return None


def _int(s: str | None) -> int | None:
    try:
        return int(s) if s else None
    except ValueError:
        return None


def artist_credit(artists: ET.Element | None) -> str | None:
    """'Herb Alpert & The Tijuana Brass' from an <artists> element."""
    if artists is None:
        return None
    parts = []
    names = artists.findall("artist")
    for i, a in enumerate(names):
        name = _DISAMBIG.sub("", (a.findtext("name") or "").strip())
        if not name:
            continue
        parts.append(name)
        join = (a.findtext("join") or "").strip()
        if i < len(names) - 1:
            parts.append(", " if join in ("", ",") else f" {join} ")
    return "".join(parts).strip() or None


def parse_masters(path: Path) -> Iterator[tuple]:
    """(master_id, artist, title, year, main_release_id) for every master in a dump."""
    for m in _records(path, "master"):
        yield (int(m.get("id")), artist_credit(m.find("artists")), _text(m, "title"),
               _year(_text(m, "year")), _int(_text(m, "main_release")))


def parse_releases(path: Path, formats: Iterable[str] = ("Vinyl",)) -> Iterator[tuple]:
    """(release_id, master_id, artist, title, label, catno, country, year, fmt) for every
    release with at least one format named in `formats`; other releases are skipped. fmt
    is the kind of its vinyl (price/formats.py), 'LP' when any of its records is one."""
    from crategoblin.price.formats import kind

    keep = set(formats)
    for r in _records(path, "release"):
        fs = [f for f in r.iterfind("formats/format") if f.get("name") in keep]
        if not fs:
            continue
        kinds = {kind([d.text or "" for d in f.iterfind("descriptions/description")])
                 for f in fs}
        fmt = "LP" if "LP" in kinds else min(kinds)
        label = r.find("labels/label")
        lname = catno = None
        if label is not None:
            lname = _DISAMBIG.sub("", label.get("name") or "").strip() or None
            catno = (label.get("catno") or "").strip() or None
        yield (int(r.get("id")), _int(_text(r, "master_id")), artist_credit(r.find("artists")),
               _text(r, "title"), lname, catno, _text(r, "country"),
               _year(_text(r, "released")), fmt)


# ---------------------------------------------------------------- building


def _batched(rows: Iterable[tuple], n: int) -> Iterator[list[tuple]]:
    batch = []
    for row in rows:
        batch.append(row)
        if len(batch) >= n:
            yield batch
            batch = []
    if batch:
        yield batch


def _load(con: sqlite3.Connection, sql: str, rows: Iterable[tuple], batch_size: int,
          progress_every: int, label: str, log: Callable[[str], None]) -> int:
    count, next_report, t0 = 0, progress_every, time.time()
    for batch in _batched(rows, batch_size):
        con.executemany(sql, batch)
        count += len(batch)
        if count >= next_report:
            log(f"{label}: {count:,} rows, {count / (time.time() - t0):,.0f}/s")
            next_report += progress_every
    con.commit()
    log(f"{label}: done, {count:,} rows in {time.time() - t0:,.0f}s")
    return count


def build(db_path: Path, masters: Path | None, releases: Path | None,
          vinyl_formats: Iterable[str] = ("Vinyl",), batch_size: int = 5000,
          progress_every: int = 250_000, log: Callable[[str], None] | None = None) -> dict:
    """Build the catalog database at db_path from dump files (either may be None).

    Writes to a temporary file and moves it into place at the end, so an interrupted build
    never leaves a half-built catalog behind. Returns the row counts.
    """
    log = log or (lambda s: print(s, file=sys.stderr, flush=True))
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_name(db_path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    t0 = time.time()
    con = sqlite3.connect(tmp)
    con.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; "
                      "PRAGMA cache_size=-1000000;" + SCHEMA)
    counts = {"masters": 0, "releases": 0}
    if masters:
        counts["masters"] = _load(con, "INSERT INTO masters VALUES (?,?,?,?,?,'')",
                                  parse_masters(masters), batch_size, progress_every,
                                  "masters", log)
    if releases:
        counts["releases"] = _load(con, "INSERT INTO releases VALUES (?,?,?,?,?,?,?,?,?)",
                                   parse_releases(releases, vinyl_formats), batch_size,
                                   progress_every, "vinyl releases", log)
    log("building search indexes")
    con.execute("CREATE INDEX releases_master ON releases(master_id)")
    log("kinds of vinyl per master")
    con.execute("UPDATE masters SET fmts = coalesce((SELECT group_concat(fmt) FROM "
                "(SELECT DISTINCT fmt FROM releases r WHERE r.master_id = masters.master_id "
                "ORDER BY fmt)), '')")
    con.commit()
    con.execute("INSERT INTO masters_fts(masters_fts) VALUES('rebuild')")
    con.execute("INSERT INTO releases_fts(releases_fts) VALUES('rebuild')")
    meta = {"masters_dump": masters.name if masters else "",
            "releases_dump": releases.name if releases else "",
            "vinyl_formats": ",".join(vinyl_formats),
            "built_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "build_seconds": f"{time.time() - t0:.0f}",
            **{f"{k}_rows": str(v) for k, v in counts.items()}}
    con.executemany("INSERT INTO meta VALUES (?,?)", meta.items())
    con.commit()
    log("optimizing")
    con.execute("INSERT INTO masters_fts(masters_fts) VALUES('optimize')")
    con.execute("INSERT INTO releases_fts(releases_fts) VALUES('optimize')")
    con.commit()
    con.close()
    os.replace(tmp, db_path)
    log(f"catalog built at {db_path} in {time.time() - t0:,.0f}s")
    return counts


def latest_dump(dump_dir: Path, kind: str) -> Path | None:
    """Newest discogs_YYYYMMDD_<kind>.xml.gz in dump_dir."""
    found = sorted(Path(dump_dir).glob(f"discogs_*_{kind}.xml.gz"))
    return found[-1] if found else None


# ---------------------------------------------------------------- searching


@dataclass
class Candidate:
    kind: str            # "master", or "release" for a vinyl release with no master
    id: int
    artist: str | None
    title: str | None
    year: int | None
    bm25: float          # FTS5 rank: lower is better
    score: float = 0.0   # rapidfuzz token_set_ratio against "artist title", 0-100
    exact: bool = False  # the catalog number and label read off a single match (45s mode)

    @property
    def text(self) -> str:
        return f"{self.artist or ''} {self.title or ''}".strip()


def normalize(text: str) -> str:
    """Lowercase, punctuation to spaces, dotted acronyms closed up ("S.R.O." -> "sro")."""
    text = _ACRONYM.sub(lambda m: m.group(0).replace(".", ""), text)
    return " ".join(utils.default_process(text).split())


def _fts_queries(text: str) -> list[str]:
    """An all-words query, then an any-word fallback without stopwords."""
    words = [w.lower() for w in _WORD.findall(text)]
    if not words:
        return []
    quoted = [f'"{w}"' for w in words]
    keep = [f'"{w}"' for w in dict.fromkeys(words) if w not in _STOPWORDS and len(w) > 1]
    queries = [" ".join(quoted)]
    if keep:
        queries.append(" OR ".join(keep))
    return queries


def search(con: sqlite3.Connection | Catalog, text: str, limit: int = 10,
           fts_candidates: int = 200, retitle_ratio: float = 90) -> list[Candidate]:
    """Candidate masters for free text, remembered per Catalog (see Catalog)."""
    if isinstance(con, Catalog):
        return con.search(text, limit, fts_candidates, retitle_ratio)
    return _search(con, text, limit, fts_candidates, retitle_ratio)


def has_kinds(con) -> bool:
    """The catalog records each release's kind of vinyl (built after formats.py came)."""
    return any(r[1] == "fmt" for r in con.execute("PRAGMA table_info(releases)"))


def _search(con, text: str, limit: int = 10,
            fts_candidates: int = 200, retitle_ratio: float = 90,
            allowed: frozenset[str] | None = None) -> list[Candidate]:
    """Candidate masters for free text like "Herb Alpert Tijuana Brass SRO".

    All vinyl releases are searched too, since a pressing's title often matches the
    cover better than its master's does: a release hit that belongs to a master is mapped
    to that master, and one that belongs to no master (common for older records) is kept
    as kind="release". Candidates are found with FTS5 (all words; if that finds fewer
    than `limit`, any word), then re-ranked by rapidfuzz token_set_ratio against
    "artist title", with the FTS rank breaking ties.

    With `allowed` kinds of vinyl ([formats] allowed: LP by default), a master none of
    whose vinyl releases is of those kinds (a 7" single, a CD-only album) and a release
    of another kind are left out, so a crate of LPs is not named after a single.
    """
    found: dict[tuple[str, int, str], Candidate] = {}

    def add(c: Candidate) -> None:
        found.setdefault((c.kind, c.id, normalize(c.text)), c)

    def fits(kinds: str | None) -> bool:
        return allowed is None or bool(set((kinds or "").split(",")) & allowed)

    mk, rk = ("m.fmts", "r.fmt") if allowed is not None else ("NULL", "NULL")
    for q in _fts_queries(text):
        rows = con.execute(
            f"SELECT m.master_id, m.artist, m.title, m.year, bm25(masters_fts), {mk} "
            "FROM masters_fts JOIN masters m ON m.master_id = masters_fts.rowid "
            "WHERE masters_fts MATCH ? ORDER BY bm25(masters_fts) LIMIT ?",
            (q, fts_candidates)).fetchall()
        for mid, artist, title, year, rank, kinds in rows:
            if fits(kinds):
                add(Candidate("master", mid, artist, title, year, rank))
        rows = con.execute(
            f"SELECT r.release_id, r.artist, r.title, r.year, bm25(releases_fts), "
            f"m.master_id, m.artist, m.title, m.year, {rk}, {mk} "
            "FROM releases_fts JOIN releases r ON r.release_id = releases_fts.rowid "
            "LEFT JOIN masters m ON m.master_id = r.master_id "
            "WHERE releases_fts MATCH ? ORDER BY bm25(releases_fts) LIMIT ?",
            (q, fts_candidates)).fetchall()
        for rid, artist, title, year, rank, mid, m_artist, m_title, m_year, kind, kinds in rows:
            if not fits(kind) or (mid is not None and not fits(kinds)):
                continue
            if mid is None:
                add(Candidate("release", rid, artist, title, year, rank))
            elif fuzz.ratio(normalize(title or ""), normalize(m_title or "")) >= retitle_ratio:
                add(Candidate("master", mid, m_artist, m_title, m_year, rank))
            else:
                # a pressing issued under another title ("An Evening With The Romeros" on
                # the master "An Evening Of Flamenco Music"): same master, the pressing's name
                add(Candidate("master", mid, artist, title, year, rank))
        if len(found) >= limit:
            break
    query = normalize(text)
    for c in found.values():
        c.score = fuzz.token_set_ratio(query, normalize(c.text))
    # many candidates contain every query word (token_set 100); the closest whole string
    # wins among those, so "plays spanish guitar classics" puts that exact title first
    return sorted(found.values(), key=lambda c: (
        -c.score, -max(fuzz.ratio(query, normalize(c.title or "")),
                       fuzz.ratio(query, normalize(c.text))), c.bm25, c.kind, c.id))[:limit]


class Catalog:
    """The read-only catalog for one run, safe to use from many threads.

    Each thread gets its own SQLite connection (`execute` goes to it), and search results
    are remembered, so the same query asked by the OCR, model and Claude steps runs once.
    `prefetch` runs many searches at once on a thread pool; the pipeline then reads them
    back in its usual order, so the answers are exactly those of a one-thread run.
    """

    def __init__(self, db_path: Path, allowed: Iterable[str] | None = None):
        self.uri = f"file:{db_path}?mode=ro"
        self._local = threading.local()
        self._memo: dict[tuple, list[Candidate]] = {}
        self._lock = threading.Lock()
        # kinds of vinyl to name; None (no filter) on a catalog built before kinds were kept
        self.allowed = (frozenset(allowed) if allowed is not None and has_kinds(self._con())
                        else None)

    def _con(self) -> sqlite3.Connection:
        con = getattr(self._local, "con", None)
        if con is None:
            con = self._local.con = sqlite3.connect(self.uri, uri=True)
        return con

    def execute(self, *args):
        return self._con().execute(*args)

    def close(self) -> None:
        """Close this thread's connection (others close when their threads end)."""
        con = getattr(self._local, "con", None)
        if con is not None:
            con.close()
            self._local.con = None

    def search(self, text: str, limit: int = 10, fts_candidates: int = 200,
               retitle_ratio: float = 90) -> list[Candidate]:
        key = (text, limit, fts_candidates, retitle_ratio)
        with self._lock:
            hit = self._memo.get(key)
        if hit is None:
            hit = _search(self._con(), *key, allowed=self.allowed)
            with self._lock:
                hit = self._memo.setdefault(key, hit)
        return [dataclasses.replace(c) for c in hit]  # callers re-score their copies

    def prefetch(self, texts: Iterable[str], limit: int, fts_candidates: int,
                 retitle_ratio: float, workers: int = 8) -> None:
        from concurrent.futures import ThreadPoolExecutor

        todo = [t for t in dict.fromkeys(texts)
                if t and (t, limit, fts_candidates, retitle_ratio) not in self._memo]
        with ThreadPoolExecutor(workers) as ex:
            list(ex.map(lambda t: self.search(t, limit, fts_candidates, retitle_ratio), todo))


def connect(db_path: Path, allowed: Iterable[str] | None = None) -> Catalog:
    """The catalog; `allowed` kinds of vinyl ([formats] allowed) limit what it names."""
    if not Path(db_path).exists():
        raise FileNotFoundError(f"no catalog at {db_path}; run `cg index-discogs` first")
    return Catalog(db_path, allowed)


def _plain_catno(s: str) -> str:
    """'4-43305', '4 43305' and '443305' alike: letters and digits only, lower case."""
    return re.sub(r"[^0-9a-z]", "", (s or "").lower())


_LABEL_FILLER = {"records", "record", "recording", "recordings", "inc", "company", "the",
                 "corp", "corporation", "ltd", "music", "label"}


def _label_words(label: str) -> str:
    return " ".join(w for w in normalize(label).split() if w not in _LABEL_FILLER)


def same_label(read: str | None, label: str | None, ratio: float = 70) -> bool:
    a, b = _label_words(read or ""), _label_words(label or "")
    return bool(a and b) and fuzz.token_set_ratio(a, b) >= ratio


def same_number(read: str | None, catno: str | None) -> bool:
    a = _plain_catno(str(read or ""))
    return len(a) >= 4 and a == _plain_catno(catno or "")


def on_label(con, label: str, c: Candidate, ratio: float = 60) -> bool:
    """Whether some pressing of the record is on the label read."""
    read, key = _label_words(label), "master_id" if c.kind == "master" else "release_id"
    return bool(read) and any(
        fuzz.token_set_ratio(read, _label_words(r[0] or "")) >= ratio for r in con.execute(
            f"SELECT DISTINCT label FROM releases WHERE {key} = ?", (int(c.id),)))


def other_label(con, label: str, c: Candidate, ratio: float = 60) -> bool:
    """Whether the label read off a cover says it is not this record: the words read are a
    label in the catalog ("RCA Victor", not "Stereophonic"), and no pressing of the record
    is on it. False whenever that cannot be told."""
    read = _label_words(label)
    if not read:
        return False
    key = "master_id" if c.kind == "master" else "release_id"
    on = [r[0] for r in con.execute(f"SELECT DISTINCT label FROM releases WHERE {key} = ?",
                                    (int(c.id),)) if r[0]]
    if not on or any(fuzz.token_set_ratio(read, _label_words(x)) >= ratio for x in on):
        return False
    known = con.execute("SELECT r.label FROM releases_fts JOIN releases r ON r.release_id = "
                        "releases_fts.rowid WHERE releases_fts MATCH ? LIMIT 50",
                        (f'label : "{read}"',)).fetchall()
    return any(_label_words(x) == read for (x,) in known)


# words that say nothing about which record it is
_COMMON = """stereo mono record records vinyl still sealed import promo shrink original
    price album volume complete long play playing presents proudly orchestra with from your this
    that high fidelity stereophonic"""


def by_words(con, texts: Iterable[str], limit: int = 8, most: int = 9, common: int = 60000,
             leave: Iterable[str] = ()) -> list[Candidate]:
    """Entries that share the rarest words printed on a cover, in whatever field: "SHURE TEST
    RECORD" is the label of one by "No Artist"; "Valle Del Locomotora", "Valle De La ..." in the
    catalog. Any two words will do, so this only says which covers to compare."""
    def split(text: str) -> list[str]:  # as the index does: without accents
        flat = unicodedata.normalize("NFKD", normalize(text or ""))
        return "".join(c for c in flat if not unicodedata.combining(c)).split()

    allowed = getattr(con, "allowed", None)
    skip = {*_COMMON.split()} | {w for s in leave for w in split(s)}
    words = dict.fromkeys(w for s in texts for w in split(s) if len(w) >= 4 and w not in skip)
    tables = (("master", "masters"), ("release", "releases"))
    count = {}
    for _, t in tables:
        con.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS temp.{t}_words "
                    f"USING fts5vocab(main, {t}_fts, 'row')")
    for w in words:
        n = max((r[0] for _, t in tables for r in con.execute(
            f"SELECT doc FROM temp.{t}_words WHERE term = ?", (w,))), default=0)
        if 0 < n < common:
            count[w] = n
    rare = sorted(count, key=count.get)[:most]
    weight = {w: math.log(1e7 / count[w]) for w in rare}
    found: dict[tuple[str, int], set] = {}
    for a, b in itertools.combinations(rare, 2):
        for kind, t in tables:
            for (rid,) in con.execute(f"SELECT rowid FROM {t}_fts WHERE {t}_fts MATCH ? LIMIT 200",
                                      (f'"{a}" "{b}"',)):
                found.setdefault((kind, rid), set()).update((a, b))
    out, seen = [], set()
    for kind, rid in sorted(found, key=lambda k: (-sum(weight[w] for w in found[k]),
                                                  k[0] != "master", k[1])):
        if len(out) >= limit:
            break
        if kind == "release":  # shown as its album, where it has one
            row = con.execute("SELECT master_id, artist, title, year"
                              + (", fmt" if allowed is not None else "")
                              + " FROM releases WHERE release_id = ?", (rid,)).fetchone()
            if row and row[0]:
                kind, rid = "master", row[0]
        if (kind, rid) in seen:
            continue
        seen.add((kind, rid))
        if kind == "master":
            row = con.execute("SELECT master_id, artist, title, year"
                              + (", fmts" if allowed is not None else "")
                              + " FROM masters WHERE master_id = ?", (rid,)).fetchone()
        if row and (allowed is None or not allowed.isdisjoint((row[4] or "").split(","))):
            out.append(Candidate(kind, rid, row[1], row[2], row[3], 0.0))
    return out


def by_catno(con, catno: str, label: str = "", limit: int = 10,
             label_ratio: float = 70, prefixes: Iterable[str] = ()) -> list[Candidate]:
    """Pressings whose catalog number is the one read off a label (45s mode reads it first:
    a single's label carries its catalog number, and many singles have no master). With a
    label read, a pressing on another label is left out. Kinds of vinyl are filtered as in
    _search when `con` is a Catalog with `allowed` set."""
    want = _plain_catno(catno)
    words = re.findall(r"[0-9A-Za-z]+", catno or "")
    if len(want) < 3 or not words:
        return []
    allowed = getattr(con, "allowed", None)
    # the number as printed ("4-43305": tokens 4, 43305 in a row), then its longest part
    # alone, for a reading that lost or added a dash; both are checked letter for letter
    longest = max(words, key=len).lower()
    queries = dict.fromkeys(['catno : "' + " ".join(w.lower() for w in words) + '"',
                             f'catno : "{longest}"' if len(longest) >= 3 else ""])
    if len(words) == 1 and len(want) >= 5:  # "443305": the dash of "4-43305" not read
        queries.update(dict.fromkeys(f'catno : "{want[:i]} {want[i:]}"' for i in (1, 2)))
    # a short, common number ("163") has more than the LIMIT of pressings: the label read
    # narrows it first (the label's words, less the generic ones)
    lw = [w for w in re.findall(r"[0-9a-z]+", normalize(label)) if len(w) >= 3
          and w not in _LABEL_FILLER]
    if lw:
        queries = {f'({q}) AND label : ({" OR ".join(lw)})': None for q in queries if q} | queries
    rows: list = []
    for q in filter(None, queries):
        try:
            rows += con.execute(
                "SELECT r.release_id, r.master_id, r.artist, r.title, r.year, r.label, r.catno, "
                + ("r.fmt " if allowed is not None else "NULL ")
                + "FROM releases_fts JOIN releases r ON r.release_id = releases_fts.rowid "
                "WHERE releases_fts MATCH ? LIMIT 500", (q,)).fetchall()
        except sqlite3.OperationalError:  # an index without the label column
            if " AND label : " not in q:
                raise
    out: list[Candidate] = []
    seen: set[int] = set()
    for rid, _mid, artist, title, year, lab, cat, kind in rows:
        if rid in seen:
            continue
        seen.add(rid)
        if _plain_catno(cat) != want:
            continue
        if allowed is not None and kind not in allowed:
            continue
        if label and lab and fuzz.token_set_ratio(normalize(label), normalize(lab)) < label_ratio:
            continue
        # the pressing itself: a single is priced as the release read off its label
        out.append(Candidate("release", rid, artist, title, year, 0.0, 100.0))
        if len(out) >= limit:
            break
    side = re.fullmatch(r"(.*\d)[\s-]?[AaBb]", (catno or "").strip())
    if not out and side:  # "EKS-45709-A": the side letter pressed after the number
        out = by_catno(con, side.group(1), label, limit, label_ratio)
    first = words[0].lower() if words else ""
    if not out and len(words) > 1 and first in {p.lower() for p in prefixes}:
        # "45EP SPA-7-12": a format mark printed before the number ([singles.vlm])
        rest = (catno or "").strip()[len(words[0]):].lstrip(" -.:")
        out = by_catno(con, rest, label, limit, label_ratio)
    return out
