"""Quest: records on the owner's Discogs want list, and ones already in their collection.

Both lists are read (never written) with the token in .env, page by page, and kept in the
API cache for [quest] refresh_hours. A record matches the want list

- as "this pressing" when the pressing in the crate is known (a release named off its
  label, or a pressing settled by the pressing check) and that release is wanted;
- as "album on want list" when its master is wanted, or any pressing of that master is.

The collection is matched the same way and only shown in the details ("owned").
"""

from __future__ import annotations

import urllib.parse
from dataclasses import dataclass, field

PRESSING, ALBUM = "this pressing", "album on want list"


@dataclass
class Lists:
    want_masters: set[str] = field(default_factory=set)
    want_releases: set[str] = field(default_factory=set)
    own_masters: set[str] = field(default_factory=set)
    own_releases: set[str] = field(default_factory=set)

    @property
    def wants(self) -> int:
        return len(self.want_releases | {f"m{m}" for m in self.want_masters})


def _ids(entries: list[dict]) -> tuple[set[str], set[str]]:
    """(masters, releases) of want-list or collection entries. A wanted master counts for
    its album; a wanted release counts for itself and for its master's album."""
    masters, releases = set(), set()
    for e in entries:
        b = e.get("basic_information") or {}
        rid = str(e.get("id") or b.get("id") or "")
        mid = str(b.get("master_id") or "")
        if rid and rid != "0":
            releases.add(rid)
        if mid and mid != "0":
            masters.add(mid)
    return masters, releases


def lists_from(wants: list[dict], owned: list[dict]) -> Lists:
    wm, wr = _ids(wants)
    om, orl = _ids(owned)
    return Lists(wm, wr, om, orl)


def _pages(client, path: str, key: str, max_age_days: float) -> list[dict]:
    out, page = [], 1
    while True:
        d = client.get(path, {"page": page, "per_page": 100}, max_age_days=max_age_days)
        out += d.get(key, [])
        if page >= int((d.get("pagination") or {}).get("pages", 1) or 1):
            return out
        page += 1


def load(client, user: str, cfg: dict) -> Lists:
    """The owner's want list and (with [quest] owned) collection, read-only."""
    age = float(cfg.get("refresh_hours", 24)) / 24
    u = urllib.parse.quote(user)
    wants = _pages(client, f"/users/{u}/wants", "wants", age)
    owned = (_pages(client, f"/users/{u}/collection/folders/0/releases", "releases", age)
             if cfg.get("owned", True) else [])
    return lists_from(wants, owned)


def _match(masters: set[str], releases: set[str], kind: str, id_: str, master: str,
           pressings: list[str]) -> str:
    known = [id_] if kind == "release" else []
    if any(r in releases for r in known + list(pressings)):
        return PRESSING
    if master and master in masters:
        return ALBUM
    return ""


def mark(p, lists: Lists) -> None:
    """Set p.quest / p.quest_match and p.owned from the lists (p: rank.Priced)."""
    master = p.id if p.kind == "master" else (p.master_of or "")
    got = _match(lists.want_masters, lists.want_releases, p.kind, str(p.id), str(master),
                 p.pressing_ids)
    if got:
        p.quest, p.quest_match = True, got
    elif p.quest and not p.quest_match:
        p.quest_match = ALBUM  # a pressing of it is wanted (Discogs' own in_wantlist mark)
    own = _match(lists.own_masters, lists.own_releases, p.kind, str(p.id), str(master),
                 p.pressing_ids)
    p.owned = {PRESSING: "this pressing", ALBUM: "another pressing of this album"}.get(own, "")
