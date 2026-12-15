"""What the owner types into "Name it" or Fix match, searched the way a person expects.

No word is required: every word is looked for in the artist, title, label, catalog number and
(7-inch) song titles, a letter wrong is forgiven, rare words count for more than common ones,
and a catalog number anywhere in the text lists the pressings that carry it. Each result says
why it is there. Local catalog only; [name_search] in config.toml."""
from __future__ import annotations

import math
import re
import sqlite3
from itertools import combinations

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
    def __init__(self, near: Closest, cfg: dict):
        self.near, self.cfg = near, cfg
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

    def find(self, q: str, kind: str = "lp", limit: int = 8) -> list[tuple[str, tuple, str, bool]]:
        """[(ref, release row, why, has every word)], the closest first; a pressing for a catalog number, else
        the album."""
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
            rows.update({r[0]: r for r in self.near._match(a, 300)})
        if self.near.sides is not None:
            ids: dict[int, None] = {}
            for a in dict.fromkeys(asks + pairs):
                ids.update((r[0], None) for r in self.near._ask(
                    self.near.sides, "select rowid from sides_fts where sides_fts match ? limit 300",
                    (a,)))
            rows.update({r[0]: r for r in self._in(self.near.con, f"select {COLS} from releases r "
                        "where r.release_id in", [i for i in ids if i not in rows][:3000])})
        songs = dict(self._in(self.near.sides, "select release_id, tracks from sides where "
                              "release_id in", list(rows))) if self.near.sides is not None else {}
        whole = _plain(q)
        got = [(*self._score(r, words, spell, weight, songs.get(i, ""), has.get(i, ""), single,
                               whole), r)
               for i, r in rows.items()]
        got.sort(key=lambda x: (-x[0], x[3][0]))
        out: list[tuple[str, tuple, str, bool]] = []
        for s, why, every, r in got:
            ref = f"m{r[1]}" if r[1] and r[0] not in has else f"r{r[0]}"
            if s <= 0 or s < self.cfg.get("at_least", 0.35) * got[0][0]:
                break
            if all(ref != o[0] and (r[0] in has or not r[1] or r[1] != o[1][1]) for o in out):
                out.append((ref, r, why, every))
                if len(out) == limit:
                    break
        return out

    def _in(self, con, sql: str, ids: list[int]) -> list[tuple]:
        out = []
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            out += self.near._ask(con, f"{sql} ({','.join('?' * len(part))})", tuple(part))
        return out

    def _score(self, r: tuple, words, spell, weight, songs: str, num: str,
               single: bool, whole: str) -> tuple[float, str, bool]:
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
        if num:
            letters = any(x.isalpha() for x in num)
            year = len(num) == 4 and num.isdigit() and num[:2] in ("19", "20")
            s += 1 if num == _key(whole) else 0  # nothing but the number was typed
            s += c.get("number_bonus", 1.0) * (1 if letters or len(num) > 4 else 0.2 if year else 0.6)
        text = " ".join(words)
        s += 0.1 * fuzz.token_set_ratio(text, f"{r[2]} {r[3]} {songs}".lower()) / 100
        best = 0.0  # a title or song typed whole, alone or with the artist
        for x in re.split(r" / | // ", f"{r[3]} / {songs}"):
            x = _plain(re.sub(r"\(.*?\)", " ", x)) or _plain(x)
            if x:
                best = max(best, fuzz.ratio(whole, x), fuzz.ratio(whole, f"{_plain(r[2])} {x}"),
                           95 if len(x) > 5 and f" {x} " in f" {whole} " else 0)
        s += c.get("whole_title", 0.3) * (best / 100) ** 2
        s -= 0.05 * min(1, len(where["title"] | where["artist"]) / 30)  # all else equal, the plainer
        s += c.get("format_bonus", 0.08) if (r[8] == "LP") != single else 0
        s += c.get("home_bonus", 0.03) if r[7] == c.get("home", "US") else 0
        why = ("same catalog number" if num else "has this song" if len(hit.get("song", [])) > 1
               else "title and artist match" if "title" in hit and "artist" in hit
               else "title matches" if "title" in hit else "artist matches" if "artist" in hit
               else "label matches" if "label" in hit else "has some of these words")
        found = {w for ws in hit.values() for w in ws}
        return s, why, all(w in found or (num and w in num) for w in words)
