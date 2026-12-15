"""Who a hidden star is: one short line for a gem ("New Orleans pianist and singer, known for
"Right Place Wrong Time"").

Written like the record stories (web/stories.py) and never from a model's memory: the facts are
the artist's Discogs profile and Wikipedia page, the local model writes a few lines from them,
the story check drops any with a name, title or number that is not in those facts, and Claude
(Haiku) reads the rest against them; the first that passes is kept. A line that fails, or that Claude could not read, is not kept: the gem then says
only what the credit is. One file per artist (data/stories/who/<Discogs artist id>.json), so
every record by that person shares it.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from crategoblin.web.stories import Stories, WikiAway, clean_artist

PROMPT = """A record collector sees this name and does not know who it is: {name}.

Write THREE different short lines, each at most 16 words. Each says who they are and the ONE song or record they \
are best known for. Use ONLY the facts below; every name and title in a line must appear in \
them. Do not start with the name. No birth or death dates, no praise. Put the song or record \
title in double quotes.
Like this: "Country singer and guitarist, known for the hit \\"Song Title\\"." If they are \
best known from a famous band, name it: "Guitarist of Band Name, known for \\"Song Title\\"."

Facts:
{facts}

Answer with JSON only: {{"sentences": ["...", "...", "..."]}}"""

FACT_CHARS = 5000


def path(stories_dir: Path, artist_id) -> Path:
    return Path(stories_dir) / "who" / f"{int(artist_id)}.json"


def line(stories_dir: Path, artist_id) -> str:
    """The checked line for an artist, or "" (never written here: no network)."""
    try:
        d = json.loads(path(stories_dir, artist_id).read_text())
    except (OSError, ValueError, TypeError):
        return ""
    return str(d.get("line") or "") if d.get("checked") else ""


def facts(st: Stories, artist_id, name: str) -> tuple[str, list[dict]]:
    """(text, sources): the Discogs profile and the introduction of the Wikipedia page."""
    name = clean_artist(name)
    lines, sources = [], []
    try:
        a = st.client.get(f"/artists/{int(artist_id)}")
    except Exception:  # noqa: BLE001 - no Discogs, no Discogs facts
        a = {}
    profile = re.sub(r"\[/?(?:url|b|i|u)[^\]]*\]|\[[armlg]=?([^\]]*)\]", r"\1",
                     a.get("profile") or "")
    if profile.strip():
        lines.append(f"Discogs, {name}: " + re.sub(r"\s+", " ", profile).strip()[:1500])
        sources.append({"name": "Discogs", "url": f"https://www.discogs.com/artist/{int(artist_id)}"})
    p = st._page(f"{name} musician", "", name, True, ["singer", "band", "music"])
    if p:
        pages = st.wiki(action="query", prop="extracts", explaintext=1, redirects=1,
                        titles=p["title"]).get("query", {}).get("pages") or []
        text = (pages[0].get("extract") if pages else "") or ""
        lines.append(f"Wikipedia, {p['title']}: " + text[:FACT_CHARS])
        sources.append({"name": "Wikipedia", "url": p["url"]})
    return "\n".join(lines), sources


def write(st: Stories, artist_id, name: str) -> dict:
    """The artist's line, written and checked once, then read from the cache. One that could
    not be written is tried again after a day."""
    f = path(st.dir, artist_id)
    if f.exists():
        old = json.loads(f.read_text())
        if old.get("line") or time.time() - float(old.get("at") or 0) < 86400:
            return old
    name = clean_artist(name)
    try:
        text, sources = facts(st, artist_id, name)
    except WikiAway:
        return {"line": "", "pending": True}  # not kept: asked again later
    got = {"id": int(artist_id), "name": name, "line": "", "checked": False, "dropped": [],
           "sources": sources, "usd": 0.0, "at": time.time()}
    if not text:
        return got
    said = st._ask(PROMPT.format(name=name, facts=text), st._llm)[:3]
    if not said:
        return got  # the local model is away: nothing kept, asked again
    kept, got["dropped"] = st.check(said, text)  # every name, title and number is in the facts
    if kept and st._checker:
        # the checker is told who each line is about: the line itself does not name them
        spent: list[float] = []
        verdicts = st._checker(text, [f"{name}: {s}" for s in kept], spent)
        got["usd"] = round(sum(spent), 6)
        if verdicts is None:
            return got  # Claude away or a cap reached: not shown, not kept
        got["checked"] = True
        for s, v in zip(kept, verdicts):
            if v.get("verdict") == "pass":
                got["line"] = got["line"] or s  # the first that holds
            else:
                got["dropped"].append({"sentence": s, "missing": [f"claude: {v.get('why')}"]})
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(got, indent=1))
    return got
