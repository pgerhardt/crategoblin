"""The pipeline's own progress lines, said in plain words for the progress view."""
from __future__ import annotations

import re

RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"^(\d+) segments\b"), "Found {0} records"),
    (re.compile(r"^ocr: (\d+)/(\d+)$"), "Reading covers, {0} of {1}"),
    (re.compile(r"^ocr: (\d+) crops in"), "Read {0} covers"),
    (re.compile(r"^vlm: (\d+)/(\d+)$"), "Looking closer, {0} of {1}"),
    (re.compile(r"^vlm: (\d+) crops,"), "Looked closer at {0} covers"),
    (re.compile(r"^claude: (\d+) unnamed crops"), "Getting help with {0} hard ones"),
    (re.compile(r"^named (\d+)/(\d+) crops"), "Named {0} of {1}"),
    (re.compile(r"^priced (\d+)/(\d+)"), "Getting prices, {0} of {1}"),
]

START = {"Finding records": "Finding records…", "Naming them": "Reading covers…",
         "Pricing": "Getting prices…"}


def plain(line: str) -> str | None:
    """Plain words for a progress line, or None for lines the user need not see."""
    for pattern, words in RULES:
        m = pattern.match(line.strip())
        if m:
            return words.format(*m.groups())
    return None
