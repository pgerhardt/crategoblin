"""Only the artist was read: "Album not read", with the app's guess as a "maybe".

With the title hidden the app falls back on the album named after the act, which is often
another album (docs/cover-check-2026-12-15.md). Display only, [web] album_unread: the name
underneath, its price, link and Right / Wrong stay. A record the owner ruled on, or whose cover
was recognised, is no longer unsure and shows its name.
"""
from __future__ import annotations

REASONS = {"no title read", "name only"}  # price.confidence: the title hidden, the act's name used


class Unread:
    def __init__(self, web: dict):
        self.on = bool(web.get("album_unread"))

    def __call__(self, r: dict) -> bool:
        return bool(self.on and r.get("title") and r.get("check") and not r.get("cover_ok")
                    and r.get("kind") != "read" and not r.get("wrong_only")
                    and not r.get("renamed") and not r.get("fixed_url")
                    and REASONS <= set(r.get("why") or []))
