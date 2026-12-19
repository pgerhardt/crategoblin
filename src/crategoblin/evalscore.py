"""Score a pipeline run against a hand-checked answer key.

Answer key CSV columns: t_start,t_end,artist,title,alt_artist,alt_title,label,catno,master_id,
confidence,notes and, optionally, release_id and exclude. A key with a release_id column
is a 45s key: release_id names a single's pressing, and a title of either side of an
"A-side / B-side" single matches. An exclude row marked there (1, yes, true or x) is a record
nobody has identified yet. It still counts as found, and for duplicates, but a name given for
it is neither right nor wrong, and it is left out of the right and wrong percentages.
Predictions JSON: [{"t": seconds, "artist": ..., "title": ..., "master_id": ...}, ...]
A prediction with no artist/title/master_id is a crop that was found but not named.
"""

from __future__ import annotations

import csv
import json
import re
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path

from rapidfuzz import fuzz


@dataclass(frozen=True)
class Truth:
    t_start: float
    t_end: float
    artist: str
    title: str
    master_id: str = ""
    alt_artist: str = ""  # another credit the same record goes by ("Rodgers & Hammerstein")
    alt_title: str = ""
    exclude: bool = False  # not identified yet: names for it are not scored
    release_id: str = ""   # the pressing (45s keys: many singles have no master)
    beneath: str = ""      # t_start of the record seen through this one's centre hole
    single: bool = False   # from a 45s key: either side of an "A / B" title matches


@dataclass
class Score:
    truth_records: int = 0
    predictions: int = 0
    found: int = 0            # truth records with at least one crop
    duplicates: int = 0       # extra crops on an already-found record
    not_a_record: int = 0     # crops matching no truth record
    right: int = 0            # truth records with a correct identification
    wrong: int = 0            # truth records whose only identifications are wrong
    excluded: int = 0         # truth records left out of right and wrong (see `exclude`)

    def _pct(self, n: int, d: int) -> float:
        return round(100.0 * n / d, 1) if d else 0.0

    def summary(self) -> dict:
        d = asdict(self)
        d.update(
            found_pct=self._pct(self.found, self.truth_records),
            duplicate_pct=self._pct(self.duplicates, self.predictions),
            not_a_record_pct=self._pct(self.not_a_record, self.predictions),
            right_pct=self._pct(self.right, self.truth_records - self.excluded),
            wrong_pct=self._pct(self.wrong, self.truth_records - self.excluded),
        )
        return d


def load_truth(path: Path) -> list[Truth]:
    with open(path, newline="") as f:
        rows = csv.DictReader(f)
        single = "release_id" in (rows.fieldnames or [])
        return [
            Truth(float(r["t_start"]), float(r["t_end"]), r["artist"].strip(),
                  r["title"].strip(), (r.get("master_id") or "").strip(),
                  (r.get("alt_artist") or "").strip(), (r.get("alt_title") or "").strip(),
                  (r.get("exclude") or "").strip().lower() in {"1", "yes", "true", "x"},
                  (r.get("release_id") or "").strip(), (r.get("beneath") or "").strip(), single)
            for r in rows
        ]


def load_predictions(path: Path) -> list[dict]:
    return json.loads(Path(path).read_text())


_EDITION = re.compile(r"\b(?:vol|volume|part|pt|ii|iii|iv|[1-9])\b")
_FILLER = {"and", "the", "his", "her", "their", "with", "of"}
_VARIOUS = {"various", "various artists", "va"}


_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9,
          "x": 10, "xi": 11, "xii": 12}
_NUMBERED = re.compile(r"\b(vol|volume|part|pt|book|no)\s+(" + "|".join(_ROMAN) + r")\b")


# Italian and French elision: "Dell' Oblio" is "Dell'Oblio", "L' Arlesienne" "L'Arlesienne"
_ELISION = re.compile(r"\b(l|d|dell|nell|dall|all|sull|degl|dagl|un|qu|j|c|n|s|m|t)['\u2019]\s+",
                      re.IGNORECASE)
ALIASES: dict[str, str] | None = None  # variant word -> one spelling; None: from config.toml


def aliases() -> dict[str, str]:
    """[eval.aliases] of config.toml, one spelling for each listed variant: transliterated
    composer names ("Tschaikowsky", "Haendel") that accents alone do not settle."""
    global ALIASES
    if ALIASES is None:
        try:
            from crategoblin import config
            table = config.load().get("eval", {}).get("aliases", {})
        except Exception:  # noqa: BLE001 - scoring works without the list
            table = {}
        ALIASES = {_plain(v): _plain(k) for k, vs in table.items() for v in vs}
    return ALIASES


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", _ELISION.sub(r"\1'", str(s or "")))
    s = s.encode("ascii", "ignore").decode().lower().replace("&", " and ").replace("'", "")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def _norm(s: str) -> str:
    """Lowercase, accents and punctuation dropped, "&" read as "and", an elided article
    joined ("Dell' Oblio" == "Dell'Oblio"), a listed transliteration read as one spelling
    ([eval.aliases]), and a Roman volume or part number read as digits ("Vol. I" ==
    "Vol. 1")."""
    s = _plain(s)
    al = aliases()
    if al:
        s = " ".join(al.get(w, w) for w in s.split())
    return _NUMBERED.sub(lambda m: f"{m.group(1)} {_ROMAN[m.group(2)]}", s)


def _artist_ok(truth: str, pred: str, threshold: float) -> bool:
    """Artist credits match when one names the other's people: "Wayne King" vs "Wayne King
    And His Orchestra", "Boston Pops, Arthur Fiedler" vs "Offenbach - Arthur Fiedler, Boston
    Pops Orchestra". "Various" only matches "Various"."""
    if not truth:
        return True
    if not pred:
        return False
    if truth in _VARIOUS or pred in _VARIOUS:
        return (truth in _VARIOUS) == (pred in _VARIOUS)
    if fuzz.token_set_ratio(truth, pred) >= threshold:
        return True
    # "Steve & Eydie" vs "Steve Lawrence, Eydie Gorme": every name word of the shorter
    # credit appears in the longer one (two words at least, so a lone surname is not enough)
    t, p = set(truth.split()) - _FILLER, set(pred.split()) - _FILLER
    small, big = (t, p) if len(t) <= len(p) else (p, t)
    return len(small) >= 2 and small <= big


def _numbers(s: str) -> set[str]:
    return set(re.findall(r"\d+", s))


def _title_ok(truth: str, pred: str, threshold: float) -> bool:
    """Titles match when close, or when one contains the other, unless the difference names
    another edition: "George M!" matches "Music From The Broadway Musical George M!", but
    "Greatest Hits" does not match "Greatest Hits Vol. 2", nor "30 Solid Gold Hits" "20 ...".
    """
    if not truth:
        return True
    if not pred:
        return False
    t, p = set(truth.split()), set(pred.split())
    tn, pn = _numbers(truth), _numbers(pred)
    if tn and pn and not (tn <= pn or pn <= tn):
        return False
    if _EDITION.search(" ".join(t ^ p)):
        return False
    if max(fuzz.ratio(truth, pred), fuzz.token_sort_ratio(truth, pred)) >= threshold:
        return True
    return fuzz.token_set_ratio(truth, pred) >= max(threshold, 95)


def _sides(title) -> list[str]:
    """A title whole, then (a single filed as "A-side / B-side") each side, normalised."""
    raw = str(title or "")
    parts = [raw, *raw.split("/")] if "/" in raw else [raw]
    return list(dict.fromkeys(p for p in map(_norm, parts) if p))


def same_record(truth: Truth, pred: dict, threshold: float = 85) -> bool | None:
    """True/False if the prediction names a record; None if it names nothing.

    Master IDs decide when both sides have one. Otherwise artist and title are compared
    separately, ignoring case, accents and punctuation; a side the answer key leaves blank
    is not checked, but one the prediction leaves blank fails."""
    pid = str(pred.get("master_id") or "").strip()
    artist, title = _norm(pred.get("artist")), _norm(pred.get("title"))
    if not pid and not (artist or title):
        return None
    if pid and truth.master_id:
        return pid == truth.master_id
    rid = str(pred.get("release_id") or "").strip()
    if rid and rid == truth.release_id:
        return True  # the very release, also when only the key says which master it is on
    if rid and truth.release_id and not (pid or truth.master_id):
        return rid == truth.release_id
    t_artist, t_title = _norm(truth.artist), _norm(truth.title)
    if not t_artist and not t_title:
        return False  # the key could not name this record, so no name can be confirmed
    # a single is filed as "A-side / B-side": naming either side matches (45s keys)
    if truth.single and any(_names_match(t_artist, tt, artist, pt, threshold)
                            for tt in _sides(truth.title) for pt in _sides(pred.get("title"))):
        return True
    if _names_match(t_artist, t_title, artist, title, threshold):
        return True
    # the key may give a second credit for the same record (cast album vs composers, a
    # translated orchestra name); either one blank in the alternative keeps the primary's
    if truth.alt_artist or truth.alt_title:
        a_artist = _norm(truth.alt_artist) if truth.alt_artist else t_artist
        a_title = _norm(truth.alt_title) if truth.alt_title else t_title
        return _names_match(a_artist, a_title, artist, title, threshold)
    return False


def _names_match(t_artist: str, t_title: str, artist: str, title: str,
                 threshold: float) -> bool:
    if not t_title:  # key knows only the artist: the artist must match outright
        return bool(artist) and _artist_ok(t_artist, artist, threshold)
    if _artist_ok(t_artist, artist, threshold) and _title_ok(t_title, title, threshold):
        return True
    # Classical credits move the composer between artist and title ("Tchaikovsky: 1812 ..."
    # vs artist "Pyotr Ilyich Tchaikovsky / Antal Dorati ..."): accept when every word of the
    # key's artist and title appears in the prediction's and no other edition is named.
    t_all = set(f"{t_artist} {t_title}".split())
    p_all = set(f"{artist} {title}".split())
    return t_all <= p_all and _title_ok(t_title, title, 0) and _artist_ok(
        t_artist, artist, threshold)


def score(truth: list[Truth], preds: list[dict], slack: float = 0.5,
          threshold: float = 85, rows: dict | None = None) -> Score:
    """`rows`, when given, is filled with each truth record's outcome by its index:
    "right", "wrong", "unnamed" (found, never named either way), "missed" (no crop) or
    "excluded"."""
    s = Score(truth_records=len(truth), predictions=len(preds),
              excluded=sum(tr.exclude for tr in truth))
    hits: dict[int, list[dict]] = {}
    for p in preds:
        t = float(p["t"])
        covering = [i for i, tr in enumerate(truth) if tr.t_start - slack <= t <= tr.t_end + slack]
        if not covering:
            s.not_a_record += 1
            continue
        # Slack makes neighbours overlap: prefer the record this prediction names,
        # then the one whose midpoint is nearest.
        named = [i for i in covering if same_record(truth[i], p, threshold)]
        pool = named or covering
        best = min(pool, key=lambda i: abs((truth[i].t_start + truth[i].t_end) / 2 - t))
        under = truth[best].beneath
        if under and not same_record(truth[best], p, threshold):
            best = next((i for i, tr in enumerate(truth) if tr.t_start == float(under)
                         and same_record(tr, p, threshold)), best)
        hits.setdefault(best, []).append(p)
    for i, ps in hits.items():
        s.found += 1
        s.duplicates += len(ps) - 1
        if truth[i].exclude:
            continue
        verdicts = [same_record(truth[i], p, threshold) for p in ps]
        if any(v is True for v in verdicts):
            s.right += 1
        elif any(v is False for v in verdicts):
            s.wrong += 1
        if rows is not None:
            rows[i] = ("right" if any(v is True for v in verdicts) else
                       "wrong" if any(v is False for v in verdicts) else "unnamed")
    if rows is not None:
        for i, tr in enumerate(truth):
            rows[i] = "excluded" if tr.exclude else rows.get(i, "missed")
    return s


def scoreboard_line(name: str, s: Score, when: str, note: str = "") -> str:
    d = s.summary()
    return (f"| {when} | {name} | {d['truth_records']} | {d['found_pct']} | {d['duplicate_pct']} "
            f"| {d['not_a_record_pct']} | {d['right_pct']} | {d['wrong_pct']} | {note} |")


SCOREBOARD_HEADER = (
    "# Scoreboard\n\nOne line per scored run. Targets: found >= 90, duplicates <= 20, "
    "not a record <= 10, right >= 80, wrong <= 5.\n\n"
    "| When | Run | Records | Found % | Duplicate % | Not a record % | Right % | Wrong % | Note |\n"
    "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
)
