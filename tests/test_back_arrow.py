"""The iPhone app has its own Back and hides the page's with `header.top a.back`: the arrow
keeps that class and place on every page that has one."""
import re
from pathlib import Path

T = Path(__file__).parents[1] / "src/crategoblin/web/templates"


def test_every_pages_back_arrow_is_header_top_a_back():
    found = 0
    for f in sorted(T.glob("*.html")):
        s = f.read_text()
        heads = "".join(re.findall(r'<header class="top[ "].*?</header>', s, re.DOTALL))
        arrows = re.findall(r"<a ([^>]*)>\s*‹\s*</a>", s)
        assert all(a.startswith('class="back" ') for a in arrows), (f.name, arrows)
        assert len(arrows) == heads.count('<a class="back" ') == s.count('class="back"'), f.name
        found += len(arrows)
    assert found >= 17
