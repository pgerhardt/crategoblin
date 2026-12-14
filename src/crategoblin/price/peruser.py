"""Prices per person (docs/accounts-discogs.md): each person's Discogs answers are their own.

The box identifies records from the dump for everyone; prices come from Discogs with the
person's own account and rate limit, and never cross between people:

- `cache_dir_for`: the owner (the box's first person, who set it up with the box's
  personal token) keeps the box's cache as it is, so the owner's results do not change;
  everyone else gets a cache of their own under data/discogs_api/users/<hash>/.
- Two back ends fill that cache, and ranking reads it the same way either way:
  - box fetch (`box_client`): the box asks Discogs with the person's OAuth token (needs
    DISCOGS_CONSUMER_KEY/SECRET in .env and the person linked; off until then);
  - client fetch (`wanted` + `ingest`): the person's browser or phone asks Discogs itself
    (api.discogs.com allows any origin) for the paths the box lists, and posts the answers
    back; they are written to that person's cache only. A client-posted answer is taken
    for what it says: it can only change that person's own results.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from crategoblin.price.discogs import Client

# what a client may post: the read-only price and pressing requests ranking makes
POSTABLE = re.compile(r"^/(releases/\d+|masters/\d+|masters/\d+/versions(\?[a-z0-9=&_%.]*)?|"
                      r"marketplace/stats/\d+(\?[a-z0-9=&_%.]*)?|"
                      r"marketplace/price_suggestions/\d+)$", re.IGNORECASE)
MAX_BYTES = 2_000_000  # one answer (a long versions page is well under this)


def person_key(identity: str) -> str:
    """A person's folder name: not their sign-in name (no email on disk as a path)."""
    return hashlib.sha256(identity.strip().lower().encode()).hexdigest()[:16]


def cache_dir_for(base: Path, identity: str, owner: str) -> Path:
    """The Discogs cache a person's runs read and write."""
    if not identity or identity == owner:
        return base
    return base / "users" / person_key(identity)


def box_client(cfg: dict, base: Path, identity: str, owner: str, token: str, secret: str,
               link) -> Client:
    """A client that asks Discogs as this person (OAuth 1.0a, PLAINTEXT over HTTPS), into
    their own cache. `link` is web.discogs_link.Link (the consumer key and secret)."""
    if not (link.on and token and secret):
        raise ValueError("this person has not linked Discogs, or linking is off")
    return Client(cfg, cache_dir_for(base, identity, owner),
                  auth=lambda: {k: v for k, v in link.header(token, secret).items()
                                if k == "Authorization"})


def cache_only(cfg: dict, base: Path, identity: str, owner: str) -> Client:
    """A client that reads this person's cache and never asks Discogs (client fetch)."""
    return Client(cfg, cache_dir_for(base, identity, owner), token="")


def wanted(client: Client, paths: Iterable[str]) -> list[str]:
    """Of the paths a run needs, those this person's cache has no fresh answer for."""
    out = []
    for p in dict.fromkeys(paths):
        if not POSTABLE.match(p):
            continue
        if not client.fresh(p):
            out.append(p)
    return out


def ingest(client: Client, answers: dict[str, dict], now: Callable[[], float] = time.time
           ) -> tuple[int, list[str]]:
    """Write a client's answers ({path: JSON body}) into this person's cache: (written,
    refused paths). Only POSTABLE paths, JSON objects, at most MAX_BYTES each."""
    ok, refused = 0, []
    for path, body in answers.items():
        if not isinstance(path, str) or not POSTABLE.match(path) or not isinstance(body, dict):
            refused.append(str(path)[:80])
            continue
        text = json.dumps(body)
        if len(text) > MAX_BYTES:
            refused.append(path)
            continue
        clean = {k: v for k, v in body.items() if not str(k).startswith("_")}
        f = client._cache_path(path)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({**clean, "_fetched": now(), "_status": 200, "_posted": True}))
        ok += 1
    return ok, refused
