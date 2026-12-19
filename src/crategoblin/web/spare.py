"""A second picture of a live record, asked for when the first was not enough.

The phone keeps a spare frame of every cover, framed differently from the still it sent. The
crate's JSON lists the records that need it ("want": the still's seq, and why in plain words);
the phone answers with the same seq and alt=1. The spare is read like any still, and only ever
helps (docs/second-picture-2026-12-16.md):

- it names a record that was unsure or had no name, when the spare's own name is sure;
- it gives the shop's price or note when the first picture's could not be read and the sticker
  is this record's (its name is on it, or beside it on the cover).

Records pass quickly, so a spare can show the next one: unless the two pictures share a word of
the title, the row stays, the spare's record is listed beside it (once: not when its own picture
named it already), and no price is taken from it.

A sure name, and a row the owner said something about, stay as they are. Files, under live/:
  spares.jsonl                one line per spare, like stills.jsonl
  crop_SSSSb_TTTT.Ts.jpg      the picture (copied to run/ once a row uses it)
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path

ALT = 1_000_000  # a spare's number beside the stills': its record's seq plus this (times its alt)
# why a row is unsure, where another view of the cover can settle it; the shop's
# note giving another year is a doubt about the pressing, which it can not
NAME = {"no title read", "name only", "no artist read", "seen, not named", "title differs",
        "artist differs", "not found on Discogs", "name not read on the cover"}


def spare_name(seq: int, t: float, alt: int = 1) -> str:
    return f"crop_{seq:04d}b{alt if alt > 1 else ''}_{t:06.1f}s.jpg"


def unsure_name(r: dict) -> bool:
    return bool(r.get("check")) and any(
        w in NAME or w.startswith("may say: ") for w in r.get("why") or [])


def _tell(s: str | None) -> list[str]:
    from crategoblin.web.fixes import SMALL, words

    return [w for w in words(s or "") if w not in SMALL and (len(w) > 1 or w.isdigit())]


def _among(w: str, seen: set[str], alike: float = 84) -> bool:
    from rapidfuzz import fuzz

    return w in seen or len(w) > 4 and any(
        abs(len(x) - len(w)) < 2 and fuzz.ratio(w, x) >= alike for x in seen)


def same_record(r: dict, other: dict) -> bool:
    """Whether what was read on another picture can be this record: a word of its title, beyond
    the act's name. The act alone is not enough: crates are filed by act (2026-12-16: Dan
    Fogelberg's The Innocent Age, his Windows And Walls falling past in front of it)."""
    seen = set(_tell(f"{other.get('artist') or ''} {other.get('title') or ''}"))
    act = set(_tell(r.get("artist")))
    return any(_among(w, seen) for w in _tell(r.get("title")) if w not in act)


def own_sticker(r: dict, lines: list[dict], reach: float = 0.12) -> bool:
    """Whether the price on a picture is this record's: its act or title is in print at the
    price's height. The cover behind shows its sticker too (2026-12-16: the $16 of Tarkus on
    A Winter's Solstice, a $3 record)."""
    name = _tell(f"{r.get('artist') or ''} {r.get('title') or ''}")

    def mid(ln: dict) -> float:
        return (ln["box"][1] + ln["box"][3]) / 2
    lines = [ln for ln in lines if ln.get("box")]
    prices = [ln for ln in lines if "$" in ln["text"]]
    return bool(prices) and all(any(
        abs(mid(ln) - mid(p)) <= reach and any(_among(w, set(_tell(ln["text"]))) for w in name)
        for ln in lines) for p in prices)


def spelled(r: dict, read: str) -> bool:
    """Whether a spare's sure name is all there in print: every telling word of the act and the
    title was read on it (a letter wrong is forgiven), and the title says more than the act.
    A first picture left a doubt, so a second one has to end it by itself: without this 5 of
    90 names were another record's (docs/second-picture-2026-12-16.md)."""
    seen = set(_tell(read))
    act, title = (str(r.get(k) or "").split(" / ")[0] for k in ("artist", "title"))
    who = [] if re.match(r"(?i)(various|unknown|no artist)\b", act) else _tell(act)
    what = _tell(re.sub(r"\(.*?\)", " ", title)) or _tell(title)
    return bool(set(what) - set(who)) and all(
        _among(w, seen) for w in (*who, *what) if len(w) > 2 or w.isdigit())


def read_on(r: dict) -> dict:
    """The name on a row, or what an unnamed one may say ("may say: Ruben & The Jets")."""
    if r.get("artist") or r.get("title"):
        return {k: r.get(k) for k in ("artist", "title")}
    said = next((w[9:] for w in r.get("why") or [] if w.startswith("may say: ")), "")
    return {"artist": said, "title": said} if said else {}


def cut_off(lines: list[dict], edge: float, notes: bool = False) -> str:
    """Which side of the picture runs through the print ("top", "side", "bottom", "" none): of
    the cover's large print, or with `notes` of the shop's sticker."""
    if not lines:
        return ""
    if notes:
        from crategoblin.identify import storenote

        lines = [ln for ln in lines if storenote.unread([ln])]
    else:
        big = max(ln.get("height") or 0 for ln in lines)
        lines = [ln for ln in lines if (ln.get("height") or 0) >= 0.6 * big]
    for ln in lines:
        x0, y0, x1, y1 = ln["box"]
        if x0 <= edge or x1 >= 1 - edge:
            return "side"
        if y0 <= edge:
            return "top"
        if y1 >= 1 - edge:
            return "bottom"
    return ""


class Spares:
    def __init__(self, live, cfg: dict):
        self.live = live
        self.on = bool(cfg.get("second_still"))
        self.edge = float(cfg.get("cut_edge", 0.01))
        self.wait = float(cfg.get("second_wait", 12))
        self.batch = int(cfg.get("second_batch", 2))
        # more views of one record (alt=2, 3...), asked for again while its title is unread;
        # the installed app sends alt=1 once and ignores the asking again (2026-12-19)
        self.most = max(1, int(cfg.get("second_most", 1)))
        self._asked: dict[tuple[str, int], float] = {}  # (job, seq) -> first asked
        self._why: dict[tuple[str, str], tuple[str, str]] = {}  # what runs off a picture

        self._none: dict[tuple[str, str], bool] = {}  # pictures that gave no name

    def all(self, job_id: str) -> list[dict]:
        f = self.live.dir(job_id) / "spares.jsonl"
        out = []
        for line in f.read_text().splitlines() if f.exists() else []:
            try:
                s = json.loads(line)
            except ValueError:
                continue
            alt = int(s.get("alt", 1))
            out.append({**s, "of": s["seq"], "alt": alt, "seq": s["seq"] + ALT * alt})
        return out

    def add(self, job, seq: int, t: float, sharp: float, jpeg: bytes, alt: int = 1) -> bool:
        """Keep a spare, once per seq and alt. After the crate has closed it is kept, not read."""
        with self.live._lock:
            if any(s["of"] == seq and s["alt"] == alt for s in self.all(job.id)):
                return False
            d = self.live.dir(job.id)
            d.mkdir(parents=True, exist_ok=True)
            name = spare_name(seq, t, alt)
            tmp = d / (name + ".part")
            tmp.write_bytes(jpeg)
            tmp.replace(d / name)
            with (d / "spares.jsonl").open("a") as f:
                f.write(json.dumps({"seq": seq, **({"alt": alt} if alt > 1 else {}), "crop": name,
                                    "t": round(t, 2), "sharpness": round(sharp, 1),
                                    "at": round(time.time(), 2)}) + "\n")
        self.live._wake.set()
        return True

    # ---- what the phone is asked for ----------------------------------------------------

    def want(self, job) -> list[dict]:
        """[{"seq", "why"}]: the records a second picture could help, oldest first; each stays
        listed until its spare is here or the crate closes. With second_most above 1, a record
        whose spares were all read and still has no title is listed again, for its next view."""
        if not self.on or self.live._closed(job.id):
            return []
        with self.live._lock:
            got = self.all(job.id)
            have = {s["of"] for s in got}
            recs = self.live._ranked(job.id)
            rows = {r["crop"]: r for r in recs if r.get("crop")}
            by_alt = {r["alt_crop"]: r for r in recs if r.get("alt_crop")}
            stills = self.live._stills(job.id)
            done = set(self.live._state(job.id).get("done", []))
        ruled = self.live.store.ruled(job.id)
        out = []
        for s in stills:
            r = rows.get(s["crop"])
            if s["seq"] in have:
                if (more := self._again(job.id, s, got, done, rows.get(s["crop"]) or by_alt.get(
                        s["crop"]), ruled)):
                    out.append(more)
                continue
            if r and f"{float(r['t']):.1f}" in ruled:
                continue
            why = (self._reason(job.id, s["crop"], r) if r else "cover not read"
                   if s["seq"] in done and self._nameless(job.id, s["crop"]) else "")
            if why:
                self._asked.setdefault((job.id, s["seq"]), time.time())
                out.append({"seq": s["seq"], "why": why})
        return out

    def _again(self, job_id: str, s: dict, got: list[dict], done: set, r: dict | None,
               ruled: set) -> dict | None:
        """The next view of a record whose views so far are all read and its title still not."""
        mine = [x for x in got if x["of"] == s["seq"]]
        if len(mine) >= self.most or not r or any(x["seq"] not in done for x in mine) \
                or f"{float(r['t']):.1f}" in ruled:
            return None
        why = self._reason(job_id, s["crop"], r) if unsure_name(r) else ""
        if not why or "price" in why:
            return None
        self._asked.setdefault((job_id, s["seq"] + ALT * (len(mine) + 1)), time.time())
        return {"seq": s["seq"], "why": why}

    def _reason(self, job_id: str, crop: str, r: dict) -> str:
        name, price = unsure_name(r), bool(r.get("store_unread"))
        if not name and not price:
            return ""
        cover, note = self._runs_off(job_id, crop)
        if name:
            return (f"cover cut off at the {cover}" if cover else "title not read"
                    if r.get("artist") or r.get("title") else "cover not read")
        return "price sticker cut off" if note else "price sticker not read"

    @staticmethod
    def _lines(bdir: Path) -> dict:
        """What the text reader saw on each picture of a batch, with its place."""
        try:
            return json.loads((bdir / "ocr_cache_v2.json").read_text())
        except (OSError, ValueError):
            return {}

    def _nameless(self, job_id: str, crop: str) -> bool:
        """Read, and no name came of it: it has no row (nor is it another's second view)."""
        from crategoblin.identify.ruled import NAMES

        k = (job_id, crop)
        if k not in self._none:
            self._none[k] = False
            for d in (f.parent for f in self.live.dir(job_id).glob(f"b[0-9]*/{crop}")):
                f = next((d / n for n in NAMES if (d / n).exists()), None)
                for e in json.loads(f.read_text()) if f else []:
                    if e.get("crop") == crop:
                        self._none[k] = not (e.get("master_id") or e.get("release_id"))
        return self._none[k]

    def _runs_off(self, job_id: str, crop: str) -> tuple[str, str]:
        k = (job_id, crop)
        if k not in self._why:
            lines: list[dict] = []
            for f in self.live.dir(job_id).glob(f"b[0-9]*/{crop}"):
                lines = self._lines(f.parent).get(crop) or lines
            lines = [ln for ln in lines if ln.get("box")]
            self._why[k] = (cut_off(lines, self.edge), cut_off(lines, self.edge, notes=True))
        return self._why[k]

    def waiting(self, job_id: str) -> bool:
        """A crate whose phone sends spares stays open a moment for the ones just asked for."""
        got = self.all(job_id)
        have = {s["of"] for s in got} | {s["seq"] for s in got}
        more = any(s["alt"] > 1 for s in got)  # a phone that sends more views: wait for them too
        return bool(have) and any(
            j == job_id and q not in have and (q < ALT * 2 or more) and time.time() - at < self.wait
            for (j, q), at in list(self._asked.items()))

    # ---- what a spare changes -----------------------------------------------------------

    def named(self, job, todo: list[dict], bdir: Path) -> bool:
        """A batch of spares was read: shop's notes go on their rows at once. True when a sure
        name is worth a price; the batch then holds only those records."""
        from crategoblin.identify import storenote
        from crategoblin.identify.ruled import NAMES

        f = next((bdir / n for n in NAMES if (bdir / n).exists()), None)
        if f is None:
            return False
        preds = json.loads(f.read_text())
        text = {e["crop"]: " ".join([e.get("ocr_text") or "", *(
            str((e.get("vlm_read") or {}).get(k) or "") for k in ("artist", "title", "other_text"))])
            for e in preds}
        sure = {r["crop"] for r in self.live._unpriced_rows(bdir)
                if not r.get("check") and r.get("kind") in ("master", "release")
                and spelled(r, text.get(r["crop"], ""))}
        firsts = {s["seq"]: s["crop"] for s in self.live._stills(job.id)}
        with self.live._lock:
            recs, notes = self.live._ranked(job.id), storenote.load(bdir)
            rows = {r["crop"]: r for r in recs if r.get("crop")}
            ruled, keep, told = self.live.store.ruled(job.id), set(), False
            print_on = self._lines(bdir)
            said = {e["crop"]: read_on(e) or e.get("vlm_read") or {} for e in preds}
            for s in todo:
                r = rows.get(firsts.get(s["of"], ""))
                if r and f"{float(r['t']):.1f}" in ruled:
                    continue
                if r and same_record(r, said.get(s["crop"]) or {}) and own_sticker(
                        r, print_on.get(s["crop"]) or []):
                    told = self._note(job.id, r, s, notes) or told
                if s["crop"] in sure and (r is None or unsure_name(r)):
                    keep.add(s["crop"])
            if told:
                self.live._write_ranked(job.id, recs)
        f.write_text(json.dumps([e for e in preds if e.get("crop") in keep], indent=1))
        return bool(keep)

    def _note(self, job_id: str, r: dict | None, s: dict, notes: dict) -> bool:
        from crategoblin.identify import storenote

        if not r or r.get("store_price") is not None or s["crop"] not in notes:
            return False
        got = storenote.settle(notes, [s["crop"]], r.get("title") or "")
        if got["store_price"] is None and not (got["store_notes"] and not r.get("store_notes")):
            return False
        r.update(got, alt_crop=s["crop"])
        self._keep(job_id, s["crop"])
        return True

    def _keep(self, job_id: str, crop: str) -> None:
        shutil.copy(self.live.dir(job_id) / crop, self.live.store.run_dir(job_id) / crop)

    @staticmethod
    def settled(recs: list[dict], got: list[dict]) -> list[dict]:
        """A batch's full prices, where a spare was quicker: a row it already settled is not
        listed again, and one it gave the shop's price keeps that."""
        by = {r["alt_crop"] for r in recs if r.get("alt_crop")}
        told = {r["crop"]: r for r in recs if r.get("alt_crop") and r.get("crop")}
        out = []
        for r in got:
            if r.get("crop") in by:
                continue
            if r.get("crop") in told and r.get("store_price") is None:
                r = {**r, **{k: told[r["crop"]].get(k) for k in (
                    "store_price", "store_notes", "store_unread", "store_crop", "alt_crop")}}
            out.append(r)
        return out

    def swap(self, job_id: str, todo: list[dict], got: list[dict], recs: list[dict]
             ) -> tuple[list[dict], list[dict]]:
        """Under the lock, the spares priced: (the list without the unsure rows they settle, the
        rows to put there)."""
        by = {s["crop"]: s for s in todo}
        firsts = {s["seq"]: s for s in self.live._stills(job_id)}
        ruled, new = self.live.store.ruled(job_id), []
        for r in got:
            s = by.get(r.get("crop") or "")
            if s is None or r.get("check") or not r.get("title"):
                continue
            if any(not x.get("check") and (x.get("kind"), str(x.get("id")))
                   == (r.get("kind"), str(r.get("id"))) for x in recs):
                continue  # its own picture named it
            first = firsts.get(s["of"], s)
            old = next((x for x in recs if x.get("crop") == first["crop"]), None) or next(
                (x for x in recs if x.get("alt_crop") == first["crop"]), None)  # an earlier view
            if old and (not unsure_name(old) or f"{float(old['t']):.1f}" in ruled):
                continue
            if old and not same_record(r, read_on(old)):
                self._keep(job_id, s["crop"])  # maybe the next record: listed as one more
                new.append(r)
                continue
            recs = [x for x in recs if x is not old]
            r = {**r, "t": first["t"], "alt_crop": first["crop"]}
            if old and r.get("store_price") is None and old.get("store_price") is not None:
                r.update({k: old.get(k) for k in (
                    "store_price", "store_notes", "store_unread", "store_crop")})
            self._keep(job_id, s["crop"])
            new.append(r)
        return recs, new
