"""The owner's corrections, shown where the record is shown.

A verdict can carry a fix: Correct with a catalog-number fix ("Jamie 1320"), or Incorrect
with the real name ("Al Martino - Merry-Go-Round"). When the fix names one Discogs release
in the local catalog, the record is shown as that release: its number, its name and its
price (a read-only lookup, cached), marked "corrected by you". ranked.json is left as it
is; this is applied when a page reads it, like the thumbs, so a re-run never loses it.
A fix that names no single release still shows what the owner wrote, without a price.
"""
from __future__ import annotations

import re
import sqlite3
import threading
from itertools import zip_longest
from pathlib import Path

from rapidfuzz import fuzz, utils

from crategoblin.price.discogs import Client, DiscogsError
from crategoblin.price.rank import tier
from crategoblin.web import alike
from crategoblin.web.closest import NOBODY, Closest
from crategoblin.web.place import SMALL, words
from crategoblin.web.typed import Typed

WORD = re.compile(r"[0-9a-z]+")
# Fix match: a Discogs entry named by link or short form ("r123" / "m123" / "[m123]")
SHORT_REF = re.compile(r"^\[?([rm])(\d{1,10})\]?$", re.IGNORECASE)
URL_REF = re.compile(r"discogs\.com/(?:[a-z]{2}/)?(?:sell/)?(release|master)s?/(?:view/)?(\d{1,10})",
                     re.IGNORECASE)
URL_MASTER_ID = re.compile(r"discogs\.com/.*[?&]master_id=(\d{1,10})", re.IGNORECASE)
# a job's kind -> the catalog formats it names (Fix match lists those first)
KIND_FMTS = {"45": ('7"',), "lp": ("LP",)}
# what a record's wrong name brought along, dropped when the owner renames it
# what the pressing check guessed, dropped once the owner names the pressing
PRESSING_GUESS = ("tells", "editions", "suggested", "pressing", "upside_id", "upside_if",
                  "upside_listed", "upside_year", "value_upside", "value_low", "value_high",
                  "reissue_note", "long_shots", "common_id", "common_ids", "value_own")
WRONG_NAME = ("gem", "gem_type", "gem_why", "gem_score", "gem_signals", "gem_who", "keeper", "keeper_why",
              "rating", "votes", "good_listen", "for_you", "for_you_why", "art", "shiny",
              "pressing", "pressing_ids", "common_ids", "mw_score", "mw_why", "want", "have",
              "for_sale", "price_for_sale", "value_low", "value_high", "value_upside",
              "upside_if", "upside_id", "upside_year", "upside_listed", "common_id", "suggested", "editions",
              "reissue_note", "check_pressing", "quest", "quest_match", "rough", "thin",
              "tier_if_sold", "seen_before", "new_here", "story",
              # the pressing lines ("Dearer: ...", "Common: ..."), the set badge and the
              # names, catalog numbers and demand of the wrong entry
              "tells", "set", "set_line", "set_seen", "catnos", "names", "liquidity",
              "album_entries", "master_of", "value_own", "version_catnos", "long_shots", "misprint")


def parse_ref(text: str) -> tuple[str, str] | None:
    """("r", "123") / ("m", "123") for a pasted Discogs link or short form, else None."""
    t = (text or "").strip()
    m = SHORT_REF.match(t)
    if m:
        return m.group(1).lower(), m.group(2)
    m = URL_REF.search(t)
    if m:
        return ("m" if m.group(1).lower() == "master" else "r"), m.group(2)
    m = URL_MASTER_ID.search(t)
    if m:
        return "m", m.group(1)
    return None


def key(s: str) -> str:
    return re.sub(r"[^0-9a-z]", "", (s or "").lower())


def split_fix(fix: str) -> tuple[str, str]:
    """"Jamie 1320" -> ("Jamie", "1320"); "United Artists XW077" -> ("United Artists",
    "XW077"); "45-R298" -> ("", "45-R298"): the number is the last word with a digit."""
    words = (fix or "").split()
    for i in range(len(words) - 1, -1, -1):
        if any(c.isdigit() for c in words[i]):
            j = i
            while j > 0 and any(c.isdigit() for c in words[j - 1]) and not words[j - 1].isalpha():
                j -= 1  # "45 R298" keeps both words
            return " ".join(words[:j]), " ".join(words[j:])
    return "", fix.strip()


def same_catno(a: str, b: str) -> bool:
    """Equal, or one ends the other with a prefix or suffix letter code (F-55914 / 55914,
    B-895 / 895, 45-R298 / 45-R298-49)."""
    a, b = key(a), key(b)
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return (len(short) >= 3 and any(c.isdigit() for c in short)
            and (long_.endswith(short) or long_.startswith(short))
            and not long_.replace(short, "", 1).isdigit())


def clean_artist(a: str) -> str:
    a = re.sub(r"\s*\(\d+\)", "", a or "")          # Discogs "(2)"
    return re.sub(r"^the\s+", "", a.strip(), flags=re.IGNORECASE).lower()


def same_artist(a: str, b: str, at_least: float = 85) -> bool:
    a, b = clean_artist(a), clean_artist(b)
    return bool(a and b) and fuzz.token_set_ratio(a, b) >= at_least


def typed(note: re.Match | None) -> str:
    """The catalog number the owner typed in "(Capitol EBF-182)", for a record Discogs has
    no entry for; "" for "(side 3)"."""
    num = split_fix(note.group(1))[1] if note else ""
    return num if sum(c.isdigit() for c in num) >= 3 else ""


class Fixes:
    def __init__(self, cfg: dict, root: Path, client: Client | None = None,
                 catalog: Path | None = None, cached: Client | None = None,
                 kinds: Path | None = None):
        dcfg = cfg.get("discogs") or {}
        self.tiers = cfg.get("tiers") or {}
        # {release id: the songs its label names}, for a release Discogs titles by its series
        self.songs = (cfg.get("fixes") or {}).get("songs") or {}
        cache = root / dcfg.get("cache_dir", "data/discogs_api")
        self.suggestions = cfg.get("suggestions") or {}
        self.client = client or (Client(dcfg, cache) if dcfg else None)
        # pages draw from the cache only (an empty token never reaches the network)
        self.cached = cached or (Client(dcfg, cache, token="") if dcfg else None)
        db = catalog or root / "data" / "discogs" / "catalog.db"
        self.db = (sqlite3.connect(f"file:{db}?mode=ro", uri=True, check_same_thread=False)
                   if db.exists() else None)
        self._lock = threading.Lock()
        self._net = threading.Lock()  # one Discogs lookup at a time from the page
        self._memo: dict[tuple, dict | None] = {}
        self.kcfg = cfg.get("keeper") or {}
        self.lcfg = cfg.get("good_listen") or {}
        # Fix match searches the catalog built with vinyl kinds ([catalog] db_path)
        kdb = kinds or root / ((cfg.get("catalog") or {}).get("db_path") or "-")
        self.kinds = (sqlite3.connect(f"file:{kdb}?mode=ro", uri=True, check_same_thread=False)
                      if kdb.is_file() else self.db)
        self.has_fmt = False
        if self.kinds is not None:
            cols = {r[1] for r in self.kinds.execute("pragma table_info(releases)")}
            self.has_fmt = "fmt" in cols
        ncfg, sides = cfg.get("name_search") or {}, (cfg.get("catalog") or {}).get("sides_db")
        self.near, self.typed, self.ncfg = None, None, ncfg
        if self.has_fmt and ncfg.get("enabled", False):
            self.near = Closest(self.kinds, self._lock, ncfg, root / sides if sides else None)
            details = (cfg.get("catalog") or {}).get("details_db")
            self.typed = Typed(self.near, ncfg, root / details if details else None)

    def _fts(self, query: str) -> list[tuple]:
        if self.db is None:
            return []
        with self._lock:
            try:
                return self.db.execute(
                    "select r.release_id, r.master_id, r.artist, r.title, r.label, r.catno "
                    "from releases_fts f join releases r on r.release_id = f.rowid "
                    "where releases_fts match ? limit 200", (query,)).fetchall()
            except sqlite3.Error:
                return []

    @staticmethod
    def _q(col: str, text: str) -> str:
        words = WORD.findall((text or "").lower())
        return " AND ".join(f'{col}:"{w}"' for w in words)

    def by_catno(self, artist: str, fix: str, own: str = "") -> dict | None:
        """The release with this catalog number (and label, when given) by this artist; of
        several entries with that number, `own` (the pressing the app matched) when it is
        one of them, else the first entered."""
        memo = ("catno", artist, fix, own)
        if memo in self._memo:
            return self._memo[memo]
        label, num = split_fix(fix)
        out, k = None, key(num)
        if len(k) >= 3:
            # the number as a word ("55914" for F-55914, "895" for B-895), then compared whole
            words = WORD.findall(num.lower())
            rows = self._fts(self._q("catno", max(words, key=len)))
            rows = [r for r in rows if same_catno(r[5], num) and same_artist(r[2], artist)]
            if label:
                rows = [r for r in rows if same_artist(r[4], label, 80)] or rows
            exact = [r for r in rows if key(r[5]) == k]
            rows = exact or rows
            if rows:
                # one catalog number, several Discogs entries (stock, promo, a second
                # pressing plant): the first entered stands for them, and says so
                pick = next((r for r in rows if str(r[0]) == own), None) or min(
                    rows, key=lambda r: r[0])
                out = {**self._row(pick), "entries": len(rows),
                       "own": str(pick[0]) == own}
        self._memo[memo] = out
        return out

    @staticmethod
    def _row(r: tuple) -> dict:
        return {"release_id": str(r[0]), "master_id": str(r[1] or ""), "artist": r[2],
                "title": r[3], "label": r[4], "catno": r[5]}

    # ---- Fix match: the owner picks the right Discogs entry ----------------------------

    def _rows(self, where: str, args: tuple, limit: int = 400) -> list[dict]:
        if self.kinds is None:
            return []
        fmt = "r.fmt" if self.has_fmt else "''"
        with self._lock:
            try:
                rows = self.kinds.execute(
                    f"select r.release_id, r.master_id, r.artist, r.title, r.label, r.catno, "
                    f"r.year, r.country, {fmt} from {where} limit {int(limit)}", args).fetchall()
            except sqlite3.Error:
                return []
        return [{"release_id": str(r[0]), "master_id": str(r[1] or ""), "artist": r[2] or "",
                 "title": r[3] or "", "label": r[4] or "", "catno": r[5] or "",
                 "year": r[6] or "", "country": r[7] or "", "fmt": r[8] or ""} for r in rows]

    def _main(self, master_id: str) -> str:
        with self._lock:
            try:
                row = self.kinds.execute("select main_release_id from masters where master_id = ?",
                                         (int(master_id),)).fetchone()
            except (sqlite3.Error, ValueError, AttributeError):
                return ""
        return str(row[0]) if row and row[0] else ""

    def entry(self, ref: str, kind: str = "lp") -> dict | None:
        """The release a pick stands for: "r123" that release; "m123" the master's main
        release when it is of the job's kind, else its first-entered pressing of that kind
        (the pressing itself not identified: "master_pick")."""
        m = SHORT_REF.match(ref or "")
        if not m:
            return None
        k, n = m.group(1).lower(), m.group(2)
        if k == "r":
            rows = self._rows("releases r where r.release_id = ?", (int(n),), 1)
            return {**rows[0], "master_pick": False, "pick": f"r{n}"} if rows else None
        rows = self._rows("releases r where r.master_id = ? order by r.release_id", (int(n),), 2000)
        if not rows:
            return None
        fmts = KIND_FMTS.get(kind, ("LP",))
        mine = [r for r in rows if r["fmt"] in fmts] or rows
        main = self._main(n)
        pick = next((r for r in mine if r["release_id"] == main), mine[0])
        return {**pick, "master_id": n, "master_pick": True, "pick": f"m{n}",
                "pressings": len(mine)}

    def search(self, q: str, kind: str = "lp", limit: int = 8) -> list[dict]:
        """Up to `limit` Discogs entries for what the owner typed, from the local catalog
        (no network): a pasted link or r123 / m123 is that entry; a catalog number lists
        the pressings with it; words list albums (masters) by artist and title, the job's
        format first."""
        q = (q or "").strip()[:200]
        ref = parse_ref(q)
        if ref:
            e = self.entry(ref[0] + ref[1], kind)
            return [self._cand(e, ref[0] == "m")] if e else []
        words = WORD.findall(q.lower())[:8]
        if not words:
            return []
        fts = " AND ".join(f'"{w}"*' for w in words)
        rows = self._rows("releases_fts f join releases r on r.release_id = f.rowid "
                          "where releases_fts match ?", (fts,))
        fmts = KIND_FMTS.get(kind, ("LP",))
        num = [w for w in q.split() if any(c.isdigit() for c in w)]
        by_num = [r for r in rows if any(same_catno(r["catno"], x) for x in num)]
        if by_num:  # a catalog number: the pressings that carry it
            by_num.sort(key=lambda r: (r["fmt"] not in fmts, int(r["release_id"])))
            return [self._cand({**r, "master_pick": False, "pick": f"r{r['release_id']}"},
                               False) for r in by_num[:limit]]
        groups: dict[str, list[dict]] = {}
        for r in rows:
            g = f"m{r['master_id']}" if r["master_id"] not in ("", "0") else f"r{r['release_id']}"
            groups.setdefault(g, []).append(r)
        text = " ".join(words)

        def rank(item):
            _g, rs = item
            fit = max(fuzz.token_set_ratio(text, f"{r['artist']} {r['title']}".lower())
                      for r in rs)
            return (-fit, not any(r["fmt"] in fmts for r in rs), -len(rs))
        out = []
        for g, rs in sorted(groups.items(), key=rank)[:limit]:
            if g[0] == "m":
                e = self.entry(g, kind)
                if e:
                    out.append(self._cand(e, True))
            else:
                out.append(self._cand({**rs[0], "master_pick": False, "pick": g}, False))
        return out

    def loose(self, q: str, kind: str = "lp", limit: int = 8, seen: str = "") -> tuple[list[dict], dict]:
        """What the owner typed: (entries, {index: heading}), the closest first, each with why
        (web/typed.py); empty only when no word of it is in the catalog."""
        if self.typed is None or parse_ref((q or "").strip()[:200]):
            return self.search(q, kind, limit), {}
        out, whole = [], False
        for ref, _r, why, every in self.typed.find((q or "")[:400], kind, limit, seen):
            e = self.entry(ref, kind)
            if e:
                whole = every if not out else whole
                out.append({**self._cand(e, ref[0] == "m"), "why": why})
        if not out:
            return self.search(q, kind, limit), {}
        return out, {} if whole else {0: "Closest matches:"}

    def proposals(self, reads: list[tuple[str, str]], text: str, allowed: set[str],
                  most: int = 24) -> list[tuple[str, str, str, str]]:
        """[(kind, id, artist, title)]: what the forgiving search makes of what was read, for
        the cover check to compare. Never a name by itself: its first answer is often wrong."""
        out: dict[tuple[str, str], tuple] = {}
        for artist, title in dict.fromkeys(reads):
            whole = self.loose(f"{artist} {title}".strip(), "lp", most, text[:300])[0]
            alone = self.loose(title, "lp", most)[0] if title.strip() and artist.strip() else []
            both = [c for pair in zip_longest(whole, alone) for c in pair if c]
            for e in filter(None, (self.entry(c["ref"], "lp") for c in both)):
                album = str(e.get("master_id") or "0")
                k, i = ("release", str(e["release_id"])) if album == "0" else ("master", album)
                if e.get("fmt") is None or e["fmt"] in allowed:
                    out.setdefault((k, i), (k, i, e.get("artist") or "", e.get("title") or ""))
        return list(out.values())[:most]

    def tracks(self, kind: str, rid: str, job_kind: str = "lp") -> list[str]:
        """The songs on a record, from what is already kept of Discogs (never the network):
        the release's, or the album's main pressing's."""
        k = ("tracks", kind, str(rid))
        if k not in self._memo:
            got: list[str] = []
            if self.cached is not None and kind in ("master", "release"):
                e = self.entry("m" + str(rid), job_kind) if kind == "master" else None
                i = e["release_id"] if e else rid if kind == "release" else ""
                try:
                    d = self.cached.release(str(i)) if i else {}
                except (DiscogsError, OSError, ValueError):
                    return []  # asked again next time
                got = [t["title"] for t in d.get("tracklist") or [] if t.get("title")]
            self._memo[k] = got
        return self._memo[k]

    def release(self, rid: str) -> dict:
        """A release's data from Discogs (read-only, cached); {} when it cannot be had."""
        with self._net:
            try:
                return self.client.release(rid) if self.client else {}
            except DiscogsError:
                return {}

    def alike(self, refs: list[str], kind: str = "lp") -> dict:
        """What tells entries with the same name apart (web/alike.py), and the album ref that
        names the record with the pressing left open, when they are one album."""
        es = [e for e in (self.entry(r, kind) for r in refs) if e]
        rels = {e["pick"]: d for e in es if (d := self.release(e["release_id"]))}
        if not rels:
            return {}
        out = alike.compare(rels)
        for x in out["each"].values():
            v = x.pop("lowest")
            x["price"] = f"${v:,.2f}" if v is not None else ""
        albums = {e["master_id"] for e in es}
        m = albums.pop() if len(albums) == 1 and len(rels) > 1 else ""
        out["either"] = f"m{m}" if m not in ("", "0") else ""
        return out

    def closest(self, artist: str, title: str, catno: str = "", label: str = "",
                kind: str = "lp") -> list[dict]:
        """For the app's guess, when no entry fits all of it: [{"head", "results"}], the
        closest entries, then others with a title like it; by the artist when there are none."""
        artist, title = artist.strip()[:200], title.strip()[:200]
        near = []
        if self.near is not None and title:
            for ref, _r, why in self.near.find(artist, title, catno[:60], label[:100], kind,
                                               int(self.ncfg.get("closest", 4))):
                e = self.entry(ref, kind)
                if e:
                    near.append({**self._cand(e, ref[0] == "m"), "why": why})
        have = {c["ref"] for c in near}
        like = [c for c in self.search(title, kind)[:int(self.ncfg.get("like", 3))]
                if c["ref"] not in have] if title else []
        none = "Nothing fits the whole guess. "
        out = [{"head": none + "The closest:", "results": near}] if near else []
        if like:
            out.append({"head": "Others with a title like it:" if near
                        else none + "With a title like it:", "results": like})
        if not near and artist and not NOBODY.match(artist):
            by = self.search(artist, kind)[:int(self.ncfg.get("like", 3))]
            if by:
                out.append({"head": "By the artist only:" if out else none + "By the artist only:",
                            "results": by})
        return out

    def best(self, artist: str, title: str, catno: str = "", label: str = "",
             kind: str = "lp", text: str = "") -> dict | None:
        """"Is it this?": the one entry that fits the app's guess best (what "Name it" would
        list first), with what read off the record agrees with it: {"fits": [...]} out of
        "catno" and "label". When its name alone does not settle it, the entry the rest of
        what was read (`text`) spells out. None when nothing comes close."""
        artist, title = artist.strip()[:200], title.strip()[:200]
        return (self._best(artist, title, catno, label, kind)
                or self._spelled(artist, title, catno, label, kind, text))

    def _spelled(self, artist: str, title: str, catno: str, label: str, kind: str,
                 text: str) -> dict | None:
        """The closest entry whose name is spelled out on the record: every telling word of its
        title and artist was read (a letter wrong is forgiven), every word of the title read
        is in its name, and it names no number the record does not show
        (docs/suggestions-2026-12-16.md). Only ever a question to the owner."""
        cut = {"spelled_words": 3, "spelled_alike": 84, **self.ncfg}

        def tell(s: str) -> list[str]:
            return [w for w in words(s) if w not in SMALL and (len(w) > 1 or w.isdigit())]

        def bare(s: str) -> str:
            return re.sub(r"\(.*?\)", " ", s)

        def has(w: str, among: set[str]) -> bool:
            return w in among or len(w) > 4 and any(
                abs(len(x) - len(w)) < 2 and fuzz.ratio(w, x) >= cut["spelled_alike"] for x in among)
        said = [w for w in tell(bare(title)) if len(w) > 3 or w.isdigit()]
        if not said:
            return None
        read = set(tell(f"{artist} {title} {label} {text}"))
        for q in (f"{artist} {title}".strip(), text[:300]):
            for c in self.loose(q, kind, 8, text)[0][:5] if q.strip() else []:
                who = [] if re.match(r"(?i)(various|unknown|no artist)\b", c["artist"]) else tell(c["artist"])
                what = tell(bare(c["title"])) or tell(c["title"])
                name = set(tell(f"{c['artist']} {c['title']}"))
                if (len({*who, *what}) >= cut["spelled_words"] and set(what) - set(who)
                        and all(has(w, read) for w in (*who, *what) if len(w) > 2 or w.isdigit())
                        and all(has(w, name) for w in said)
                        and {w for w in name if w.isdigit()} <= read):
                    return {**self._fits(c, catno, label), "spelled": True}
        return None

    def _best(self, artist: str, title: str, catno: str, label: str, kind: str) -> dict | None:
        if not title:
            return None
        got = self.search(" - ".join(x for x in (artist, title) if x), kind, 8)
        if not got:
            near = self.closest(artist, title, catno, label, kind)
            got = near[0]["results"] if near and self.near is not None else []
        if not got:
            return None
        first = self._fits(got[0], catno, label)
        if "catno" not in first["fits"] and sum(x.isdigit() for x in catno) >= 3:
            # the number read is on another entry of that name (Sam's Song on the EP ED 2001,
            # not the single): the entry that carries it is the better guess
            for c in self.loose(" ".join(x for x in (artist, title, catno) if x), kind)[0][:5]:
                c = self._fits(c, catno, label)
                if "catno" in c["fits"] and self._named_alike(c, artist, title):
                    return c
        return first if "catno" in first["fits"] or self._close(first, artist, title) else None

    def _close(self, c: dict, artist: str, title: str) -> bool:
        """Near enough to ask "Is it this?" about on its name: the title, and the artist too
        (or, when another artist is named, the whole title and the label)."""
        cut = {"isit_title": 75, "isit_artist": 80, "isit_title_alone": 90, **{k: v for k, v in self.ncfg.items() if k.startswith("isit_")}}
        t = max(fuzz.token_sort_ratio(title, x, processor=utils.default_process)
                for x in (c["title"], *c["title"].split(" / ")))
        loose = re.compile(r"(various|unknown)\b", re.IGNORECASE)
        who = (not artist or loose.match(artist) or loose.match(c["artist"])
               or fuzz.token_set_ratio(artist, c["artist"], processor=utils.default_process)
               >= cut["isit_artist"])
        return bool(t >= cut["isit_title"] and who
                    or t >= cut["isit_title_alone"] and "label" in c["fits"])

    def _fits(self, c: dict, catno: str, label: str) -> dict:
        """`c` with what it shares with the label and number read off the record."""
        rows = [c]
        if c["master"]:  # the album's pressings: any of them may carry the number or label
            rows = self._rows("releases r where r.master_id = ?", (int(c["ref"][1:]),), 2000)
        num = [r for r in rows if catno and len(key(catno)) >= 3 and same_catno(r["catno"], catno)]
        co = [r for r in num or rows if label and same_artist(r["label"], label, 80)]
        shown = next(iter(co if num else num or co), None) or (num or [c])[0]
        return {**c, "label": re.sub(r"\s*\(\d+\)", "", shown["label"]), "catno": shown["catno"],
                "fits": [k for k, x in (("catno", num), ("label", co)) if x]}

    @staticmethod
    def _named_alike(c: dict, artist: str, title: str) -> bool:
        """A number alone is on many records: the artist or the title must agree too."""
        return any(x and same_artist(c[y], x, 80) for x, y in (
            (artist, "artist"), (title, "title"), (artist, "title")))

    @staticmethod
    def _cand(e: dict, master: bool) -> dict:
        return {"ref": e["pick"], "master": master, "artist": re.sub(r"\s*\(\d+\)", "",
                e["artist"]), "title": e["title"], "label": re.sub(r"\s*\(\d+\)", "",
                e["label"]), "catno": e["catno"], "year": e["year"], "country": e["country"],
                "fmt": e["fmt"], "release_id": e["release_id"],
                "pressings": e.get("pressings", 1)}

    def price(self, release_id: str, fetch: bool) -> dict:
        """Lowest asking price, copies for sale, want and have: from the cache, and from
        Discogs (read-only) only when `fetch` (never while a page is being drawn)."""
        c = self.client if fetch else self.cached
        if c is None:
            return {}
        try:
            d = c.release(release_id)
        except DiscogsError:
            return {}
        com = d.get("community") or {}
        return {"value": d.get("lowest_price"), "for_sale": d.get("num_for_sale") or 0,
                "want": com.get("want") or 0, "have": com.get("have") or 0}

    def suggested(self, ids: list[str], grade: str, fetch: bool = False
                  ) -> tuple[float, float] | None:
        """What Discogs suggests a copy in `grade` goes for, lowest and highest over these
        pressings: from the cache (however old), asked of Discogs (read-only) only when `fetch`."""
        from crategoblin.price import suggest
        got = []
        for i in ids:
            if fetch and self.client is not None:
                suggest.for_client(self.client, self.suggestions).get(i)
            elif self.cached is not None:
                try:
                    d = suggest.parse(self.cached.get(
                        f"/marketplace/price_suggestions/{i}", max_age_days=3650))
                except (DiscogsError, OSError, ValueError):
                    continue
                if d.get(grade) is not None:
                    got.append(d[grade])
        return (min(got), max(got)) if got else None

    def resolve(self, rec: dict, fix: dict, kind: str = "lp") -> dict | None:
        """What the owner's fix names: {"artist", "title", "catno", "release"?}, or None."""
        v = fix.get("verdict")
        if v == -1 and fix.get("pick"):
            e = self.entry(fix["pick"], kind)
            if e:
                name = f"{e['artist']} - {e['title']}"
                return {"artist": re.sub(r"\s*\(\d+\)", "", e["artist"]), "title": e["title"],
                        "catno": "" if e["master_pick"] else e["catno"],
                        "said": fix.get("correction") or name, "release": e}
        if v == 1 and str(fix.get("pick") or "").startswith("r"):
            # the name confirmed and the pressing picked (pmg's ruling on Woman, 5001621)
            e = self.entry(fix["pick"], kind)
            if e:
                said = ", ".join(str(x) for x in (e.get("label"), e.get("catno"), e.get(
                    "country"), e.get("year")) if x)
                return {"artist": rec.get("artist"), "title": rec.get("title"),
                        "catno": e["catno"], "said": f"the pressing: {said}", "release": e}
        if v == 1 and fix.get("catno_fix"):
            own = str(rec.get("id")) if rec.get("kind") == "release" else ""
            rel = self.by_catno(rec.get("artist") or "", fix["catno_fix"], own)
            return {"artist": rec.get("artist"), "title": rec.get("title"),
                    "catno": split_fix(fix["catno_fix"])[1], "said": fix["catno_fix"],
                    "release": rel}
        if v == -1 and fix.get("correction"):
            artist, _, title = fix["correction"].partition(" - ")
            note = re.search(r"\(([^)]*\d[^)]*)\)\s*$", title)  # "(RCA Victor CEP-6144X)"
            title = re.sub(r"\s*\([^)]*\)\s*$", "", title).strip()  # "(side 3)"
            # a name alone can name another format of the same song (Tango on a 10" LP
            # for the EP): only a catalog number in the correction picks the release
            rel = self.by_catno(artist.strip(), note.group(1)) if note else None
            # without a release, no number: the one read belongs to the doubtful reading
            return {"artist": artist.strip(), "title": title or artist.strip(),
                    "catno": rel["catno"] if rel else typed(note), "said": fix["correction"],
                    "release": rel}
        return None

    def warm(self, rec: dict, fix: dict, kind: str = "lp") -> None:
        """Look the named release's price up now (when a verdict is saved)."""
        got = self.resolve(rec, fix, kind)
        if got and got["release"]:
            self.price(got["release"]["release_id"], fetch=True)

    def apply(self, recs: list[dict], reviewed: dict[str, dict], rkey,
              kind: str = "lp") -> list[dict]:
        """Copies of the records with this person's fixes shown (only fixes of the record
        as it is named now: a re-run that names the moment differently leaves them out)."""
        out = []
        for r in recs:
            fix = reviewed.get(rkey(r))
            got = None
            if fix and (fix.get("kind"), str(fix.get("id"))) == (r.get("kind"), str(r.get("id"))):
                got = self.resolve(r, fix, kind)
            if not got and fix and fix.get("verdict") == -1 and (
                    fix.get("kind"), str(fix.get("id"))) == (r.get("kind"), str(r.get("id"))):
                # Wrong with no name yet: the app's match is not shown as fact any more
                r = {k: v for k, v in r.items() if k not in WRONG_NAME}
                r.update(renamed=True, wrong_only=True, value=None, tier="", flip=False,
                         fixed_url="", source="marked wrong: no price until it is named")
                out.append(r)
                continue
            if not got:
                out.append(r)
                continue
            was = {k: r.get(k) for k in ("artist", "title", "catno", "value")}
            r = {**r, "artist": got["artist"] or r.get("artist"),
                 "title": got["title"] or r.get("title"),
                 "catno": got["catno"] or ("" if fix["verdict"] == -1 else r.get("catno")),
                 "corrected": got["said"],
                 "corrected_was": was}
            rel = got["release"]
            renamed = (got["artist"], got["title"]) != (was["artist"], was["title"])
            if not renamed and fix["verdict"] == -1 and rel and rel.get("master_id"):
                # Wrong, then a record of the same name: another album (Wilson Pickett's 1987
                # promo 12-inch "In The Midnight Hour", not his 1965 LP) is still a new name
                own = r.get("id") if r.get("kind") == "master" else r.get("master_id")
                renamed = str(rel["master_id"]) != str(own or "")
            if renamed:  # what the wrong name brought along goes with it
                for k in WRONG_NAME:
                    if not (k == "set_line" and r.get("set_label")):  # the disc's own label
                        r.pop(k, None)
                r["renamed"] = True
            if rel and rel.get("master_pick"):
                p = self.price(rel["release_id"], fetch=False)
                fmt = '7"' if kind == "45" else "LP"
                from urllib.parse import urlencode
                r.update(fixed_url="https://www.discogs.com/sell/list?" + urlencode(
                    {"master_id": rel["master_id"], "format": "Vinyl", "format_desc": fmt}),
                         fixed_release=rel["release_id"], fixed_master=rel["master_id"],
                         check=False, big=False, check_pressing=False, confirmed=True)
                self.music(r, rel)
                if p:
                    r.update(value=p["value"], price_for_sale=p["for_sale"],
                             for_sale=p["for_sale"], want=p["want"], have=p["have"],
                             tier=tier(p["value"], self.tiers) if self.tiers else r.get("tier"),
                             rough=False, value_high=None, trust="ok", flip=False,
                             source="lowest asking price of its main pressing "
                                    "(you named the album, not the pressing)")
                else:
                    r.update(value=None, tier="", flip=False, source="price not looked up yet")
            elif rel:
                p = self.price(rel["release_id"], fetch=False)
                for k in PRESSING_GUESS:  # the pressing is known: no other pressing's lines
                    r.pop(k, None)
                if renamed:
                    r.update(fixed_release=rel["release_id"],
                             fixed_master=rel.get("master_id") or "")
                    self.music(r, rel)
                r.update(fixed_url=f"https://www.discogs.com/release/{rel['release_id']}",
                         catno=rel["catno"] or r["catno"], check=False, big=False,
                         check_pressing=False, confirmed=True)
                if p:
                    r.update(value=p["value"], price_for_sale=p["for_sale"],
                             for_sale=p["for_sale"], want=p["want"], have=p["have"],
                             tier=tier(p["value"], self.tiers) if self.tiers else r.get("tier"),
                             rough=False, value_high=None, trust="ok", flip=False,
                             source="lowest asking price, the pressing you named" + (
                                 f" (first of {rel['entries']} Discogs entries with that number)"
                                 if rel.get("entries", 1) > 1 and not rel.get("own") else ""))
                else:
                    r.update(value=None, tier="", flip=False, source="price not looked up yet")
            elif renamed:
                # named by the owner: nothing left to review, though it has no price
                r.update(value=None, tier="", flip=False, fixed_url="", check=False, big=False,
                         check_pressing=False, confirmed=True,
                         source="no single Discogs release found for your name")
            songs = self.songs.get(str((rel or {}).get("release_id") or ""))
            if songs:
                r["series"], r["title"] = r["title"], songs
            out.append(r)
        return out

    def music(self, r: dict, rel: dict) -> None:
        """Keeper score, rating and Top rated for the release the owner named, from the
        cached Discogs release (no network while a page is drawn)."""
        from crategoblin.price import keeper, listen

        if self.cached is None:
            return
        try:
            d = self.cached.release(rel["release_id"])
        except DiscogsError:
            return
        if not d.get("community"):
            return
        mid = rel.get("master_id") or ""
        con = self.kinds
        with self._lock:
            year = keeper.master_year(con, mid) if mid and con is not None else None
            n = keeper.artist_masters(con, rel.get("artist") or "") if con is not None else 0
        f = keeper.facts(d, year, n)
        com = d.get("community") or {}
        want, have = int(com.get("want") or 0), int(com.get("have") or 0)
        r["keeper"], r["keeper_why"] = keeper.score(f, want, have, self.kcfg)
        r["rating"], r["votes"] = f["rating"], f["votes"]
        r["good_listen"] = listen.score(f["rating"], f["votes"], want, self.lcfg, have,
                                        listen.compilation(d))
