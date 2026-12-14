# ruff: noqa  (a one-off analysis script, kept for reproducing docs/pressing-check-stage0.md)
"""Stage 0: on the answer-key albums, which have a sought-after edition (the stage 1
opportunity rule, from cached Discogs answers only), and which recorded fields tell it
from the common edition."""
import csv
import glob
import json
import os
import sqlite3
import sys
from collections import Counter
from pathlib import Path

WT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, WT + "/src")
from rapidfuzz import fuzz

from crategoblin import config
from crategoblin.price import pressing
from crategoblin.price.discogs import Client, DiscogsError
from crategoblin.price.rank import _versions

os.chdir(WT)
base = config.load(Path(WT) / "config.toml")
client = Client({**base["discogs"], "cache_days": 1e9}, Path("data/discogs_api"), token="")
db = sqlite3.connect("file:data/web/jobs.db?mode=ro", uri=True)
albums = {}
for f in sorted(glob.glob("eval/truth/*.csv")):
    stem = os.path.basename(f)[:-4]
    key = list(csv.DictReader(open(f)))
    for (job, kind) in db.execute("select id, kind from jobs where name like ? and status='done' and deleted_at is null", (stem + "%",)):
        for r in json.load(open(f"data/web/jobs/{job}/run/ranked.json")):
            if r.get("kind") != "master" or r.get("check"):
                continue
            k = next((x for x in key if float(x["t_start"]) - 0.6 <= r["t"] <= float(x["t_end"]) + 0.6), None)
            if not k or fuzz.token_set_ratio(k["title"].lower(), (r.get("title") or "").lower()) < 80:
                continue  # only albums the key confirms
            albums.setdefault(r["id"], (kind or "lp", r))
stats = Counter(); found = []
for mid, (kind, r) in albums.items():
    cfg = config.for_kind(base, kind)
    pcfg = {**cfg["pressing"], "common_pressings": cfg["album"].get("common_pressings", 3),
            "formats": cfg.get("formats") or {}, "suggestions": {**cfg["suggestions"], "cache_days": 1e9}}
    try:
        ps = pressing.vinyl(_versions(client, mid), pcfg.get("formats"))
    except DiscogsError:
        stats["no versions cached"] += 1; continue
    stats["albums"] += 1
    if len(ps) < 2:
        stats["one vinyl edition"] += 1; continue
    stats["2+ vinyl editions"] += 1
    common_ids = {q.id for q in sorted(ps, key=lambda q: (-q.have, q.id))[: pcfg["common_pressings"]]}
    sc = pressing.scarce_original(ps, pcfg)
    if sc: common_ids.discard(sc[0].id)
    cands = pressing.candidates(ps, common_ids, pcfg)
    if sc and sc[0].id not in {q.id for q in cands}: cands.append(sc[0])
    if not cands:
        stats["no wanted edition"] += 1; continue
    common = next(q for q in sorted(ps, key=lambda q: (-q.have, q.id)) if q.id in common_ids)
    for q in [*cands, common]:
        try:
            st = client.marketplace_stats(q.id)
            q.ask = pressing._money(st.get("lowest_price")); q.for_sale = int(st.get("num_for_sale") or 0)
        except DiscogsError:
            pass
        pressing.sold(client, q, pcfg)
    high = [q for q in cands if pressing.opportunity(q, sc[1] if sc and q.id == sc[0].id else common, r.get("value"), pcfg)]
    if not high:
        stats["wanted edition, no opportunity"] += 1
        if any(q.sold is None for q in cands): stats["  (of which no sold-based figure cached)"] += 1
        continue
    up = max(high, key=lambda q: (pressing.ref(q) or 0, q.want))
    c = sc[1] if sc and up.id == sc[0].id else common
    diff = []
    if pressing._alnum(up.label) != pressing._alnum(c.label): diff.append("label")
    if pressing._alnum(up.catno) != pressing._alnum(c.catno): diff.append("catalog number")
    if up.country != c.country: diff.append("country")
    if up.year != c.year: diff.append("year")
    if pressing._sound(up.fmt) != pressing._sound(c.fmt): diff.append("mono/stereo")
    def ids(q):
        try:
            rel = client.release(q.id)
        except DiscogsError:
            return None
        out = {}
        for i in rel.get("identifiers") or []:
            t = (i.get("type") or "").lower()
            if "barcode" in t: out.setdefault("barcode", set()).add(i.get("value"))
            if "matrix" in t or "runout" in t: out.setdefault("runout", set()).add(i.get("value"))
        return out
    iu, ic = ids(up), ids(c)
    if iu is None or ic is None:
        diff.append("(release details not cached: barcode/runout unknown)")
    else:
        if iu.get("barcode") != ic.get("barcode") and (iu.get("barcode") or ic.get("barcode")): diff.append("barcode")
        if iu.get("runout") and ic.get("runout") and iu["runout"] != ic["runout"]: diff.append("runout")
    stats["sought-after edition"] += 1
    for d in diff: stats["tells: " + d] += 1
    found.append((r["artist"], r["title"], f"{up.year} {up.label} {up.catno} sold {up.sold} ask {up.ask} x{up.for_sale} want {up.want}",
                  f"{c.year} {c.label} {c.catno} sold {c.sold}", diff))
for k, v in stats.items(): print(f"{k}: {v}")
for x in found: print(*x, sep=" | ")
