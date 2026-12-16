"""My records (/mine): what the person bought or owns, in one place.

Three sources, never mixed up: records marked Bought in a crate, records added by hand
("Add a record I own", found in the local Discogs catalog or kept as typed), and the person's
Discogs collection, which is only read and listed apart. A record in two of them is listed
once. What they own gets a quiet "You own this" wherever another copy turns up (docs/mine-2026-12-16.md).
"""
from __future__ import annotations

import re
import threading
import uuid
from urllib.parse import parse_qs, urlencode

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from crategoblin.price import sets
from crategoblin.web import bought, market, verdicts
from crategoblin.web.words import W

PLAIN = re.compile(r"\s*\(\d+\)$")  # Discogs' "Express (4)"


def known_as(r: dict) -> tuple[str, str, list[str]]:
    """(kind, id, the releases it is known to be) of a record row, as the owner named it."""
    if r.get("renamed"):
        rid = str(r.get("fixed_release") or "")
        return ("release", rid, [rid]) if rid else ("", "", [])
    return r.get("kind") or "", str(r.get("id") or ""), bought.pressings(r)


class Yours:
    """What a person owns, to mark the same record in a crate."""

    def __init__(self, rows: dict, master_of, profile=None):
        self.master_of = master_of
        self.releases = set(profile.own_releases) if profile else set()
        self.masters = set(profile.own_masters) if profile else set()
        for b in rows.values():
            if b.get("unsure") or not b.get("id"):
                continue
            if b["kind"] == "release":
                self.releases.add(b["id"])
                self.masters.add(master_of(b["id"]))
            elif b["kind"] == "master":
                self.masters.add(b["id"])
        self.masters -= {"", "0"}

    def note(self, r: dict) -> str:
        """"You own this", "You own this album" (another pressing, or not known which), ""."""
        if r.get("check") or r.get("divider") or not (self.releases or self.masters):
            return ""
        kind, rid, rels = known_as(r)
        if any(x in self.releases for x in rels):
            return W["own_this"]
        m = rid if kind == "master" else (
            str(r.get("fixed_master") or r.get("master_of") or "") or self.master_of(rid))
        return W["own_album"] if m and m in self.masters else ""


def apart(entries: list[dict], rows: list[dict], master_of) -> list[dict]:
    """The Discogs collection without the records already listed: each listed row stands for
    one entry, the same pressing first, else the same album."""
    left = [{**(e.get("basic_information") or {}), "id": str(e.get("id") or "")} for e in entries]
    albums = []
    for b in rows:
        hit = next((e for e in left if b["kind"] == "release" and e["id"] == b["id"]), None)
        if hit:
            left.remove(hit)
        elif b.get("id"):
            albums.append(b["id"] if b["kind"] == "master" else master_of(b["id"]))
    for m in albums:
        hit = next((e for e in left if m and str(e.get("master_id") or "") == m), None)
        if hit:
            left.remove(hit)
    out = []
    for e in left:
        lab = (e.get("labels") or [{}])[0]
        out.append({"id": e["id"], "title": e.get("title") or "",
                    "artist": " & ".join(PLAIN.sub("", a.get("name") or "")
                                         for a in e.get("artists") or []),
                    "line": line(PLAIN.sub("", lab.get("name") or ""), lab.get("catno"), e.get("year"))})
    return out


def line(label, catno, year) -> str:
    """'Verve MG V-4001 · 1956'."""
    name = " ".join(str(x) for x in (label, catno) if x and str(x).lower() not in ("none", "0"))
    return " · ".join(x for x in (name, str(year) if year and str(year) != "0" else "") if x)


def routes(app, flow) -> None:
    pages, have = flow.pages, flow.bought

    async def form(request: Request) -> dict[str, str]:
        body = (await request.body()).decode()[:4000]
        return {k: v[0].strip() for k, v in parse_qs(body).items()}

    def said(f: dict) -> tuple[float | None, float, str]:
        try:
            return (bought.parse_price(f.get("price", ""), have.most),
                    bought.parse_day(f.get("day", "")), f.get("store", "")[:80])
        except ValueError:
            raise HTTPException(400, "a price like 0.50 and a day that has been, "
                                     "or leave them empty") from None

    def mine(request: Request, job: str, rkey: str) -> dict:
        b = have.all(request.state.user).get((job, rkey))
        if b is None:
            raise HTTPException(404, "not in your records")
        return b

    def release(b: dict) -> str:
        """The release a hand-added record is priced and pictured by."""
        if b["kind"] == "master" and flow.fixes is not None:
            return (flow.fixes.entry("m" + b["id"], "45" if '7"' in (b["line"] or "") else "lp")
                    or {}).get("release_id") or ""
        return b["id"] if b["kind"] == "release" else ""

    def fetch(ids: list[str]) -> None:
        """Their prices read again from Discogs when old (aside, one after another)."""
        if not ids or flow.fixes is None or flow.fixes.client is None:
            return

        def run():
            for i in ids:
                p = flow.fixes.price(i, fetch=True)
                if bought.worth(now(i, p)) is None:
                    flow.fixes.suggested([i], have.grade, True)
        threading.Thread(target=run, daemon=True, name="cg-mine").start()

    def now(rid: str, p: dict | None = None) -> dict:
        """The asking price as it is trusted everywhere: one seller's price is none."""
        p = flow.fixes.price(rid, fetch=False) if p is None and flow.fixes is not None else p or {}
        r = {"value": p.get("value"), "price_for_sale": p.get("for_sale"),
             "price_have": p.get("have"), "want": p.get("want")}
        return market.annotate([r], flow.thin_listings, flow.few_owners)[0]

    def listed(who: str) -> list[dict]:
        """Every record bought or added, latest first: paid, and what it goes for now."""
        said = have.all(who)
        jobs = {j for j, _ in said}
        seen = {(x["job"].id, verdicts.rkey(x["r"])): x for x in flow.sightings(
            who, [c for c in flow.visits.finished_jobs(who) if c[0].id in jobs],
            every=True, bought=True)}
        rows, old = [], []
        for k, b in said.items():
            x = seen.get(k) or {"b": b, "r": None}  # its crate gone: as it was when bought
            sug, rid, art = None, "", ""
            if x["r"]:
                w, ids = bought.worth(x["r"]), bought.pressings(x["r"])
            elif b["job"] == bought.OWN and (rid := release(b)):
                w, ids, art = bought.worth(now(rid)), [rid], f"/art/{rid}/0?t=1"
                old.append(rid)
            else:
                w, ids = b["value"], []
            if w is None and ids and flow.fixes is not None:
                # no copy of its own to go by: Discogs' suggestion, the lowest counted
                sug = flow.fixes.suggested(ids, have.grade)
                w = sug[0] if sug else None
                if x["r"]:
                    flow.look_up(ids)
            rows.append({**x, "worth": w, "sug": sug, "art": art})
        fetch(old)
        crate = [x for x in rows if x["r"]]
        for x, words in zip(crate, sets.owned([
                (x["job"].kind or "", "", x["job"].id, x["r"]) for x in crate]), strict=True):
            x["set"] = words
        return rows

    def as_known(x: dict) -> dict:
        """What a listed row is on Discogs now (a crate row may have been renamed since)."""
        if not x["r"]:
            return x["b"]
        kind, rid, rels = known_as(x["r"])
        return {"kind": "release", "id": rels[0]} if len(rels) == 1 else {"kind": kind, "id": rid}

    @app.get("/mine", response_class=HTMLResponse)
    def my_records(request: Request, removed: str = "", added: str = ""):
        who = request.state.user
        rows = listed(who)
        job, _, k = removed.partition("/")
        other = flow.foryou.collection(who) if flow.foryou else []
        return pages.TemplateResponse(request, "mine.html", {
            "tab": "finds", "rows": rows, "sum": bought.totals(rows), "where": "mine",
            "removed": have.removed(who, job, k) if k else "", "removed_at": f"{job}/{k}",
            "added": (have.all(who).get((bought.OWN, added)) or {}).get("title") if added else "",
            "discogs": apart(other, [as_known(x) for x in rows], flow.masters),
            "gem_types": flow.gem_types})

    @app.get("/mine/add", response_class=HTMLResponse)
    def add_page(request: Request, q: str = "", s45: int = 0, ref: str = ""):
        """Find it in the local Discogs catalog, pick it, then say what is known of it."""
        q, kind = q.strip()[:200], "45" if s45 else "lp"
        found, pick = [], None
        if ref and flow.fixes is not None:
            e = flow.fixes.entry(ref, kind)
            pick = flow.fixes._cand(e, ref[0] == "m") if e else None
            if pick is None:
                raise HTTPException(404, "no such entry")
        elif q and flow.fixes is not None:
            found, _ = flow.fixes.loose(q, kind)
        yours = flow.yours(request.state.user)
        for c in [pick] if pick else found:
            c["own"] = yours.note({"kind": "master" if c["master"] else "release", "id": c["ref"][1:]})
            c["line"] = line(c["label"], c["catno"], c["year"])
            c["go"] = "/mine/add?" + urlencode({"ref": c["ref"], "q": q, "s45": int(bool(s45))})
        return pages.TemplateResponse(request, "mine_add.html", {
            "tab": "finds", "q": q, "s45": s45, "found": found, "pick": pick,
            "most": have.most})

    @app.post("/mine/add")
    async def add(request: Request):
        f, who = await form(request), request.state.user
        price, at, store = said(f)
        ref, kind = f.get("ref", ""), "45" if f.get("s45") == "1" else "lp"
        words = ""
        if ref:
            e = flow.fixes.entry(ref, kind) if flow.fixes is not None else None
            if e is None:
                raise HTTPException(404, "no such entry")
            c = flow.fixes._cand(e, ref[0] == "m")
            r = {"kind": "master" if c["master"] else "release", "id": c["ref"][1:],
                 "artist": c["artist"], "title": c["title"]}
            words = (("album" if c["fmt"] != '7"' else '7" single') + ", pressing not said" if c["master"] else
                     line(c["label"], c["catno"], c["year"]))
        else:
            a, dash, t = f.get("name", "")[:200].partition(" - ")
            r = {"kind": "", "id": "", "artist": a.strip() if dash else "",
                 "title": (t if dash else a).strip()}
            if not r["title"]:
                raise HTTPException(400, "which record?")
        k = uuid.uuid4().hex[:12]
        have.save(who, bought.OWN, k, price, r, "", store, at=at, line=words)
        print(f"answer: own {k} added", flush=True)
        b = have.all(who)[bought.OWN, k]
        fetch([x for x in [release(b)] if x])
        return RedirectResponse(f"/mine?added={k}", 303)

    @app.get("/mine/{job}/{rkey}", response_class=HTMLResponse)
    def one(request: Request, job: str, rkey: str):
        """One record of theirs: the price, the day and the place, to change or remove."""
        b = mine(request, job, rkey)
        j = None if job == bought.OWN else flow.store.get(job)
        c = flow.visits.crate_of(j) if j and not j.deleted_at else None
        rid = release(b)
        return pages.TemplateResponse(request, "mine_one.html", {
            "tab": "finds", "b": b, "crate": c, "most": have.most,
            "art": f"/art/{rid}/0" if rid and job == bought.OWN else "",
            "discogs": f"https://www.discogs.com/{b['kind']}/{b['id']}"
            if b["kind"] in ("master", "release") and b["id"] else ""})

    @app.post("/mine/{job}/{rkey}")
    async def change(request: Request, job: str, rkey: str):
        mine(request, job, rkey)
        f = await form(request)
        have.edit(request.state.user, job, rkey, *said(f))
        print(f"answer: {job} {rkey} bought changed", flush=True)
        return RedirectResponse("/mine", 303)

    @app.post("/mine/{job}/{rkey}/remove")
    def remove(request: Request, job: str, rkey: str):
        mine(request, job, rkey)
        have.undo(request.state.user, job, rkey)
        print(f"answer: {job} {rkey} bought=cleared saved", flush=True)
        return RedirectResponse(f"/mine?removed={job}/{rkey}", 303)

    @app.post("/mine/{job}/{rkey}/back")
    def back(request: Request, job: str, rkey: str):
        if not have.removed(request.state.user, job, rkey):
            raise HTTPException(404, "nothing to bring back")
        have.undo(request.state.user, job, rkey, gone=False)
        print(f"answer: {job} {rkey} bought saved", flush=True)
        return RedirectResponse("/mine", 303)
