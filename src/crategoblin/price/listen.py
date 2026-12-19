"""Good listen (early version): how good a record is to listen to, not what it sells for.

The Discogs community rating of the album's most-owned LP pressing, as a vote-weighted
(Bayesian) average so a 5.0 from two votes does not beat a 4.4 from four hundred:

    rated = v / (v + m) * R + m / (v + m) * C

plus a small lift for albums many collectors want: want_weight * log10(1 + wants), scaled
by how far wants outrun copies owned (2 * wants / (wants + haves), at most want_share_cap:
an album everyone already has is not lifted on popularity alone, 2026-12-19), less
compilation_penalty for a compilation (a greatest hits rates its songs, not an album).
m, C and the rest are [good_listen] tunables in config.toml.
"""
from __future__ import annotations

import math

from crategoblin.price.discogs import Client, DiscogsError


def score(rating: float, votes: int, wants: int, cfg: dict, haves: int | None = None,
          compilation: bool = False) -> float:
    m, c = float(cfg.get("m", 10)), float(cfg.get("prior", 3.7))
    v = max(0, int(votes))
    rated = (v * float(rating or 0) + m * c) / (v + m) if v + m else c
    w = max(0, wants)
    share = 1.0
    if haves:  # 0 or None: owners not counted (nothing priced), no scaling
        share = min(float(cfg.get("want_share_cap", 1.5)), 2 * w / (w + max(0, haves)))
    lift = float(cfg.get("want_weight", 0.15)) * math.log10(1 + w) * share
    return round(rated + lift - (float(cfg.get("compilation_penalty", 0.2)) if compilation else 0), 3)


def compilation(rel: dict) -> bool:
    """The release is a compilation (its formats say so)."""
    return any("Compilation" in (f.get("descriptions") or []) for f in rel.get("formats") or [])


def rate(client: Client, p, cfg: dict) -> None:
    """Fill p.rating, p.votes and p.good_listen from the release that stands for it: the
    most-owned LP pressing of a master (common_ids), or the release itself."""
    rid = p.id if p.kind == "release" else (p.common_ids[0] if p.common_ids else None)
    if not rid:
        return
    try:
        rel = client.release(rid)
    except DiscogsError:
        return
    r = (rel.get("community") or {}).get("rating") or {}
    p.rating, p.votes = float(r.get("average") or 0), int(r.get("count") or 0)
    comp = compilation(rel)
    p.good_listen = score(p.rating, p.votes, p.want, cfg,
                          getattr(p, "have", None) if cfg.get("want_share", True) else None, comp)


def listen_pass(client: Client, out: list, cfg: dict, log) -> None:
    """Rate every sure record (one cached release request each)."""
    for p in out:
        if not p.check:
            rate(client, p, cfg)
    log(f"good listen: {sum(p.good_listen is not None for p in out)} rated "
        f"({client.requests} requests)")
