"""What the owner types into "Name it" or Fix match, searched the way a person expects.

No word is required: every word is looked for in the artist, title, label, catalog number and
(7-inch) song titles, a letter wrong is forgiven, rare words count for more than common ones,
and a catalog number anywhere in the text lists the pressings that carry it. Each result says
why it is there. Local catalog only; [name_search] in config.toml."""
from __future__ import annotations

import json
import math
import re
import sqlite3
from itertools import combinations
from pathlib import Path

from rapidfuzz import fuzz

from .closest import COLS, COMMON, Closest, _key

FILLER = COMMON | {"feat", "featuring", "at", "is", "or", "record", "lp", "ep", "rpm", "vinyl",
                   "inch", "side", "single", "album", "stereo", "mono", "label", "year", "circa",
                   "country", "format", "matrix", "track", "usa", "us"}
LETTERS = "abcdefghijklmnopqrstuvwxyz"


def tokens(s: str) -> list[str]:
    """Words as the catalog's index splits them ("Sam's" is sam, s), without one-letter ones."""
    return [w for w in re.findall(r"[^\W_]+", (s or "").lower()) if len(w) > 1 or w.isdigit()]


def _plain(s: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", (s or "").lower()))


def as_typed(q: str, k: str) -> str:
    """The number `k` (spaces and hyphens out) as the text has it: "S-102" for s102."""
    m = re.search(r"[\W_]*".join(map(re.escape, k)), q, re.IGNORECASE)
    return m.group().upper() if m else k.upper()


def numbers(q: str) -> list[str]:
    """Catalog numbers the text may hold, longest first, spaces and hyphens out: "Deca ED
    2001" gives decaed2001, ed2001, 2001."""
    w = re.findall(r"[^\W_]+", q.lower())
    out = {}
    for i in range(len(w)):
        for j in range(i + 1, min(i + 4, len(w)) + 1):
            k = "".join(w[i:j])
            if sum(c.isdigit() for c in k) >= 3 and len(k) <= 14 and any(
                    c.isdigit() for c in w[j - 1]):
                out[k] = " ".join(w[i:j])
    return sorted(out, key=lambda k: -len(k))


def one_off(w: str) -> set[str]:
    """Every spelling one letter away."""
    cut = [(w[:i], w[i:]) for i in range(len(w) + 1)]
    return ({a + b[1:] for a, b in cut if b}
            | {a + b[1] + b[0] + b[2:] for a, b in cut if len(b) > 1}
            | {a + c + b[1:] for a, b in cut if b for c in LETTERS}
            | {a + c + b for a, b in cut for c in LETTERS}) - {w}


class Typed:
    def __init__(self, near: Closest, cfg: dict, details: Path | None = None):
        self.near, self.cfg = near, cfg
        self.details = (sqlite3.connect(f"file:{details}?mode=ro", uri=True, check_same_thread=False)
                        if details and details.is_file() else None)
        self._n: dict[str, int] = {}
        with near.lock:
            try:
                near.con.execute("create virtual table if not exists temp.words using "
                                 "fts5vocab(main, releases_fts, row)")
                self.ok = True
            except sqlite3.Error:
                self.ok = False

    def count(self, words: list[str]) -> dict[str, int]:
        """How many releases have each word (0: none)."""
        new = [w for w in words if w not in self._n]
        for i in range(0, len(new), 500):
            part = new[i:i + 500]
            got = dict(self.near._ask(self.near.con, "select term, doc from temp.words where term in ("
                                      + ",".join("?" * len(part)) + ")", tuple(part)))
            if len(self._n) > 200_000:
                self._n.clear()
            self._n.update({w: got.get(w, 0) for w in part})
        return {w: self._n.get(w, 0) for w in words}

    def spellings(self, w: str, last: bool = False) -> list[str]:
        """The word, and the likelier words one letter away when it is rare or unknown."""
        n = self.count([w])[w]
        if len(w) < 4 or any(c.isdigit() for c in w) or n > self.cfg.get("known_word", 300):
            return [w]
        near = self.count(sorted(one_off(w)))
        if last and not n:  # still being typed: "cros" is crosby
            near.update(self.near._ask(self.near.con, "select term, doc from temp.words where "
                                       "term >= ? and term < ? limit 2000", (w, w + "\U0010ffff")))
        best = sorted((x for x, c in near.items() if c > max(20, 5 * n)), key=lambda x: -near[x])
        return [w, *best[:int(self.cfg.get("spellings", 4))]]

    def _numbered(self, q: str) -> tuple[dict[int, tuple], dict[int, str]]:
        """Releases whose whole catalog number is in the text, and the number each carries."""
        rows, has = {}, {}
        for k in numbers(q):
            bits = re.findall(r"[a-z]+|\d+", k)
            asks = {f'"{k}"', '"' + " ".join(bits) + '"'}
            for m in re.finditer(r"[^\W_]+(?:[\W_]+[^\W_]+)*", q.lower()):  # as it was typed
                w = re.findall(r"[^\W_]+", m.group())
                asks |= {'"' + " ".join(w[i:j]) + '"' for i in range(len(w))
                         for j in range(i + 1, i + 5) if "".join(w[i:j]) == k}
            for a in asks:
                for r in self.near._match("catno : " + a, 400):
                    if r[0] not in has and any(_key(x) == k for x in (r[5] or "").split(",")):
                        rows[r[0]], has[r[0]] = r, k
        return rows, has

    def _matrix(self, q: str, ids: list[int]) -> dict[int, tuple[int, str]]:
        """{release id: (album, number)} of `ids` whose matrix or run-out is in the text."""
        want, out = {k for k in numbers(q) if any(c.isalpha() for c in k) or len(k) > 4}, {}
        digits = {max(re.findall(r"\d+", k), key=len) for k in want}
        if not want or self.details is None:
            return out
        like = " or ".join(f"identifiers like '%{d}%'" for d in sorted(digits))
        for rid, album, js in self._in(self.details, "select release_id, master_id, identifiers "
                                       f"from details where ({like}) and release_id in", ids):
            for x in json.loads(js or "[]"):
                k = _key(x.get("value"))
                if k in want and "matrix" in (x.get("type") or "").lower():
                    out[rid] = (album or 0, k)
        return out

    def find(self, q: str, kind: str = "lp", limit: int = 8, seen: str = "") -> list[tuple[str, tuple, str, bool]]:
        """[(ref, release row, why, has every word)], the closest first; a pressing for a catalog number, else
        the album. `seen`: what the app read off the label or cover, parts between "|"; it only
        helps order what the typed words find."""
        if not self.ok:
            return []
        single = kind == "45"
        rows, has = self._numbered(q)
        words = list(dict.fromkeys(w for w in tokens(q) if w not in FILLER))[:14]
        words = words or list(dict.fromkeys(tokens(q)))[:4]
        spell = {w: self.spellings(w, w == words[-1]) for w in words}
        n = {w: sum(self.count(s).values()) for w, s in spell.items()}
        weight = {w: 1 / math.log2(4 + n[w]) if n[w] else 0.02 for w in words}
        known = sorted((w for w in words if n[w]), key=lambda w: n[w])
        alt = {w: "(" + " OR ".join(f'"{x}"' for x in s) + ")" for w, s in spell.items()}
        rare = known[:int(self.cfg.get("pair_words", 6))]
        asks = [" AND ".join(alt[w] for w in known)] if known else []
        asks += [f"{alt[a]} AND {alt[b]} AND {alt[c]}" for a, b, c in combinations(rare[:5], 3)]
        pairs = [f"{alt[a]} AND {alt[b]}" for a, b in combinations(rare, 2)]
        few = [alt[w] for w in rare if n[w] <= self.cfg.get("rare_word", 2000)] or (
            [alt[w] for w in rare[:1]])
        said = []  # each part of the text as a phrase: a name or a title typed whole
        for part in re.split(r"\s[-\u2013\u2014]\s|[,()/:;|\n]", q.lower()):
            w = re.findall(r"[^\W_]+", part)
            if 2 <= len(w) <= 10:
                said.append('"' + " ".join(w) + '"')
        asks = said + asks
        for a in dict.fromkeys(asks + pairs + few):
            rows.update({r[0]: r for r in self.near._match(a, 300, ranked=len(words) < 3)})
        if self.near.sides is not None:
            ids: dict[int, None] = {}
            for a in dict.fromkeys(asks + pairs):
                ids.update((r[0], None) for r in self.near._ask(
                    self.near.sides, "select rowid from sides_fts where sides_fts match ? limit 300",
                    (a,)))
            rows.update({r[0]: r for r in self._in(self.near.con, f"select {COLS} from releases r "
                        "where r.release_id in", [i for i in ids if i not in rows][:3000])})
        # a matrix number: among the releases that have a typed word
        pool = set(rows)
        if numbers(q) and self.details is not None:
            for w in [x for x in known if not any(c.isdigit() for c in x)][:3]:
                if n[w] <= self.cfg.get("matrix_words", 12000):
                    pool |= {r[0] for r in self.near._ask(self.near.con, "select rowid from "
                             "releases_fts where releases_fts match ?", (alt[w],))}
        matrix = self._matrix(q, list(pool))
        albums = {a: k for a, k in matrix.values() if a}
        on, parts = {}, [p for p in seen.split("|") if any(c.isdigit() for c in p)][:12]
        for part in parts:  # catalog numbers read off this record
            got_rows, its = self._numbered(part)
            for i, k in its.items():
                if any(c.isalpha() for c in k) or len(k) > 4:  # a bare "2001" may be a year
                    on[i], rows[i] = as_typed(part, k), got_rows[i]
        more = [i for i in matrix if i not in rows]
        rows.update({r[0]: r for r in self._in(self.near.con, f"select {COLS} from releases r "
                                               "where r.release_id in", more)})
        rows.update({r[0]: r for r in self._in(self.near.con, f"select {COLS} from releases r "
                                               "where r.master_id in", list(albums))})
        read = set(tokens(seen)) - FILLER
        songs = dict(self._in(self.near.sides, "select release_id, tracks from sides where "
                              "release_id in", list(rows))) if self.near.sides is not None else {}
        whole = _plain(q)
        got, typed_no = [], _key(q)
        only = typed_no in numbers(q) and any(typed_no in numbers(x) for x in parts)
        for i, r in rows.items():
            mine, said = songs.get(i, ""), has.get(i, "")
            num = self._number(q, i, r, has, matrix, albums)
            sc, why, every = self._score(r, words, spell, weight, mine, said, num, single, whole)
            if i in on:
                # typed only a number that was read off this record: its other number decides
                sc += (0 if said else 2.5) if only else self.cfg.get("read_number", 0.35) if sc > 0.15 else 0.1
                why = why if said else f"{on[i]} is on yours" if only else f"{why}, {on[i]} is on yours"
            if read:
                t = set(tokens(f"{r[2]} {r[3]} {mine} {r[4]}")) - FILLER
                sc += self.cfg.get("read_words", 0.15) * len(t & read) / max(3, len(t))
            got.append((sc, why, every, r))
        got.sort(key=lambda x: (-x[0], x[3][0]))
        named = {**on, **has}
        has = {**named, **matrix}  # shown as the pressing, not the album
        out: list[tuple[str, tuple, str, bool]] = []
        for s, why, every, r in got:
            ref = f"m{r[1]}" if r[1] and r[0] not in has else f"r{r[0]}"
            if s <= 0 or s < self.cfg.get("at_least", 0.35) * got[0][0]:
                break
            if all(ref != o[0] and (r[0] in has or not r[1] or r[1] != o[1][1]
                                    or o[1][0] not in named) for o in out):
                out.append((ref, r, why, every))
                if len(out) == limit:
                    break
        return out

    def _number(self, q, i, r, has, matrix, albums) -> tuple[float, str]:
        """What a number in the text is worth on this release, and how to say it."""
        c = self.cfg
        if i in has:
            k = has[i]
            year = len(k) == 4 and k.isdigit() and k[:2] in ("19", "20")
            full = any(x.isalpha() for x in k) or len(k) > 4
            return c.get("number_bonus", 1.0) * (1 if full else 0.2 if year else 0.6), (
                "same catalog number")
        if i in matrix:
            return c.get("matrix_bonus", 0.9), f"matrix {as_typed(q, matrix[i][1])}"
        if r[1] in albums:
            return c.get("matrix_album", 0.7), (
                f"matrix {as_typed(q, albums[r[1]])} on another pressing of it")
        return 0.0, ""

    def _in(self, con, sql: str, ids: list[int]) -> list[tuple]:
        out = []
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            out += self.near._ask(con, f"{sql} ({','.join('?' * len(part))})", tuple(part))
        return out

    def _score(self, r: tuple, words, spell, weight, songs: str, num: str,
               number: tuple[float, str], single: bool, whole: str) -> tuple[float, str, bool]:
        c = self.cfg
        where = {"artist": set(tokens(r[2])), "title": set(tokens(r[3])), "song": set(tokens(songs)),
                 "label": set(tokens(r[4])), "number": set(tokens(r[5]))}
        s, hit = 0.0, {}
        for w in words:
            if num and w in num:
                continue  # counted once, as the number
            for f, t in where.items():
                if any(x in t for x in spell[w]):
                    s += weight[w] * (1 if w in t else 0.9) * (0.6 if f in ("label", "number") else 1)
                    hit.setdefault(f, []).append(w)
                    break
        total = sum(weight.values()) or 1
        s /= total
        if number[0]:
            if num and num == _key(whole):
                s += 1  # nothing but the number was typed
            others = [w for w in words if not any(x.isdigit() for x in w) and not (num and w in num)]
            alone = others and not any(w in ws for ws in hit.values() for w in others)
            # a number alone, when other words were typed that this one has none of, says little
            s += number[0] * (c.get("number_alone", 0.35) if alone else 1)
        text = " ".join(words)
        s += 0.1 * fuzz.token_set_ratio(text, f"{r[2]} {r[3]} {songs}".lower()) / 100
        best = 0.0  # a title or song typed whole, alone or with the artist
        for x in re.split(r" / | // ", f"{r[3]} / {songs}"):
            x = _plain(re.sub(r"\(.*?\)", " ", x)) or _plain(x)
            if x:
                best = max(best, fuzz.ratio(whole, x), fuzz.ratio(whole, f"{_plain(r[2])} {x}"),
                           95 if len(x) > 5 and f" {x} " in f" {whole} " else 0)
        best = max(best, 0.9 * fuzz.ratio(whole, _plain(r[2])))
        s += c.get("whole_title", 0.3) * (best / 100) ** 2
        s -= 0.05 * min(1, len(where["title"] | where["artist"]) / 30)  # all else equal, the plainer
        s += c.get("format_bonus", 0.08) if (r[8] == "LP") != single else 0
        s += c.get("home_bonus", 0.03) if r[7] == c.get("home", "US") else 0
        why = (number[1] if number[1] else "has this song" if len(hit.get("song", [])) > 1
               else "title and artist match" if "title" in hit and "artist" in hit
               else "title matches" if "title" in hit else "artist matches" if "artist" in hit
               else "label matches" if "label" in hit else "has some of these words")
        found = {w for ws in hit.values() for w in ws}
        return s, why, all(w in found or (num and w in num) for w in words)
