"""The pipeline's own progress lines, said in plain words for the progress view."""
from __future__ import annotations

import re

RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"^segments so far: (\d+)$"), "Finding records… {0} so far"),
    (re.compile(r"^(\d+) segments\b"), "Found {0} records"),
    (re.compile(r"^ocr: (\d+)/(\d+)$"), "Naming {0} of {1}"),
    (re.compile(r"^ocr: (\d+) crops in"), "Read {0} covers"),
    (re.compile(r"^vlm: (\d+)/(\d+)$"), "Taking a closer look, {0} of {1}"),
    (re.compile(r"^vlm: (\d+) crops,"), "Took a closer look at {0}"),
    (re.compile(r"^claude: (\d+) unnamed crops"), "Checking {0} hard ones"),
    (re.compile(r"^named (\d+)/(\d+) crops"), "Named {0} of {1}"),
    (re.compile(r"^priced (\d+)/(\d+)"), "Getting prices, {0} of {1}"),
]

START = {"Finding records": "Finding records…", "Naming them": "Naming…",
         "Pricing": "Getting prices…",
         "Cover pictures": "Straightening covers…", "Keepers": "Picking keepers…",
         "Cover art": "Getting cover art…"}


def plain(line: str) -> str | None:
    """Plain words for a progress line, or None for lines the user need not see."""
    for pattern, words in RULES:
        m = pattern.match(line.strip())
        if m:
            return words.format(*m.groups())
    return None


# One name per thing, everywhere: tabs, views, chips, badges, groups, alerts, settings.
# Templates and alert text take their labels from here (Jinja global `w`), so a name is
# changed in one place (docs/nav-spec.md, "Names").
W = {
    # tabs
    "dig": "Dig", "finds": "Finds", "review": "Review", "visits": "Visits",
    "settings": "Settings", "favorites": "Favorites",
    # views (what "best" means) and the Music chips
    "value": "Value", "demand": "Demand", "music": "Music", "order": "Crate order",
    "all": "All", "essentials": "Essentials", "top": "Top rated", "foryou": "For you",
    # badges and groups
    "b_wantlist": "WANTLIST", "b_demand": "IN DEMAND", "b_flip": "FLIP",
    "b_shiny": "SHINY?", "b_pressing": "PRESSING",  # alerts also say ESSENTIALS
    "wantlist": "Wantlist", "on_wantlist": "On your wantlist", "in_demand": "In demand",
    "to_review": "To review", "check_pressing": "Check pressing", "flip": "Flip",
    "shiny": "Shiny",
    # one verdict control
    "right": "Right", "wrong": "Wrong", "hold": "Hold",
    # alert settings
    "a_gold": "{tier} and up", "a_wantlist": "Wantlist matches", "a_demand": "In demand",
    "a_shiny": "Shiny pressings", "a_essentials": "Essentials",
}
