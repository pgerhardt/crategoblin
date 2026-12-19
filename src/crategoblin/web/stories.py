"""Record stories: a short "why this record is interesting" card in a record's details.

Grounded, never invented:
1. Facts are gathered first: the Discogs release (and its master): label, year, country,
   styles, credits, notes, want/have and rating; then Wikipedia (its public API, from the
   box, artist and title text only, cached, paced, a generic User-Agent): the song or
   album's page and the artist's page, each only when the page is plainly about them.
2. The local model writes 2 to 4 sentences from those facts only.
3. A check keeps a sentence only when every name, year, number, quotation and superlative
   in it is found in the gathered text. With too little left, the card is one plain line
   (label, year, style) or nothing.
Claude (Haiku) can write instead when the local write-up fails the check, for notable
records only, under its own per-story cap; it is off by default ([stories]).
Stories are cached per master (per release when there is none), so each is written once.
Never in the naming or pricing path: written when details are opened, and ahead of time
only for notable records while no crate is being worked on.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import urllib.parse
from pathlib import Path

from rapidfuzz import fuzz

DEFAULTS = {"enabled": True, "cache_dir": "data/stories", "wiki_gap_s": 1.0,
            "wiki_timeout_s": 10, "wiki_chars": 3500, "min_sentences": 1, "max_sentences": 4,
            "title_min": 88, "artist_min": 88, "llm_max_tokens": 400,
            "claude_fallback": False, "claude_model": "claude-haiku-5-5",
            "claude_max_usd_per_story": 0.005,
            "ahead": False, "claude_check": False,
            "claude_max_usd_per_day": 0.25, "wiki_backoff_s": 60, "wiki_backoff_max_s": 1800}


class WikiAway(RuntimeError):
    """Wikipedia refused lately (403/429): not asked again until the back-off ends."""
UA = "record-stories/0.1"  # no names or contacts
WIKI = "https://en.wikipedia.org/w/api.php"

PROMPT = """You write a short note for a record collector about why a record is \
interesting: its story, who made it, what happened to it.

Use ONLY the facts below. Do not add anything you know from elsewhere. Every name, year, \
number and claim in your sentences must appear in the facts. No praise or superlatives \
that the facts do not state. If the facts say little of interest, write fewer sentences.

The record: {artist} - {title} ({kind}).

Facts:
{facts}

Lead with what is most interesting about this record or its song: its history, the \
people behind it, what happened to it. Keep facts with the record they belong to: do not \
say this record did what the facts say another record did. Do not list genres or \
collector counts. Write 2 to 4 short sentences. Answer with JSON only: {{"sentences": ["...", "..."]}}"""

VERIFY = """Facts:
{facts}

Sentence: {sentence}

Split the sentence into its separate claims. For each claim, copy the exact words from \
the facts that state it. A claim counts only if those words say the same thing about the \
same record, song, person, year and event: a fact about a different record, or a year \
that belongs to something else, does not count. Answer with JSON only:
{{"claims": [{{"claim": "...", "quote": "exact words from the facts, or empty"}}], \
"supported": true or false}}"""

# words that may start a sentence or join names without being facts themselves
COMMON = {"a", "an", "the", "this", "that", "these", "those", "it", "its", "his", "her",
          "their", "he", "she", "they", "we", "you", "i", "in", "on", "at", "of", "for",
          "to", "from", "by", "with", "and", "or", "but", "as", "after", "before",
          "when", "while", "during", "later", "then", "also", "both", "one", "two",
          "three", "first", "second", "side", "record", "records", "single", "singles",
          "song", "songs", "album", "albums", "label", "released", "release",
          "recorded", "recording", "version", "versions", "cover", "covers", "b-side",
          "a-side", "lp", "ep", "chart", "charts", "hit", "hits", "number", "no",
          "band", "group", "singer", "artist", "producer", "written", "wrote", "writer",
          "co", "was", "were", "is", "are", "be", "been", "has", "had", "have",
          "became", "become", "did", "does", "not", "only", "original", "originally",
          "year", "years", "early", "late", "mid"}
SUPER = re.compile(r"\b(best|greatest|biggest|first|most|only|legendary|iconic|famous|"
                   r"classic|seminal|landmark|influential|acclaimed|definitive|rare|"
                   r"rarest|highest|top)\b", re.IGNORECASE)
# with only Discogs notes to go on, a sentence must be about the music or its history
MUSIC = re.compile(r"\b(recorded|recording session|written|wrote|composed|hit|charts?|film|"
                   r"movie|picture|tour|concert|live at|originally|award|grammy|debut|"
                   r"banned|withdrawn|soundtrack|session)\b", re.IGNORECASE)
YEAR = re.compile(r"\b(1[89]\d\d|20\d\d)s?\b")
NUM = re.compile(r"\b\d[\d,.]*\b")
QUOTE = re.compile(r"(?:^|(?<=\s))[\"“‘]([^\"”’]{2,80})[\"”’]|(?:^|(?<=\s))'([^']{2,80})'"
                   r"(?=[\s.,;:!?]|$)")
NAME = re.compile(r"\b([A-Z][\w'’.\-]+(?:\s+(?:[A-Z][\w'’.\-]+|&|and|of|the|de|von))*)")


def norm(s: str) -> str:
    s = (s or "").replace("’", "'").replace("“", '"').replace("”", '"').lower()
    return re.sub(r"\s+", " ", s)


def clean_title(s: str) -> str:
    s = re.sub(r"\s*\([^)]*\)", "", s or "")
    return s.split(" / ")[0].strip()


def clean_artist(s: str) -> str:
    return re.sub(r"\s*\(\d+\)$", "", (s or "").strip())


def supported(sentence: str, text: str) -> tuple[bool, list[str]]:
    """Is every checkable part of the sentence found in the facts? (ok, what was missing)"""
    t = norm(text)
    missing = []
    for y in YEAR.findall(sentence):
        if y not in t:
            missing.append(y)
    for n in NUM.findall(sentence):
        if not YEAR.fullmatch(n) and n.strip(".,") not in t:
            missing.append(n)
    for q in (a or b for a, b in QUOTE.findall(sentence)):
        if norm(q).strip(" ,.") not in t:
            missing.append(f'"{q}"')
    for w in SUPER.findall(sentence):
        if not re.search(rf"\b{w.lower()}\b", t):
            missing.append(w)
    for name in NAME.findall(sentence):
        words = [w for w in re.split(r"\s+", name) if w.lower().strip(".'’") not in COMMON]
        for w in words:
            w = w.strip(".,'’")
            if len(w) >= 2 and w[0].isupper() and norm(w) not in t:
                missing.append(w)
    return not missing, missing


def quoted(quote: str, text: str) -> bool:
    """Is the model's quote really in the facts (allowing for spacing, quote marks and a
    shortened quote)?"""
    def bare(s: str) -> str:
        return re.sub(r"[\"'‘’“”]", "", norm(s))

    q, t = bare(quote).strip(" .,…"), bare(text)
    if q in t:
        return True
    parts = [p.strip(" .,") for p in re.split(r"\.\.\.|…", q) if len(p.strip()) > 8]
    return bool(parts) and all(p in t for p in parts)


def _names(xs: list[str]) -> str:
    xs = list(dict.fromkeys(xs))
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def local_facts(d: dict, people=None, cfg: dict | None = None, known=None) -> list[dict]:
    """At most two plain sentences from the Discogs data this box holds, the most telling
    first, each with the field it comes from ({"sentence", "from"}): how wanted it is
    (Discogs' want and have counts), who the artist is (the dump's artists: a line-up of 2
    to 4, the groups a person was in) and who produced it (the release's credits, when that
    is another name with records of its own: `known(name)`). [] when there is nothing to
    say. `people(artist_id) -> {"members", "groups"}` reads artists.db."""
    cfg = cfg or {}
    demand, who, made = [], [], []
    a = next((x for x in d.get("artists") or [] if x.get("id")), None)
    name = clean_artist((a or {}).get("name", ""))
    if a and people and name.lower() not in ("various", "unknown artist"):
        p = people(int(a["id"])) or {}
        members = [clean_artist(m) for m in p.get("members") or []]
        if 2 <= len(members) <= 4:  # a whole small line-up; a long one is not who they "were"
            who.append({"sentence": f"{name} were {_names(members)}.",
                        "from": "Discogs artist data: members"})
        groups = [g for g in (clean_artist(g) for g in p.get("groups") or [])
                  if norm(name.split()[-1]) not in norm(g)][:3]  # not "<name> And His Orchestra"
        if groups:
            who.append({"sentence": f"{name} was also in {_names(groups)}.",
                        "from": "Discogs artist data: groups"})
    by = [n for n, role in d.get("credits") or [] if re.search(r"\bProducer\b", role or "")
          and norm(n) not in norm(name) and known and known(n)]  # not Herb Alpert's own
    if by:
        made.append({"sentence": f"Produced by {_names(by[:2])}.",
                     "from": "Discogs credits: Producer"})
    want, have = int(d.get("want") or 0), int(d.get("have") or 0)
    if want >= int(cfg.get("facts_want_min", 25)) and want > have:
        demand.append({"sentence": f"More collectors want it than have it on Discogs: "
                                   f"{want:,} want it, {have:,} have it.",
                       "from": "Discogs community: want, have"})
        order = demand + who + made
    else:
        if want >= int(cfg.get("facts_want_many", 300)):
            demand.append({"sentence": f"{want:,} collectors want it on Discogs "
                                       f"({have:,} have it).",
                           "from": "Discogs community: want, have"})
        order = who + made + demand
    return order[:2]


def people_reader(path: Path):
    """people(artist_id) from artists.db (the dump's artists: groups and members)."""
    import sqlite3

    if not path.exists():
        return None
    lock = threading.Lock()
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)

    def people(aid: int) -> dict:
        with lock:
            members = [r[0] for r in con.execute(
                "select x.name from links l join artists x on x.id = l.b "
                "where l.a = ? and l.kind = 'member' order by x.name", (aid,))]
            groups = [r[0] for r in con.execute(
                "select x.name from links l join artists x on x.id = l.a "
                "where l.b = ? and l.kind = 'member' order by x.name", (aid,))]
        return {"members": members, "groups": groups}
    return people


def known_reader(path: Path):
    """known(name): the name has records of its own in the catalog (the dump's masters)."""
    import sqlite3

    if not path.exists():
        return None
    lock = threading.Lock()
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)

    def known(name: str) -> bool:
        words = re.findall(r"\w+", clean_artist(name))
        if not words:
            return False
        q = " ".join(f'"{w}"' for w in words)
        with lock:
            rows = con.execute("select m.artist from masters_fts f join masters m on "
                               "m.master_id = f.rowid where masters_fts match ? limit 200",
                               (f"artist: ({q})",)).fetchall()
        return any(norm(clean_artist(a or "")) == norm(clean_artist(name)) for (a,) in rows)
    return known


def plain_line(f: dict) -> str:
    """One plain line from the Discogs facts (label, year, country, style), or ""."""
    bits = [x for x in (f.get("label"), str(f.get("year") or "") or None,
                        f.get("country")) if x]
    style = ", ".join((f.get("styles") or [])[:2])
    if style:
        bits.append(style)
    return " · ".join(bits)


class Stories:
    def __init__(self, cfg: dict, root: Path, client=None, wiki_fetch=None, llm=None,
                 claude=None, checker=None):
        """`client`: the Discogs client (read-only). `wiki_fetch(params) -> dict`,
        `llm(prompt) -> str` and `claude(prompt) -> (text, usd)` are replaced in tests."""
        self.cfg = {**DEFAULTS, **(cfg.get("stories") or {})}
        self.on = bool(self.cfg["enabled"])
        self.dir = root / self.cfg["cache_dir"]
        self.client = client
        self.vlm = cfg.get("vlm") or {}
        self._wiki = wiki_fetch or self._wiki_http
        self._llm = llm or self._llm_http
        self._claude = claude
        if claude is None and self.cfg["claude_fallback"] and cfg.get("claude"):
            self._claude = claude_writer(cfg["claude"], root, self.cfg)
        self._checker = checker
        art = (cfg.get("catalog") or {}).get("artists_db", "data/discogs/artists.db")
        self._people = people_reader(root / art) if self.cfg.get("local_facts", True) else None
        cat = (cfg.get("catalog") or {}).get("db_path", "")
        self._known = known_reader(root / cat) if cat and self._people else None
        if checker is None and self.cfg["claude_check"] and cfg.get("claude"):
            self._checker = claude_checker(cfg["claude"], root, self.cfg)
        self._lock = threading.Lock()
        self._last = 0.0
        self._writing: dict[str, threading.Lock] = {}
        self._kind45 = False
        self._net = threading.Lock()   # one Wikipedia request at a time, from the whole box
        self._away_until = 0.0         # Wikipedia refused: wait until then (doubling)
        self._backoff = 0.0
        self._queue: list = []         # stories asked for on a sheet, written one by one
        self._queued: set[str] = set()
        self._wake = threading.Condition()
        self._worker: threading.Thread | None = None

    @property
    def refused(self) -> bool:
        return time.time() < self._away_until

    # ---- the network -----------------------------------------------------------------

    def _wiki_http(self, params: dict) -> dict:
        import httpx

        r = httpx.get(WIKI, params={**params, "format": "json", "formatversion": 2},
                      headers={"User-Agent": UA}, timeout=float(self.cfg["wiki_timeout_s"]))
        if r.status_code in (403, 429):
            raise RuntimeError(f"wikipedia refused ({r.status_code})")
        r.raise_for_status()
        return r.json()

    def wiki(self, **params) -> dict:
        """One Wikipedia API call, cached on disk; one at a time and at most one every
        `wiki_gap_s`. A refusal (403/429) backs off: no request for `wiki_backoff_s`,
        doubling up to `wiki_backoff_max_s`, and WikiAway meanwhile."""
        key = hashlib.sha1(json.dumps(params, sort_keys=True).encode()).hexdigest()
        f = self.dir / "wiki" / f"{key}.json"
        if f.exists():
            return json.loads(f.read_text())
        with self._net:
            if self.refused:
                raise WikiAway("wikipedia backing off")
            wait = self._last + float(self.cfg["wiki_gap_s"]) - time.time()
            if wait > 0:
                time.sleep(wait)
            self._last = time.time()
            try:
                got = self._wiki(params)
            except RuntimeError as e:
                if "refused" not in str(e):
                    raise
                self._backoff = min(max(2 * self._backoff, float(self.cfg["wiki_backoff_s"])),
                                    float(self.cfg["wiki_backoff_max_s"]))
                self._away_until = time.time() + self._backoff
                print(f"stories: {e}; asking again in {self._backoff:.0f} s", flush=True)
                raise WikiAway(str(e)) from e
            self._backoff = 0.0
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(got))
        return got

    def _llm_http(self, prompt: str) -> str:
        from crategoblin.identify.vlm import http_transport

        return http_transport([{"role": "user", "content": prompt}],
                              {**self.vlm, "max_tokens": int(self.cfg["llm_max_tokens"]),
                               "temperature": 0.0})

    # ---- facts -----------------------------------------------------------------------

    def discogs(self, kind: str, id_: str) -> dict:
        """Facts from Discogs (cached client, read-only): {lines, label, year, ...}."""
        if self.client is None or kind not in ("master", "release"):
            return {}
        try:
            rel = m = None
            if kind == "master":
                m = self.client.master(id_)
                rid = m.get("main_release")
                rel = self.client.release(rid) if rid else None
            else:
                rel = self.client.release(id_)
                if rel.get("master_id"):
                    m = self.client.master(rel["master_id"])
        except Exception:  # noqa: BLE001 - no Discogs, no Discogs facts
            return {}
        rel, m = rel or {}, m or {}
        labels = rel.get("labels") or []
        label = labels[0].get("name", "") if labels else ""
        catno = labels[0].get("catno", "") if labels else ""
        year = m.get("year") or rel.get("year") or ""
        styles = list(dict.fromkeys((m.get("styles") or []) + (rel.get("styles") or [])))
        genres = list(dict.fromkeys((m.get("genres") or []) + (rel.get("genres") or [])))
        lines = []
        artist = ", ".join(clean_artist(a.get("name", "")) for a in rel.get("artists") or [])
        lines.append(f"Discogs, this record: {artist} - {rel.get('title') or m.get('title') or ''}."
                     f" Label: {label}. Catalog number: {catno}. Release date of this "
                     f"pressing: {rel.get('released') or year or 'not given'}. Country: "
                     f"{rel.get('country') or 'not given'}.")
        fmts = [" ".join([f.get("name", ""), *(f.get("descriptions") or [])])
                for f in rel.get("formats") or []]
        if fmts:
            lines.append("Discogs format: " + "; ".join(fmts) + ".")
        if genres or styles:
            lines.append(f"Discogs genres and styles: {', '.join(genres + styles)}.")
        credits = [f"{clean_artist(x.get('name', ''))} ({x.get('role', '')})"
                   for x in rel.get("extraartists") or [] if x.get("name")]
        if credits:
            lines.append("Discogs credits: " + "; ".join(credits[:12]) + ".")
        tracks = [t.get("title", "") for t in rel.get("tracklist") or [] if t.get("title")]
        if tracks:
            lines.append("Discogs tracklist: " + "; ".join(tracks[:14]) + ".")
        com = rel.get("community") or {}
        if com.get("want") or com.get("have"):
            lines.append(f"Discogs community: {com.get('want', 0)} want it, "
                         f"{com.get('have', 0)} have it.")
        notes = re.sub(r"\[url=[^\]]*\]|\[/url\]|\[[mrla]=?\d+\]", "", rel.get("notes") or "")
        notes = re.sub(r"\s+", " ", notes).strip()
        if notes:
            lines.append("Discogs release notes: " + notes[:1200])
        url = (f"https://www.discogs.com/master/{m['id']}" if m.get("id")
               else f"https://www.discogs.com/release/{rel.get('id')}" if rel.get("id") else "")
        return {"lines": lines, "label": label, "year": year, "country": rel.get("country"),
                "styles": styles or genres, "url": url,
                "want": int(com.get("want") or 0), "have": int(com.get("have") or 0),
                "artists": [{"id": a.get("id"), "name": a.get("name", "")}
                            for a in rel.get("artists") or []],
                "credits": [(clean_artist(x.get("name", "")), x.get("role", ""))
                            for x in rel.get("extraartists") or [] if x.get("name")]}

    def relevant(self, text: str, mention: list[str]) -> str:
        """The page's introduction plus the paragraphs that mention the record, to the
        configured length."""
        limit = int(self.cfg["wiki_chars"])
        paras = [p.strip() for p in text.split("\n") if p.strip()]
        intro = []
        for p in paras:
            if p.startswith("=="):
                break
            intro.append(p)
        out = "\n".join(intro)[: limit // 3]
        names = [norm(m) for m in mention if len(m) >= 4]
        for p in paras[len(intro):]:
            if p.startswith("==") or not any(n in norm(p) for n in names):
                continue
            if len(out) + len(p) > limit:
                continue
            out += "\n" + p
        return out

    def _page(self, query: str, want_title: str, artist: str, about_artist: bool,
              mention: list[str] | None = None, also: list[str] | None = None) -> dict | None:
        """The Wikipedia page a search finds that is plainly about this song, album or
        artist: its title fits, and (for a song or album) the artist is named in it."""
        try:
            hits = self.wiki(action="query", list="search", srsearch=query,
                             srlimit=5).get("query", {}).get("search") or []
        except WikiAway:
            raise  # not "no page": the story waits for Wikipedia
        except Exception:  # noqa: BLE001 - Wikipedia away or refusing: no Wikipedia facts
            return None
        a_min, t_min = float(self.cfg["artist_min"]), float(self.cfg["title_min"])
        # a page named for what is wanted first: "X (album)" / "X (song)" / "X (band)",
        # then a bare title, then other namesakes ("Andy Williams (guitarist)")
        kinds = (r"\((?:[^)]*\s)?(?:singer|musician|band|group|duo|composer|pianist|"
                 r"conductor|bandleader|entertainer|rapper)\)" if about_artist
                 else r"\((?:[^)]*\s)?(?:song|single)\)" if self._kind45
                 else r"\((?:[^)]*\s)?(?:album|ep|soundtrack)\)")

        def rank(h: dict) -> int:
            t = h.get("title", "")
            return 0 if re.search(kinds, t, re.IGNORECASE) else 1 if "(" not in t else 2
        hits = sorted(hits, key=rank)
        for h in hits:
            title = h.get("title", "")
            bare = re.sub(r"\s*\([^)]*\)$", "", title)
            if about_artist:
                if fuzz.ratio(norm(bare), norm(artist)) < a_min:
                    continue
            elif fuzz.ratio(norm(bare), norm(want_title)) < t_min:
                continue
            try:
                pages = self.wiki(action="query", prop="extracts", explaintext=1,
                                  redirects=1, titles=title).get("query", {}).get("pages") or []
            except WikiAway:
                raise
            except Exception:  # noqa: BLE001
                return None
            text = (pages[0].get("extract") if pages else "") or ""
            if not text or "may refer to" in text[:300]:
                continue
            if not about_artist and norm(artist.split(" & ")[0].split(" and ")[0]) not in norm(text):
                continue
            if about_artist and "(" in title and not any(
                    norm(w) in norm(text) for w in (mention or []) + (also or []) if len(w) >= 3):
                continue  # a namesake: names neither the record nor its label
            return {"title": title, "text": self.relevant(text, mention or [want_title]),
                    "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(
                        title.replace(" ", "_"))}
        return None

    def facts(self, rec: dict, kind45: bool) -> dict:
        artist, title = clean_artist(rec.get("artist") or ""), rec.get("title") or ""
        d = self.discogs(str(rec.get("kind") or ""), str(rec.get("id") or ""))
        self._kind45 = kind45
        song = clean_title(title)
        wiki = []
        if artist and song and artist.lower() not in ("various", "various artists"):
            what = "song" if kind45 else "album"
            mention = [clean_title(x) for x in title.split(" / ")]
            p = self._page(f"{song} {artist} {what}", song, artist, False, mention)
            if p:
                wiki.append(p)
            label = (d.get("label") or "").split(" ")[0]
            a = self._page(f"{artist} musician", "", artist, True, mention, [label])
            if a and all(a["title"] != x["title"] for x in wiki):
                wiki.append(a)
        lines = list(d.get("lines") or [])
        for p in wiki:
            lines.append(f"Wikipedia, {p['title']}: {p['text']}")
        sources = ([{"name": "Wikipedia", "url": p["url"]} for p in wiki]
                   + ([{"name": "Discogs", "url": d["url"]}] if d.get("url") else []))
        return {"text": "\n".join(lines), "sources": sources, "discogs": d,
                "wiki": [p["title"] for p in wiki]}

    # ---- writing ---------------------------------------------------------------------

    def key(self, rec: dict) -> str:
        return f"{rec.get('kind')}-{rec.get('id')}"

    def cached(self, rec: dict) -> dict | None:
        f = self.dir / f"{self.key(rec)}.json"
        return json.loads(f.read_text()) if f.exists() else None

    def story(self, rec: dict, kind45: bool = False, notable: bool = False) -> dict:
        """{"sentences", "plain", "sources", "dropped", "by"} for a named record (cached)."""
        if not self.on or rec.get("kind") not in ("master", "release"):
            return {"sentences": [], "plain": "", "sources": [], "dropped": [], "by": ""}
        got = self.cached(rec)
        if got is not None:
            return self._refresh(rec, got)
        with self._lock:
            lock = self._writing.setdefault(self.key(rec), threading.Lock())
        with lock:  # one writer per record
            got = self.cached(rec)
            if got is not None:
                return got
            try:
                got = self._write(rec, kind45, notable)
            except WikiAway:
                return self.waiting(rec)  # shown plain, not kept: written later
            if self._checker and got["sentences"] and not got.get("checked"):
                return got  # Claude could not check it (away, or a cap): shown, not kept
            self.dir.mkdir(parents=True, exist_ok=True)
            (self.dir / f"{self.key(rec)}.json").write_text(json.dumps(got, indent=1))
            return got

    def waiting(self, rec: dict) -> dict:
        """The plain line while a record's story is still to be written."""
        try:
            plain = plain_line(self.discogs(str(rec.get("kind") or ""), str(rec.get("id") or "")))
        except Exception:  # noqa: BLE001 - Discogs away: no line either
            plain = ""
        return {"sentences": [], "plain": plain, "sources": [], "dropped": [], "by": "",
                "pending": True}

    def request(self, rec: dict, kind45: bool = False) -> dict:
        """A record's story for a sheet being opened: the cached one, or the plain line
        now and the story queued, written in the background one record at a time (so
        opening sheets never fires Wikipedia requests of its own)."""
        if not self.on or rec.get("kind") not in ("master", "release"):
            return self.story(rec, kind45)
        got = self.cached(rec)
        if got is not None:
            return self._refresh(rec, got)
        k = self.key(rec)
        with self._wake:
            if k not in self._queued:
                self._queued.add(k)
                self._queue.append((rec, kind45))
                self._wake.notify()
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._drain, daemon=True,
                                                name="stories")
                self._worker.start()
        return self.waiting(rec)

    def _drain(self) -> None:
        while True:
            with self._wake:
                while not self._queue:
                    self._wake.wait()
                rec, kind45 = self._queue[0]
            wait = self._away_until - time.time()
            if wait > 0:
                time.sleep(wait)  # Wikipedia said no lately: nothing asked till then
            try:
                got = self.story(rec, kind45)
            except Exception as e:  # noqa: BLE001 - one record's failure is not the queue's
                print(f"stories: {self.key(rec)} not written ({type(e).__name__})", flush=True)
                got = {}
            with self._wake:
                self._queue.pop(0)
                if got.get("pending"):
                    self._queue.append((rec, kind45))  # after the back-off, at the back
                else:
                    self._queued.discard(self.key(rec))

    def _ask(self, prompt: str, ask) -> list[str]:
        from crategoblin.identify.vlm import parse_json

        try:
            out = parse_json(ask(prompt)).get("sentences") or []
        except Exception:  # noqa: BLE001 - the model away: no story now
            return []
        return [s.strip() for s in out if isinstance(s, str) and s.strip()]

    def _write(self, rec: dict, kind45: bool, notable: bool) -> dict:
        f = self.facts(rec, kind45)
        base = {"sources": f["sources"], "plain": plain_line(f["discogs"]),
                "wiki": f["wiki"], "at": time.time()}
        if not f["wiki"] and not any("notes" in x for x in f["discogs"].get("lines") or []):
            # nothing beyond label, year and style: the plain line, not a padded story
            return self._facts({**base, "sentences": [], "dropped": [], "by": "plain"}, f["discogs"])
        prompt = PROMPT.format(artist=rec.get("artist"), title=rec.get("title"),
                               kind="a 45 single" if kind45 else "an LP", facts=f["text"])
        said = self._ask(prompt, self._llm)[: int(self.cfg["max_sentences"])]
        kept, dropped = self.check(said, f["text"], self._llm)
        if not f["wiki"]:  # Discogs notes only: about the music or its history, or nothing
            trivia = [s for s in kept if not MUSIC.search(s)]
            kept = [s for s in kept if s not in trivia]
            dropped += [{"sentence": s, "missing": ["pressing detail, not a story"]}
                        for s in trivia]
        by = "local"
        usd = 0.0
        if (len(kept) < int(self.cfg["min_sentences"]) and notable
                and self.cfg["claude_fallback"] and self._claude):
            spent: list[float] = []
            said2 = self._ask(prompt, lambda p: self._claude(p, spent))
            kept2, dropped2 = self.check(said2[: int(self.cfg["max_sentences"])], f["text"],
                                         self._llm)
            usd = sum(spent)
            if len(kept2) > len(kept):
                kept, dropped, by = kept2, dropped + dropped2, "claude"
        checked = False
        if kept and self._checker:  # Claude reads each kept sentence: pass, fix or drop
            spent = []
            verdicts = self._checker(f["text"], kept, spent)
            usd += sum(spent)
            if verdicts is not None:
                checked, final = True, []
                for s, v in zip(kept, verdicts):
                    fixed = (v.get("fixed") or "").strip()
                    if v.get("verdict") == "pass":
                        final.append(s)
                    elif v.get("verdict") == "fix" and fixed and supported(fixed, f["text"])[0]:
                        final.append(fixed)
                        dropped.append({"sentence": s, "fixed": fixed,
                                        "missing": [f"claude: {v.get('why') or 'fixed'}"]})
                    else:
                        dropped.append({"sentence": s,
                                        "missing": [f"claude: {v.get('why') or 'dropped'}"]})
                kept = final
        if len(kept) < int(self.cfg["min_sentences"]):
            return self._facts({**base, "sentences": [], "dropped": dropped, "by": "plain",
                                "usd": round(usd, 6), "checked": checked}, f["discogs"])
        return {**base, "sentences": kept, "dropped": dropped, "by": by, "usd": round(usd, 6),
                "checked": checked}

    def _facts(self, got: dict, d: dict) -> dict:
        """A story with nothing written: the plain sentences the box's own Discogs data
        supports (local_facts), each kept with the field it comes from; else as it was."""
        facts = (local_facts(d, self._people, self.cfg, self._known)
                 if self.cfg.get("local_facts", True) else [])
        got = {**got, "facts": facts}
        if facts:
            got.update(sentences=[x["sentence"] for x in facts][: int(self.cfg["max_sentences"])],
                       by="facts",  # from Discogs alone: no other page is its source
                       sources=[s for s in got.get("sources") or [] if s.get("name") == "Discogs"])
        return got

    def _refresh(self, rec: dict, got: dict) -> dict:
        """A plain story cached before the box's own facts were used: those added once."""
        if got.get("by") != "plain" or "facts" in got or not self.cfg.get("local_facts", True):
            return got
        got = self._facts(got, self.discogs(str(rec.get("kind") or ""), str(rec.get("id") or "")))
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / f"{self.key(rec)}.json").write_text(json.dumps(got, indent=1))
        return got

    @staticmethod
    def check(sentences: list[str], text: str, ask=None) -> tuple[list[str], list[dict]]:
        """Keep a sentence only if every name, year, number, quotation and superlative in
        it is in the facts and, with a model to ask, the model reading the facts again
        finds the whole sentence stated there."""
        from concurrent.futures import ThreadPoolExecutor

        from crategoblin.identify.vlm import parse_json

        def reread(s: str) -> dict:
            try:
                return parse_json(ask(VERIFY.format(facts=text, sentence=s)))
            except Exception:  # noqa: BLE001 - no second reading, no sentence
                return {"supported": False}

        first = [(False, ["about Discogs, not the record"]) if re.search(
                     r"\bDiscogs\b|\bcollectors?\b", s) else supported(s, text)
                 for s in sentences]
        todo = [s for s, (ok, _) in zip(sentences, first) if ok and ask is not None]
        with ThreadPoolExecutor(max(1, len(todo))) as pool:  # the server batches them
            second = dict(zip(todo, pool.map(reread, todo)))
        kept, dropped = [], []
        for s, (ok, missing) in zip(sentences, first):
            if s in second:
                v = second[s]
                claims = v.get("claims") if isinstance(v.get("claims"), list) else []
                bad = [c.get("claim", "") for c in claims if isinstance(c, dict)
                       and not (c.get("quote") and quoted(c["quote"], text))]
                if v.get("supported") is not True or not claims or bad:
                    ok, missing = False, [f"check: {b}" for b in bad] or ["check: not stated"]
            if ok:
                kept.append(s)
            else:
                dropped.append({"sentence": s, "missing": missing})
        return kept, dropped


def notable(recs: list[dict], top: int = 5) -> list[dict]:
    """Records worth a story ahead of time: FLIPs, want-list hits, WANTED, and the top of
    Most wanted, Keepers and Good listen (sure names only)."""
    sure = [r for r in recs if not r.get("check") and r.get("kind") in ("master", "release")]
    out = {(r["kind"], str(r["id"])): r for r in sure
           if r.get("flip") or r.get("quest") or r.get("mw_hot")}
    for key in ("mw_score", "keeper", "good_listen", "want"):
        for r in sorted((r for r in sure if r.get(key) is not None),
                        key=lambda r: -(r.get(key) or 0))[:top]:
            out.setdefault((r["kind"], str(r["id"])), r)
    return list(out.values())


class Day:
    """Claude dollars spent on stories today (local date), kept in data/stories, so a
    daily ceiling ([stories] claude_max_usd_per_day) holds across restarts."""

    def __init__(self, path: Path, cap: float):
        self.path, self.cap, self._lock = path, cap, threading.Lock()

    def _read(self) -> dict:
        today = time.strftime("%Y-%m-%d")
        d = json.loads(self.path.read_text()) if self.path.exists() else {}
        return d if d.get("date") == today else {"date": today, "usd": 0.0, "calls": 0}

    def allows(self, usd: float) -> bool:
        with self._lock:
            return self._read()["usd"] + usd <= self.cap

    def add(self, usd: float) -> None:
        with self._lock:
            d = self._read()
            d["usd"], d["calls"] = round(d["usd"] + usd, 6), d["calls"] + 1
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(d))


def claude_writer(ccfg: dict, root: Path, scfg: dict):
    """Claude (Haiku) as the optional fallback writer: metered against the per-story cap
    in [stories] and the all-time cap in [claude] (the same ledger as naming)."""
    from crategoblin.identify.claude import Meter, sdk_sender

    send = sdk_sender(ccfg)
    model, max_tokens = scfg["claude_model"], int(scfg["llm_max_tokens"]) * 4
    day = Day(root / scfg["cache_dir"] / "claude-day.json", float(scfg["claude_max_usd_per_day"]))

    def write(prompt: str, spent: list[float]) -> str:
        meter = Meter(ccfg, float(scfg["claude_max_usd_per_story"]),
                      root / ccfg.get("ledger", "data/claude_spend.json"))
        worst = meter.worst_case(model, max_tokens, len(prompt) // 3 + 200)
        if not day.allows(worst) or not meter.reserve(worst):
            return ""  # over a cap: no Claude for this story
        try:
            r = send(model, {"max_tokens": max_tokens, "output_config": {"effort": "low"},
                             "messages": [{"role": "user", "content": prompt}]})
        finally:
            meter.release(worst)
        usd = meter.cost(model, r["input_tokens"], r["output_tokens"])
        meter.add(model, usd)
        day.add(usd)
        spent.append(usd)
        return r["text"]

    return write


CHECK = """You check short notes about records against the facts they were written from.

Facts:
{facts}

Sentences:
{sentences}

For each sentence decide:
- "pass": every claim is stated in the facts, about the same subject.
- "fix": a claim is wrong or not stated but the rest is; give the sentence with only that \
part removed or corrected from the facts.
- "drop": otherwise.
Look hardest for: a clause attached to the wrong subject (who did what, which record sold \
or charted); a pressing's release year used as the year of some other event (a concert, \
a recording); and guesses (side or track positions, causes, firsts, praise) the facts do \
not state. Answer with JSON only:
{{"results": [{{"n": 1, "verdict": "pass", "fixed": "", "why": ""}}]}}"""


def claude_checker(ccfg: dict, root: Path, scfg: dict):
    """Claude (Haiku) as a second reader: pass, fix or drop each sentence the local model
    kept. Metered like the writer: per-story cap in [stories], all-time cap in [claude]."""
    from crategoblin.identify.claude import Meter, sdk_sender
    from crategoblin.identify.vlm import parse_json

    send = sdk_sender(ccfg)
    model = scfg["claude_model"]
    day = Day(root / scfg["cache_dir"] / "claude-day.json", float(scfg["claude_max_usd_per_day"]))

    def check(facts: str, sentences: list[str], spent: list[float]) -> list[dict] | None:
        if not sentences:
            return []
        prompt = CHECK.format(facts=facts, sentences="\n".join(
            f"{n}. {x}" for n, x in enumerate(sentences, 1)))
        max_tokens = 2000 + 400 * len(sentences)  # room to think, then the JSON
        meter = Meter(ccfg, float(scfg["claude_max_usd_per_story"]),
                      root / ccfg.get("ledger", "data/claude_spend.json"))
        worst = meter.worst_case(model, max_tokens, len(prompt) // 3 + 200)
        if not day.allows(worst) or not meter.reserve(worst):
            return None  # over a cap: no second reader
        try:
            r = send(model, {"max_tokens": max_tokens, "output_config": {"effort": "low"},
                             "messages": [{"role": "user", "content": prompt}]})
        except Exception:  # noqa: BLE001 - Claude away: no second reader
            meter.release(worst)
            return None
        meter.release(worst)
        usd = meter.cost(model, r["input_tokens"], r["output_tokens"])
        meter.add(model, usd)
        day.add(usd)
        spent.append(usd)
        got = parse_json(r["text"]).get("results")
        if not isinstance(got, list):
            return None
        by_n = {int(x.get("n", 0)): x for x in got if isinstance(x, dict)
                and str(x.get("n", "")).isdigit()}
        return [by_n.get(n, {"verdict": "drop", "why": "not answered"})
                for n in range(1, len(sentences) + 1)]

    return check


BUSY = ("select 1 from jobs where deleted_at is null and (status in "
        "('queued', 'running', 'uploading', 'live') or rerun != '') limit 1")


def warm(stories: Stories, store, stop, every_s: float = 900, per_job: int = 3,
         jobs: int = 40) -> None:
    """Background: write the stories of notable records ahead of time, only while no
    crate is being uploaded, named or re-run (so never in the naming or pricing path)."""
    def busy() -> bool:
        with store._lock:
            return store.db.execute(BUSY).fetchone() is not None

    while not stop.wait(every_s):
        if not stories.on or not stories.cfg["ahead"]:
            continue  # ahead-of-time writing is off: stories are written when opened
        with store._lock:
            rows = store.db.execute(
                "select id, kind from jobs where deleted_at is null and status = 'done' "
                "order by rowid desc limit ?", (jobs,)).fetchall()
        for job_id, kind in rows:
            f = store.run_dir(job_id) / "ranked.json"
            if stop.is_set() or busy() or not f.exists():
                break
            try:
                recs = json.loads(f.read_text())
            except ValueError:
                continue
            for r in notable(recs, per_job):
                if stop.is_set() or busy():
                    break
                if stories.cached(r) is None:
                    got = stories.story(r, kind45=kind == "45", notable=True)
                    if stories._checker and got["sentences"] and not got.get("checked"):
                        break  # no check today (daily ceiling or Claude away): wait
