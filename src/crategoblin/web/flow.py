"""The store-visit flow: start a visit, record crates, get an alert, review the finds.

Pages: / (start a visit, or the visit under way with its Record button), /visits, one
visit, /finds (the good ones from every crate). A crate's own list is the results page.
"""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode

from fastapi import HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

from crategoblin.identify import dividers, likely
from crategoblin.price import art, gems, keeper, sets, shiny
from crategoblin.price import wanted as most_wanted
from crategoblin.web import (
    again45,
    bought,
    by_artist,
    hole,
    market,
    place,
    stores,
    untitled,
    upside,
    verdicts,
)
from crategoblin.web import mine as mine_page
from crategoblin.web.push import alert_for, rank, wanted
from crategoblin.web.unread import Unread
from crategoblin.web.visits import Visit
from crategoblin.web.words import W

HERE = Path(__file__).parent
NO_ARTIST = {"", "unknown artist", "various", "no artist"}


def first_row(recs: list[dict]) -> dict | None:
    """The first row a visit's list shows (visit_records): its card's headline."""
    return next((x for x in recs if x["r"].get("title") and "divider" not in x["r"]
                 and not x["r"].get("wrong_only")), None)


def unsure(r: dict) -> bool:
    return bool(r.get("check") or r.get("kind") == "read") and not r.get("confirmed")


def best_note(r: dict | None) -> str:
    """Plain words for a headline that is not a sure name: "if right", "no artist credited"."""
    if not r:
        return ""
    said = []
    if unsure(r):
        said.append("if right")
    if (r.get("artist") or "").strip().lower() in NO_ARTIST:
        said.append("no artist credited")
    return ", ".join(said)
# share of the bar each stage fills (the rest of the time is mostly these)
STAGES = {"Finding records": (0, 30), "Naming them": (30, 70), "Pricing": (70, 95),
          "Cover pictures": (95, 97), "Keepers": (97, 98), "Notable pressings": (98, 98), "Pressing guides": (98, 98),
          "Cover art": (98, 99), "Stills": (99, 100)}
OF = re.compile(r"(\d+) of (\d+)")
FILTERS = {"flip": W["flip"], "pressing": W["check_pressing"], "quest": W["wantlist"],
           "wanted": W["demand"], "keeper": W["essentials"], "shiny": W["shiny"],
           "listen": W["top"], "foryou": W["foryou"], "favorites": W["favorites"]}
SORTS = {"value": W["value"], "wanted": W["demand"], "keeper": W["essentials"],
         "listen": W["top"], "foryou": W["foryou"]}
# the old Finds chips (?f=), as the view that replaced each
OLD_FILTER = {"wanted": {"by": "demand"}, "quest": {"by": "demand"},
              "keeper": {"by": "music", "music": "essentials"},
              "listen": {"by": "music", "music": "top"},
              "foryou": {"by": "music", "music": "foryou"}}
# the old ?sort= of a visit, as the view that replaced it
OLD_SORT = {"wanted": {"by": "demand"}, "keeper": {"by": "music", "music": "essentials"},
            "listen": {"by": "music", "music": "top"},
            "foryou": {"by": "music", "music": "foryou"}}
SORT_KEY = {"value": "value", "wanted": "mw_score", "keeper": "keeper",
            "listen": "good_listen", "foryou": "for_you"}


def back_to(url: str, default: str) -> str:
    """Where a form sent from a visit returns to: that visit (never another site)."""
    return url if url.startswith("/visits/") and "//" not in url else default


ONE_LISTING = "price from one listing"  # a doubt about the price, not the name (price/rank.py)


def overpriced(r: dict) -> bool:
    """The shop's sticker asks as much as the record goes for online, or more: money alone
    does not make it a find (it stays in its crate's list)."""
    return bool(r.get("store_price")) and (r.get("value") or 0) <= r["store_price"]


def is_find(r: dict, min_tier: str) -> bool:
    """Worth a look: a flip, a want-list hit, a dearer pressing to check, or min_tier+.
    One disc of a set whose other discs were not seen is none (its price is the set's)."""
    if r.get("provisional"):  # a quick first price (web/live.py): not looked at yet
        return False
    return wanted(r) or not r.get("check") and not r.get("set_missing") and bool(
        r.get("flip") or r.get("check_pressing")
        or not overpriced(r) and not r.get("thin") and rank(r.get("tier")) >= rank(min_tier))


def listed_as(r: dict) -> tuple[str, str]:
    """(kind, Discogs id) of the album a row is listed as. The id under a row the owner renamed
    is the name they rejected, so it never joins that album's row: it goes by their own entry,
    or stands alone ("read") when they gave none (a Cadence disc, IMG_5959 0:43, vanished into
    Soft Lights Warm Mood once that was listed for sure)."""
    if not r.get("renamed"):
        return str(r.get("kind")), str(r.get("id"))
    if r.get("fixed_master"):
        return "master", str(r["fixed_master"])
    return ("release", str(r["fixed_release"])) if r.get("fixed_release") else ("read", "")


def badge(r: dict) -> str:
    """The one small word a find gets."""
    if r.get("quest"):
        return W["b_wantlist"]
    if r.get("set_badge"):  # one disc of a set, or a set to check: before any money word
        return r["set_badge"]
    if r.get("flip"):
        return "FLIP"
    if r.get("check_pressing"):
        return W["b_pressing"]
    if r.get("shiny"):  # a pressing collectors look for exists: check the runout
        return "SHINY?"
    if r.get("mw_hot"):  # many want it, few have it: a hint, never an alert
        return W["b_demand"]
    return ""


def progress(job, idle: float = 0.0, pause_s: float = 30.0) -> tuple[int, str] | None:
    """(percent, words) for a crate still on its way; None once it is done. `idle`: seconds
    since its last bytes arrived; an upload quiet that long is paused (the phone left the
    Record page, locked or lost signal), not still going."""
    if job.status == "uploading":
        pct = int(100 * job.received / job.size) if job.size else 0
        if idle > pause_s:
            return pct, f"Paused at {pct}%"
        return pct, f"Uploading {pct}%"
    if job.status == "live":  # stills arriving from the phone, named as they come
        return 100, "Live · " + (job.detail or "waiting for the first record")
    if job.status == "queued":
        return 0, "Waiting its turn"
    if job.status == "running" and not job.rerun:
        lo, hi = STAGES.get(job.stage, (0, 5))
        m = OF.search(job.detail or "")
        frac = int(m.group(1)) / max(1, int(m.group(2))) if m else 0.0
        return int(lo + (hi - lo) * min(1.0, frac)), job.detail or job.stage or "Starting"
    if job.status == "failed":
        return 0, job.error or "Failed"
    return None


def when(ts: float | None) -> str:
    """'10:21 am' on this box's clock."""
    if not ts:
        return ""
    t = time.localtime(ts)
    return f"{t.tm_hour % 12 or 12}:{t.tm_min:02d} {'am' if t.tm_hour < 12 else 'pm'}"


def weekday(ts: float) -> str:
    return time.strftime("%a %b %-d", time.localtime(ts))


def visit_name(v: Visit) -> str:
    if v.name:
        return v.name
    if v.day:
        return "Videos, " + time.strftime("%b %-d", time.strptime(v.day, "%Y-%m-%d"))
    return "Visit, " + weekday(v.started)


def held_near(recs: list[dict]) -> None:
    """A held record's neighbours in its crate, to find it again: "after X · before Y"."""
    order = sorted((r for r in recs if r.get("t") is not None), key=lambda r: r["t"])
    for i, r in enumerate(order):
        if not r.get("held"):
            continue
        prev = order[i - 1].get("title") if i else ""
        nxt = order[i + 1].get("title") if i + 1 < len(order) else ""
        r["held_near"] = " · ".join(b for b in (f"after {prev}" if prev else "",
                                                f"before {nxt}" if nxt else "") if b)


class Flow:
    def __init__(self, cfg, store, visits, places, push, pages, job_or_404, worker):
        self.web, self.store, self.visits = cfg["web"], store, visits
        self.nameless_on = bool(self.web.get("nameless_rows"))  # no name on the picture: not unsure
        self.walls_on = bool(self.web.get("wall_rows"))
        self.hole_on = bool(self.web.get("hole_words"))
        self.guide_on = bool(self.web.get("pressing_guide"))  # guided pressing checks on the sheet
        self.again45_on = bool(self.web.get("again45_rows"))
        self.again45_seconds = float(self.web.get("again45_seconds", 6.0))  # 45s: what the centre hole shows
        self.hole_seconds = float(self.web.get("hole_seconds", 8.0))  # no record in the picture: not listed
        self.dividers_on = bool(self.web.get("divider_rows"))  # "Divider: Misc", not counted
        self.unread = Unread(self.web)  # only the artist read: the album is a "maybe"
        self.places, self.push, self.pages = places, push, pages
        self.job_or_404, self.worker = job_or_404, worker
        self.min_tier = (cfg.get("push") or {}).get("min_tier", "gold")
        self.mw = cfg.get("most_wanted") or {}
        self.keep_min = float((cfg.get("keeper") or {}).get("list_min", 2.5))
        self.top_min = float((cfg.get("good_listen") or {}).get("top_min", 4.2))
        self.keeper_alert = float((cfg.get("push") or {}).get("keeper_min", 3.0))
        self.thin_listings = int((cfg.get("price_trust") or {}).get("thin_listings", 1))
        self.few_owners = int((cfg.get("price_trust") or {}).get("few_owners", 0))
        self.ask_from = float((cfg.get("review") or {}).get("ask_from", 10.0))
        self.unknowns = None  # web/unknown.Unknowns, set by the app
        from crategoblin.web.misprint import Misprints
        self.misprints = Misprints(None, cfg.get("misprints") or {})  # the app gives the dump
        from crategoblin.web import variants
        self.vcfg = {**{k: v for k, v in (cfg.get("pressing") or {}).items()
                        if k in ("rare_share", "reissue_gap")}, **(cfg.get("variants") or {})}
        self.variant_runs = variants.Runs()  # run/variants.json of each crate
        self.foryou = None  # web/foryou.ForYou, set by the app
        self.keys_dir: Path | None = None  # eval/truth, set by the app
        self.story_dir: Path | None = None  # data/stories, set by the app
        # gem types still being designed: [[gems.types]] key, name, colour, signal
        self.gem_types = {t["key"]: t for t in (cfg.get("gems") or {}).get("types") or []
                          if t.get("key")}
        self._waiting: dict[str, tuple] = {}  # person -> (when, state counted, counts)
        self.shiny = shiny.Shiny(Path((cfg.get("shiny") or {}).get(
            "db_path", "data/discogs/shiny.db")), cfg.get("shiny") or {})  # app: under root
        self.hours = float(self.web.get("visit_hours", 8))
        self.tiers, self.pcfg = cfg.get("tiers"), cfg.get("pressing") or {}
        # the first screen ([web] home): "visits" (the Visits list; Dig moves to /dig)
        # or "dig" (the capture screen at /)
        self.home = "visits" if self.web.get("home") == "visits" else "dig"
        self.dig_url = "/dig" if self.home == "visits" else "/"
        self._ranked: dict[Path, tuple[float, list[dict]]] = {}
        self._named: dict[str, float] = {}  # visit -> when its store was last looked up
        self._lock = threading.Lock()
        self.stores = stores.Stores(visits, float((cfg.get("places") or {}).get(
            "same_store_m", 150)), locate=self.locate)
        self.bought = bought.Bought(store, cfg.get("bought"))  # what they took home
        self.artists = by_artist.Names(None)  # the app points it at the artists table
        self.masters = stores.Masters(None)  # the app points it at the catalog
        pages.env.filters["when"] = when
        pages.env.filters["want_have"] = lambda w, h: f"{w or 0:,} want · {h or 0:,} have"
        pages.env.globals["sorts"] = SORTS
        pages.env.filters["weekday"] = weekday
        pages.env.filters["vname"] = visit_name

    # ---- reading results --------------------------------------------------------------

    def review_groups(self, owner: str, only=None, every: bool = False) -> list[dict]:
        """[{label, cards}] per crate with records the app is unsure of (newest visit
        first), answered or not. `every`: the records the app is sure of
        too (they never queue: pmg, 2026-12-15, White Nights was not in the 226 reviewed)."""
        from crategoblin.web import review

        groups = []
        for v in ([only] if only else self.visits.all(owner)):
            for c in self.visits.crates(v.id):
                if c.job.status != "done" or c.job.deleted_at:
                    continue
                recs = upside.annotate(self.rule(owner, c.job, self.ranked(c.job), drop=False),
                                       self.pcfg, self.tiers, self.min_tier)
                q = ([(0, r) for r in sorted(recs, key=lambda r: float(r.get("t") or 0))] if every
                     else review.queue(recs, review.key_doubts(self.keys_dir, c.job.name)))
                if not q:
                    continue
                q.sort(key=lambda pr: pr[0])  # unsure first, then key doubts; by time within
                cards = review.cards(c.job, self.store.run_dir(c.job.id), [r for _, r in q],
                                     self.store.reviewed(owner, c.job.id), crate=recs)
                kind = " · 45s" if c.job.kind == "45" else ""
                label = f"Crate {c.n}{kind}"  # the page is about one visit
                for x in cards:
                    x["where"] = label
                groups.append({"label": label, "cards": cards})
        return groups

    def to_review(self, owner: str, v) -> int:
        """How many of this visit's records Review asks about: its "N to review"."""
        return self.review_counts(owner, v)[0]

    def review_counts(self, owner: str, v) -> tuple[int, int]:
        """(records Review asks about, everything else unsure or not named) of one visit."""
        left = [c for g in self.review_groups(owner, only=v) for c in g["cards"]
                if self.waits(c)]
        n = sum(map(self.asks, left))
        return n, len(left) - n

    def latest(self, owner: str):
        """The newest visit with a finished crate: the one the Review tab is about."""
        return next((v for v in self.visits.all(owner) if any(
            c.job.status == "done" and not c.job.deleted_at
            for c in self.visits.crates(v.id))), None)

    def asks(self, card: dict) -> bool:
        """Could this answer change what to buy? A want-list hit, a pressing question with
        money in it, or an unsure name worth ask_from or more if right. A sure name whose
        price is the only doubt is no question: nothing to answer (pmg, 2026-12-15: a few
        hundred records to review by hand "kind of blew up my app")."""
        r = card["r"]
        if not self.waits(card) or not (r.get("title") or r.get("artist")):
            return False
        if r.get("quest") or upside.open_check(r):  # on the want list, however sure the name
            return bool(r.get("quest")) or self.stake(card) >= self.ask_from
        doubts = [w for w in r.get("why") or [] if w != ONE_LISTING]
        return bool(r.get("check") and doubts) and (r.get("value") or 0) >= self.ask_from

    def likely(self, card: dict) -> bool:
        """A name to confirm with five others at one tap (identify/likely.py)."""
        r = card["r"]
        return bool(self.waits(card) and (r.get("title") or r.get("artist")) and card.get("crop")
                    and not upside.open_check(r) and r.get("likely"))

    def in_turn(self, card: dict) -> tuple:
        """Names first, the most money first; a price few copies or owners back later; "which
        pressing?" is the slower question, asked at the end."""
        return upside.open_check(card["r"]), bool(card["r"].get("thin")), -self.stake(card)

    @staticmethod
    def waits(card: dict) -> bool:
        """Still waiting for the owner: no verdict yet
        (pmg, 2026-12-14: a labeled record leaves the queue at once; an unanswered
        pressing question stays in Check pressing, a held one in the Held list)."""
        return not card["verdict"] and not card["r"].get("held") and not card["r"].get("row_ruled")

    @staticmethod
    def stake(card: dict) -> float:
        """The money a verdict settles: the price if right, or a pressing's upside."""
        r = card["r"]
        up = r.get("value_upside") if upside.open_check(r) else 0
        return max(r.get("value") or 0, up or 0)

    def waiting(self, owner: str, fresh: bool = False) -> int:
        """The Review tab's badge, here and in the phone app: the cards its page asks about,
        those of the latest visit (one number, one meaning: pmg, 2026-12-15)."""
        return self.waiting_counts(owner, fresh)[0]

    def waiting_counts(self, owner: str, fresh: bool = False) -> tuple[int, int]:
        """review_counts of the latest visit. Polled by the phone app, so counted again only
        after an answer or a change to the crates, or once a minute."""
        with self.store._lock:
            now_is = tuple(self.store.db.execute(
                "select (select count(*) || '/' || coalesce(max(at), 0) from ratings where owner = ?),"
                " (select count(*) || '/' || coalesce(max(at), 0) from marks where owner = ?),"
                " (select count(*) || '/' || coalesce(max(finished), 0) from jobs where "
                "owner = ? and deleted_at is null and status = 'done')", (owner,) * 3).fetchone())
        hit = self._waiting.get(owner)
        if hit and not fresh and hit[1] == now_is and time.time() - hit[0] < 60:
            return hit[2]
        v = self.latest(owner)
        out = self.review_counts(owner, v) if v else (0, 0)
        self._waiting[owner] = (time.time(), now_is, out)
        return out

    fixes = None  # web.fixes.Fixes, set by the app
    favorites = None  # web.favorites.Favorites, set by the app

    def favorites_page(self, request, visit: str = ""):
        """Finds · Favorites: the songs this person hearted, each with the record and where
        it was seen (visit, crate, moment), playable again."""
        owner = request.state.user
        found = {job.id: (job, v, c) for job, v, c in self.visits.finished_jobs(owner)}
        loaded: dict[str, list[dict]] = {}
        rows = []
        for fav in self.favorites.list(owner) if self.favorites else []:
            where = found.get(fav["job"])
            if not where or (visit and where[1].id != visit):
                continue
            job, v, c = where
            if job.id not in loaded:
                loaded[job.id] = self.fixed(owner, job, self.ranked(job))
            r = next((x for x in loaded[job.id] if verdicts.rkey(x) == fav["rkey"]), None)
            if r is None:  # a re-run moved it: what was hearted, as it was
                r = {"kind": fav["kind"], "id": fav["id"], "t": float(fav["rkey"]),
                     "artist": fav["artist"], "title": fav["title"]}
            rows.append({"r": {**r, "check": False}, "job": job, "v": v, "n": c.n,
                         "badge": "", "fav": fav})
        v = self.visits.get(visit) if visit else None
        return self.pages.TemplateResponse(request, "favorites.html", {
            "tab": "finds", "rows": rows,
            "visit": v if v and v.owner == owner else None})

    def fixed(self, owner: str, job, recs: list[dict]) -> list[dict]:
        """The owner's catalog-number and name fixes shown (web.fixes)."""
        if self.fixes is None:
            return recs
        return self.rule(owner, job, self.fixes.apply(
            recs, self.store.reviewed(owner, job.id), verdicts.rkey, job.kind or "lp"))

    def home_country(self, owner: str) -> str:
        """The person's home country, in Discogs' words: what "foreign" is measured from."""
        return self.push.pref(owner, "home_country", (self.pcfg.get("home_countries") or ["US"])[0])

    def foreign(self, owner: str, job, recs: list[dict],
                answers: dict[str, str] | None = None) -> list[dict]:
        """Check pressing as this person set it: foreign pressings flagged, or long shots."""
        from crategoblin.web import variants

        data = self.variant_runs.of(self.store.run_dir(job.id))
        return variants.foreign(
            variants.numbers(recs, data, verdicts.rkey), data, verdicts.rkey,
            self.push.pref(owner, "foreign", "1") == "1", self.home_country(owner), self.vcfg,
            answers, job.id)

    def notable(self, job, recs: list[dict]) -> list[dict]:
        """Shiny, Misprint and Promo on each record: on this copy, or possible."""
        from crategoblin.web import variants

        return variants.Notable(self.misprints, self.shiny, self.vcfg).annotate(
            recs, self.variant_runs.of(self.store.run_dir(job.id)), verdicts.rkey)

    def rule(self, owner: str, job, recs: list[dict], drop: bool = True) -> list[dict]:
        """The owner's pressing rulings (an edition, or Hold), and notes forwarded on a
        record (marks "note": shown as "Note: ..." on its Review card and sheet)."""
        notes = self.store.marks(owner, job.id, "note")
        if notes:
            for r in recs:
                n = notes.get(verdicts.rkey(r))
                if n and n.get("note"):
                    r["review_note"] = n["note"]
                    # written about a still since remade (a sharper, truer frame)
                    s = self.store.run_dir(job.id) / "stills" / str(r.get("crop") or "-")
                    try:
                        r["review_note_old"] = s.stat().st_mtime > float(n.get("at") or 0)
                    except (OSError, ValueError):
                        r["review_note_old"] = False
        # "Same as before" / "Same as after": counted once; "Discard" / "Not a record": not at all
        gone = {k: m["value"] for k, m in self.store.marks(owner, job.id, "row").items()
                if m["value"] in verdicts.ROW_GONE}
        if gone and drop:
            recs = [r for r in recs if verdicts.rkey(r) not in gone]
        for r in recs:
            if verdicts.rkey(r) in gone:
                r["row_ruled"] = gone[verdicts.rkey(r)]
        done = self.store.reviewed(owner, job.id)
        for r in recs:  # Hold on the name: look at it again (the Held lists)
            d = done.get(verdicts.rkey(r)) or {}
            if d.get("verdict") == verdicts.HOLD and (d.get("kind"), str(d.get("id"))) == (
                    r.get("kind"), str(r.get("id"))):
                r["held"] = r["held_name"] = True
        got = {k: m["value"] for k, m in self.store.marks(owner, job.id, "pressing").items()}
        recs = self.foreign(owner, job, recs, got)
        return upside.rule(recs, got, verdicts.rkey, self.tiers, self.thin_listings) if got else recs

    def ranked(self, job) -> list[dict]:
        """A finished crate's records, each set among them marked against the discs seen
        in the whole visit (sets.annotate)."""
        # copies: the owner's rulings are written onto them (never onto the cached list)
        return self.mark_sets(job, [dict(r) for r in self._load(job)])

    def mark_sets(self, job, recs: list[dict]) -> list[dict]:
        """Mark the records of `job` that belong to a set, with the discs seen across its
        visit's crates (or the crate alone, outside a visit)."""
        where = self.visits.crate_of(job)
        crates = self.visits.crates(where[0].id) if where else []
        rows = [(job.kind or "", f"Crate {where[1].n}" if where else "this crate", job.id, r)
                for r in recs]
        for c in crates:
            if c.job.id != job.id and c.job.status == "done":
                rows += [(c.job.kind or "", f"Crate {c.n}", c.job.id, r)
                         for r in self._load(c.job)]
        sets.annotate(rows)
        return recs

    # ---- repeat visits to a store ----------------------------------------------------

    def locate(self, v: Visit) -> tuple[float, float] | None:
        """Where a visit without a phone location was filmed: its first video's GPS."""
        from crategoblin.video.decode import located

        for c in self.visits.crates(v.id):
            video = self.store.video(c.job)
            if video.exists():
                try:
                    return located(video)
                except Exception:  # noqa: BLE001 - a video without a readable location
                    return None
        return None

    def earlier(self, v: Visit, kind: str) -> list[stores.Sighting]:
        """Every record of this kind ("45" or LP) seen at v's store before v, latest
        visit first."""
        out = []
        for e in reversed(self.stores.of(v).visits):
            if e.started >= v.started or e.id == v.id:
                continue
            for c in self.visits.crates(e.id):
                if c.job.status == "done" and (c.job.kind == "45") == (kind == "45"):
                    out += [stores.Sighting(e, c.n, c.job.id, r) for r in self._load(c.job)]
        return out

    def kinds(self, v: Visit) -> set[str]:
        """"45" and/or "" (LPs): what v's finished crates hold."""
        return {"45" if c.job.kind == "45" else "" for c in self.visits.crates(v.id)
                if c.job.status == "done"}

    def repeat(self, v: Visit) -> dict | None:
        """v is a repeat visit to its store (an earlier one filmed the same kind of
        records): the store, which visit this is, and the one before (visit page)."""
        st = self.stores.of(v)
        before = [e for e in st.visits if e.started < v.started and e.id != v.id]
        mine = self.kinds(v)
        like = [e for e in before if self.kinds(e) & mine]
        if not like:
            return None
        return {"store": st, "nth": len(before) + 1, "last": like[-1]}

    def mark_history(self, job, recs: list[dict], v: Visit | None = None) -> int | None:
        """Each record of `job` seen at this store on an earlier visit (seen_before), or
        new there (new_here). None, and nothing marked, when there is no earlier visit."""
        for r in recs:
            r.pop("seen_before", None)
            r.pop("new_here", None)
        if v is None:
            where = self.visits.crate_of(job)
            v = where[0] if where else None
        earlier = self.earlier(v, job.kind or "") if v else []
        if not earlier:
            return None
        # a record the owner renamed: the app's match is not a fact, so no history from it
        return stores.history([r for r in recs if not r.get("renamed")], earlier, self.masters)

    def store_page(self, owner: str, st: stores.Store) -> dict:
        """A store's visits, and what its latest visit did not show again (per kind)."""
        gone_rows = []
        for kind in ("", "45"):
            with_kind = [x for x in st.visits if kind in self.kinds(x)]
            if len(with_kind) < 2:
                continue
            latest = with_kind[-1]  # the latest visit that filmed this kind, and the one before
            now = [r for c in self.visits.crates(latest.id) if c.job.status == "done"
                   and (c.job.kind == "45") == (kind == "45") for r in self._load(c.job)]
            prev = self.earlier(latest, kind)
            last = prev[0].visit.id
            gone_rows += stores.gone(now, [s for s in prev if s.visit.id == last],
                                     self.masters)
        mine = self.bought.all(owner)
        gone_rows = [s for s in gone_rows if (s.job, verdicts.rkey(s.r)) not in mine]
        gone_rows.sort(key=lambda s: (bool(s.r.get("check")), -(s.r.get("value") or 0)))
        return {"st": st, "cards": [self.visit_card(x) for x in reversed(st.visits)],
                "gone": gone_rows}

    def _load(self, job) -> list[dict]:
        """A finished crate's records (read once per change on disk)."""
        f = self.store.run_dir(job.id) / "ranked.json"
        # a live crate's list grows as stills are named; a re-run keeps the old list up
        if job.status not in ("done", "live") and not job.rerun or not f.exists():
            f = self.store.run_dir(job.id) / "ranked.partial.json"
            if job.status != "running" or not f.exists():
                return []
        try:
            k, a, g = f.parent / keeper.FILE, f.parent / art.FILE, f.parent / gems.FILE
            ok, dv = f.parent / likely.FILE, f.parent / dividers.FILE
            un = f.parent / untitled.FILE
            mtime = (f.stat().st_mtime, k.stat().st_mtime if k.exists() else 0,
                     a.stat().st_mtime if a.exists() else 0, g.stat().st_mtime if g.exists() else 0,
                     ok.stat().st_mtime if ok.exists() else 0,
                     dv.stat().st_mtime if dv.exists() else 0,
                     un.stat().st_mtime if un.exists() else 0)
        except OSError:
            return []
        with self._lock:
            hit = self._ranked.get(f)
        if hit and hit[0] == mtime:
            return hit[1]
        try:
            recs = market.own_pressing(json.loads(f.read_text()))
        except (OSError, ValueError):
            return []
        gems.merge(recs, f.parent)
        likely.merge(recs, f.parent)
        dividers.annotate(f.parent, recs, self.dividers_on)
        untitled.annotate(f.parent, recs, self.nameless_on)
        recs = untitled.walls(f.parent, recs, self.walls_on)
        if getattr(job, "kind", "lp") == "45":  # words read inside the centre hole
            hole.annotate(f.parent, recs, self.hole_on, self.hole_seconds)
            if self.again45_on:  # an unsure 45 seen again beside its sure row
                answered = {k for (k,) in self.store.db.execute(
                    "select rkey from ratings where job = ? union select rkey from marks "
                    "where job = ?", (job.id, job.id))}
                recs = again45.drop(recs, True, self.again45_seconds, answered)
        most_wanted.annotate(art.merge(keeper.merge(recs, f.parent), f.parent), self.mw)
        self.shiny.annotate(recs)
        market.annotate(recs, self.thin_listings, self.few_owners)
        with self._lock:
            self._ranked[f] = (mtime, recs)
        return recs

    def first_still(self, job) -> str:
        """The address of the first picture of a crate, the whole frame: it tells which crate
        this is (its color, its place in the store, the first record). "" before any came."""
        crops = min((p.name for p in self.store.run_dir(job.id).glob("crop_*.jpg")), default="")
        return f"/jobs/{job.id}/front/{crops}" if crops else ""

    def crate_row(self, c) -> dict:
        recs = self.ranked(c.job)
        pause = float(self.web.get("upload_pause_seconds", 30))
        return {"id": c.job.id, "n": c.n, "label": c.label, "job": c.job,
                "first": self.first_still(c.job),
                "progress": progress(c.job, self.idle(c.job), pause),
                "paused": c.job.status == "uploading" and self.idle(c.job) > pause,
                "done": c.job.status == "done",
                "records": sum("divider" not in r for r in recs), "check": sum(bool(r.get("check")) for r in recs)}

    def visit_rows(self, v: Visit) -> list[dict]:
        return [self.crate_row(c) for c in self.visits.crates(v.id)]

    def visit_sure(self, v: Visit) -> list[dict]:
        return [x for x in self.visit_records(v.owner, v)["sure"] if not x["r"].get("wrong_only")]

    def count_finds(self, recs: list[dict]) -> int:
        """How many finds a visit has: the one count its card and the phone both show."""
        return sum(is_find(x["r"], self.min_tier) for x in recs)

    def visit_card(self, v: Visit) -> dict:
        """A visit in short. Its best record, covers and count of finds come from the very
        rows its list shows (visit_records), so the owner's verdicts, fixes and pressing
        choices count here too. The headline is the list's own first row, never a wrong one
        (pmg 2026-12-18: the card said $6 while the list opened on $10); one that is unsure
        or has no artist credited says so (best_note)."""
        rows = self.visit_rows(v)
        recs = self.visit_sure(v)
        sure = [x for x in recs if not x["r"].get("check") and x["r"].get("kind") != "read"]
        covers = [f"/jobs/{x['job'].id}/thumb/{x['r']['crop']}" for x in sure if x["r"].get("crop")]
        best = first_row(recs)
        r, at = (best["r"], best["job"].id) if best else (None, "")
        return {"v": v, "rows": rows, "covers": covers[:6],
                "records": sum(c["records"] for c in rows),
                "check": sum(c["check"] for c in rows),
                "finds": self.count_finds(recs),
                "best": r, "best_note": best_note(r),
                "best_open": f"/r/{at}/{r.get('kind')}-{r.get('id')}?t={r['t']:.1f}" if r else "",
                "best_sheet": f"/jobs/{at}/sheet?t={r['t']:.1f}" if r else "",
                "busy": any(c["progress"] for c in rows)}

    def visit_records(self, owner: str, v: Visit, sort: str = "", only: str = "") -> dict:
        """Every record named in a visit's crates, one row per album or single (the
        owner's thumbs applied), dearest first or best listen first; unsure ones apart.
        On a repeat visit to a store each is marked new there or seen before; only="new"
        keeps the new ones. Each row knows every crate of the visit it was seen in."""
        # a crate still being worked on shows what it has so far: its names as soon as they
        # are read, each "pricing…" until its price is in (ranked.partial.json)
        crates = [(c.job, v, c) for c in self.visits.crates(v.id)
                  if c.job.status in ("done", "live") or c.job.status == "running" and not c.job.rerun]
        rows = self.sightings(owner, crates, history=True)
        key = SORT_KEY.get(sort, "value")
        key = "rank_value" if key == "value" else key
        rows.sort(key=lambda x: ("divider" in x["r"],  # a bin divider last, seen but not named above
                                 not x["r"].get("title"),
                                 -(x["r"].get(key) or 0), x["n"], x["r"].get("t") or 0))
        sure, check = rows, []  # unsure names in the one list, marked (see sightings)
        new = sum(bool(x["r"].get("new_here")) for x in rows)
        repeat = any("new_here" in x["r"] for x in rows)
        if only == "new":
            sure = [x for x in sure if x["r"].get("new_here")]
        held = sorted((x for x in rows if x["r"].get("held") and (x["r"].get("check_pressing") or x["r"].get("held_name"))),
                      key=lambda x: (x["n"], x["r"].get("t") or 0))
        return {"sure": sure, "check": check, "new": new, "repeat": repeat, "held": held}

    def shop_baseline(self, rows: list[dict]) -> dict | None:
        """The shop's prices against online ones, for a visit whose shop prices its records
        (docs/live-app.md): how many times online it asks (the median), the totals, and the
        records it asks least for against online, cheapest relative first. Only sure rows
        with both prices. None under [web] shop_baseline_min records."""
        both = [x for x in rows if not x["r"].get("check") and not x.get("b")
                and isinstance(x["r"].get("store_price"), (int, float))
                and isinstance(x["r"].get("value"), (int, float)) and x["r"]["value"] > 0
                and x["r"]["store_price"] > 0]
        if len(both) < int(self.web.get("shop_baseline_min", 10)):
            return None
        q = sorted(x["r"]["store_price"] / x["r"]["value"] for x in both)
        mid = len(q) // 2
        times = q[mid] if len(q) % 2 else (q[mid - 1] + q[mid]) / 2
        near = float(self.web.get("shop_baseline_near", 1.5))
        low = sorted((x for x in both if x["r"]["store_price"] <= near * x["r"]["value"]),
                     key=lambda x: x["r"]["store_price"] / x["r"]["value"])
        return {"n": len(both), "times": times,
                "shop": sum(x["r"]["store_price"] for x in both),
                "online": sum(x["r"]["value"] for x in both),
                "low": low[: int(self.web.get("shop_baseline_list", 8))], "near": near}

    def sightings(self, owner: str, crates: list, history: bool = False,
                  every: bool = False, bought: bool | None = False) -> list[dict]:
        """One row per album per visit over finished crates [(job, visit, crate)], with
        the owner's verdicts and fixes, demand, shiny, gems and For you, and what each
        view needs: the bars it clears (`bar`), every crate it was seen in (`crates`),
        the first crate and moment (`n`, `r.t`). Dearest first. every=True: one row per
        record seen instead (two copies are two places to look). bought: False leaves out
        what they took home (another copy stays), True lists only that, None marks it."""
        rows, earlier = [], {}
        mine, yours = self.bought.all(owner), self.yours(owner)
        for job, v, c in crates:
            recs = self.ranked(job)
            if history:
                kind = "45" if job.kind == "45" else ""
                if kind not in earlier:
                    earlier[kind] = self.earlier(v, kind)
                for r in recs:
                    r.pop("seen_before", None)
                    r.pop("new_here", None)
                if earlier[kind]:
                    stores.history(recs, earlier[kind], self.masters)
            rated = self.store.ratings(owner, job.id, {
                verdicts.rkey(r): (r["kind"], str(r["id"])) for r in recs})
            recs = self.fixed(owner, job, verdicts.apply(recs, rated))
            held_near(recs)
            if job.status == "done":  # a live crate has no places yet
                place.annotate(recs, job.id, job.kind, unread=self.unread)
            for r in self.notable(job, self.shiny.annotate(most_wanted.annotate(recs, self.mw))):
                b = mine.get((job.id, verdicts.rkey(r)))
                if bought is not None and bool(b) != bought:
                    continue
                if b:
                    r["spot"] = None  # it is not there any more
                rows.append({"r": r, "job": job, "v": v, "n": c.n, "badge": badge(r), "b": b,
                             "own": "" if b else yours.note(r)})
        if self.foryou:  # over the whole list at once (what is common, judged across it)
            self.foryou.annotate(owner, [x["r"] for x in rows])
        # an open Check pressing: both prices, ranked by a blend, clears the bar on its upside
        upside.annotate([x["r"] for x in rows], self.pcfg, self.tiers, self.min_tier)
        rows.sort(key=lambda x: (bool(x["r"].get("thin")), -(x["r"].get("rank_value") or 0),
                                 x["n"], x["r"].get("t") or 0))
        by, once = {}, []
        for x in rows:  # an album seen in two crates (or twice in one) is listed once
            k = (x["v"].id, *listed_as(x["r"]))
            if every or k[1] == "read":  # its id is only its moment: two crates can have the same
                k += (x["job"].id, x["r"].get("t"))
            if k in by:
                by[k]["crates"].add(x["n"])
                continue
            x["crates"] = {x["n"]}
            by[k] = x
            once.append(x)
        for x in once:
            r = x["r"]
            sure = not r.get("check")
            # an unsure name stays where its claimed price or demand puts it, marked unsure
            # (a dear record missed costs more than one pulled to look at); it is never a
            # confirmed gem, Essential or Top rated
            x["bar"] = {
                "value": not r.get("thin") and not r.get("set_missing")
                and (rank(r.get("tier")) >= rank(self.min_tier) or bool(r.get("upside_clears"))),
                "demand": bool(r.get("quest") or r.get("mw_hot")),
                "keeper": sure and (r.get("keeper") or -9) >= self.keep_min,
                "top": sure and (r.get("good_listen") or -9) >= self.top_min}
            x["story"] = sure and bool(r.get("gem")) and self.has_story(r)
            if not sure:
                x["badge"] = W["b_unsure"]
        return once

    def yours(self, owner: str) -> mine_page.Yours:
        """What this person owns: bought, added by hand, and their Discogs collection."""
        return mine_page.Yours(self.bought.all(owner), self.masters,
                               self.foryou.profile(owner) if self.foryou else None)

    def look_up(self, ids: list[str]) -> None:
        """Discogs' suggested prices fetched aside (nothing is asked while they are fresh)."""
        if ids and self.fixes is not None and self.fixes.client is not None:
            threading.Thread(target=self.fixes.suggested, args=(ids, self.bought.grade, True),
                             daemon=True, name="cg-suggest").start()

    def store_of(self, v: Visit | None) -> str:
        """A visit's store, by the name the person gave it or another visit there."""
        return (v.name or self.stores.of(v).name) if v else ""

    def untitled(self, job) -> list[dict]:
        """A closed crate's covers that showed no title (web/untitled.py); [] while it is off."""
        if not self.web.get("untitled_line") or job.status != "done" or job.kind == "45":
            return []
        return untitled.covers(self.ranked(job), self.store.ruled(job.id),
                               skip=untitled.load(self.store.run_dir(job.id)))

    def visit_context(self, request, v: Visit, card: dict) -> dict:
        """What the visit screen shows, live or past."""
        who = request.state.user
        ask, rest = self.review_counts(who, v)
        return {"card": {**card, "check": ask, "rest": rest}, "poll": self.web["poll_seconds"],
                "hidden": self.visits.hidden(v.id), "show": request.query_params.get("all"),
                "repeat": self.repeat(v),
                "others": [x for x in self.visits.all(who) if x.id != v.id],
                "same_store": self.stores.links(who).get(v.id, ""),
                "n_bought": sum(b["visit"] == v.id for b in self.bought.all(who).values()),
                "recs": (recs := self.visit_records(who, v)),
                "shop": self.shop_baseline(recs["sure"]),
                "untitled": [{"job": c.job, "n": c.n, "r": r} for c in self.visits.crates(v.id)
                             for r in self.untitled(c.job)],
                "for_you_on": self.for_you_on(who),
                "gem_types": self.gem_types}

    def for_you_on(self, owner: str) -> bool:
        return bool(self.foryou and self.foryou.profile(owner))

    def has_story(self, r: dict) -> bool:
        """A checked story is waiting for this record (its "Deep cut" line)."""
        if self.story_dir is None:
            return False
        f = self.story_dir / f"{r.get('kind')}-{r.get('id')}.json"
        try:
            return bool(json.loads(f.read_text()).get("sentences"))
        except (OSError, ValueError):
            return False

    def describe(self, job) -> str:
        """'Crate 1 at Goodwill on Lamar, Sat Dec 12' for a job filed in a visit."""
        where = self.visits.crate_of(job)
        if not where:
            return ""
        v, c = where
        return f"Crate {c.n} at {visit_name(v)}" + ("" if v.day else f", {weekday(v.started)}")

    # ---- events -----------------------------------------------------------------------

    def filed(self, job, vid: str) -> None:
        """A new upload goes into the visit it was sent from; when that one is over, into
        the open one, and with none open still into its own (the phone had not heard)."""
        v = self.visits.get(vid) if vid else None
        if v and (v.owner != job.owner or time.time() - (v.ended or time.time())
                  > self.hours * 3600):
            v = None
        if not v or v.ended:
            v = self.visits.open(job.owner, self.hours) or v
        if v:
            self.visits.add(job.id, v.id)

    def uploaded(self, job) -> None:
        """A whole video has arrived: file it, and name its visit from where it was
        filmed if nobody has."""
        if not self.visits.crate_of(job) and job.status != "short":
            self.visits.file_loose(job.owner)
        where = self.visits.crate_of(job)
        if where and not where[0].name:
            self.name_soon(where[0], job)

    def name_soon(self, v: Visit, job) -> None:
        if v.name or not self.places.on or time.time() - self._named.get(v.id, 0) < 600:
            return
        self._named[v.id] = time.time()  # at most one try per visit every 10 minutes

        def look():
            from crategoblin.video.decode import located

            video = self.store.video(job)
            at = located(video) if video.exists() else None
            if at is None and v.lat is not None:
                at = (v.lat, v.lon)
            found = self.places.near(*at) if at else []
            if found:
                self.visits.place(v.id, found[0]["name"], *at)

        threading.Thread(target=look, daemon=True, name="cg-place").start()

    def idle(self, job) -> float:
        """Seconds since the last bytes of an unfinished upload arrived."""
        try:
            return time.time() - self.store.video(job).stat().st_mtime
        except OSError:
            return 0.0

    def crate_done(self, job) -> None:
        """A crate's first run finished: tell the phone if it found anything good."""
        try:
            if not self.push.on or (self.store.get(job.id) or job).deleted_at:
                return  # (a crate deleted while it ran finishes hidden, without an alert)
            where = self.visits.crate_of(job)
            name = (f"Crate {where[1].n}, {visit_name(where[0])}" if where else
                    job.name)
            recs = self.ranked(job)
            key = job.id
            if self.live_crate(job):  # finds already sent live are not sent again
                sent = self.push.claimed(job.id + ":")
                recs = [r for r in recs if self.find_key(job, r) not in sent]
                self.push.claim([self.find_key(job, r) for r in recs])
                key = f"{job.id}:full:{int(job.finished or time.time())}"
            self.notable(job, self.foreign(job.owner, job, recs))
            upside.annotate(recs, self.pcfg, self.tiers, self.min_tier)
            msg = alert_for(recs, self.min_tier, name, self.push.settings(job.owner),
                            self.keeper_alert)
            if msg:
                msg["url"] = f"/jobs/{job.id}/results"
                self.push.later(key, job.owner, msg)
        except Exception as e:  # noqa: BLE001 - an alert never fails a crate
            print(f"alert for {job.id} not sent: {e}", flush=True)

    def live_crate(self, job) -> bool:
        return (self.store.dir(job.id) / "live").is_dir()

    @staticmethod
    def find_key(job, r: dict) -> str:
        return f"{job.id}:{r.get('kind')}:{r.get('id')}"

    def live_found(self, job, added: list[dict]) -> None:
        """Records a live crate just named: one alert per new find, right away."""
        if not self.push.on or job.deleted_at:
            return
        from crategoblin.price.rank import money
        from crategoblin.web.push import DEFAULTS, why_alert

        on = {**DEFAULTS, **self.push.settings(job.owner)}
        where = self.visits.crate_of(job)
        crate = f"Crate {where[1].n}" if where else "Live crate"
        recs = market.annotate([dict(r) for r in added], self.thin_listings,
                               self.few_owners)
        self.shiny.annotate(most_wanted.annotate(recs, self.mw))
        self.notable(job, self.foreign(job.owner, job, recs))
        upside.annotate(recs, self.pcfg, self.tiers, self.min_tier)
        for r in self.mark_sets(job, recs):
            why = why_alert(r, self.min_tier, on, self.keeper_alert)
            if not why or not self.push.claim([self.find_key(job, r)]):
                continue
            from crategoblin.web.push import pressing_words

            tag = ((r.get("tier") or "").capitalize() if why == "money" else
                   f"{(r.get('tier') or '').capitalize()}, unsure match" if why == "UNSURE" else why)
            self.push.send_later(job.owner, {
                "title": f"{crate}: {W['check_pressing'] if why == 'pressing' else tag}",
                "body": pressing_words(r) if why == "pressing" else
                f"{r.get('title')}, {r.get('artist')}, {money(r.get('value'))}",
                "url": f"/r/{job.id}/{r.get('kind')}-{r.get('id')}?t={r['t']:.1f}"})

    # ---- routes -----------------------------------------------------------------------

    def routes(self, app) -> None:
        pages, visits, web = self.pages, self.visits, self.web

        def mine(request: Request, vid: str) -> Visit:
            v = visits.get(vid) if re.fullmatch(r"[0-9a-f]{12}", vid) else None
            if not v or v.owner != request.state.user:
                raise HTTPException(404, "no such visit")
            return v

        async def form(request: Request) -> dict[str, str]:
            body = (await request.body()).decode()[:1000]
            return {k: v[0] for k, v in parse_qs(body).items()}

        def number(x: str) -> float | None:
            try:
                return float(x)
            except ValueError:
                return None

        @app.get("/", response_class=HTMLResponse)
        def home(request: Request):
            return all_visits(request, request.query_params.get("ended", "")) if self.home == "visits" else dig(request)

        def live_page(request: Request, v: Visit):
            card = self.visit_card(v)
            return pages.TemplateResponse(request, "visit.html", {
                **self.visit_context(request, v, card), "live": True,
                "tab": "dig", "next": len(card["rows"]) + 1,
                "chunk": int(web["chunk_mb"]) * 1024 * 1024,
                "fp_mb": float(web.get("fingerprint_mb", 2)),
                "wait_s": float(web.get("upload_wait_seconds", 20))})

        @app.get("/dig", response_class=HTMLResponse)
        def dig(request: Request):
            who = request.state.user
            v = visits.open(who, self.hours)
            if v:  # the live visit: the capture block on top of the visit screen
                return live_page(request, v)
            last = next(iter(visits.all(who)), None)
            return pages.TemplateResponse(request, "start.html", {
                "tab": "dig", "last": self.visit_card(last) if last else None,
                "places": self.places.on})

        @app.post("/visits")
        async def start(request: Request):
            f = await form(request)
            lat, lon = number(f.get("lat", "")), number(f.get("lon", ""))
            if lat is None or lon is None:
                lat = lon = None
            visits.start(request.state.user, f.get("name", "").strip(), lat, lon)
            return RedirectResponse(self.dig_url, 303)

        @app.post("/visits/{vid}/end")
        def end(request: Request, vid: str):
            visits.end(mine(request, vid).id)
            return RedirectResponse(f"/visits?ended={vid}", 303)

        @app.post("/visits/{vid}/reopen")
        def reopen(request: Request, vid: str):
            visits.reopen(mine(request, vid).id)
            return RedirectResponse(self.dig_url, 303)

        @app.post("/visits/{vid}/name")
        async def rename(request: Request, vid: str):
            v = mine(request, vid)
            visits.rename(v.id, (await form(request)).get("name", ""))
            return RedirectResponse(self.dig_url if not v.ended and not v.day else f"/visits/{vid}",
                                    303)

        @app.post("/jobs/{job_id}/label")
        async def label(request: Request, job_id: str):
            job = self.job_or_404(job_id, request)
            f = await form(request)
            visits.label(job.id, f.get("label", ""))
            return RedirectResponse(back_to(f.get("back", ""), f"/jobs/{job.id}/results"), 303)

        @app.get("/visits", response_class=HTMLResponse)
        def all_visits(request: Request, ended: str = ""):
            cards = []
            for v in visits.all(request.state.user):
                card = {**self.visit_card(v), "check": self.to_review(request.state.user, v)}
                if not v.name and card["rows"]:
                    self.name_soon(v, card["rows"][0]["job"])
                cards.append(card)
            live = visits.open(request.state.user, self.hours)
            over = visits.get(ended) if ended else None  # just ended, maybe with no crate in it
            return pages.TemplateResponse(request, "visits.html", {
                "tab": "visits", "live": live,
                "cards": cards,
                "ended": over if over and over.owner == request.state.user and over.ended else None,
                "owned": bought.totals([{"b": b, "worth": None} for b in
                                        self.bought.all(request.state.user).values()]),
                "n_deleted": len(visits.deleted(request.state.user))})

        @app.get("/visits/deleted", response_class=HTMLResponse)
        def recently_deleted(request: Request):
            """Visits this person deleted, newest first, each with Restore."""
            rows = [{"id": vid, "name": name, "at": at, "crates": n}
                    for vid, _, name, at, n in visits.deleted(request.state.user)]
            return pages.TemplateResponse(request, "deleted.html", {
                "tab": "visits", "rows": rows})

        @app.get("/visits/{vid}", response_class=HTMLResponse)
        def one_visit(request: Request, vid: str, view: str = "", sort: str = ""):
            v = mine(request, vid)
            if view or sort:  # the old chips and sort links: the same list, a view of it
                q = dict(request.query_params)
                q.pop("view", None)
                by = OLD_SORT.get(q.pop("sort", ""), {})
                return RedirectResponse(f"/visits/{v.id}" + ("?" + urlencode({**q, **by})
                                                              if q or by else ""), 301)
            live = visits.open(request.state.user, self.hours)
            if live and live.id == v.id:  # under way: with its record button and End visit
                return live_page(request, v)
            return pages.TemplateResponse(request, "visit.html", {
                **self.visit_context(request, v, self.visit_card(v)), "live": False,
                "tab": "visits"})

        @app.get("/visits/{vid}/list", response_class=HTMLResponse)
        def visit_list(request: Request, vid: str):
            v = mine(request, vid)
            recs = self.visit_records(request.state.user, v)
            return pages.TemplateResponse(request, "_vlist.html", {
                "sure": recs["sure"], "check": recs["check"], "scope": "visit",
                "where": "visit", "for_you_on": self.for_you_on(request.state.user),
                "gem_types": self.gem_types})

        @app.post("/visits/{vid}/store")
        async def same_store(request: Request, vid: str):
            """Join this visit to another's store by hand, keep it apart, or go back to
            automatic."""
            v = mine(request, vid)
            to = (await form(request)).get("to", "")
            if to not in ("", "-"):
                to = mine(request, to).id  # only one of this person's own visits
            self.stores.link(v.id, to)
            return RedirectResponse(f"/visits/{v.id}", 303)

        @app.get("/stores/{sid}", response_class=HTMLResponse)
        def one_store(request: Request, sid: str):
            v = mine(request, sid)
            st = self.stores.of(v)
            if st.id != v.id:
                return RedirectResponse(f"/stores/{st.id}", 303)
            return pages.TemplateResponse(request, "store.html", {
                "tab": "visits", **self.store_page(request.state.user, st)})

        # ---- unknown covers (web/unknown.py) ---------------------------------------

        @app.post("/jobs/{job_id}/unknown")
        async def save_unknown(request: Request, job_id: str):
            """Keep a record as an unknown cover: one read clearly but not found on
            Discogs, or one this person marked wrong."""
            job = self.job_or_404(job_id, request)
            f = await form(request)
            k = str(f.get("t", ""))
            rec = next((r for r in self._load(job) if verdicts.rkey(r) == k), None)
            if rec is None:
                raise HTTPException(404, "no such record")
            if f.get("remove"):  # undone in Review: not kept after all
                uid = self.unknowns.saved(request.state.user, job.id).get(f"{float(rec['t']):.1f}")
                if uid:
                    self.unknowns.update(request.state.user, uid, "", "", remove=True)
                return JSONResponse({"removed": bool(uid)})
            wrong = (self.store.reviewed(request.state.user, job.id).get(k) or {}
                     ).get("verdict") == -1
            if rec.get("kind") != "read" and not wrong:
                raise HTTPException(400, "only a record not found, or marked wrong")
            uid = self.unknowns.save(request.state.user, job, rec,
                                     "not found" if rec.get("kind") == "read" else "review",
                                     f.get("name", ""), f.get("link", ""))
            return RedirectResponse(f"/unknown#u-{uid}", 303)

        @app.get("/unknown", response_class=HTMLResponse)
        def unknown_page(request: Request):
            return pages.TemplateResponse(request, "unknown.html", {
                "tab": "finds", "rows": self.unknowns.of(request.state.user)})

        @app.post("/unknown/{uid}")
        async def edit_unknown(request: Request, uid: str):
            f = await form(request)
            if not self.unknowns.update(request.state.user, uid, f.get("name", ""),
                                        f.get("link", ""), remove=bool(f.get("remove"))):
                raise HTTPException(404, "no such unknown cover")
            return RedirectResponse("/unknown" + ("" if f.get("remove") else f"#u-{uid}"), 303)

        @app.get("/unknown/{uid}/{kind}.jpg")
        def unknown_file(request: Request, uid: str, kind: str):
            u = self.unknowns.get(request.state.user, uid)
            p = self.unknowns.file(uid, kind) if u else None
            if not p:
                raise HTTPException(404)
            return FileResponse(p, media_type="image/jpeg",
                                headers={"Cache-Control": "private, max-age=86400"})

        @app.get("/settings", response_class=HTMLResponse)
        def settings_page(request: Request, saved: str = ""):
            """Which finds send a phone alert, switched on and off per person."""
            from crategoblin.web.push import KINDS

            on = self.push.settings(request.state.user)
            user = self.accounts.get(request.state.user)
            return pages.TemplateResponse(request, "settings.html", {
                "who": request.state.user, "via_access": request.state.via_access,
                "discogs_user": user.get("discogs_user", ""), "discogs_on": self.discogs.on,
                "discogs": request.query_params.get("discogs", ""),
                "usage": self.accounts.usage(request.state.user),
                "unknown_n": len(self.unknowns.of(request.state.user)),
                "tab": "dig", "saved": saved, "phones": self.push.count(request.state.user),
                "kinds": [(k, label.format(tier=self.min_tier.capitalize()), on[k])
                          for k, label, _ in KINDS],
                "foreign": self.push.pref(request.state.user, "foreign", "1") == "1",
                "home": self.home_country(request.state.user),
                "countries": self.vcfg.get("countries") or ["US"],
                "recent": self.push.recent(request.state.user, n=5),
                "reached": request.query_params.get("reached", "")})

        @app.post("/push/test")
        def push_test(request: Request):
            """One test alert to each of this person's phones (not kept in the list)."""
            n = self.push.send_all(request.state.user, {
                "title": "crategoblin: test alert", "body": "Alerts reach this phone.",
                "url": "/settings"}, keep=False) if self.push.on else 0
            return RedirectResponse(f"/settings?saved=test&reached={n}#alerts-on", 303)

        @app.get("/api/alerts")
        def recent_alerts(request: Request, since: float = 0.0):
            """This person's alerts after `since` (epoch seconds), newest first: the native
            iPhone app shows them as its own notifications (no paid Apple account needed).
            Only those after `since`, never one at it; 404 while alerts are off on the box."""
            if not self.push.on:
                raise HTTPException(404, "alerts are off on this box")
            return JSONResponse({"alerts": self.push.recent(request.state.user, since),
                                 "now": time.time()})

        @app.post("/settings")
        async def save_settings(request: Request):
            from crategoblin.web.push import KINDS

            f = await form(request)
            if f.get("what") == "pressings":
                country = f.get("home_country", "")
                if country not in (self.vcfg.get("countries") or ["US"]):
                    raise HTTPException(400, "not a country in the list")
                self.push.set_pref(request.state.user, "foreign",
                                   "1" if f.get("foreign") == "1" else "0")
                self.push.set_pref(request.state.user, "home_country", country)
                self._waiting.pop(request.state.user, None)  # the Review badge counts again
                return RedirectResponse("/settings?saved=pressings", 303)
            self.push.set(request.state.user, {k: f.get(k) == "1" for k, _, _ in KINDS})
            return RedirectResponse("/settings?saved=1", 303)

        @app.post("/settings/discogs/link")
        def discogs_link(request: Request):
            """Send the person to Discogs to approve read access to their account."""
            from crategoblin.web.discogs_link import LinkError

            if not request.state.user:
                raise HTTPException(403, "sign in first")
            host = request.headers.get("host", "")
            scheme = "https" if request.state.via_access else request.url.scheme
            try:
                token, secret, url = self.discogs.start(
                    f"{scheme}://{host}/settings/discogs/done")
            except LinkError as e:
                print(f"discogs link: {e}", flush=True)  # step and status only
                return RedirectResponse("/settings?discogs=failed", 303)
            self.accounts.pending(request.state.user, token, secret)
            return RedirectResponse(url, 303)

        @app.get("/settings/discogs/done")
        def discogs_done(request: Request, oauth_token: str = "", oauth_verifier: str = "",
                         denied: str = ""):
            """Back from Discogs: swap the approved request token for an access token."""
            from crategoblin.web.discogs_link import LinkError

            p = self.accounts.pending(request.state.user) if request.state.user else {}
            fresh = p and time.time() - float(p.get("at", 0)) < 900
            if denied or not fresh or not oauth_verifier or \
                    not secrets.compare_digest(p.get("token", ""), oauth_token):
                return RedirectResponse("/settings?discogs=failed", 303)
            try:
                name, token, secret = self.discogs.finish(p["token"], p["secret"],
                                                          oauth_verifier[:200])
            except LinkError as e:
                print(f"discogs link: {e}", flush=True)
                return RedirectResponse("/settings?discogs=failed", 303)
            self.accounts.link(request.state.user, name, token, secret)
            return RedirectResponse("/settings?discogs=linked", 303)

        @app.post("/settings/discogs/unlink")
        def discogs_unlink(request: Request):
            self.accounts.unlink(request.state.user)
            return RedirectResponse("/settings?discogs=unlinked", 303)

        @app.get("/visits/{vid}/review")
        def review_visit(request: Request, vid: str):
            """A visit's Review: the one queue, filtered to this visit."""
            v = mine(request, vid)
            return RedirectResponse(f"/review?visit={v.id}", 303)

        @app.get("/review", response_class=HTMLResponse)
        def review_queue(request: Request, visit: str = "", rated: str = "", show: str = ""):
            """What the app asks this person, one visit at a time, the latest first: only
            records whose answer could change what to buy (asks). The visit's other unsure
            and unnamed records are under "Everything else", older visits below the list."""
            who = request.state.user
            show = "done" if rated else show  # old links: ?rated=1
            show = show if show in ("rest", "unnamed", "held", "done", "all", "six") else ""
            newest = self.latest(who)
            v = mine(request, visit) if visit else newest
            if show == "all" and not visit:  # every record of the newest visit
                return RedirectResponse(f"/review?visit={v.id}&show=all" if v else "/review", 303)
            groups = self.review_groups(who, v, every=show == "all") if v else []
            every = [c for g in groups for c in g["cards"]]
            ask = [c for c in every if self.asks(c)]
            rest = [c for c in every if self.waits(c) and not self.asks(c)]

            def named(c):
                return bool(c["r"].get("title") or c["r"].get("artist"))
            held = [c for c in every if c["r"].get("held") and not c["r"].get("row_ruled")]
            done = [c for c in every if c["r"].get("row_ruled")
                    or c["verdict"] and not c["r"].get("held")]
            six = [c for c in ask + rest if self.likely(c)]
            cards = {"": ask, "six": six, "rest": rest, "unnamed": [c for c in rest if not named(c)],
                     "held": held, "done": done, "all": every}[show]
            if show in ("rest", "unnamed"):  # names by money, then guesses to say yes to
                cards.sort(key=lambda c: (not named(c), not c.get("guess") if not named(c) else 0,
                                          self.in_turn(c) if named(c) else ()))
            elif show != "all":
                cards.sort(key=self.in_turn)
            older = []
            if not show and v and newest and v.id == newest.id:
                for o in self.visits.all(who):
                    if o.id != v.id:
                        n, m = self.review_counts(who, o)
                        if n or m:
                            older.append({"v": o, "n": n, "rest": m})
            return pages.TemplateResponse(request, "review.html", {
                "tab": "review", "only": "", "at": "", "queue": True, "show": show,
                "visit": v, "heading": visit_name(v) if v else "", "n_ask": len(ask),
                "n_rest": len(rest), "n_likely": len(six), "n_held": len(held), "older": older,
                # the tab's badge counts these very cards, so it follows the answers here
                "counted": not show and bool(v and newest and v.id == newest.id),
                "back": f"/visits/{v.id}" if visit and v else "",
                "base": "/review" + (f"?visit={v.id}" if visit and v else ""), "cards": cards})

        @app.get("/review/count")
        def review_count(request: Request):
            return JSONResponse({"waiting": self.waiting(request.state.user, fresh=True),
                                 "version": pages.env.globals.get("version", "")})

        @app.get("/api/review/waiting")
        def review_waiting(request: Request):
            """For the phone app's Review badge: the same number as the web tab."""
            n, rest = self.waiting_counts(request.state.user)
            return JSONResponse({"waiting": n, "rest": rest}, headers={"Cache-Control": "no-store"})

        # ---- deleting: soft (hidden everywhere, kept on disk), confirmed, undoable ----

        def deleted_visit(request: Request, vid: str) -> tuple[str, float]:
            with self.store._lock:
                row = self.store.db.execute("select owner, deleted_at from visits where id = ?",
                                      (vid,)).fetchone() if re.fullmatch(r"[0-9a-f]{12}", vid) else None
            if not row or row[0] != request.state.user:
                raise HTTPException(404, "no such visit")
            return row

        @app.get("/visits/{vid}/delete", response_class=HTMLResponse)
        def ask_delete_visit(request: Request, vid: str):
            v = mine(request, vid)
            n = len(visits.crates(v.id))
            return pages.TemplateResponse(request, "delete.html", {
                "tab": "visits", "heading": "Delete visit", "back": f"/visits/{v.id}",
                "action": f"/visits/{v.id}/delete",
                "what": f"{visit_name(v)} and its {n} crate{'' if n == 1 else 's'} will "
                        "leave Visits, Finds and alerts."})

        @app.post("/visits/{vid}/delete")
        def delete_visit(request: Request, vid: str):
            v = mine(request, vid)
            visits.delete(v.id)
            return RedirectResponse(f"/visits/{v.id}/deleted", 303)

        @app.get("/visits/{vid}/deleted", response_class=HTMLResponse)
        def visit_deleted(request: Request, vid: str):
            deleted_visit(request, vid)
            return pages.TemplateResponse(request, "delete.html", {
                "tab": "visits", "heading": "Visit deleted", "back": "/visits",
                "done": "The visit is gone from your lists.", "undo": f"/visits/{vid}/restore"})

        @app.post("/visits/{vid}/restore")
        def restore_visit(request: Request, vid: str):
            deleted_visit(request, vid)
            visits.restore(vid)
            return RedirectResponse(f"/visits/{vid}", 303)

        def own_job(request: Request, job_id: str):
            job = self.store.get(job_id) if re.fullmatch(r"[0-9a-f]{12}", job_id) else None
            if not job or job.owner != request.state.user:
                raise HTTPException(404, "no such job")
            return job

        @app.get("/jobs/{job_id}/delete", response_class=HTMLResponse)
        def ask_delete_job(request: Request, job_id: str):
            job = self.job_or_404(job_id, request)
            return pages.TemplateResponse(request, "delete.html", {
                "tab": "visits", "heading": "Delete crate", "back": f"/jobs/{job.id}/results",
                "action": f"/jobs/{job.id}/delete",
                "what": f"{job.name} will leave its visit, Finds and alerts."})

        @app.post("/jobs/{job_id}/delete")
        def delete_job(request: Request, job_id: str):
            job = self.job_or_404(job_id, request)
            self.store.update(job.id, deleted_at=time.time())
            return RedirectResponse(f"/jobs/{job.id}/deleted", 303)

        @app.get("/jobs/{job_id}/deleted", response_class=HTMLResponse)
        def job_deleted(request: Request, job_id: str):
            own_job(request, job_id)
            return pages.TemplateResponse(request, "delete.html", {
                "tab": "visits", "heading": "Crate deleted", "back": "/visits",
                "done": "The crate is gone from your lists.", "undo": f"/jobs/{job_id}/restore"})

        @app.post("/jobs/{job_id}/restore")
        def restore_job(request: Request, job_id: str):
            own_job(request, job_id)
            self.store.update(job_id, deleted_at=None)
            return RedirectResponse(f"/jobs/{job_id}/results", 303)

        @app.get("/visits/{vid}/crates", response_class=HTMLResponse)
        def crates(request: Request, vid: str):
            card = self.visit_card(mine(request, vid))
            r = pages.TemplateResponse(request, "_crates.html", {"card": card})
            if not card["busy"]:
                r.headers["X-Settled"] = "1"
            return r

        @app.get("/finds", response_class=HTMLResponse)
        def finds(request: Request, f: str = "", visit: str = ""):
            """Records across every visit that clear the current view's bar: the same row,
            view switch and Music chips as a visit (static/vlist.js)."""
            if f or visit:  # the old filter chips: the view that replaced each
                if f == "favorites":
                    return RedirectResponse("/favorites" + (f"?visit={visit}" if visit else ""), 301)
                by = OLD_FILTER.get(f, {})
                to = f"/visits/{visit}" if visit else "/finds"
                return RedirectResponse(to + ("?" + urlencode(by) if by else ""), 301)
            who = request.state.user
            rows = self.sightings(who, visits.finished_jobs(who))
            return pages.TemplateResponse(request, "finds.html", {
                "tab": "finds", "sure": rows, "check": [], "scope": "finds",
                "where": "finds", "for_you_on": self.for_you_on(who),
                "gem_types": self.gem_types})

        @app.get("/search", response_class=HTMLResponse)
        def search(request: Request, q: str = "", tab: str = Query("finds", alias="from")):
            """Where a record is: every record in every crate, by artist, title or number."""
            who, q = request.state.user, q.strip()[:120]
            rows = self.sightings(who, visits.finished_jobs(who), every=True, bought=None) if q else []
            rows.sort(key=lambda x: -(x["job"].recorded or x["job"].created or 0))  # equal fits: newest
            if self.fixes is not None:
                for x in rows:
                    r = x["r"]
                    x["songs"] = self.fixes.tracks(r.get("kind") or "", str(r.get("id") or ""),
                                                   x["job"].kind or "lp")
            found, near = place.search(rows, q)
            songs = place.by_song(rows, q, skip=found)
            near = [x for x in near if not any(x is y for y in songs)]
            return pages.TemplateResponse(request, "search.html", {
                "tab": tab if tab in ("finds", "visits") else "finds", "q": q,
                "found": found, "songs": songs, "near": near, "where": "finds", "spot_sides": 2,
                "gem_types": self.gem_types})

        @app.get("/artist", response_class=HTMLResponse)
        def artist(request: Request, name: str = "", job: str = "",
                   tab: str = Query("finds", alias="from")):
            """Everything by one artist: at the store of the record tapped, then elsewhere."""
            who, name = request.state.user, name.strip()[:200]
            crates = visits.finished_jobs(who)
            at = next((v for j, v, _ in crates if j.id == job), None)
            st = self.stores.of(at) if at else None
            here = {v.id for v in st.visits} if st else set()
            rows = self.sightings(who, crates, every=True, bought=None) if name else []
            rows.sort(key=lambda x: (-(x["job"].recorded or x["job"].created or 0), x["r"]["t"]))
            names = self.artists.of(name)
            split = [[x for x in rows if (x["v"].id in here) is inside] for inside in (True, False)]
            first, rest = (by_artist.find(part, names) for part in split)
            parts = [(f"{W['by_at']} {st.name}" if st and st.name else W["by_here"], *first)] if st else []
            parts.append((W["by_else"] if st else W["finds"], *rest))
            return pages.TemplateResponse(request, "artist.html", {
                "tab": tab if tab in ("finds", "visits") else "finds", "name": name, "here": st,
                "parts": parts, "n": sum(len(p[1]) + len(p[2]) for p in parts), "where": "finds",
                "spot_sides": 2, "gem_types": self.gem_types})

        mine_page.routes(app, self)

        @app.post("/jobs/{job_id}/bought")
        async def set_bought(request: Request, job_id: str):
            """Bought, with the price paid (or none said); undo=1 takes it back."""
            job, who = self.job_or_404(job_id, request), request.state.user
            f = await form(request)
            k = f.get("rkey", "")
            if f.get("undo"):
                self.bought.undo(who, job.id, k)
                print(f"answer: {job.id} {k} bought=cleared saved", flush=True)
                return JSONResponse({"bought": None})
            try:
                price = bought.parse_price(f.get("price", ""), self.bought.most)
            except ValueError:
                raise HTTPException(400, "a price like 0.50, or leave it empty") from None
            r = next((r for r in self.fixed(who, job, self.ranked(job))
                      if verdicts.rkey(r) == k), None)
            if r is None:
                raise HTTPException(404, "no such record")
            v = self.visit_of(job)
            self.bought.save(who, job.id, k, price, r, v.id if v else "", self.store_of(v))
            print(f"answer: {job.id} {k} bought saved", flush=True)
            self.look_up(bought.pressings(r))
            return JSONResponse({"bought": self.bought.all(who)[job.id, k]["said"]})

        @app.get("/favorites", response_class=HTMLResponse)
        def favorites(request: Request, visit: str = ""):
            return self.favorites_page(request, visit)

        @app.get("/places")
        def near(lat: float, lon: float):
            return JSONResponse({"places": self.places.near(lat, lon)})

        @app.get("/jobs/{job_id}/first.jpg")
        def first_frame(request: Request, job_id: str):
            """The crate's video as it starts: to tell clips apart by eye."""
            job = self.job_or_404(job_id, request)
            out = self.store.dir(job.id) / "first.jpg"
            if not out.exists():
                video = self.store.video(job)
                if job.status in ("uploading",) or not video.exists():
                    raise HTTPException(404)
                import cv2

                from crategoblin.video.decode import frame_at

                try:
                    img = frame_at(video, 0.2, width=int(web.get("first_frame_px", 120)))
                except Exception:  # noqa: BLE001 - an unreadable video has no picture
                    raise HTTPException(404) from None
                tmp = out.with_suffix(".tmp.jpg")
                cv2.imwrite(str(tmp), cv2.cvtColor(img, cv2.COLOR_RGB2BGR),
                            [cv2.IMWRITE_JPEG_QUALITY, 80])
                tmp.replace(out)
            return FileResponse(out, media_type="image/jpeg",
                                headers={"Cache-Control": "max-age=604800"})

        @app.get("/push/key")
        def push_key(request: Request):
            on = self.push.on
            return JSONResponse({"on": on, "key": self.push.public_key() if on else "",
                                 "phones": self.push.count(request.state.user)})

        @app.post("/push/subscribe")
        async def subscribe(request: Request):
            if not self.push.on:
                raise HTTPException(409, "alerts are off on this box")
            try:
                sub = json.loads((await request.body())[:4000])
                self.push.subscribe(request.state.user, sub)
            except (ValueError, TypeError, AttributeError):
                raise HTTPException(400, "not a push subscription") from None
            return JSONResponse({"ok": True})

        @app.get("/sw.js")
        def service_worker():
            return FileResponse(HERE / "static" / "sw.js", media_type="text/javascript",
                                headers={"Cache-Control": "no-cache",
                                         "Service-Worker-Allowed": "/"})

        @app.get("/manifest.webmanifest")
        def manifest():
            return FileResponse(HERE / "static" / "manifest.webmanifest",
                                media_type="application/manifest+json")

    def visit_of(self, job) -> Visit | None:
        where = self.visits.crate_of(job)
        return where[0] if where else None

