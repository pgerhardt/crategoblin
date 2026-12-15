"""The Music list's order is made on the phone (static/vlist.js): run it in a real browser."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).parent
JS = HERE.parent / "src/crategoblin/web/static/vlist.js"
CHROME = shutil.which("google-chrome") or shutil.which("chromium")


def total(keeper: str, foryou: str) -> float:
    k, f = float(keeper or -9), float(foryou or -9)
    return k + (0.3 * f if f > -9 else 0)


@pytest.mark.skipif(CHROME is None, reason="no browser here")
def test_the_all_list_is_in_score_order_with_unscored_rows_last(tmp_path):
    # (essentials, for you, bars) of the 132 rows of the Hillcrest Hope 45s visit as they were
    # on 2026-12-15: 33 without an Essentials score, which left the list out of order
    rows = json.loads((HERE / "fixtures/music_rows_45s.json").read_text())
    html = "".join(f'<a class="rec" data-k="{i}" data-n="1" data-crates=" 1 " data-t="{i}" '
                   f'data-keeper="{k}" data-foryou="{f}" data-bar="{b}" data-value="0"></a>'
                   for i, (k, f, b) in enumerate(rows))
    page = tmp_path / "list.html"
    page.write_text(f"""<!doctype html><div id="vlist" data-scope="visit" data-foryou="1">
<button data-by="music"></button><nav class="mchips"></nav><div class="rows">{html}</div>
<p class="empty"></p><template class="t-divider"><h2>--</h2></template></div>
<script>history.replaceState(null, "", "?by=music");</script><script>{JS.read_text()}</script>""")
    out = subprocess.run([CHROME, "--headless", "--no-sandbox", "--disable-gpu",
                          f"--user-data-dir={tmp_path / 'c'}", "--dump-dom", f"{page.as_uri()}?by=music"],
                         capture_output=True, text=True, timeout=60, check=False).stdout
    order = [int(i) for i in re.findall(r'<a class="rec" data-k="(\d+)"', out)]
    assert sorted(order) == list(range(len(rows)))
    above = [i for i in order if "k" in rows[i][2]]
    below = [i for i in order if "k" not in rows[i][2]]
    assert order == above + below and "<h2>--</h2>" in out
    for part in (above, below):
        got = [total(*rows[i][:2]) for i in part]
        assert got == sorted(got, reverse=True)
    blank = [i for i in order if rows[i][0] == ""]
    assert len(blank) == 33 and order[-33:] == blank
