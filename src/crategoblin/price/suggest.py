"""Discogs price suggestions (GET /marketplace/price_suggestions/{release_id}): what Discogs
suggests a copy sells for in each media condition, from its sales. Fetched only for the
pressings that matter: a record's pinned pressings and the two pressings of a Check
pressing row. Kept in the row as data (`suggested`) and shown as plain lines in the sheet;
no price or ranking uses it yet.

The endpoint needs the token owner's seller settings filled in; until then Discogs answers
404 "You must fill out your seller settings first." That refusal is not cached: it is noted
in a small state file and the endpoint is asked again at most once an hour, so it switches
on by itself once the settings are saved."""
from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path

from crategoblin.price import discogs
from crategoblin.price.discogs import Client, DiscogsError

GRADES = {"Mint (M)": "M", "Near Mint (NM or M-)": "NM", "Very Good Plus (VG+)": "VG+",
          "Very Good (VG)": "VG", "Good Plus (G+)": "G+", "Good (G)": "G",
          "Fair (F)": "F", "Poor (P)": "P"}
SHOWN = ("NM", "VG+", "VG")


def ids_for(p) -> list[str]:
    """The pressings of one row worth a suggestion, most telling first."""
    out = []
    if getattr(p, "check_pressing", False):
        out += [str(getattr(p, "upside_id", "") or ""), str(getattr(p, "common_id", "") or "")]
    out += [str(i) for i in getattr(p, "pressing_ids", []) or []]
    seen, keep = set(), []
    for i in out:
        if i and i not in seen:
            seen.add(i)
            keep.append(i)
    return keep


def parse(d: dict) -> dict[str, float]:
    """{"NM": 420.0, "VG+": 321.18, ...} from the answer, USD only."""
    out = {}
    for k, v in d.items():
        g = GRADES.get(k)
        if g and isinstance(v, dict) and v.get("value") is not None and v.get("currency", "USD") == "USD":
            out[g] = round(float(v["value"]), 2)
    return out


class Suggester:
    def __init__(self, client: Client, cfg: dict, state: Path | None = None,
                 now: Callable[[], float] = time.time):
        self.c, self.cfg, self.now = client, cfg, now
        self.state = state or client.cache_dir.parent / "discogs_suggest_state.json"
        self.asked = 0

    def _st(self) -> dict:
        try:
            return json.loads(self.state.read_text())
        except (OSError, ValueError):
            return {}

    def _save(self, d: dict) -> None:
        try:
            self.state.parent.mkdir(parents=True, exist_ok=True)
            self.state.write_text(json.dumps(d))
        except OSError:
            pass

    def off(self) -> bool:
        """Refused within the last retry_minutes: not asked again yet."""
        st = self._st()
        at = st.get("refused_at")
        return bool(at) and self.now() - at < 60 * float(self.cfg.get("retry_minutes", 60))

    def get(self, rid: str) -> dict[str, float] | None:
        """One release's suggestions; None when there are none or the endpoint refuses."""
        if self.off():
            return None
        path = f"/marketplace/price_suggestions/{rid}"
        try:
            d = self.c.get(path, max_age_days=float(self.cfg.get("cache_days", 7)))
        except DiscogsError as e:
            if "seller settings" in str(e) or e.status in (401, 403):
                # the token's account cannot ask yet: drop the cached refusal, ask later
                self.c._cache_path(path).unlink(missing_ok=True)
                self._save({**self._st(), "refused_at": self.now(), "message": str(e)[:200]})
            return None
        st = self._st()
        if st.get("refused_at"):
            self._save({k: v for k, v in st.items() if k not in ("refused_at", "message")}
                       | {"working_since": self.now()})
        return parse(d) or None


class _Plain:
    """for_client's answer for a client with no cache of its own (a test's fake)."""

    def __init__(self, client):
        self.c = client

    def get(self, rid: str) -> dict[str, float] | None:
        f = getattr(self.c, "price_suggestions", None)
        if f is None:
            return None
        try:
            return parse(f(rid)) or None
        except DiscogsError:
            return None


_BY: dict[int, Suggester] = {}


def for_client(client, cfg: dict):
    """One Suggester per client (its refusal state shared), or a plain reader."""
    # discogs.CLIENT, not Client: the live worker swaps discogs.Client for a caching
    # factory (cli._resident), and a module imported after that sees the factory
    if not isinstance(client, discogs.CLIENT):
        return _Plain(client)
    if not cfg.get("enabled", True):
        return _Plain(None)
    s = _BY.get(id(client))
    if s is None or s.c is not client:
        s = _BY[id(client)] = Suggester(client, cfg)
    return s


def suggest_pass(client: Client, out: list, cfg: dict,
                 log: Callable[[str], None] = lambda s: None) -> None:
    """Fill `suggested` ({release id: {grade: usd}}) on the rows that have pressings to
    look at; at most max_per_row pressings each."""
    if not cfg.get("enabled", True):
        return
    s = Suggester(client, cfg)
    cap = int(cfg.get("max_per_row", 3))
    before, n = client.requests, 0
    for p in out:
        if getattr(p, "check", False):
            continue
        ids = ids_for(p)[:cap]
        got = {}
        for rid in ids:
            g = s.get(rid)
            if g:
                got[rid] = g
            if s.off():
                break
        if got:
            p.suggested = got
            n += 1
        if s.off():
            log("price suggestions: refused by Discogs (seller settings); asked again in an hour")
            return
    log(f"price suggestions: {n} records ({client.requests - before} requests)")


def lines(r: dict) -> list[str]:
    """For the sheet: "1974 original: VG+ $321 · NM $420 · VG $222, Discogs suggests from
    sales" per pressing, upside first."""
    sug = r.get("suggested") or {}
    out = []
    for rid, g in sug.items():
        if not isinstance(g, dict):
            continue
        name = ""
        if str(rid) == str(r.get("upside_id") or ""):
            name = f"{r.get('upside_year') or ''} original".strip()
        elif str(rid) == str(r.get("common_id") or ""):
            name = r.get("reissue_note") or "common pressing"
        else:
            name = "this pressing" if len(sug) == 1 else f"release {rid}"
        parts = [f"{k} ${g[k]:,.0f}" for k in ("VG+", "NM", "VG") if g.get(k) is not None]
        if parts:
            out.append(f"{name}: " + " · ".join(parts))
    return out
