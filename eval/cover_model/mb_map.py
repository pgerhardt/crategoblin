"""Discogs master -> MusicBrainz release group, from a MusicBrainz JSON dump (CC0 core
data), streamed: only the Discogs links are kept (docs/cover-model-plan.md).

    python eval/cover_model/mb_map.py data/musicbrainz/DATE/release-group.tar.xz OUT.tsv

OUT.tsv lines: "m<discogs master id>\t<release group mbid>". A master linked from several
release groups keeps none (no guessing which cover is its own).
"""
from __future__ import annotations

import json
import re
import sys
import tarfile
from collections import defaultdict

MASTER = re.compile(r"discogs\.com/master/(\d+)")


def links(stream):
    """(discogs master id, release group mbid) for each Discogs master link in the dump."""
    for raw in stream:
        if b"discogs.com/master/" not in raw:
            continue
        rg = json.loads(raw)
        for rel in rg.get("relations") or []:
            url = ((rel.get("url") or {}).get("resource")) or ""
            m = MASTER.search(url)
            if m:
                yield m.group(1), rg["id"]


def main(argv=None) -> int:
    src, out = (argv or sys.argv[1:])[:2]
    seen = defaultdict(set)
    with tarfile.open(src, "r|xz") as tar:
        for member in tar:
            if not member.isfile() or not member.name.endswith("release-group"):
                continue
            for master, mbid in links(tar.extractfile(member)):
                seen[master].add(mbid)
    kept = {m: next(iter(ids)) for m, ids in seen.items() if len(ids) == 1}
    with open(out, "w") as f:
        f.writelines(f"m{m}\t{kept[m]}\n" for m in sorted(kept, key=int))
    print(f"{len(kept)} masters linked ({len(seen) - len(kept)} linked from several groups)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
