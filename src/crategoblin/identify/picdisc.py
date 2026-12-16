"""Is the disc in view a picture disc? One question to the local model per sure LP, asked by
`cg variants` ([variants] picture_disc). A yes counts only when Discogs lists a picture disc of
that album (price/variants.py): then the record says "Possible Picture disc" under Variants.

Measured 2026-12-16 on 1,069 LP rows: both looks at the one picture disc filmed, nothing else
(docs/unnamed-2026-12-16.md). Coloured vinyl, asked the same way, was wrong five times of five.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from crategoblin.identify.vlm import Client, Transport, parse_json

PROMPT = (
    "Look at the record at the front of the bin. Is the vinyl disc itself visible, not only its "
    "cardboard cover? A picture disc is a round record with a photo or artwork pressed into the "
    "vinyl, seen through a clear sleeve or a round window: you see the round edge of the disc, "
    "grooves over the picture, and a small spindle hole in the middle. A photo or drawing of a "
    "record printed on a cover is not a disc. Answer with JSON only: "
    '{"disc": "none" | "black" | "coloured" | "picture", "colour": "", "sure": true | false}')


def ask(run: Path, recs: list[dict], cfg: dict, transport: Transport | None = None) -> set[str]:
    """Crops of the sure albums whose picture shows a picture disc."""
    client = Client(cfg, run / "vlm_cache", transport)
    crops = sorted({str(r["crop"]) for r in recs if r.get("kind") == "master"
                    and not r.get("check") and r.get("crop") and (run / r["crop"]).exists()})
    with ThreadPoolExecutor(cfg.get("workers", 8)) as ex:
        said = list(ex.map(lambda c: parse_json(client.ask(run / c, PROMPT)).get("disc"), crops))
    client.save()
    return {c for c, d in zip(crops, said, strict=True) if str(d).lower() == "picture"}
