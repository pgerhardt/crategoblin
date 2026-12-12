"""Which store is here: named shops near a point, from OpenStreetMap (Overpass API).

Free and keyless. Small shops can be missing from the map, so the start page always lets
the person type a name. [places] provider = "none" turns lookups off; another provider
(Apple MapKit, say) can slot in as one more function with the same shape.
"""
from __future__ import annotations

import json
import math
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Callable

# shop kinds that sell used records first, then anything else with a name
LIKELY = ("second_hand", "charity", "music", "books", "antiques", "variety_store",
          "department_store", "general", "collector", "pawnbroker")
UA = "crategoblin/0.1 (self-hosted record-finder)"

Fetch = Callable[[str, bytes, float], bytes]  # (url, body, timeout) -> response body


def _fetch(url: str, body: bytes, timeout: float) -> bytes:
    req = urllib.request.Request(url, data=body, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def metres(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def query(lat: float, lon: float, radius: int) -> str:
    return (f"[out:json][timeout:8];nwr(around:{radius},{lat:.5f},{lon:.5f})"
            f'["shop"]["name"];out center 40;')


def parse(raw: bytes, lat: float, lon: float, n: int) -> list[dict]:
    """Nearby shops, record-ish kinds first, then by distance."""
    out = []
    for e in json.loads(raw).get("elements", []):
        tags = e.get("tags") or {}
        at = e.get("center") or e
        if "lat" not in at or not tags.get("name"):
            continue
        d = metres(lat, lon, at["lat"], at["lon"])
        kind = tags.get("shop", "")
        out.append({"name": tags["name"], "kind": kind.replace("_", " "), "m": round(d),
                    "lat": at["lat"], "lon": at["lon"], "_likely": kind in LIKELY})
    out.sort(key=lambda p: (not p["_likely"], p["m"]))
    seen, best = set(), []
    for p in out:
        if p["name"] not in seen:
            seen.add(p["name"])
            best.append({k: v for k, v in p.items() if not k.startswith("_")})
    return best[:n]


class Places:
    def __init__(self, cfg: dict, fetch: Fetch | None = None):
        self.cfg, self.fetch = cfg, fetch or _fetch
        self._cache: dict[tuple, tuple[float, list[dict]]] = {}
        self._lock = threading.Lock()

    @property
    def on(self) -> bool:
        return self.cfg.get("provider", "none") == "osm"

    def near(self, lat: float, lon: float) -> list[dict]:
        """Up to [places] results shops near (lat, lon); [] when off or unreachable."""
        if not self.on or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return []
        key = (round(lat, 4), round(lon, 4))  # ~10 m: the same spot asks once
        with self._lock:
            hit = self._cache.get(key)
        if hit and time.time() - hit[0] < 86400:
            return hit[1]
        found: list[dict] = []
        r = int(self.cfg.get("radius_m", 150))
        for radius in (r, int(self.cfg.get("wider_m", 4 * r))):  # GPS indoors drifts
            body = urllib.parse.urlencode({"data": query(lat, lon, radius)}).encode()
            raw = None
            for wait in (0, 3):  # the public server is often busy: one more try
                time.sleep(wait)
                try:
                    raw = self.fetch(self.cfg.get("overpass_url",
                                                  "https://overpass-api.de/api/interpreter"),
                                     body, float(self.cfg.get("timeout_s", 6)))
                    break
                except OSError:
                    continue
            if raw is None:
                return []  # unreachable or busy: not cached, asked again later
            try:
                found = parse(raw, lat, lon, int(self.cfg.get("results", 5)))
            except ValueError:
                return []
            if found:
                break
        with self._lock:
            self._cache[key] = (time.time(), found)
        return found
